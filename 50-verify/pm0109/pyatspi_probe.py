#!/usr/bin/env python3
"""pyatspi_probe.py - 量一个标准客户端(pyatspi/libatspi)实际能拿到什么。

只读：不 DoAction、不点任何东西。

它回答：
  1) 桌面枚举到几个 app、其中 SourceTree 别名几个（PM-0153 的 sourcetree_entries）；
  2) 能不能按名字走到真实控件、控制数、角色、有没有遍历错误；
  3) 该控件 queryComponent().getExtents() 能不能取到；
  4) 一行机器判据 PROBE_VERDICT（大肥鱼定：found=1 且 role=text 且 extents 非空 ⇒ pass=1）。

用法:
  python3 pyatspi_probe.py --bus unix:path=/run/user/1000/at-spi/bus --find 文件状态
  python3 pyatspi_probe.py --find 文件状态 --extents 文件状态 --pid <应用PID> --max-nodes 4000

坑（都踩过，别再犯）：
  - 命中后 break 必须放在 apps.append 之后，否则 matching_apps=0、误报 FAIL；
  - matched 元素格式是 "role|name"，解析角色用 split("|")[0]；
  - 重启/resize 后首帧可能没重绘完，采样前留 1s 以上。
  - --find 必填：漏了会静默 pass=0（假失败），现在直接 exit 2；--extents 必须与 --find 同名。
"""
import argparse
import json
import os
import signal
import subprocess
import sys
import time

_PROBE_PID = 0
_PROBE_MAX = 4000


class Abort(Exception):
    pass


def timed(label, fn):
    t0 = time.time()
    try:
        return fn(), time.time() - t0, None
    except Exception as exc:  # noqa: BLE001 - 探针要如实记录任何异常
        return None, time.time() - t0, exc


def pid_alive(pid):
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def walk(node, depth, want, stats, max_depth):
    """深度优先统计；命中记 role|name，并在节点对象上留给 extents 用。"""
    try:
        n_children = node.childCount
    except Exception:
        stats["cc_err"] = stats.get("cc_err", 0) + 1
        return
    for i in range(n_children):
        try:
            child = node.getChildAtIndex(i)
        except Exception:
            stats["child_err"] = stats.get("child_err", 0) + 1
            continue
        if child is None:
            continue
        stats["nodes"] += 1
        if stats["nodes"] > _PROBE_MAX:
            raise Abort("node_cap_%d" % _PROBE_MAX)
        if _PROBE_PID and stats["nodes"] % 50 == 0 and not pid_alive(_PROBE_PID):
            raise Abort("app_dead_after_%d_nodes" % stats["nodes"])
        try:
            role = str(child.getRoleName())
        except Exception:
            role = "?"
        try:
            nm = child.name or ""
        except Exception:
            nm = ""
        if nm:
            stats["named"] += 1
        if len(stats.setdefault("sample", [])) < 12:
            stats["sample"].append("%s|%s" % (role, nm))
        if role in ("push button", "menu item", "page tab", "list item", "text", "table cell"):
            stats["controls"] += 1
        if role in ("frame", "application"):
            stats["frames"] += 1
        if want and want.lower() in nm.lower():
            stats["matched"].append("%s|%r" % (role, nm))
            if stats.get("hit_node") is None:
                stats["hit_node"] = child
                stats["hit_path"] = app_path(child)
        if depth < max_depth and n_children:
            walk(child, depth + 1, want, stats, max_depth)


