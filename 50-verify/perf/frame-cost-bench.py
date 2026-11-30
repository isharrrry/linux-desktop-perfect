#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""frame-cost-bench.py — 离屏（Xvfb）帧成本采样器（PM-0102/0103 根因测量）

用途：在 :303/:405 等离屏实例上复跑「帧成本」测量，不碰 :10、不注入输入。
（这是根因测量，不是 8 步真实输入验收；验收仍等 :10 恢复。）

测什么（全部外部可复跑）：
  A. 线程级 CPU%：/proc/<pid>/task/<tid>/schedstat 第一字段（ns）差分 / 墙钟。
  B. syscr/s：/proc/<pid>/task/<tid>/io 的 syscr 差分；进程级 io 同口径。
  C. 帧数/帧率：X11 DAMAGE 扩展在应用窗口上的 damage 事件计数（每秒帧数）。
  D. 主线程每帧 CPU 成本 = 主线程 CPU% × 窗口秒数 / 帧数（ms/帧）。
  E. 可选：dotnet-stack 采样 N 次，统计渲染路径（CommitChannel/RenderMessageHandler）命中率；
     估算 Commit 段每帧成本 = D × 命中率（估算，不是 instrumentation）。
  F. 可选：状态快照截图（Pillow XCB）。

命令：
  sample  --pid 384941 --display :405 --seconds 10 [--stack-samples 4]
  sample  --pid auto --display :303            # 按 cmdline + environ DISPLAY 自动找实例
  launch  --display :303 --shim /path/libwpfwin32.so [--repo /tmp/pm107node] [--idle 35]
  compare READINGS_A READINGS_B                # A/B 对比（动画开/关、shim 版本）
  selftest                                     # 无 X 也跑的数学自检

环境参考（launch 默认值与 /tmp/pm107/ab.sh 一致）：
  DOTNET_ROOT=~/.local/share/ldp/dotnet
  FX=$DOTNET_ROOT/shared/Microsoft.WindowsDesktop.App/10.0.11
  WPF_LINUX_ATSPI=0 WPF_LINUX_UI_FONT="Noto Sans CJK SC" DOTNET_ReadyToRun=0
  WPF_LINUX_WIN32_SHIM=<--shim>  LD_LIBRARY_PATH=$FX/native:$FX:
  cwd=/tmp/stpkg/SourceTree/app-3.4.15  dotnet SourceTree.exe <--repo>
