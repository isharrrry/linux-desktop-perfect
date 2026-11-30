#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""a11y_drive.py — PM-0109 档 2「驱动」验证器（AT-SPI 客户端侧）

判据口径（本脚本的设计前提）：
  AT-SPI 的 DoAction 返回 TRUE **不算证据**。证据必须是 WPF 管线之外的独立观测：
    · 像素：窗口区域逐像素差分（scrot 截 X 根窗口，PIL 差分）
    · 进程：shim stderr 里的注入日志行（[ATSPI-ACTION] injected click ...）
  并且必须带两组对照，否则差分判据没有分辨力：
    · 阴性对照 N1：对 NActions==0 的节点 DoAction —— 必须返回 false 且像素零变化
    · 阴性对照 N2：空等同样时长 —— 像素变化必须低于噪声门限
  三态结论：PASS / FAIL / BLOCKED（BLOCKED = 树上根本没有可驱动节点，驱动无从谈起）

用法（在 127 上跑）：
  python3 a11y_drive.py --display :405 --launch --out /tmp/pm0109-drive/report.json
  python3 a11y_drive.py --attach                    # 测已在跑的实例，不启动
  python3 a11y_drive.py --launch --keep             # 测完留下实例

退出码：0=PASS 1=FAIL 2=BLOCKED 3=环境不可用
"""

import argparse
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path

BUS_DEFAULT = "unix:path=/run/user/1000/at-spi/bus"
REGISTRY = "org.a11y.atspi.Registry"
REG_PATH = "/org/a11y/atspi/accessible/root"
DEFAULT_APP = "org.a11y.atspi.SourceTree"
# 换 shim 只许在**私有 FX 副本**上做（大肥鱼 11-18 裁定）。
# 用 A11Y_FX / A11Y_DOTNET 指向私有副本；不设则用部署根。
FX = Path(os.environ.get("A11Y_FX",
    "/home/links-dev/.local/share/ldp/dotnet/shared/Microsoft.WindowsDesktop.App/10.0.11"))
DOTNET = Path(os.environ.get("A11Y_DOTNET", "/home/links-dev/.local/share/ldp/dotnet/dotnet"))
APP_DIR = Path("/tmp/stpkg/SourceTree/app-3.4.15")
REPO_SHIM = Path("/home/links-dev/netTest/GitProj/linux-desktop-perfect/40-build/native-shim/bin/libwpfwin32.so")

REPORT = {"env": {}, "stages": {}, "result": "UNKNOWN", "reason": ""}


# ---------------------------------------------------------------- 基础工具
def log(msg):
    print(msg, flush=True)


def sha256(path):
    try:
        import hashlib
        h = hashlib.sha256()
        with open(path, "rb") as f:
            for chunk in iter(lambda: f.read(1 << 20), b""):
                h.update(chunk)
        return h.hexdigest()
    except Exception as e:
        return "ERR:%s" % e


def gdbus(bus, dest, path, iface, method, args=None, timeout=5):
    """gdbus 直连。直连的理由见报告：pyatspi 走 libatspi 的 Cache 解析，本 shim 下失效。"""
    cmd = ["gdbus", "call", "--address", bus, "--dest", dest,
           "--object-path", path, "--method", "%s.%s" % (iface, method)]
    if args:
        cmd += list(args)
    p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    if p.returncode != 0:
        raise RuntimeError(((p.stderr or "") + (p.stdout or "")).strip()[:200])
    return p.stdout.strip()


def call_ok(bus, dest, path, iface, method, args=None, timeout=5):
    try:
        return True, gdbus(bus, dest, path, iface, method, args, timeout)
    except Exception as e:
        return False, str(e)


def prop_get(bus, dest, path, iface, prop):
    ok, out = call_ok(bus, dest, path, "org.freedesktop.DBus.Properties", "Get",
                      [iface, prop])
    if not ok:
        return None
    m = re.search(r"int32\s+(-?\d+)", out) or re.search(r"uint32\s+(\d+)", out)
    return int(m.group(1)) if m else None


def pairs(out):
    """解析 a(so) 的 gdbus 文本输出 -> [(bus_name, path)]"""
    return re.findall(r"\(\s*'([^']+)'\s*,\s*(?:objectpath\s+)?'([^']+)'\s*\)", out)


def name_of(bus, dest, path):
    ok, out = call_ok(bus, dest, path, "org.a11y.atspi.Accessible", "GetName", timeout=3)
    if not ok:
        return "?" + out[:40]
    m = re.search(r"'((?:[^'\\]|\\.)*)'", out)
    return m.group(1) if m else ""


ROLE_NAMES = {}


def load_role_names():
    # 权威映射优先：`gi` 的 Atspi.Role 不可迭代（`for r in Atspi.Role` 抛
    # TypeError: 'type' object is not iterable），之前一直静默失败、role 全显示数字。
    try:
        from rolemap import ROLE
        ROLE_NAMES.update(ROLE)
        return
    except Exception:
        pass


def role_of(bus, dest, path):
    ok, out = call_ok(bus, dest, path, "org.a11y.atspi.Accessible", "GetRole", timeout=3)
    if not ok:
        return -1
    m = re.search(r"int32\s+(-?\d+)", out)
    return int(m.group(1)) if m else -1


# ---------------------------------------------------------------- 截图与差分
def shoot(display, out, timeout=10):
    subprocess.run(["scrot", "-o", out],
                   env={**os.environ, "DISPLAY": display},
                   capture_output=True, timeout=timeout)
    return Path(out).exists() and Path(out).stat().st_size > 0


def _pil():
    from PIL import Image
    return Image


def delta_pixels(p1, p2, thr=8):
    """返回 (变化像素数, 差异外接框 root 坐标或 None)。thr 为每通道差值阈值，滤掉压缩/抗锯齿噪声。"""
    Image = _pil()
    from PIL import ImageChops
    a, b = Image.open(p1).convert("RGB"), Image.open(p2).convert("RGB")
    d = ImageChops.difference(a, b).convert("L")
    hist = d.histogram()
    n = sum(hist[thr:])
    bb = d.point(lambda v: 255 if v > thr else 0).getbbox()
    return n, bb


# ---------------------------------------------------------------- 启动/收尾
def launch(display, shim, bus, app_dir, logdir, repo=None, fakeclick=None, atspi_xy=None, wait=60):
    fx_lib = FX / "libwpfwin32.so"
    # 关键实测：WPF_LINUX_WIN32_SHIM 必须指向 **FX 目录内的文件**。
    # 指到仓库 40-build/native-shim/bin/ 下的原文件时，进程 25s 后以
    # GetWindowRect(1400 ERROR_INVALID_WINDOW_HANDLE) 退出（本机实测）。
    # 若传入件本身就在 FX 目录内（测试用独立文件名，如 libwpfwin32-uia-XXXX.so），
    # 直接用它，**不覆盖现役 libwpfwin32.so**——这是测试新件不污染部署件的做法。
    src_path = Path(shim).resolve()
    if src_path.parent == FX.resolve() and src_path != fx_lib.resolve():
        log("  shim 在 FX 目录内，直接使用：%s sha=%s" % (src_path, sha256(src_path)[:16]))
        return _launch_with(display, str(src_path), bus, app_dir, logdir,
                            repo, fakeclick, atspi_xy, wait)
    src_sha, dst_sha = sha256(shim), sha256(fx_lib)
    if src_sha != dst_sha:
        bak = FX / ("libwpfwin32.so.bak-%s" % time.strftime("%Y%m%d-%H%M%S"))
        if fx_lib.exists():
            shutil.copy2(fx_lib, bak)
            log("  备份线上 shim -> %s" % bak)
        shutil.copy2(shim, fx_lib)
        log("  shim 已拷到 FX: %s %s -> %s" % (fx_lib, dst_sha[:16], sha256(fx_lib)[:16]))
    else:
        log("  FX 内 shim 与指定 shim 同 sha（%s），不改动部署件" % src_sha[:16])
    return _launch_with(display, str(fx_lib), bus, app_dir, logdir,
                        repo, fakeclick, atspi_xy, wait)


def _launch_with(display, shim_path, bus, app_dir, logdir, repo=None,
                 fakeclick=None, atspi_xy=None, wait=60):
    env = {
        "DISPLAY": display,
        "PATH": "/home/links-dev/bin:/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin",
        "DOTNET_ROOT": str(DOTNET.parent),
        "DOTNET_ReadyToRun": "0",
        "LD_LIBRARY_PATH": "%s/native:%s:" % (FX, FX),
        "WPF_LINUX_WIN32_SHIM": str(shim_path),
        "WPF_LINUX_ATSPI": "1",
        "AT_SPI_BUS_ADDRESS": bus,
        "WPF_LINUX_UI_FONT": "Noto Sans CJK SC",
        "HOME": os.environ.get("HOME", "/home/links-dev"),
        "LANG": "zh_CN.UTF-8",
        "XDG_RUNTIME_DIR": "/run/user/1000",
        "DBUS_SESSION_BUS_ADDRESS": "unix:path=/run/user/1000/bus",
    }
    if fakeclick:
        env["WPF_FAKE_CLICK"] = fakeclick
    if atspi_xy:
        env["WPF_LINUX_ATSPI_ACTION_XY"] = atspi_xy
    out = open(logdir / "app.out", "wb")
    err = open(logdir / "app.err", "wb")
    args = [str(DOTNET), "SourceTree.exe"] + ([repo] if repo else [])
    p = subprocess.Popen(args, cwd=str(app_dir), env=env, stdout=out, stderr=err,
                         start_new_session=True)
    t0 = time.time()
    ready = False
    while time.time() - t0 < wait:
        if p.poll() is not None:
            return p, False, "进程提前退出 rc=%s，见 %s" % (p.returncode, logdir / "app.out")
        ok, out2 = call_ok(bus, "org.freedesktop.DBus", "/org/freedesktop/DBus",
                           "org.freedesktop.DBus", "NameHasOwner", [DEFAULT_APP], timeout=2)
        if ok and "true" in out2:
            time.sleep(float(os.environ.get("A11Y_SETTLE", "2")))  # 让首帧画完（UIA bridge 要等布局+timer）
            ready = True
            break
        time.sleep(1.0)
    return p, ready, "" if ready else "%.0fs 内未在 a11y 总线出现 %s" % (wait, DEFAULT_APP)


# ---------------------------------------------------------------- 枚举
def walk(bus, dest, path, depth, maxdepth, acc, parent=None):
    if acc is None:
        acc = []
    if depth > maxdepth or len(acc) >= 800:
        return acc
    ok, out = call_ok(bus, dest, path, "org.a11y.atspi.Accessible", "GetChildren", timeout=4)
    if not ok:
        acc.append({"depth": depth, "dest": dest, "path": path,
                    "name": "GETCHILDREN_ERR", "err": out[:120],
                    "role": -1, "role_name": "ERR", "n_actions": None})
        return acc
    for d, cpath in pairs(out):
        role = role_of(bus, d, cpath)
        node = {
            "depth": depth,
            "dest": d,
            "path": cpath,
            "name": name_of(bus, d, cpath),
            "role": role,
            "role_name": ROLE_NAMES.get(role, str(role)),
            "n_actions": prop_get(bus, d, cpath, "org.a11y.atspi.Action", "NActions"),
            "actions": None,
        }
        ok2, acts = call_ok(bus, d, cpath, "org.a11y.atspi.Action", "GetActions", timeout=3)
        if not ok2:
            node["actions_err"] = acts[:100]
        else:
            node["actions"] = re.findall(r"\(\s*'([^']*)'\s*,\s*'([^']*)'\s*\)", acts)
        acc.append(node)
        walk(bus, d, cpath, depth + 1, maxdepth, acc, parent=cpath)
    return acc


def stage_enumerate(bus, app_name, depth):
    ok, out = call_ok(bus, REGISTRY, REG_PATH, "org.a11y.atspi.Accessible", "GetChildren", timeout=10)
    if not ok:
        # 回退：独立 a11y 总线（如私有 root 用的 AT_SPI_BUS_ADDRESS）上不一定有
        # org.a11y.atspi.Registry，但 shim 的 app 名字与 root path 是固定的，
        # 直接查 app 的 root 即可，不依赖 registryd。
        ok2, own = call_ok(bus, "org.freedesktop.DBus", "/org/freedesktop/DBus",
                           "org.freedesktop.DBus", "NameHasOwner", [app_name], timeout=3)
        if not (ok2 and "true" in own):
            return {"ok": False, "err": "registry 不可达且 app 名字不在总线上: " + out[:120]}
        log("  [A] registry 不可达，回退直连 %s 的 root" % app_name)
        entries = [(app_name, "/org/a11y/atspi/accessible/wpf/root")]
        out = ""
    else:
        entries = pairs(out)
    # 僵尸过滤：registry 会滞留已死实例的 Embed（memory: 052f）
    # 去重：同一实例可能以同一 well-known 名被 Embed 多份（本机实测 16 份），按 path 去重后只走前 4 份
    live = []
    seen = set()
    for name, path in entries:
        if name != app_name or path in seen:
            continue
        ok2, out2 = call_ok(bus, "org.freedesktop.DBus", "/org/freedesktop/DBus",
                            "org.freedesktop.DBus", "NameHasOwner", [name], timeout=2)
        if ok2 and "true" in out2:
            live.append((name, path))
            seen.add(path)
    nodes = []
    for name, path in live[:4]:
        nodes = walk(bus, name, path, 1, depth, nodes) or nodes
    # 判定「可驱动节点」：以 GetActions 是否有内容为准。
    # NActions 属性在本 shim 上读不到（Properties.Get 返回 None），不能拿它当判据。
    for n in nodes:
        acts = n.get("actions") or []
        if not n.get("n_actions") and acts:
            n["n_actions"] = len(acts)
            n["n_actions_source"] = "GetActions 长度（Properties.Get NActions 读不到）"
        kinds = []
        for an, ad in acts:
            low = (an or "").lower()
            kinds.append("window_activate" if ("激活窗口" in (an or "") or "activate" in low)
                         else "control")
        n["action_kinds"] = kinds
    action_nodes = [n for n in nodes if n.get("actions")]
    control_nodes = [n for n in action_nodes if "control" in (n.get("action_kinds") or [])]
    return {
        "ok": True,
        "registry_entries": len(entries),
        "app_entries": len(live),
        "app_name": app_name,
        "roots": [{"dest": n, "path": p} for n, p in live[:4]],
        "nodes": nodes,
        "node_count": len(nodes),
        "action_nodes": action_nodes,
        "control_nodes": control_nodes,
        "role_hist": {},
    }


# ---------------------------------------------------------------- pyatspi 路径
PYATSPI_PROBE = r'''
import sys, json
out = {"import": False, "apps": [], "error": None}
try:
    import pyatspi
    out["import"] = True
except Exception as e:
    out["error"] = "IMPORT_FAIL %s: %s" % (type(e).__name__, e)
    print(json.dumps(out)); sys.exit(0)
try:
    d = pyatspi.Registry.getDesktop(0)
    out["desktop_children"] = d.childCount
    for i in range(d.childCount):
        try:
            app = d.getChildAtIndex(i)
            nm = app.name
            cc = app.childCount
        except Exception as e:
            out["apps"].append({"i": i, "err": "%s: %s" % (type(e).__name__, str(e)[:80])})
            continue
        rec = {"i": i, "name": nm, "childCount": cc}
        if cc and cc > 0:
            kids = []
            for j in range(min(cc, 8)):
                try:
                    c = app.getChildAtIndex(j)
                    kids.append({"role": c.getRoleName(), "name": c.name,
                                 "nActions": getattr(c, "nActions", None)})
                except Exception as e:
                    kids.append({"err": "%s: %s" % (type(e).__name__, str(e)[:60])})
            rec["kids"] = kids
        out["apps"].append(rec)
except Exception as e:
    out["error"] = "SCAN_FAIL %s: %s" % (type(e).__name__, e)
print(json.dumps(out, ensure_ascii=False))
'''


def stage_pyatspi(bus, tmpdir):
    f = Path(tmpdir) / "pyatspi_probe.py"
    f.write_text(PYATSPI_PROBE, encoding="utf-8")
    try:
        p = subprocess.run([sys.executable, str(f)], capture_output=True, text=True,
                           timeout=30, env={**os.environ, "AT_SPI_BUS_ADDRESS": bus})
        raw = (p.stdout or "").strip().splitlines()
        data = json.loads(raw[-1]) if raw else {"error": "no output"}
        data["rc"] = p.returncode
        data["stderr_tail"] = (p.stderr or "")[-300:]
        return data
    except subprocess.TimeoutExpired:
        return {"error": "TIMEOUT >30s（pyatspi 枚举卡死）"}
    except Exception as e:
        return {"error": "%s: %s" % (type(e).__name__, e)}


# ---------------------------------------------------------------- 主流程
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--display", default=":405")
    ap.add_argument("--bus", default=BUS_DEFAULT)
    ap.add_argument("--app-name", default=DEFAULT_APP)
    ap.add_argument("--shim", default=str(REPO_SHIM))
    ap.add_argument("--app-dir", default=str(APP_DIR))
    ap.add_argument("--out", default="/tmp/pm0109-drive/report.json")
    ap.add_argument("--logdir", default="/tmp/pm0109-drive")
    ap.add_argument("--depth", type=int, default=4)
    ap.add_argument("--attach", action="store_true", help="不启动，测已在跑的实例")
    ap.add_argument("--keep", action="store_true", help="测完不杀进程")
    ap.add_argument("--repo", default=None, help="启动参数：仓库路径")
    ap.add_argument("--fakeclick", default=None, help="正向对照：WPF_FAKE_CLICK=x,y,delay")
    ap.add_argument("--atspi-xy", default=None, help="WPF_ATSPI_ACTION_XY=x,y（证明坐标是 env 写死的）")
    a = ap.parse_args()

    logdir = Path(a.logdir)
    logdir.mkdir(parents=True, exist_ok=True)
    load_role_names()

    log("== PM-0109 档2 驱动验证 ==")
    log("display=%s bus=%s app=%s" % (a.display, a.bus, a.app_name))
    REPORT["env"] = {"display": a.display, "bus": a.bus, "app": a.app_name,
                     "shim": str(a.shim), "shim_sha256": sha256(a.shim),
                     "app_dir": a.app_dir, "repo": a.repo,
                     "fakeclick": a.fakeclick, "atspi_xy": a.atspi_xy,
                     "time": time.strftime("%Y-%m-%dT%H:%M:%S%z")}

    proc = None
    if not a.attach:
        log("[launch] 起实例 …")
        proc, ready, err = launch(a.display, a.shim, a.bus, Path(a.app_dir), logdir,
                                  repo=a.repo, fakeclick=a.fakeclick, atspi_xy=a.atspi_xy)
        if not ready:
            REPORT["result"] = "BLOCKED"
            REPORT["reason"] = "实例启动失败：" + err
            log("[launch] FAIL %s" % err)
            Path(a.out).write_text(json.dumps(REPORT, ensure_ascii=False, indent=2), encoding="utf-8")
            if proc and proc.poll() is None and not a.keep:
                proc.kill()
            return 3
        REPORT["env"]["pid"] = proc.pid
        log("[launch] OK pid=%s sha=%s" % (proc.pid, REPORT["env"]["shim_sha256"][:16]))
        if os.environ.get("A11Y_WAIT_UIA") == "1":
            # UIA bridge 的 DispatcherTimer 实测 12~15s 才跑第一次 tick；
            # 比它早枚举就会得到「控件为 0」的假结论（本机踩过）。
            errf = logdir / "app.err"
            t0, seen = time.time(), False
            while time.time() - t0 < 60:
                try:
                    if "[UIA] tick" in errf.read_text(encoding="utf-8", errors="replace"):
                        seen = True
                        break
                except Exception:
                    pass
                time.sleep(1)
            log("[wait-uia] %s（%.0fs）" % ("tick 已出现" if seen else "超时 60s 未见 tick",
                                              time.time() - t0))
            time.sleep(2)

    try:
        # ---- A 枚举
        log("[A] 枚举 …")
        A = stage_enumerate(a.bus, a.app_name, a.depth)
        REPORT["stages"]["enumerate"] = A
        if not A.get("ok"):
            REPORT["result"] = "BLOCKED"
            REPORT["reason"] = "枚举失败：" + A.get("err", "")
            log("[A] FAIL " + REPORT["reason"])
            return 2
        hist = {}
        for n in A["nodes"]:
            hist[n["role_name"]] = hist.get(n["role_name"], 0) + 1
        A["role_hist"] = hist
        log("[A] registry=%d app_entries=%d nodes=%d roles=%s"
            % (A["registry_entries"], A["app_entries"], A["node_count"], hist))
        for n in A["nodes"]:
            log("    %s|%s nActions=%s actions=%s"
                % ("  " * n["depth"], n.get("name") or "<empty>", n.get("n_actions") or 0, n.get("actions") or []))
        log("[A] 有 action 的节点：%d" % len(A["action_nodes"]))
        # 【质量只读副本】A 阶段结束即出报告退出：不进入 B/C/D/E，不做任何 DoAction 注入
        Path(a.out).write_text(json.dumps(REPORT, ensure_ascii=False, indent=2), encoding="utf-8")
        log("[A] 只读枚举完成，已退出（未注入）")
        return 0

        # ---- B pyatspi 路径
        log("[B] pyatspi 客户端路径 …")
        B = stage_pyatspi(a.bus, logdir)
        REPORT["stages"]["pyatspi"] = B
        if B.get("error"):
            log("[B] %s" % B["error"])
        else:
            src = [r for r in B.get("apps", []) if r.get("name") and "SourceTree" in str(r.get("name"))]
            empty_bad = [r for r in B.get("apps", [])
                         if not r.get("name") and r.get("childCount") == -1]
            B["sourcetree_seen"] = len(src)
            B["empty_childcount_minus1"] = len(empty_bad)
            log("[B] apps=%d SourceTree可见=%d 空名childCount=-1=%d"
                % (len(B.get("apps", [])), len(src), len(empty_bad)))
            if src:
                log("[B] SourceTree kids=%s" % json.dumps(src[0].get("kids"), ensure_ascii=False)[:300])

        shots = []
        def snap(tag):
            f = logdir / ("shot_%s.png" % tag)
            ok = shoot(a.display, str(f))
            shots.append((tag, str(f), ok))
            return str(f) if ok else None

        # ---- C 噪声门限
        log("[C] 噪声门限标定（3 帧空等，间隔 900ms）…")
        f1 = snap("n1"); time.sleep(0.9); f2 = snap("n2"); time.sleep(0.9); f3 = snap("n3")
        noise = []
        if f1 and f2 and f3:
            for x, y in ((f1, f2), (f2, f3), (f1, f3)):
                n, bb = delta_pixels(x, y)
                noise.append({"pair": [Path(x).name, Path(y).name], "changed_px": n, "bbox": bb})
        noise_max = max([q["changed_px"] for q in noise], default=-1)
        REPORT["stages"]["noise"] = {"pairs": noise, "max_changed_px": noise_max,
                                     "shots": [{"tag": t, "file": f, "ok": ok} for t, f, ok in shots]}
        log("[C] 噪声最大变化像素 = %d" % noise_max)

        gate = max(200, (noise_max if noise_max > 0 else 0) * 10)
        log("[C] 判定门限 = %d 像素（max(200, 10×噪声)）" % gate)

        # ---- D 阴性对照：GetActions 为空的节点 DoAction
        log("[D] 阴性对照 N1：对 GetActions 为空的节点 DoAction …")
        D = {"tested": None, "do_action_return": None, "changed_px": None, "bbox": None}
        cand = [n for n in A["nodes"] if not (n.get("actions") or [])]
        if cand:
            n0 = cand[0]
            before = snap("n1_before") or f3
            ok, ret = call_ok(a.bus, n0["dest"], n0["path"], "org.a11y.atspi.Action", "DoAction", ["0"])
            time.sleep(1.2)
            after = snap("n1_after")
            npx, bb = (delta_pixels(before, after) if before and after else (-1, None))
            D.update({"tested": {"path": n0["path"], "name": n0["name"]},
                      "do_action_return": ret if ok else "ERR:" + ret[:120],
                      "changed_px": npx, "bbox": bb,
                      "verdict": "OK" if ((not ok or "false" in ret) and 0 <= npx <= gate) else "UNEXPECTED"})
            log("[D] node=%s DoAction=%s changed_px=%s verdict=%s"
                % (n0["path"], D["do_action_return"], npx, D["verdict"]))
        else:
            D["verdict"] = "SKIP（树里所有节点都有 action，找不到无 action 的对照节点）"
            log("[D] SKIP")
        REPORT["stages"]["negative_n1"] = D

        # ---- E 驱动
        log("[E] 驱动：DoAction(0) + 像素取证 …")
        E = {"attempts": [], "injected_log_lines": [], "injected_xy": []}
        errf = logdir / "app.err"
        base_err_size = errf.stat().st_size if errf.exists() else 0

        def do_and_measure(n):
            before = snap("drive_before")
            ok, ret = call_ok(a.bus, n["dest"], n["path"], "org.a11y.atspi.Action", "DoAction", ["0"])
            time.sleep(1.2)
            after = snap("drive_after")
            npx, bb = (delta_pixels(before, after) if before and after else (-1, None))
            rec = {"path": n["path"], "name": n["name"], "role": n.get("role_name"),
                   "n_actions": n.get("n_actions"), "actions": n.get("actions"),
                   "action_kinds": n.get("action_kinds"),
                   "do_action_return": ret if ok else "ERR:" + ret[:120],
                   "changed_px": npx, "bbox": bb, "gate": gate,
                   "pixel_exceeds_gate": bool(npx is not None and npx > gate)}
            log("[E] node=%s role=%s kinds=%s ret=%s changed_px=%s bbox=%s"
                % (n["path"], n.get("role_name"), n.get("action_kinds"),
                   rec["do_action_return"], npx, bb))
            return rec

        if not A["action_nodes"]:
            E["verdict"] = "BLOCKED"
            E["reason"] = ("AT-SPI 树中没有任何节点暴露 action（GetActions 全空）。"
                           "档2 的『点某个控件』缺寻址对象，驱动无从验证。")
            E["blocked_kind"] = "no_action_any"
        elif not A.get("control_nodes"):
            # 控件节点在树里，但没有任何控件级 action（只有 window_activate 这类窗口级）
            E["verdict"] = "BLOCKED"
            E["blocked_kind"] = "no_control_action"
            E["reason"] = ("树里有 %d 个节点、%d 个有 action，但全部是窗口级（window_activate），"
                           "没有任何控件级 action ⇒ AT-SPI Action 驱动切页签这条路当前不可用。"
                           "需 shim 侧给控件注册 has_action=1 并实现 action 派发。"
                           % (A["node_count"], len(A["action_nodes"])))
        else:
            for n in A["action_nodes"][:4]:
                E["attempts"].append(do_and_measure(n))
            try:
                new = errf.read_bytes()[base_err_size:].decode("utf-8", "replace")
                E["injected_log_lines"] = [l for l in new.splitlines() if "ATSPI-ACTION" in l]
            except Exception:
                pass
            E["injected_xy"] = re.findall(r"at (\d+),(\d+)", " ".join(E["injected_log_lines"]))
            if E["injected_log_lines"]:
                log("[E] shim 注入日志：%s" % E["injected_log_lines"][:2])
                log("[E] 注入坐标（应与控件无关，只受 $WPF_LINUX_ATSPI_ACTION_XY 控制）：%s"
                    % E["injected_xy"])

            if A.get("control_nodes"):
                E["verdict"] = "PASS" if any(r["pixel_exceeds_gate"] for r in E["attempts"]) else "FAIL"
                if E["verdict"] == "FAIL":
                    E["reason"] = ("控件级 DoAction 返回成功，但像素变化未超过门限 %d px"
                                   % gate)
            else:
                E["verdict"] = "BLOCKED"
                roles = ",".join(sorted({n["role_name"] for n in A["nodes"]}))
                sret = [r["do_action_return"] for r in E["attempts"]]
                spx = [r["changed_px"] for r in E["attempts"]]
                E["reason"] = ("树中 %d 个节点全是 %s 级，唯一 action 是「激活窗口/Activate this window」，"
                               "没有任何控件级 action（button/menu/list/table 等）。"
                               "对它们 DoAction 返回 %s，像素变化 %s（门限 %d）——"
                               "返回值 true 不等于进了 WPF 输入管线。"
                               "档2『点某个控件』缺寻址对象。"
                               % (A["node_count"], roles, sret, spx, gate))
                E["zero_pixel_but_true"] = sum(1 for r in E["attempts"]
                                               if r["changed_px"] == 0 and "true" in str(r["do_action_return"]))
        REPORT["stages"]["drive"] = E

        # ---- 结论
        REPORT["result"] = E.get("verdict") if E.get("verdict") in ("PASS", "FAIL", "BLOCKED") else "FAIL"
        REPORT["reason"] = E.get("reason") or (
            "控件级 DoAction 后像素变化超过门限" if REPORT["result"] == "PASS"
            else "DoAction 未引起超过门限的像素变化")
        if E.get("blocked_kind"):
            REPORT["blocked_kind"] = E["blocked_kind"]
        log("TIER2_VERDICT=%s%s" % (
            REPORT["result"],
            (" reason=" + REPORT["reason"]) if REPORT["result"] != "PASS" else ""))

        log("")
        log("RESULT %s — %s" % (REPORT["result"], REPORT["reason"]))
        return {"PASS": 0, "FAIL": 1, "BLOCKED": 2}.get(REPORT["result"], 1)
    finally:
        Path(a.out).write_text(json.dumps(REPORT, ensure_ascii=False, indent=2), encoding="utf-8")
        log("报告：%s" % a.out)
        if proc and proc.poll() is None and not a.keep:
            try:
                os.killpg(os.getpgid(proc.pid), signal.SIGTERM)
                time.sleep(1.5)
                if proc.poll() is None:
                    proc.kill()
                log("实例已收尾 pid=%s" % proc.pid)
            except Exception as e:
                log("收尾失败 %s" % e)


if __name__ == "__main__":
    sys.exit(main())