def app_path(a):
    try:
        v = getattr(a, "path", None)
        if v:
            return str(v)
    except Exception:
        pass
    try:
        f = getattr(a, "getPath", None)
        if callable(f):
            return str(f())
    except Exception:
        pass
    return "?"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--bus", default=os.environ.get("AT_SPI_BUS_ADDRESS", ""))
    ap.add_argument("--app", default="SourceTree")
    ap.add_argument("--timeout", type=int, default=90)
    ap.add_argument("--find", default=None)
    ap.add_argument("--extents", default=None)
    ap.add_argument("--pid", type=int, default=0)
    ap.add_argument("--max-nodes", type=int, default=4000)
    ap.add_argument("--full-walk", action="store_true", help="不早停，走完全部 app（量整树耗时用）")
    args = ap.parse_args()
    # --find 必填：漏了会让探针静默给出 matched_n=0/pass=0 的假失败（2026-11-19 已踩过一次，
    # 质量第一次跑漏参数被判成环境回归）。这里显式拦：exit 2，且不打印 PROBE_VERDICT。
    if not args.find:
        sys.stderr.write(
            "USAGE_ERROR missing_required_arg=--find\n"
            "  原因：漏 --find 时探针会静默 matched_n=0/pass=0，这是假失败，不是环境回归。\n"
            "  正确用法：python3 pyatspi_probe.py --bus unix:path=/run/user/1000/at-spi/bus --find 文件状态\n")
        ap.print_usage(sys.stderr)
        return 2
    # --extents 只能与 --find 同名：探针量的就是命中节点的 extents，
    # 两个名字不同等于静默忽略 --extents，同样按失败处理。
    if args.extents and args.extents != args.find:
        sys.stderr.write(
            "USAGE_ERROR extents_mismatch find=%r extents=%r\n"
            "  原因：探针只量命中节点(--find)的 extents，--extents 与 --find 不同名会被静默忽略。\n"
            % (args.find, args.extents))
        return 2

    global _PROBE_PID, _PROBE_MAX
    _PROBE_PID = args.pid
    _PROBE_MAX = args.max_nodes
    if not args.bus:
        args.bus = "unix:path=/run/user/1000/at-spi/bus"
    os.environ["AT_SPI_BUS_ADDRESS"] = args.bus
    # 总线不存在时 libatspi 会直接 abort（dbind-ERROR + SIGTRAP），先显式判掉
    if args.bus.startswith("unix:path="):
        _sock = args.bus.split("unix:path=", 1)[1].split(",", 1)[0]
        if not os.path.exists(_sock):
            print("BUS_MISSING path=%s（a11y 总线不存在；libatspi 会 abort，不是件的问题）" % _sock)
            print("PROBE_VERDICT found=0 role=none extents=none pass=0 reason=bus_missing")
            return 2

    def hard_timeout(_s, _f):
        print("TIMEOUT after %ds" % args.timeout)
        sys.exit(3)

    signal.signal(signal.SIGALRM, hard_timeout)
    signal.alarm(args.timeout)

    try:
        import pyatspi  # noqa: F401
    except Exception as exc:
        print("PYATSPI_IMPORT_FAIL %r" % (exc,))
        return 2
    import pyatspi

    print("bus=%s" % args.bus)
    desktop, dt, derr = timed("desktop", lambda: pyatspi.Registry.getDesktop(0))
    if derr is not None:
        print("DESKTOP_FAIL %r" % (derr,))
        return 2
    print("desktop_ready_s=%.2f" % dt)

    try:
        n_apps = desktop.childCount
    except Exception as exc:
        print("APPCOUNT_FAIL %r" % (exc,))
        n_apps = 0

    # 一次枚举拿全量 (对象, 名字, 路径)——别名计数不依赖后面的 walk/break
    entries = []
    names = []
    for i in range(n_apps):
        try:
            a = desktop.getChildAtIndex(i)
        except Exception:
            continue
        try:
            nm = (a.name or "")
        except Exception:
            nm = ""
        names.append(nm)
        entries.append((i, a, nm, app_path(a)))
    print("apps=%d names=%s" % (n_apps, json.dumps(names, ensure_ascii=False)))

    mine = [e for e in entries if args.app.lower() in e[2].lower()]
    paths = sorted({e[3] for e in mine})
    print("APPS_TOTAL=%d SOURCETREE_ENTRIES=%d DISTINCT_PATHS=%d"
          % (len(entries), len(mine), len(paths)))
    if paths:
        print("APP_PATH_SAMPLE=%s" % json.dumps(paths[:4], ensure_ascii=False))

    if not mine:
        print("APP_NOT_FOUND %s" % args.app)
        print("PROBE_VERDICT found=0 role=none extents=none pass=0")
        return 1

    apps = []
    for (i, a, nm, apath) in mine:
        st = {"nodes": 0, "named": 0, "controls": 0, "frames": 0, "matched": []}
        _, wt, werr = timed("walk", lambda a=a: walk(a, 0, args.find, st, 6))
        try:
            cc = a.childCount
        except Exception:
            cc = -1
        apps.append({"i": i, "app_path": apath, "childCount": cc, "nodes": st["nodes"],
                     "hit_node": st.get("hit_node"), "hit_path": st.get("hit_path"),
                     "child_err": st.get("child_err", 0), "cc_err": st.get("cc_err", 0),
                     "sample": st.get("sample", []), "controls": st["controls"],
                     "matched": st["matched"], "walk_s": round(wt, 2),
                     "err": None if werr is None else str(werr)})
        if werr is not None:
            print("WALK_ABORT i=%d err=%s" % (i, werr))
            if "app_dead" in str(werr):
                break
        if args.find and st["matched"] and not args.full_walk:
            break  # 注意：必须在 append 之后（--full-walk 时不早停）

    live = [x for x in apps if x["childCount"] > 0]
    if live:
        print("SAMPLE %s" % json.dumps(live[0].get("sample", []), ensure_ascii=False))
    print("WALKED_APPS=%d with_children=%d" % (len(apps), len(live)))
    for x in live[:4]:
        print("APP i=%d childCount=%d nodes=%d controls=%d walk_s=%.2f matched_n=%d child_err=%d cc_err=%d"
              % (x["i"], x["childCount"], x["nodes"], x["controls"], x["walk_s"],
                 len(x["matched"]), x.get("child_err", 0), x.get("cc_err", 0)))

    _tn = sum(x["nodes"] for x in apps)
    _ts = sum(x["walk_s"] for x in apps)
    print("FULL_WALK walk_mode=%s apps=%d nodes=%d s=%.2f"
          % ("full" if args.full_walk else "early-stop", len(apps), _tn, _ts))
    hit = [x for x in apps if x["matched"]]
    if hit:
        print("LIVE_APP_FOUND i=%d matched=%s"
              % (hit[0]["i"], json.dumps(hit[0]["matched"][:4], ensure_ascii=False)))
    else:
        print("LIVE_APP_FOUND none")

    # 判据：找得到真控件 + 角色 text + 能取 extents
    node = hit[0].get("hit_node") if hit else None
    role = hit[0]["matched"][0].split("|")[0] if hit else "none"
    ext = "none"
    if node is not None:
        try:
            e = node.queryComponent().getExtents(pyatspi.DESKTOP_COORDS)
            ext = "%d,%d,%d,%d" % (e.x, e.y, e.width, e.height)
        except Exception as exc:
            ext = "FAIL:%r" % (exc,)
    ok = 1 if (hit and role == "text" and ext != "none" and not ext.startswith("FAIL")) else 0
    _path = (hit[0].get("hit_path") or "?") if hit else "?"
    print("PROBE_VERDICT found=%d role=%s extents=%s path=%s pass=%d" % (1 if hit else 0, role, ext, _path, ok))

    # Cache.GetItems 直接走 gdbus 再验一次（不经 pyatspi）
    try:
        out = subprocess.run(
            ["gdbus", "call", "--address", args.bus, "--dest", "org.a11y.atspi.SourceTree",
             "--object-path", "/org/a11y/atspi/cache",
             "--method", "org.a11y.atspi.Cache.GetItems"],
            capture_output=True, text=True, timeout=10)
        txt = (out.stdout or out.stderr).strip().replace("\n", " ")[:200]
        print("cache_getitems_rc=%d body=%s" % (out.returncode, txt))
    except Exception as exc:
        print("cache_getitems_fail %r" % (exc,))

    signal.alarm(0)
    return 0


if __name__ == "__main__":
    sys.exit(main())