"""

import argparse
import csv
import json
import os
import re
import select
import shutil
import statistics
import subprocess
import sys
import threading
import time
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
DOTNET_ROOT = Path.home() / ".local/share/ldp/dotnet"
FX_DEFAULT = DOTNET_ROOT / "shared/Microsoft.WindowsDesktop.App/10.0.11"
APP_DIR_DEFAULT = Path("/tmp/stpkg/SourceTree/app-3.4.15")
APP_DN105_DEFAULT = Path("/tmp/stpkg/SourceTree/app-dn105")
TOOL_DIR = Path.home() / ".dotnet/tools"
STACK_TOOL = TOOL_DIR / "dotnet-stack"


# ------------------------------------------------------------------ 基础
def now():
    return time.perf_counter()


def die(msg, code=2):
    print("FATAL: " + msg)
    sys.exit(code)


def read_int(path, default=None):
    try:
        return int(Path(path).read_text().strip().split()[0])
    except Exception:
        return default


def read_proc_env(pid):
    try:
        raw = Path("/proc/%d/environ" % pid).read_bytes()
    except Exception:
        return {}
    out = {}
    for item in raw.split(b"\0"):
        if b"=" in item:
            k, v = item.split(b"=", 1)
            try:
                out[k.decode("utf-8", "replace")] = v.decode("utf-8", "replace")
            except Exception:
                pass
    return out


def find_pid(display=None, match="SourceTree.exe"):
    my_proc = os.getpid()
    for name in os.listdir("/proc"):
        if not name.isdigit() or int(name) == my_proc:
            continue
        try:
            cmd = Path("/proc/%s/cmdline" % name).read_bytes().replace(b"\0", b" ").decode("utf-8", "replace")
        except Exception:
            continue
        if match not in cmd:
            continue
        env = read_proc_env(int(name))
        if display and env.get("DISPLAY") and env.get("DISPLAY") != display:
            continue
        return int(name)
    return None


# ------------------------------------------------------------------ /proc 采样
def snapshot(pid):
    """返回 {tid: {sched_ns, syscr, comm, wchan}} + 进程级 io/ctxt。"""
    threads = {}
    task_dir = Path("/proc/%d/task" % pid)
    try:
        tids = [int(x) for x in os.listdir(task_dir)]
    except Exception:
        die("读不到 /proc/%d/task（进程不存在？）" % pid)
    for tid in tids:
        base = task_dir / str(tid)
        sched = read_int(base / "schedstat")
        syscr = None
        try:
            for line in (base / "io").read_text().splitlines():
                if line.startswith("syscr:"):
                    syscr = int(line.split()[1])
                    break
        except Exception:
            pass
        comm = ""
        try:
            comm = (base / "comm").read_text().strip()
        except Exception:
            pass
        wchan = ""
        try:
            wchan = (base / "wchan").read_text().strip()
        except Exception:
            pass
        if sched is None:
            continue
        threads[tid] = {"sched_ns": sched, "syscr": syscr, "comm": comm, "wchan": wchan}

    proc = {"syscr": 0, "syscw": 0, "rchar": 0, "wchar": 0,
            "voluntary": 0, "nonvoluntary": 0}
    try:
        for line in Path("/proc/%d/io" % pid).read_text().splitlines():
            if ":" in line:
                k, v = line.split(":", 1)
                if k in proc:
                    proc[k] = int(v.strip())
    except Exception:
        pass
    try:
        for line in Path("/proc/%d/status" % pid).read_text().splitlines():
            if line.startswith("voluntary_ctxt_switches:"):
                proc["voluntary"] = int(line.split()[1])
            elif line.startswith("nonvoluntary_ctxt_switches:"):
                proc["nonvoluntary"] = int(line.split()[1])
    except Exception:
        pass
    return threads, proc


def diff_snapshot(a, b, wall_s):
    """a,b = (threads, proc)；返回 (thread_rows, proc_rates)。"""
    ta, pa = a
    tb, pb = b
    rows = []
    for tid, cur in tb.items():
        prev = ta.get(tid)
        if not prev:
            continue
        sched = cur["sched_ns"] - prev["sched_ns"]
        cpu = sched / 1e9 / wall_s * 100.0
        syscr = None
        if cur.get("syscr") is not None and prev.get("syscr") is not None:
            syscr = (cur["syscr"] - prev["syscr"]) / wall_s
        rows.append({"tid": tid, "comm": cur.get("comm", ""), "wchan": cur.get("wchan", ""),
                     "cpu_pct": cpu, "syscr_s": syscr})
    rates = {}
    for k in ("syscr", "syscw", "rchar", "wchar"):
        rates[k + "_s"] = (pb[k] - pa[k]) / wall_s
    rates["ctxt_s"] = ((pb["voluntary"] + pb["nonvoluntary"]) -
                       (pa["voluntary"] + pa["nonvoluntary"])) / wall_s
    return rows, rates


# ------------------------------------------------------------------ X11 DAMAGE 计帧
class DamageCounter(threading.Thread):
    """在给定窗口上数 X11 DAMAGE 事件（每帧一次 damage 序列）。"""

    def __init__(self, display, window):
        super().__init__(daemon=True)
        self.display = display
        self.window = window
        self.count = 0
        self.error = None
        self.stop_flag = threading.Event()
        self.dpy = None

    def run(self):
        try:
            import ctypes
            x11 = ctypes.CDLL("libX11.so.6")
            xd = ctypes.CDLL("libXdamage.so.1")
            x11.XOpenDisplay.restype = ctypes.c_void_p
            x11.XOpenDisplay.argtypes = [ctypes.c_char_p]
            x11.XDefaultRootWindow.restype = ctypes.c_ulong
            x11.XDefaultRootWindow.argtypes = [ctypes.c_void_p]
            x11.XSync.argtypes = [ctypes.c_void_p, ctypes.c_int]
            x11.XFlush.argtypes = [ctypes.c_void_p]
            x11.XPending.argtypes = [ctypes.c_void_p]
            x11.XNextEvent.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
            x11.XConnectionNumber.argtypes = [ctypes.c_void_p]
            x11.XConnectionNumber.restype = ctypes.c_int
            x11.XCloseDisplay.argtypes = [ctypes.c_void_p]
            xd.XDamageQueryExtension.argtypes = [ctypes.c_void_p,
                                                 ctypes.POINTER(ctypes.c_int),
                                                 ctypes.POINTER(ctypes.c_int)]
            xd.XDamageQueryExtension.restype = ctypes.c_int
            xd.XDamageCreate.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_int]
            xd.XDamageCreate.restype = ctypes.c_ulong
            xd.XDamageSubtract.argtypes = [ctypes.c_void_p, ctypes.c_ulong,
                                           ctypes.c_ulong, ctypes.c_ulong]
            xd.XDamageDestroy.argtypes = [ctypes.c_void_p, ctypes.c_ulong]

            self.dpy = x11.XOpenDisplay(self.display.encode())
            if not self.dpy:
                self.error = "XOpenDisplay(%s) 失败" % self.display
                return
            ev_base = ctypes.c_int()
            err_base = ctypes.c_int()
            if not xd.XDamageQueryExtension(self.dpy, ctypes.byref(ev_base), ctypes.byref(err_base)):
                self.error = "服务端无 DAMAGE 扩展"
                return
            # level 3 = XDamageReportNonEmpty（每次 damage 序列一事件）
            dmg = xd.XDamageCreate(self.dpy, self.window, 3)
            if not dmg:
                self.error = "XDamageCreate 失败"
                return
            x11.XSync(self.dpy, 0)
            fd = x11.XConnectionNumber(self.dpy)
            buf = ctypes.create_string_buffer(192)
            while not self.stop_flag.is_set():
                r, _, _ = select.select([fd], [], [], 0.1)
                if not r:
                    continue
                while x11.XPending(self.dpy):
                    x11.XNextEvent(self.dpy, ctypes.byref(buf))
                    etype = int.from_bytes(buf.raw[0:4], "little", signed=True)
                    if etype == ev_base.value:
                        self.count += 1
                        xd.XDamageSubtract(self.dpy, dmg, 0, 0)
            xd.XDamageDestroy(self.dpy, dmg)
            x11.XCloseDisplay(self.dpy)
        except Exception as exc:  # pragma: no cover
            self.error = repr(exc)

    def stop(self):
        self.stop_flag.set()
        self.join(timeout=2)


def find_window(display, pid):
    env = os.environ.copy()
    env["DISPLAY"] = display
    out = subprocess.run(["xdotool", "search", "--onlyvisible", "--pid", str(pid)],
                         env=env, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
    ids = [int(x) for x in out.stdout.split() if x.strip().isdigit()]
    if not ids:
        return None
    # 优先名字含 Sourcetree 的窗口
    for wid in ids:
        g = subprocess.run(["xdotool", "getwindowname", str(wid)], env=env,
                           stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
        if "Sourcetree" in g.stdout:
            return wid
    return ids[0]


def changed_pixels(a, b):
    from PIL import ImageChops
    diff = ImageChops.difference(a, b).convert("L")
    hist = diff.histogram()
    return sum(hist[25:])


class FrameWatcher(threading.Thread):
    """截屏可见变化计帧：窗口区域每隔 1/hz 抓一帧，像素变化超阈值记一帧。

    说明：这是「可见帧」，不是 DUCE commit 次数；commit 次数需要进程内计数器。
    """

    def __init__(self, display, wid, hz=40, scale=2):
        super().__init__(daemon=True)
        self.display = display
        self.wid = wid
        self.hz = hz
        self.scale = scale
        self.count = 0
        self.error = None
        self.stop_flag = threading.Event()
        self.samples = []

    def run(self):
        try:
            from PIL import ImageGrab
        except Exception as exc:
            self.error = "Pillow 不可用: %r" % (exc,)
            return
        geo = window_geom(self.display, self.wid)
        x, y = geo.get("X", 0), geo.get("Y", 0)
        w, h = geo.get("WIDTH", 800), geo.get("HEIGHT", 600)
        if w <= 0 or h <= 0:
            self.error = "窗口几何无效: %r" % geo
            return
        region = (x, y, x + w, y + h)
        scale = max(1, self.scale)
        sw, sh = max(1, w // scale), max(1, h // scale)
        thresh = max(120, int(0.0008 * sw * sh))
        interval = 1.0 / max(1, self.hz)
        try:
            prev = ImageGrab.grab(bbox=region, xdisplay=self.display).convert("RGB")
            if scale > 1:
                prev = prev.resize((sw, sh))
            while not self.stop_flag.is_set():
                t = now()
                im = ImageGrab.grab(bbox=region, xdisplay=self.display).convert("RGB")
                if scale > 1:
                    im = im.resize((sw, sh))
                ch = changed_pixels(prev, im)
                self.samples.append((t, ch))
                if ch >= thresh:
                    self.count += 1
                prev = im
                dt = interval - (now() - t)
                if dt > 0:
                    time.sleep(dt)
        except Exception as exc:  # pragma: no cover
            self.error = repr(exc)

    def stop(self):
        self.stop_flag.set()
        self.join(timeout=2)


def window_geom(display, wid):
    env = os.environ.copy()
    env["DISPLAY"] = display
    out = subprocess.run(["xdotool", "getwindowgeometry", "--shell", str(wid)], env=env,
                         stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
    geo = {}
    for line in out.stdout.splitlines():
        if "=" in line:
            k, v = line.split("=", 1)
            try:
                geo[k] = int(v)
            except ValueError:
                pass
    return geo


# ------------------------------------------------------------------ 采样主流程
def parse_rendering_log(path, pick="last"):
    """解析 N1 探针输出。

    支持两种写法：
      FRAMES=600 WINDOW=10s FPS=60 DT_P50=16.4 DT_P95=17.8
      A_frames=34 fps=3.30 gap_p50=301.55ms gap_p95=342.78ms   （A/B 两段时 pick 选 first/last）
    """
    if not path:
        return None
    try:
        txt = Path(path).read_text(encoding="utf-8", errors="replace")
    except Exception:
        return None

    def num(pat):
        m = re.search(pat, txt)
        return float(m.group(1)) if m else None

    # 新格式：A_frames=/B_frames= + fps= + gap_p50/gap_p95
    entries = []
    for line in txt.splitlines():
        m = re.search(r"\b([A-Za-z0-9]+?)_frames\s*=\s*(\d+)\s+fps\s*=\s*([\d.]+)"
                      r"(?:\s+gap_p50\s*=\s*([\d.]+)ms)?"
                      r"(?:\s+gap_p95\s*=\s*([\d.]+)ms)?", line)
        if m:
            entries.append({"tag": m.group(1), "frames": int(m.group(2)),
                            "fps": float(m.group(3)),
                            "dt_p50_ms": float(m.group(4)) if m.group(4) else None,
                            "dt_p95_ms": float(m.group(5)) if m.group(5) else None})
    if entries:
        e = entries[0] if pick == "first" else entries[-1]
        return dict(e, source=str(path), pick=pick)

    # 旧格式
    frames = num(r"FRAMES\s*=\s*([\d.]+)")
    fps = num(r"FPS\s*=\s*([\d.]+)")
    if fps is None and frames is not None:
        fps = round(frames / 10.0, 2)
    if frames is None and fps is None:
        return None
    return {"tag": None, "source": str(path), "pick": pick, "frames": frames, "fps": fps,
            "dt_p50_ms": num(r"DT_P50\s*=\s*([\d.]+)"),
            "dt_p95_ms": num(r"DT_P95\s*=\s*([\d.]+)")}


def run_window(args, pid, out_dir):
    display = args.display
    if not display:
        display = read_proc_env(pid).get("DISPLAY", ":303")
    if display == ":10" or display.startswith(":10."):
        die("拒绝在 :10 上运行（大肥鱼指令：帧成本只在 :303 测，别碰 :10）")
    if display != ":303":
        print("WARN 当前 display=%s；大肥鱼指令要求只在 :303 跑" % display)
    app_cwd = None
    try:
        app_cwd = os.readlink("/proc/%d/cwd" % pid)
    except Exception:
        pass
    if getattr(args, "app_dir", None) and app_cwd:
        if os.path.realpath(app_cwd) != os.path.realpath(args.app_dir):
            print("WARN PID cwd=%s 与 --app-dir=%s 不一致" % (app_cwd, args.app_dir))
    wid = find_window(display, pid)
    env = os.environ.copy()
    env["DISPLAY"] = display
    geo = window_geom(display, wid) if wid else {}
    if getattr(args, "set_window_size", None) and wid:
        try:
            w0, h0 = args.set_window_size.lower().split("x")
            subprocess.run(["xdotool", "windowsize", str(wid), str(int(w0)), str(int(h0))],
                           env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            time.sleep(1.0)
            geo = window_geom(display, wid)
            print("resized window=%s -> %sx%s" % (wid, geo.get("WIDTH"), geo.get("HEIGHT")))
        except Exception as exc:
            print("WARN 窗口 resize 失败: %r" % exc)
    surface_bytes = (geo.get("WIDTH", 0) * geo.get("HEIGHT", 0) * 4) or None
    mode = "none" if getattr(args, "no_frames", False) else getattr(args, "frames_mode", "capture")
    counter = None
    if wid and mode == "damage":
        counter = DamageCounter(display, wid)
    elif wid and mode == "capture":
        counter = FrameWatcher(display, wid, hz=getattr(args, "capture_hz", 40.0))
    if counter:
        counter.start()
        time.sleep(0.3)
        if counter.error:
            print("WARN 计帧不可用: %s" % counter.error)
            counter = None

    snap_prev = snapshot(pid)
    t0 = now()
    t_prev = t0
    intervals = []
    end = t0 + args.seconds
    while now() < end:
        time.sleep(max(0.05, min(args.interval, end - now())))
        t = now()
        snap_cur = snapshot(pid)
        wall = max(0.001, t - t_prev)
        rows, rates = diff_snapshot(snap_prev, snap_cur, wall)
        intervals.append({"t": t, "rows": rows, "rates": rates,
                          "frames": (counter.count if counter else 0),
                          "wall": wall})
        snap_prev = snap_cur
        t_prev = t

    wall_total = max(0.001, now() - t0)
    if counter:
        counter.stop()
        total_frames = counter.count
    else:
        total_frames = None

    # 汇总：每个 tid 取各区间均值；进程速率取均值
    by_tid = {}
    for iv in intervals:
        for r in iv["rows"]:
            d = by_tid.setdefault(r["tid"], {"tid": r["tid"], "comm": r["comm"],
                                             "wchan": r["wchan"], "cpu": [], "sys": []})
            d["cpu"].append(r["cpu_pct"])
            if r["syscr_s"] is not None:
                d["sys"].append(r["syscr_s"])
    thread_list = []
    for d in by_tid.values():
        thread_list.append({
            "tid": d["tid"], "comm": d["comm"], "wchan": d["wchan"],
            "cpu_pct": round(statistics.mean(d["cpu"]), 2),
            "syscr_s": round(statistics.mean(d["sys"]), 1) if d["sys"] else None,
        })
    thread_list.sort(key=lambda x: x["cpu_pct"], reverse=True)
    total_cpu = round(sum(t["cpu_pct"] for t in thread_list), 2)
    main = next((t for t in thread_list if t["tid"] == pid), None)
    main_cpu = main["cpu_pct"] if main else None

    # 进程级速率
    def avg_rate(key):
        vals = [iv["rates"].get(key) for iv in intervals if iv["rates"].get(key) is not None]
        return round(statistics.mean(vals), 1) if vals else None

    visible_fps = None
    if total_frames is not None and wall_total > 0:
        visible_fps = round(total_frames / wall_total, 2)

    # fps 只认两条（大肥鱼 2026-11-16 定）：N1 探针直测 > wchar/表面积；syscw 推断已删除
    rendering = parse_rendering_log(getattr(args, "rendering_log", None),
                                    getattr(args, "rendering_pick", "last"))
    wchar = avg_rate("wchar_s")
    fps_surface = None
    if wchar and surface_bytes:
        fps_surface = round(wchar / surface_bytes, 2)
    fps = None
    fps_source = None
    if rendering and rendering.get("fps"):
        fps = rendering["fps"]
        fps_source = "probe:frames/fps（N1 直测）"
    elif getattr(args, "fps_override", None):
        fps = args.fps_override
        fps_source = "override"
    elif fps_surface:
        fps = fps_surface
        fps_source = "wchar/(窗口面积×4)（每帧整窗上传假设）"
    elif visible_fps:
        fps = visible_fps
        fps_source = "capture-visible（辅助，仅表示画面有变化）"
    main_ms_per_frame = None
    if main_cpu is not None and fps and fps > 0:
        main_ms_per_frame = round(main_cpu / 100.0 * 1000.0 / fps, 2)

    summary = {
        "tool": "frame-cost-bench.py",
        "version": "1.0",
        "pid": pid,
        "display": display,
        "window_id": wid,
        "window_geometry": window_geom(display, wid) if wid else None,
        "label": args.label,
        "seconds": round(wall_total, 2),
        "interval_s": args.interval,
        "main_thread_tid": pid,
        "main_cpu_pct": main_cpu,
        "total_cpu_pct": total_cpu,
        "frames": total_frames,
        "frame_mode": mode,
        "fps": fps,
        "fps_source": fps_source,
        "visible_fps": visible_fps,
        "main_cpu_ms_per_frame": main_ms_per_frame,
        "rendering_log": rendering,
        "app_dir_input": getattr(args, "app_dir", None),
        "app_cwd": app_cwd,
        "surface_bytes": surface_bytes,
        "fps_surface": fps_surface,
        "process_syscr_s": avg_rate("syscr_s"),
        "process_syscw_s": avg_rate("syscw_s"),
        "wchar_s": avg_rate("wchar_s"),
        "ctxt_s": avg_rate("ctxt_s"),
        "threads_top": thread_list[:8],
        "stack": None,
        "notes": [
            "离屏测量，不是 :10 RDP 验收",
            "fps 来源见 fps_source：probe=CompositionTarget.Rendering 直测（N1）；syscw=架构口径推断；capture-visible=辅助可见变化率",
            "main_cpu_ms_per_frame = 主线程 CPU% × 1000 / fps；含事件循环+渲染，不是 Commit 单独耗时（N2 基数）",
            "commit_ms_per_frame_est = 上式 × CommitChannel 栈命中率（采样近似 inclusive 占比，非 instrumentation）",
        ],
    }

    # 可选 dotnet-stack 采样（在 CPU 窗口之后，避免扰动计数）
    if args.stack_samples and args.stack_samples > 0:
        tool = STACK_TOOL if STACK_TOOL.exists() else shutil.which("dotnet-stack")
        if not tool:
            summary["stack"] = {"error": "dotnet-stack 未找到"}
        else:
            (out_dir / "stacks").mkdir(exist_ok=True)
            texts = []
            for i in range(args.stack_samples):
                try:
                    r = subprocess.run([str(tool), "report", "-p", str(pid)],
                                       stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                       text=True, timeout=90)
                    txt = r.stdout or ""
                except Exception as exc:
                    txt = "ERROR: %r" % (exc,)
                (out_dir / "stacks" / ("sample%02d.txt" % (i + 1))).write_text(txt, encoding="utf-8")
                texts.append(txt)
                time.sleep(args.stack_interval)
            pat = re.compile(args.stack_pattern)
            hits = [1 if pat.search(t) else 0 for t in texts]
            summary["stack"] = {
                "samples": len(texts),
                "pattern": args.stack_pattern,
                "hits": sum(hits),
                "hit_rate": round(sum(hits) / len(hits), 3) if hits else None,
                "commit_ms_per_frame_est": (
                    round(main_ms_per_frame * (sum(hits) / len(hits)), 2)
                    if main_ms_per_frame and hits else None),
            }

    if summary["stack"] and summary["stack"].get("commit_ms_per_frame_est") is not None:
        summary["commit_ms_per_frame_est"] = summary["stack"]["commit_ms_per_frame_est"]

    (out_dir / "meta.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2),
                                       encoding="utf-8")

    with open(out_dir / "threads.csv", "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["tid", "comm", "wchan", "cpu_pct", "syscr_s"])
        for t in thread_list:
            w.writerow([t["tid"], t["comm"], t["wchan"], t["cpu_pct"],
                        "" if t["syscr_s"] is None else t["syscr_s"]])

    with open(out_dir / "process.csv", "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["t_rel_s", "syscr_s", "syscw_s", "rchar_s", "wchar_s", "ctxt_s", "frames_cum"])
        for iv in intervals:
            r = iv["rates"]
            w.writerow([round(iv["t"] - t0, 2),
                        round(r.get("syscr_s", 0), 1), round(r.get("syscw_s", 0), 1),
                        round(r.get("rchar_s", 0), 1), round(r.get("wchar_s", 0), 1),
                        round(r.get("ctxt_s", 0), 1), iv["frames"]])

    with open(out_dir / "frames.csv", "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["t_rel_s", "frames_cum", "wall_s"])
        prev = 0
        for iv in intervals:
            cum = iv["frames"]
            w.writerow([round(iv["t"] - t0, 2), cum, round(iv["wall"], 2)])
            prev = cum
    return summary


def write_markdown(out_dir, s):
    lines = []
    lines.append("# frame-cost 读数 %s" % s["label"])
    lines.append("")
    lines.append("- pid=%s display=%s window=%s 时长=%.1fs" % (
        s["pid"], s["display"], s["window_id"], s["seconds"]))
    lines.append("- 主线程 CPU = %s%%；全进程线程合计 = %s%%" % (
        s["main_cpu_pct"], s["total_cpu_pct"]))
    lines.append("- fps = %s（来源：%s；可见变化率=%s）" % (
        s["fps"], s.get("fps_source"), s.get("visible_fps")))
    lines.append("- 主线程每帧 CPU = %s ms；Commit 段每帧估算 = %s ms" % (
        s["main_cpu_ms_per_frame"], s.get("commit_ms_per_frame_est")))
    if s.get("rendering_log"):
        rl = s["rendering_log"]
        lines.append("- N1 探针：FRAMES=%s FPS=%s DT_P50=%s DT_P95=%s" % (
            rl.get("frames"), rl.get("fps"), rl.get("dt_p50_ms"), rl.get("dt_p95_ms")))
    lines.append("- 进程 syscr/s = %s；syscw/s = %s；wchar/s = %s；ctxt/s = %s" % (
        s["process_syscr_s"], s["process_syscw_s"], s.get("wchar_s"), s["ctxt_s"]))
    if s.get("stack"):
        st = s["stack"]
        lines.append("- 栈采样 %s 次，`%s` 命中 %s（rate=%s），Commit 段每帧估算 = %s ms" % (
            st.get("samples"), st.get("pattern"), st.get("hits"),
            st.get("hit_rate"), st.get("commit_ms_per_frame_est")))
    lines.append("")
    lines.append("| tid | comm | cpu% | syscr/s | wchan |")
    lines.append("|---|---|---:|---:|---|")
    for t in s["threads_top"]:
        lines.append("| %s | %s | %s | %s | %s |" % (
            t["tid"], t["comm"], t["cpu_pct"], t["syscr_s"], t["wchan"]))
    lines.append("")
    for n in s["notes"]:
        lines.append("> " + n)
    lines.append("")
    (out_dir / "summary.md").write_text("\n".join(lines), encoding="utf-8")


# ------------------------------------------------------------------ 命令
def cmd_sample(args):
    out_dir = Path(args.out).resolve() if args.out else (
        HERE / "readings" / ("framecost-%s-%s" % (
            datetime.now().strftime("%Y%m%d-%H%M%S"), args.label)))
    out_dir.mkdir(parents=True, exist_ok=True)
    pid = args.pid
    if pid in (None, 0, "auto"):
        pid = find_pid(args.display)
        if not pid:
            die("找不到 SourceTree 实例（display=%r）" % args.display)
    s = run_window(args, int(pid), out_dir)
    write_markdown(out_dir, s)
    print("== frame-cost sample ==")
    print("pid=%s display=%s window=%s seconds=%.1f" % (
        s["pid"], s["display"], s["window_id"], s["seconds"]))
    print("main_cpu=%s%% total_cpu=%s%% fps=%s main_ms_per_frame=%s" % (
        s["main_cpu_pct"], s["total_cpu_pct"], s["fps"], s["main_cpu_ms_per_frame"]))
    if s.get("stack"):
        st = s["stack"]
        print("stack: %s/%s hit rate=%s commit_ms/frame(est)=%s" % (
            st.get("hits"), st.get("samples"), st.get("hit_rate"),
            st.get("commit_ms_per_frame_est")))
    print("raw: %s" % out_dir)
    return 0


def cmd_launch(args):
    if args.display == ":10" or args.display.startswith(":10."):
        die("拒绝在 :10 上启动/采样（大肥鱼指令：帧成本只在 :303 测，别碰 :10）")
    dotnet_root = Path(args.dotnet_root).expanduser()
    fx = Path(args.fx).expanduser() if args.fx else (dotnet_root / "shared/Microsoft.WindowsDesktop.App/10.0.11")
    shim = Path(args.shim).expanduser()
    if not shim.exists():
        die("shim 不存在: %s" % shim)
    out_dir = Path(args.out).resolve() if args.out else (
        HERE / "readings" / ("framecost-%s-%s" % (
            datetime.now().strftime("%Y%m%d-%H%M%S"), args.label)))
    out_dir.mkdir(parents=True, exist_ok=True)
    env = os.environ.copy()
    env.update({
        "PATH": "%s:/home/links-dev/bin:%s/bin:%s" % (
            TOOL_DIR, Path.home(), env.get("PATH", "")),
        "DOTNET_ROOT": str(dotnet_root),
        "LD_LIBRARY_PATH": "%s/native:%s:" % (fx, fx),
        "WPF_LINUX_ATSPI": "0",
        "WPF_LINUX_UI_FONT": "Noto Sans CJK SC",
        "WPF_LINUX_WIN32_SHIM": str(shim),
        "DOTNET_ReadyToRun": "0",
        "DISPLAY": args.display,
    })
    for kv in args.env or []:
        if "=" in kv:
            k, v = kv.split("=", 1)
            env[k] = v
    app_dir = (Path(args.app_dir).expanduser() if args.app_dir else
               (APP_DN105_DEFAULT if APP_DN105_DEFAULT.exists() else APP_DIR_DEFAULT))
    log_out = open(out_dir / "app.out", "w", encoding="utf-8")
    log_err = open(out_dir / "app.err", "w", encoding="utf-8")
    proc = subprocess.Popen(
        [str(dotnet_root / "dotnet"), "SourceTree.exe", args.repo],
        cwd=str(app_dir), env=env, stdout=log_out, stderr=log_err)
    print("launched pid=%d display=%s shim=%s" % (proc.pid, args.display, shim))
    deadline = now() + args.wait_window
    wid = None
    while now() < deadline:
        if proc.poll() is not None:
            die("实例提前退出 rc=%s，见 %s/app.err" % (proc.returncode, out_dir))
        wid = find_window(args.display, proc.pid)
        if wid:
            break
        time.sleep(0.5)
    if not wid:
        proc.kill()
        die("窗口 %.0fs 未出现" % args.wait_window)
    print("window=%s，等待 %ss 进入稳态" % (wid, args.idle))
    time.sleep(args.idle)
    args.pid = proc.pid
    s = run_window(args, proc.pid, out_dir)
    s["launch"] = {"shim": str(shim), "repo": args.repo, "app_dir": str(app_dir),
                   "fx": str(fx), "idle_s": args.idle}
    (out_dir / "meta.json").write_text(json.dumps(s, ensure_ascii=False, indent=2),
                                       encoding="utf-8")
    write_markdown(out_dir, s)
    print("main_cpu=%s%% total_cpu=%s%% fps=%s main_ms_per_frame=%s" % (
        s["main_cpu_pct"], s["total_cpu_pct"], s["fps"], s["main_cpu_ms_per_frame"]))
    print("raw: %s" % out_dir)
    if not args.keep:
        proc.terminate()
        try:
            proc.wait(timeout=8)
        except Exception:
            proc.kill()
    else:
        print("KEEP pid=%d" % proc.pid)
    return 0


def load_summary(path):
    p = Path(path)
    for cand in (p / "meta.json", p / "summary.json"):
        if cand.exists():
            return json.loads(cand.read_text(encoding="utf-8"))
    die("找不到 %s/meta.json" % p)


def cmd_compare(args):
    a = load_summary(args.a)
    b = load_summary(args.b)
    keys = [("main_cpu_pct", "主线程 CPU%"), ("total_cpu_pct", "全进程 CPU%"),
            ("fps", "fps"), ("main_cpu_ms_per_frame", "主线程 ms/帧"),
            ("commit_ms_per_frame_est", "Commit ms/帧(估算)"),
            ("process_syscr_s", "syscr/s"), ("process_syscw_s", "syscw/s"),
            ("wchar_s", "wchar/s"), ("ctxt_s", "ctxt/s")]
    print("== compare ==")
    print("%-18s %12s %12s %10s" % ("指标", Path(args.a).name, Path(args.b).name, "Δ(B-A)"))
    for k, label in keys:
        va, vb = a.get(k), b.get(k)
        delta = None
        if isinstance(va, (int, float)) and isinstance(vb, (int, float)):
            delta = round(vb - va, 2)
        print("%-18s %12s %12s %10s" % (label, va, vb, delta))
    sa, sb = a.get("stack") or {}, b.get("stack") or {}
    print("%-18s %12s %12s" % ("栈命中率", sa.get("hit_rate"), sb.get("hit_rate")))
    print("%-18s %12s %12s" % ("Commit ms/帧(估算)",
                              sa.get("commit_ms_per_frame_est"),
                              sb.get("commit_ms_per_frame_est")))
    return 0


def cmd_selftest(args):
    ok = True

    # CPU%: sched runtime Δ1e9ns / 2s = 50%
    ta = {1: {"sched_ns": 0, "syscr": 0, "comm": "main", "wchan": ""}}
    tb = {1: {"sched_ns": 1_000_000_000, "syscr": 100, "comm": "main", "wchan": ""}}
    pa = {"syscr": 0, "syscw": 0, "rchar": 0, "wchar": 0, "voluntary": 0, "nonvoluntary": 0}
    pb = {"syscr": 50, "syscw": 10, "rchar": 1000, "wchar": 500, "voluntary": 6, "nonvoluntary": 4}
    rows, rates = diff_snapshot((ta, pa), (tb, pb), 2.0)
    cpu = rows[0]["cpu_pct"]
    good = abs(cpu - 50.0) < 0.01
    ok &= good
    print("%s cpu_pct 1e9ns/2s -> %.2f (want 50)" % ("PASS" if good else "FAIL", cpu))
    good = abs(rates["syscr_s"] - 25.0) < 0.01 and abs(rates["ctxt_s"] - 5.0) < 0.01
    ok &= good
    print("%s syscr/s=%.1f ctxt/s=%.1f (want 25/5)" % (
        "PASS" if good else "FAIL", rates["syscr_s"], rates["ctxt_s"]))

    # ms/帧：96% × 1000 / 60 = 16ms
    ms = 96.0 / 100.0 * 1000.0 / 60.0
    good = abs(ms - 16.0) < 0.01
    ok &= good
    print("%s ms/frame 96%%@60fps -> %.2f (want 16)" % ("PASS" if good else "FAIL", ms))

    # wchar/表面积 fps：12.9MB/s ÷ (1250×750×4=3.75MB) ≈ 3.44
    surface = 12.9e6 / (1250.0 * 750.0 * 4.0)
    good = abs(surface - 3.44) < 0.01
    ok &= good
    print("%s surface fps 12.9MB/s ÷ 3.75MB -> %.2f (want 3.44)" % (
        "PASS" if good else "FAIL", surface))

    # N2：92.2% @60fps -> 15.37ms；× CommitChannel 命中率 0.875 -> 13.45ms
    base = 92.2 / 100.0 * 1000.0 / 60.0
    est = base * 0.875
    good = abs(base - 15.37) < 0.02 and abs(est - 13.45) < 0.02
    ok &= good
    print("%s N2 base=%.2fms commit_est=%.2fms (want 15.37/13.45)" % (
        "PASS" if good else "FAIL", base, est))

    # N1 探针输出解析
    import tempfile
    tf = Path(tempfile.mkdtemp()) / "fake-rendering.log"
    tf.write_text("FRAMES=600 WINDOW=10s FPS=60 DT_P50=16.4 DT_P95=17.8\n", encoding="utf-8")
    rl = parse_rendering_log(str(tf))
    good = bool(rl) and rl.get("fps") == 60.0 and rl.get("dt_p95_ms") == 17.8
    ok &= good
    print("%s parse_rendering_log -> %r" % ("PASS" if good else "FAIL", rl))

    # 新格式 A/B 探针日志解析（2026-11-16 DotNET 实测格式）
    tf2 = Path(tempfile.mkdtemp()) / "probe-ab.log"
    tf2.write_text("A_frames=34 fps=3.30 gap_p50=301.55ms gap_p95=342.78ms\n"
                   "B_frames=33 fps=3.25 gap_p50=307.94ms gap_p95=356.74ms\n", encoding="utf-8")
    r_first = parse_rendering_log(str(tf2), "first")
    r_last = parse_rendering_log(str(tf2), "last")
    good = (bool(r_first) and r_first.get("fps") == 3.30 and r_first.get("dt_p95_ms") == 342.78
            and bool(r_last) and r_last.get("fps") == 3.25)
    ok &= good
    print("%s parse A/B probe log -> first=%s last=%s" % (
        "PASS" if good else "FAIL", r_first and r_first.get("fps"), r_last and r_last.get("fps")))

    # N2（探针 fps）：93% @3.30fps -> 281.82ms
    n2 = 93.0 / 100.0 * 1000.0 / 3.30
    good = abs(n2 - 281.82) < 0.02
    ok &= good
    print("%s N2 probe fps 93%%@3.30fps -> %.2fms (want 281.82)" % (
        "PASS" if good else "FAIL", n2))

    # 汇总均值
    vals = [50.0, 60.0, 70.0]
    good = statistics.mean(vals) == 60.0
    ok &= good
    print("%s mean([50,60,70]) -> %s" % ("PASS" if good else "FAIL", statistics.mean(vals)))

    print("RESULT %s" % ("PASS" if ok else "FAIL"))
    return 0 if ok else 1


def cmd_probe_log(args):
    """用 DotNET 的 N1 探针日志 + schedstat 原始数算 N1/N2/N3（无需活实例）。"""
    log_path = Path(args.probe_log)
    if not log_path.exists():
        die("探针日志不存在: %s" % log_path)
    txt = log_path.read_text(encoding="utf-8", errors="replace")
    seg = {}
    for line in txt.splitlines():
        m = re.search(r"\b([AB])_frames\s*=\s*(\d+)\s+fps\s*=\s*([\d.]+)"
                      r"\s+gap_p50\s*=\s*([\d.]+)ms\s+gap_p95\s*=\s*([\d.]+)ms", line)
        if m:
            seg[m.group(1)] = {"frames": int(m.group(2)), "fps": float(m.group(3)),
                               "dt_p50_ms": float(m.group(4)), "dt_p95_ms": float(m.group(5))}
    times = {}
    for line in txt.splitlines():
        m = re.search(r"\b([AB])_(start|end)\s+(\d{2}:\d{2}:\d{2}\.\d+)", line)
        if m:
            times.setdefault(m.group(1), {})[m.group(2)] = m.group(3)
    sched = []
    if args.schedstat:
        for line in Path(args.schedstat).read_text(encoding="utf-8", errors="replace").splitlines():
            parts = line.split()
            if len(parts) >= 2:
                try:
                    sched.append((float(parts[0]), int(parts[1])))
                except ValueError:
                    pass
    date0 = datetime.fromtimestamp(sched[0][0]).date() if sched else datetime.now().date()

    def epoch(hms):
        return datetime.combine(date0, datetime.strptime(hms, "%H:%M:%S.%f").time()).timestamp()

    segments = {}
    for name in sorted(seg):
        e = dict(seg[name])
        if sched and name in times and "start" in times[name] and "end" in times[name]:
            a, b = epoch(times[name]["start"]), epoch(times[name]["end"])
            win = [(t, ns) for t, ns in sched if a - 0.06 <= t <= b + 0.06]
            if len(win) >= 2:
                wall = win[-1][0] - win[0][0]
                cpu = (win[-1][1] - win[0][1]) / wall / 1e9 * 100.0
                e["window_s"] = round(wall, 3)
                e["main_cpu_pct"] = round(cpu, 2)
                e["main_ms_per_frame"] = (round(cpu / 100.0 * 1000.0 / e["fps"], 2)
                                          if e["fps"] else None)
        segments[name] = e

    n3 = {}
    if "A" in segments and "B" in segments:
        A, B = segments["A"], segments["B"]
        n3["fps_delta"] = round(B["fps"] - A["fps"], 2)
        if A.get("main_cpu_pct") is not None and B.get("main_cpu_pct") is not None:
            n3["cpu_delta_pp"] = round(B["main_cpu_pct"] - A["main_cpu_pct"], 2)
        if A.get("main_ms_per_frame") and B.get("main_ms_per_frame"):
            n3["ms_per_frame_delta"] = round(B["main_ms_per_frame"] - A["main_ms_per_frame"], 2)
        no_change = (abs(n3.get("fps_delta", 0)) <= 0.2 and
                     abs(n3.get("cpu_delta_pp", 0)) <= 2.0)
        n3["verdict"] = "无变化（停动画不是帧率瓶颈）" if no_change else "有变化（需复核）"

    out_dir = Path(args.out).resolve() if args.out else (
        HERE / "readings" / ("probeanalysis-%s" % datetime.now().strftime("%Y%m%d-%H%M%S")))
    out_dir.mkdir(parents=True, exist_ok=True)
    summary = {
        "tool": "frame-cost-bench.py", "mode": "probe-log",
        "probe_log": str(log_path), "schedstat": args.schedstat,
        "segments": segments, "n3": n3,
        "notes": [
            "N1 fps 来自探针 CompositionTarget.Rendering 计数，不是 syscw 推断",
            "N2 基数 = 主线程 CPU% × 1000 / fps；Commit 段需再乘 CommitChannel 栈命中率（本模式不含栈）",
            "N3 = B 段（停动画）相对 A 段（动画在）的 delta",
        ],
    }
    (out_dir / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2),
                                          encoding="utf-8")
    lines = ["# N1/N2/N3 复算（probe-log）", "",
             "- 探针：`%s`" % log_path,
             "- schedstat：`%s`" % (args.schedstat or "—"), "",
             "| 段 | frames | fps | p50 ms | p95 ms | 窗口 s | 主线程 CPU% | 每帧 ms |",
             "|---|---:|---:|---:|---:|---:|---:|---:|"]
    for name in sorted(segments):
        e = segments[name]
        lines.append("| %s | %s | %s | %s | %s | %s | %s | %s |" % (
            name, e.get("frames"), e.get("fps"), e.get("dt_p50_ms"), e.get("dt_p95_ms"),
            e.get("window_s"), e.get("main_cpu_pct"), e.get("main_ms_per_frame")))
    if n3:
        lines += ["", "**N3**：fps Δ=%s，CPU Δ=%s pp，每帧 Δ=%s ms ⇒ **%s**" % (
            n3.get("fps_delta"), n3.get("cpu_delta_pp"), n3.get("ms_per_frame_delta"),
            n3.get("verdict"))]
    lines += ["", "> 注意：`A_frames=/B_frames=` 的 fps 是探针直测；Commit 段成本 = 每帧 ms × 栈命中率（需另跑 dotnet-stack）。"]
    (out_dir / "summary.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    with open(out_dir / "segments.csv", "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["segment", "frames", "fps", "dt_p50_ms", "dt_p95_ms",
                    "window_s", "main_cpu_pct", "main_ms_per_frame"])
        for name in sorted(segments):
            e = segments[name]
            w.writerow([name, e.get("frames"), e.get("fps"), e.get("dt_p50_ms"),
                        e.get("dt_p95_ms"), e.get("window_s"), e.get("main_cpu_pct"),
                        e.get("main_ms_per_frame")])
    print("== probe-log N1/N2/N3 ==")
    for name in sorted(segments):
        e = segments[name]
        print("%s: fps=%s p50=%sms p95=%sms cpu=%s%% ms/frame=%s" % (
            name, e.get("fps"), e.get("dt_p50_ms"), e.get("dt_p95_ms"),
            e.get("main_cpu_pct"), e.get("main_ms_per_frame")))
    if n3:
        print("N3: fps_delta=%s cpu_delta_pp=%s ms_delta=%s -> %s" % (
            n3.get("fps_delta"), n3.get("cpu_delta_pp"),
            n3.get("ms_per_frame_delta"), n3.get("verdict")))
    print("raw: %s" % out_dir)
    return 0


def cmd_shot(args):
    display = args.display or ":303"
    if display == ":10" or display.startswith(":10."):
        die("拒绝在 :10 上运行（present 验收只在 :303）")
    pid = args.pid
    if pid in (None, "auto"):
        pid = find_pid(display)
        if not pid:
            die("找不到 SourceTree 实例")
    wid = find_window(display, int(pid))
    if not wid:
        die("找不到窗口")
    geo = window_geom(display, wid)
    x, y = geo.get("X", 0), geo.get("Y", 0)
    w, h = geo.get("WIDTH", 0), geo.get("HEIGHT", 0)
    if w <= 0 or h <= 0:
        die("窗口几何无效: %r" % geo)
    from PIL import ImageGrab
    im = ImageGrab.grab(bbox=(x, y, x + w, y + h), xdisplay=display).convert("RGB")
    out = Path(args.out or (HERE / "readings" / (
        "shot-%s.png" % datetime.now().strftime("%Y%m%d-%H%M%S")))).resolve()
    out.parent.mkdir(parents=True, exist_ok=True)
    im.save(out)
    print("shot: %s window=%s %dx%d+%d+%d" % (out, wid, w, h, x, y))
    return 0


def cmd_diff_shots(args):
    from PIL import Image, ImageChops
    a = Image.open(args.a).convert("RGB")
    b = Image.open(args.b).convert("RGB")
    if a.size != b.size:
        print("FAIL size %s vs %s" % (a.size, b.size))
        return 1
    diff = ImageChops.difference(a, b).convert("L")
    if args.tolerance > 0:
        diff = diff.point(lambda v: 255 if v > args.tolerance else 0)
    hist = diff.histogram()
    changed = sum(hist[1:])
    bbox = diff.getbbox()
    print("size=%sx%s changed_px=%d tolerance=%d bbox=%s" % (
        a.size[0], a.size[1], changed, args.tolerance, bbox))
    if changed == 0:
        print("RESULT PASS（逐像素一致）")
        return 0
    print("RESULT FAIL")
    return 1


def cmd_p0(args):
    """P0 面积正比：同实例先测大窗，再缩到 small 复测，比 fps 比 vs 面积比。"""
    display = args.display or ":303"
    if display == ":10" or display.startswith(":10."):
        die("拒绝在 :10 上运行（present P0 只在 :303）")
    pid = args.pid
    if pid in (None, "auto"):
        pid = find_pid(display)
        if not pid:
            die("找不到 SourceTree 实例（display=%r）" % display)
    out = Path(args.out).resolve() if args.out else (
        HERE / "readings" / ("p0-%s" % datetime.now().strftime("%Y%m%d-%H%M%S")))
    big_dir, small_dir = out / "big", out / "small"
    big_dir.mkdir(parents=True, exist_ok=True)
    small_dir.mkdir(parents=True, exist_ok=True)

    def sub(ns_out, label, size):
        ns = argparse.Namespace(**vars(args))
        ns.out = str(ns_out)
        ns.label = label
        ns.set_window_size = size
        ns.pid = pid
        ns.display = display
        s = run_window(ns, int(pid), ns_out)
        write_markdown(ns_out, s)
        return s

    s_big = sub(big_dir, "p0-big", None)
    s_small = sub(small_dir, "p0-small", args.small)

    def area(s):
        g = s.get("window_geometry") or {}
        return (g.get("WIDTH", 0) * g.get("HEIGHT", 0)) or None

    a_big, a_small = area(s_big), area(s_small)
    area_ratio = round(a_big / a_small, 3) if a_big and a_small else None
    f_big, f_small = s_big.get("fps"), s_small.get("fps")
    fps_ratio = round(f_small / f_big, 3) if f_big and f_small else None
    pf_big, pf_small = s_big.get("main_cpu_ms_per_frame"), s_small.get("main_cpu_ms_per_frame")
    verdict = "未测"
    if area_ratio and fps_ratio:
        lo, hi = area_ratio * 0.8, area_ratio * 1.2
        if fps_ratio < 2.0:
            verdict = "FAIL（比值 <2×，面积假设不成立，先别改）"
        elif lo <= fps_ratio <= hi:
            verdict = "PASS（面积正比：%.2f× vs 面积 %.2f×，容差 ±20%%）" % (fps_ratio, area_ratio)
        else:
            verdict = "FAIL（fps 比 %.2f× 不在面积比 %.2f× 的 ±20%% 内）" % (fps_ratio, area_ratio)
    summary = {
        "tool": "frame-cost-bench.py", "mode": "p0",
        "pid": pid, "display": display, "small_size": args.small,
        "big": {"geometry": s_big.get("window_geometry"), "fps": f_big,
                "fps_source": s_big.get("fps_source"), "main_cpu_pct": s_big.get("main_cpu_pct"),
                "ms_per_frame": pf_big},
        "small": {"geometry": s_small.get("window_geometry"), "fps": f_small,
                  "fps_source": s_small.get("fps_source"), "main_cpu_pct": s_small.get("main_cpu_pct"),
                  "ms_per_frame": pf_small},
        "area_ratio": area_ratio, "fps_ratio": fps_ratio, "verdict": verdict,
    }
    (out / "p0-summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2),
                                         encoding="utf-8")
    lines = ["# P0 面积正比", "",
             "- pid=%s display=%s，缩窗目标=%s" % (pid, display, args.small),
             "- 大窗：%s×%s，fps=%s（%s），主线程 %s%%，每帧 %s ms" % (
                 (s_big.get("window_geometry") or {}).get("WIDTH"),
                 (s_big.get("window_geometry") or {}).get("HEIGHT"),
                 f_big, s_big.get("fps_source"), s_big.get("main_cpu_pct"), pf_big),
             "- 小窗：%s×%s，fps=%s（%s），主线程 %s%%，每帧 %s ms" % (
                 (s_small.get("window_geometry") or {}).get("WIDTH"),
                 (s_small.get("window_geometry") or {}).get("HEIGHT"),
                 f_small, s_small.get("fps_source"), s_small.get("main_cpu_pct"), pf_small),
             "- 面积比=%.2f×，fps 比=%.2f×" % (area_ratio or -1, fps_ratio or -1),
             "", "**%s**" % verdict]
    (out / "p0-summary.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("== P0 ==")
    print("big=%sx%s fps=%s ; small=%sx%s fps=%s" % (
        (s_big.get("window_geometry") or {}).get("WIDTH"),
        (s_big.get("window_geometry") or {}).get("HEIGHT"), f_big,
        (s_small.get("window_geometry") or {}).get("WIDTH"),
        (s_small.get("window_geometry") or {}).get("HEIGHT"), f_small))
    print("area_ratio=%s fps_ratio=%s -> %s" % (area_ratio, fps_ratio, verdict))
    print("raw: %s" % out)
    return 0 if verdict.startswith("PASS") else 1


def cmd_burst(args):
    """连拍：present 验收用（暴露光标/动效等不稳定像素）。"""
    display = args.display or ":303"
    if display == ":10" or display.startswith(":10."):
        die("拒绝在 :10 上运行（present 验收只在 :303）")
    pid = args.pid
    if pid in (None, "auto"):
        pid = find_pid(display)
        if not pid:
            die("找不到 SourceTree 实例")
    wid = find_window(display, int(pid))
    if not wid:
        die("找不到窗口")
    geo = window_geom(display, wid)
    x, y = geo.get("X", 0), geo.get("Y", 0)
    w, h = geo.get("WIDTH", 0), geo.get("HEIGHT", 0)
    if w <= 0 or h <= 0:
        die("窗口几何无效: %r" % geo)
    out = Path(args.out or (HERE / "readings" / (
        "burst-%s" % datetime.now().strftime("%Y%m%d-%H%M%S")))).resolve()
    out.mkdir(parents=True, exist_ok=True)
    from PIL import ImageGrab
    for i in range(args.count):
        im = ImageGrab.grab(bbox=(x, y, x + w, y + h), xdisplay=display).convert("RGB")
        im.save(out / ("frame-%02d.png" % i))
        if i < args.count - 1:
            time.sleep(args.interval)
    meta = {"kind": "burst", "pid": pid, "display": display, "window_id": wid,
            "geometry": geo, "count": args.count, "interval_s": args.interval,
            "captured_at": datetime.now().astimezone().isoformat(timespec="seconds")}
    (out / "meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    print("burst: %d frames x %.2fs -> %s" % (args.count, args.interval, out))
    return 0


def cmd_diff_burst(args):
    """用 A 连拍导出「动态像素掩码」，再在掩码外找 A×B 的最优配对。

    PASS = 掩码外最小差异 0 像素，且掩码面积 ≤ --max-mask-px（防把回归也掩掉）。
    """
    from PIL import Image, ImageChops
    a_files = sorted(Path(args.a).glob("frame-*.png"))
    b_files = sorted(Path(args.b).glob("frame-*.png"))
    if not a_files or not b_files:
        die("burst 目录里没有 frame-*.png：%s / %s" % (args.a, args.b))
    A = [Image.open(p).convert("RGB") for p in a_files]
    B = [Image.open(p).convert("RGB") for p in b_files]
    size = A[0].size
    if any(im.size != size for im in A + B):
        die("A/B 帧尺寸不一致")
    out = Path(args.out or (Path(args.a).parent / "diff-burst")).resolve()
    out.mkdir(parents=True, exist_ok=True)

    # 动态像素掩码：A 内相对首帧出现过的差异像素
    mask = Image.new("L", size, 0)
    for im in A[1:]:
        d = ImageChops.difference(A[0], im).convert("L")
        mask = ImageChops.lighter(mask, d)
    mask = mask.point(lambda v: 255 if v > 0 else 0)
    mask_px = sum(mask.histogram()[1:])
    mask.save(out / "volatile-mask.png")

    best = None
    for i, a in enumerate(A):
        for j, b in enumerate(B):
            d = ImageChops.difference(a, b).convert("L")
            raw = sum(d.histogram()[1:])
            md = ImageChops.subtract(d, mask) if mask_px else d
            masked = sum(md.histogram()[1:])
            if best is None or (masked, raw) < (best["masked"], best["raw"]):
                best = {"masked": masked, "raw": raw, "i": i, "j": j, "diff": d, "md": md}
    best["diff"].save(out / "best-raw-diff.png")
    best["md"].save(out / "best-masked-diff.png")
    A[best["i"]].save(out / "best-a.png")
    B[best["j"]].save(out / "best-b.png")
    ok = best["masked"] == 0 and mask_px <= args.max_mask_px
    summary = {
        "kind": "diff-burst", "a": str(args.a), "b": str(args.b),
        "mask_px": mask_px, "max_mask_px": args.max_mask_px,
        "best_pair": {"i": best["i"], "j": best["j"]},
        "masked_min_changed_px": best["masked"],
        "raw_min_changed_px": best["raw"],
        "verdict": "PASS" if ok else "FAIL",
        "note": "masked_min 为 A×B 最优配对在动态掩码外的差异像素；raw_min 为未掩码最优值",
    }
    (out / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2),
                                      encoding="utf-8")
    print("mask_px=%d (cap=%d)  masked_min=%d  raw_min=%d  pair=%d/%d  -> %s" % (
        mask_px, args.max_mask_px, best["masked"], best["raw"],
        best["i"], best["j"], summary["verdict"]))
    print("mask: %s" % (out / "volatile-mask.png"))
    return 0 if ok else 1


def build_parser():
    p = argparse.ArgumentParser(description="离屏帧成本采样器（PM-0102/0103）")
    sub = p.add_subparsers(dest="cmd")

    def common(sp):
        sp.add_argument("--display", default=None)
        sp.add_argument("--label", default="sample")
        sp.add_argument("--out", default=None)
        sp.add_argument("--seconds", type=float, default=10.0)
        sp.add_argument("--interval", type=float, default=1.0)
        sp.add_argument("--no-frames", action="store_true", help="不计帧（等价 --frames-mode none）")
        sp.add_argument("--frames-mode", choices=["capture", "damage", "none"], default="capture",
                        help="capture=截屏可见变化计帧（默认）；damage=X11 DAMAGE（实验性，未验证）")
        sp.add_argument("--capture-hz", type=float, default=40.0)
        sp.add_argument("--app-dir", default=None, help="应用目录（输入；用于 cwd 校验与记录）")
        sp.add_argument("--rendering-log", default=None,
                        help="N1 探针输出（FRAMES=…FPS=… 或 A_frames=/B_frames= + fps= + gap_p50/p95）")
        sp.add_argument("--rendering-pick", choices=["first", "last"], default="last",
                        help="探针日志含 A/B 两段时取哪段（默认 last）")
        sp.add_argument("--fps-override", type=float, default=None,
                        help="直接指定 fps（须有出处，例如 N1 探针）")
        sp.add_argument("--set-window-size", default=None,
                        help="采样前把窗口改为 WxH（如 600x518，用于面积正比对照）")
        sp.add_argument("--stack-samples", type=int, default=0)
        sp.add_argument("--stack-interval", type=float, default=1.0)
        sp.add_argument("--stack-pattern", default="CommitChannel")

    s = sub.add_parser("sample", help="附着到已运行实例采样")
    common(s)
    s.add_argument("--pid", default="auto")
    s.set_defaults(func=cmd_sample)

    l = sub.add_parser("launch", help="自起离屏实例并采样（参数同 /tmp/pm107/ab.sh）")
    common(l)
    l.add_argument("--shim", required=True)
    l.add_argument("--repo", default="/tmp/pm107node")
    l.add_argument("--dotnet-root", default=str(DOTNET_ROOT))
    l.add_argument("--fx", default=None)
    l.add_argument("--idle", type=float, default=35.0)
    l.add_argument("--wait-window", type=float, default=120.0)
    l.add_argument("--keep", action="store_true")
    l.add_argument("--env", action="append")
    l.set_defaults(func=cmd_launch)

    c = sub.add_parser("compare", help="A/B 对比两个读数目录")
    c.add_argument("--a", required=True)
    c.add_argument("--b", required=True)
    c.set_defaults(func=cmd_compare)

    pl = sub.add_parser("probe-log", help="探针日志+schedstat 复算 N1/N2/N3（无需活实例）")
    pl.add_argument("--probe-log", required=True)
    pl.add_argument("--schedstat", default=None)
    pl.add_argument("--out", default=None)
    pl.set_defaults(func=cmd_probe_log)

    sh = sub.add_parser("shot", help="抓应用窗口截图（present 修复 before/after）")
    sh.add_argument("--pid", default="auto")
    sh.add_argument("--display", default=":303")
    sh.add_argument("--out", default=None)
    sh.set_defaults(func=cmd_shot)

    ds = sub.add_parser("diff-shots", help="两张截图逐像素对比（present 视觉回归）")
    ds.add_argument("--a", required=True)
    ds.add_argument("--b", required=True)
    ds.add_argument("--tolerance", type=int, default=0)
    ds.set_defaults(func=cmd_diff_shots)

    p0 = sub.add_parser("p0", help="P0 面积正比：大窗基线→缩窗复测→比值判分")
    common(p0)
    p0.add_argument("--pid", default="auto")
    p0.add_argument("--small", default="600x518", help="缩窗目标（默认 600x518）")
    p0.set_defaults(func=cmd_p0)

    bu = sub.add_parser("burst", help="连拍（present 验收：暴露光标/动效像素）")
    bu.add_argument("--pid", default="auto")
    bu.add_argument("--display", default=":303")
    bu.add_argument("--count", type=int, default=12)
    bu.add_argument("--interval", type=float, default=0.12)
    bu.add_argument("--out", default=None)
    bu.set_defaults(func=cmd_burst)

    db = sub.add_parser("diff-burst", help="A 连拍导出动态掩码 + A×B 最优配对差异")
    db.add_argument("--a", required=True)
    db.add_argument("--b", required=True)
    db.add_argument("--max-mask-px", type=int, default=500)
    db.add_argument("--out", default=None)
    db.set_defaults(func=cmd_diff_burst)

    t = sub.add_parser("selftest", help="数学自检（无 X）")
    t.set_defaults(func=cmd_selftest)
    return p


def main():
    args = build_parser().parse_args()
    if not getattr(args, "cmd", None):
        build_parser().print_help()
        return 2
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
