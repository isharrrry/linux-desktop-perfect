#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""stage1-accept.py — 阶段 1 部署验收（:10，只读）

验收项（对应群目标阶段 1）：
  1) 健康 N 秒：进程存活、主窗口一直在（默认 60s）；
  2) 无崩溃关键字：只扫描「本轮启动之后新增」的日志（不把昨天的旧崩点算进来）；
  3) 工具栏 + tab 截图证据：整窗 PNG + 顶部条带 2× 放大（判「文字可识别」由人看图）；
  4) 可选 --probe-log：统计 OpenRepoInTab 结果与崩溃关键字（打开新仓库不崩，需 DotNET 探针产出）。

用法：
  python3 stage1-accept.py --display :10 --window-name Sourcetree --seconds 60 --out <dir>
  python3 stage1-accept.py --pid 12345 --dry-run 10     # 只测脚本，不判 60s
"""

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

try:
    from PIL import ImageGrab
except Exception as exc:  # pragma: no cover
    print("FATAL: 需要 Pillow: %r" % (exc,))
    sys.exit(2)

CRASH_PATTERNS = [
    "RenderTransform.ScaleX",
    "KeyNotFoundException",
    "The application is terminating",
    "Unhandled exception",
    "core dumped",
    "Segmentation fault",
    "SIGSEGV",
    "SIGABRT",
    "Aborted",
]
BASE = Path("/home/links-dev/netTest/GitProj/linux-desktop-perfect/50-verify/perf")


def sh(cmd, timeout=8, env=None):
    try:
        return subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                              text=True, timeout=timeout, env=env)
    except Exception:
        return subprocess.CompletedProcess(cmd, 1, "", "")


def find_pid(display):
    for name in os.listdir("/proc"):
        if not name.isdigit():
            continue
        try:
            cmd = Path("/proc/%s/cmdline" % name).read_bytes().replace(b"\0", b" ").decode("utf-8", "replace")
        except Exception:
            continue
        if "SourceTree.exe" not in cmd:
            continue
        try:
            raw = Path("/proc/%s/environ" % name).read_bytes()
        except Exception:
            continue
        env = {}
        for item in raw.split(b"\0"):
            if b"=" in item:
                k, v = item.split(b"=", 1)
                env[k.decode("utf-8", "replace")] = v.decode("utf-8", "replace")
        if display and env.get("DISPLAY") and env["DISPLAY"] != display:
            continue
        return int(name)
    return None


def env_for(display):
    env = os.environ.copy()
    env["DISPLAY"] = display
    xa = os.environ.get("XAUTHORITY")
    if not xa:
        cand = Path.home() / ".Xauthority"
        if cand.exists():
            xa = str(cand)
    if xa and Path(xa).exists():
        env["XAUTHORITY"] = xa
    return env


def find_window(display, pid):
    out = sh(["xdotool", "search", "--onlyvisible", "--pid", str(pid),
              "--name", "Sourcetree"], env=env_for(display))
    ids = [int(x) for x in out.stdout.split() if x.strip().isdigit()]
    return ids[0] if ids else None


def window_geo(display, wid):
    out = sh(["xdotool", "getwindowgeometry", "--shell", str(wid)], env=env_for(display))
    geo = {}
    for line in out.stdout.splitlines():
        if "=" in line:
            k, v = line.split("=", 1)
            try:
                geo[k.strip()] = int(v.strip())
            except ValueError:
                pass
    return geo


def log_files(pid):
    files = []
    for fd in (1, 2):
        try:
            tgt = os.readlink("/proc/%d/fd/%d" % (pid, fd))
            if tgt.startswith("/") and Path(tgt).exists():
                files.append(tgt)
        except Exception:
            pass
    try:
        cwd = os.readlink("/proc/%d/cwd" % pid)
        files.append(str(Path(cwd) / "\\Atlassian\\SourceTree\\sourcetree.log"))
    except Exception:
        pass
    files.append(str(Path.home() / ".local/share/Atlassian/SourceTree/sourcetree.log"))
    seen, out = set(), []
    for f in files:
        if f not in seen:
            seen.add(f)
            out.append(f)
    return out


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def sha_match(actual, expected):
    """允许全 sha 或 >=12 位前缀（命令行粘贴前缀时不误判）。"""
    if not actual or not expected:
        return False
    expected = expected.strip().lower()
    actual = actual.strip().lower()
    return actual == expected or (len(expected) >= 12 and actual.startswith(expected))


def proc_start_epoch(pid):
    out = sh(["ps", "-o", "lstart=", "-p", str(pid)])
    try:
        return datetime.strptime(out.stdout.strip(), "%a %b %d %H:%M:%S %Y").timestamp()
    except Exception:
        return None


def take_shots(display, wid, out_dir, tag):
    geo = window_geo(display, wid)
    x, y = geo.get("X", 0), geo.get("Y", 0)
    w, h = geo.get("WIDTH", 0), geo.get("HEIGHT", 0)
    if w <= 0 or h <= 0:
        return None
    im = ImageGrab.grab(bbox=(x, y, x + w, y + h), xdisplay=display).convert("RGB")
    full = out_dir / ("%s-full.png" % tag)
    im.save(full)
    top = im.crop((0, 0, w, min(180, h)))
    top2 = top.resize((w * 2, top.height * 2))
    top2.save(out_dir / ("%s-top-2x.png" % tag))
    tab = im.crop((0, 0, w, min(60, h)))
    tab.resize((w * 2, tab.height * 2)).save(out_dir / ("%s-tabstrip-2x.png" % tag))
    return {"full": str(full), "top_2x": str(out_dir / ("%s-top-2x.png" % tag)),
            "tabstrip_2x": str(out_dir / ("%s-tabstrip-2x.png" % tag)),
            "geometry": geo}


def main():
    ap = argparse.ArgumentParser(description="阶段1部署验收（:10，只读）")
    ap.add_argument("--display", default=":10")
    ap.add_argument("--window-name", default="Sourcetree")
    ap.add_argument("--pid", default="auto")
    ap.add_argument("--seconds", type=float, default=60.0)
    ap.add_argument("--probe-log", default=None)
    ap.add_argument("--expect-shim-sha", default=None, help="重启后应加载的 libwpfwin32.so sha256")
    ap.add_argument("--expect-dragablz-sha", default=None, help="重启后应加载的 Dragablz.dll sha256")
    ap.add_argument("--out", default=None)
    args = ap.parse_args()

    out = Path(args.out).resolve() if args.out else (
        BASE / "readings" / ("stage1-%s" % datetime.now().strftime("%Y%m%d-%H%M%S")))
    out.mkdir(parents=True, exist_ok=True)

    pid = args.pid if str(args.pid).isdigit() else find_pid(args.display)
    if not pid or not Path("/proc/%d" % int(pid)).exists():
        print("FATAL: 找不到 :10 上的 SourceTree 进程")
        return 2
    pid = int(pid)
    wid = find_window(args.display, pid)
    if not wid:
        print("FATAL: 找不到主窗口")
        return 2
    geo = window_geo(args.display, wid)

    # 重启验真：进程必须是 v5 落盘之后新起的，且加载的 shim 是期望 sha
    try:
        cwd = os.readlink("/proc/%d/cwd" % pid)
    except Exception:
        cwd = None
    drag = (Path(cwd) / "Dragablz.dll") if cwd else None
    drag_sha = sha256_file(drag) if drag and drag.exists() else None
    drag_mtime = drag.stat().st_mtime if drag and drag.exists() else None
    start_epoch = proc_start_epoch(pid)
    started_after_deploy = bool(start_epoch and drag_mtime and start_epoch >= drag_mtime)
    shim_path = None
    try:
        for line in Path("/proc/%d/maps" % pid).read_text(errors="replace").splitlines():
            parts = line.split()
            if len(parts) >= 6 and parts[-1].endswith("libwpfwin32.so") and parts[-1].startswith("/"):
                shim_path = parts[-1]
                break
    except Exception:
        pass
    shim_sha = sha256_file(shim_path) if shim_path and Path(shim_path).exists() else None
    deploy_ok = True
    if args.expect_dragablz_sha:
        deploy_ok = deploy_ok and sha_match(drag_sha, args.expect_dragablz_sha) and started_after_deploy
    if args.expect_shim_sha:
        deploy_ok = deploy_ok and sha_match(shim_sha, args.expect_shim_sha)

    logs = log_files(pid)
    offsets = {}
    for f in logs:
        try:
            offsets[f] = Path(f).stat().st_size
        except Exception:
            offsets[f] = 0
    crash_hits = []
    probe_hits = []

    def scan_new():
        for f, off in list(offsets.items()):
            try:
                size = Path(f).stat().st_size
                if size <= off:
                    continue
                with open(f, "rb") as fh:
                    fh.seek(off)
                    chunk = fh.read(size - off)
                offsets[f] = size
            except Exception:
                continue
            txt = chunk.decode("utf-8", "replace")
            for pat in CRASH_PATTERNS:
                if pat in txt:
                    crash_hits.append({"file": f, "pattern": pat})
            for line in txt.splitlines():
                if "OpenRepoInTab" in line:
                    probe_hits.append(line.strip()[:200])

    start = datetime.now().astimezone()
    t0 = time.perf_counter()
    shots_start = take_shots(args.display, wid, out, "start")
    alive_s = 0.0
    window_gone = False
    while time.perf_counter() - t0 < args.seconds:
        time.sleep(1.0)
        scan_new()
        if not Path("/proc/%d" % pid).exists():
            break
        if not find_window(args.display, pid):
            window_gone = True
            break
        alive_s = time.perf_counter() - t0
    shots_end = take_shots(args.display, wid, out, "end") if Path("/proc/%d" % pid).exists() else None
    elapsed = time.perf_counter() - t0
    scan_new()

    if args.probe_log:
        try:
            ptxt = Path(args.probe_log).read_text(encoding="utf-8", errors="replace")
            for line in ptxt.splitlines():
                if "OpenRepoInTab" in line:
                    probe_hits.append(line.strip()[:200])
                for pat in CRASH_PATTERNS:
                    if pat in line:
                        crash_hits.append({"file": args.probe_log, "pattern": pat})
        except Exception as exc:
            print("WARN 读 probe-log 失败: %r" % exc)

    alive = Path("/proc/%d" % pid).exists() and not window_gone
    ok = alive and elapsed >= args.seconds - 0.5 and not crash_hits and deploy_ok
    summary = {
        "kind": "stage1-accept", "pid": pid, "display": args.display,
        "window_id": wid, "geometry": geo, "seconds_requested": args.seconds,
        "elapsed_s": round(elapsed, 2), "alive": alive,
        "window_gone": window_gone, "crash_hits": crash_hits,
        "deploy": {
            "cwd": cwd,
            "dragablz_sha": drag_sha,
            "dragablz_mtime": (datetime.fromtimestamp(drag_mtime).astimezone().isoformat(timespec="seconds")
                               if drag_mtime else None),
            "process_start": (datetime.fromtimestamp(start_epoch).astimezone().isoformat(timespec="seconds")
                              if start_epoch else None),
            "started_after_deploy": started_after_deploy,
            "shim_path": shim_path, "shim_sha": shim_sha,
            "expect_dragablz_sha": args.expect_dragablz_sha,
            "expect_shim_sha": args.expect_shim_sha,
            "deploy_ok": deploy_ok,
        },
        "probe_openrepo_lines": probe_hits,
        "logs_watched": logs, "started_at": start.isoformat(timespec="seconds"),
        "shots": {"start": shots_start, "end": shots_end},
        "verdict": "PASS" if ok else "FAIL",
        "note": "工具栏/tab 文字可识别需人看 shots.top_2x/tabstrip_2x；本脚本只给证据与健康/崩溃/重启验真判据",
    }
    (out / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2),
                                      encoding="utf-8")
    lines = ["# 阶段 1 部署验收", "",
             "- pid=%s display=%s window=%s %sx%s" % (
                 pid, args.display, wid, geo.get("WIDTH"), geo.get("HEIGHT")),
             "- 存活 %.1fs（要求 %.1fs）" % (elapsed, args.seconds),
             "- 崩溃关键字命中：%d %s" % (len(crash_hits), crash_hits[:3]),
             "- 重启验真：started_after_deploy=%s（进程 %s / Dragablz 落盘 %s）" % (
                 started_after_deploy,
                 datetime.fromtimestamp(start_epoch).astimezone().isoformat(timespec="seconds")
                 if start_epoch else "?", 
                 datetime.fromtimestamp(drag_mtime).astimezone().isoformat(timespec="seconds")
                 if drag_mtime else "?"),
             "- Dragablz sha=%s（期望 %s）" % (drag_sha, args.expect_dragablz_sha or "—"),
             "- shim=%s sha=%s（期望 %s）" % (shim_path, shim_sha, args.expect_shim_sha or "—"),
             "- OpenRepoInTab 记录：%s" % (probe_hits[:3] or "—"),
             "- 截图：`%s`（整窗）、`%s`（顶部 2×）、`%s`（tab 2×）" % (
                 (shots_start or {}).get("full"), (shots_start or {}).get("top_2x"),
                 (shots_start or {}).get("tabstrip_2x")),
             "", "**deploy_ok=%s；RESULT %s**" % (deploy_ok, "PASS" if ok else "FAIL")]
    (out / "summary.md").write_text("\n".join(lines) + "\n", encoding="utf-8")

    print("== stage1-accept ==")
    print("pid=%s window=%s alive=%.1fs/%.1fs" % (pid, wid, elapsed, args.seconds))
    print("deploy: dragablz=%s started_after=%s shim=%s deploy_ok=%s" % (
        str(drag_sha)[:16], started_after_deploy, str(shim_sha)[:16], deploy_ok))
    print("crash_hits=%d %s" % (len(crash_hits), crash_hits[:2]))
    print("RESULT %s" % ("PASS" if ok else "FAIL"))
    print("raw: %s" % out)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
