#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""rdp-lag-bench.py — RDP 会话内「真实输入 → 可见响应」计时器

背景（2026-11-16 实测 / K-1263 / L-17 / PM-0104 §1.1 B）：
  XTEST 合成点击进不了 SourceTree 的 WPF 输入管线（3 个靶点 0 像素变化），
  所以 8 步流程只能由人在 RDP 客户端里真实点击。本脚本不注入事件，只做两件事：
    1) 监听 X 服务器上的真实输入事件（xinput test-xi2 的 XI2 raw 事件）；
    2) 以 ~30-40Hz 抓屏，测「事件到达 X 服务器 → 应用窗口首个可见变化」的毫秒数。
  每个输入事件（ButtonPress / KeyPress）自动成为一个「步」，按发生顺序对齐流程。

测量边界（写进判据，不许含糊）：
  本脚本测得的是【服务端响应 T_s】：输入事件到达 X server → Xorg 出帧。
  不含：RDP 客户端→服务端的输入传输、服务端画面→客户端的编码/传输/解码/呈现。
  用户端到端 T_u 需要客户端侧录屏，当前环境（第三方 RDP 会话 192.168.193.38）不可控。

用法：
  check   ：只读自检（不注入、不点任何东西）
  record  ：人工执行一轮 8 步流程，落原始数据（frames.csv/events.csv/screens/）
  report  ：3 轮汇总，输出每步中位数与分档判定
  selftest：离线验证测量与判定数学（无 X 也能跑）

只依赖：python3 + Pillow（127 上实测 9.0.1）+ xdotool/xinput/xmodmap（系统自带）。
"""

import argparse
import csv
import json
import os
import queue
import re
import shutil
import statistics
import subprocess
import sys
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

try:
    from PIL import Image, ImageChops, ImageGrab
except Exception as exc:  # pragma: no cover
    print("FATAL: 需要 Pillow: %s" % exc)
    sys.exit(2)

HERE = Path(__file__).resolve().parent
DEFAULT_SCENARIO = HERE / "rdp-lag-scenario.json"
DEFAULT_CRITERIA = HERE / "rdp-lag-criteria.json"


# ---------------------------------------------------------------- 基础工具
def die(msg, code=2):
    print("FATAL: " + msg)
    sys.exit(code)


def env_for(display):
    env = os.environ.copy()
    env["DISPLAY"] = display
    xauth = os.environ.get("XAUTHORITY")
    if not xauth:
        cand = Path.home() / ".Xauthority"
        if cand.exists():
            xauth = str(cand)
    if xauth and Path(xauth).exists():
        env["XAUTHORITY"] = xauth
    return env


def run(cmd, env, timeout=8):
    try:
        return subprocess.run(
            cmd, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            text=True, timeout=timeout,
        )
    except subprocess.TimeoutExpired:
        return subprocess.CompletedProcess(cmd, 124, "", "timeout")
    except FileNotFoundError as exc:
        return subprocess.CompletedProcess(cmd, 127, "", str(exc))


def load_json(path):
    with open(path, "r", encoding="utf-8") as fh:
        return json.load(fh)


# ---------------------------------------------------------------- 窗口 / 抓屏
def find_windows(display, name):
    env = env_for(display)
    pattern = ("^%s$" % re.escape(name)) if name else "."
    out = run(["xdotool", "search", "--onlyvisible", "--name", pattern], env)
    if out.returncode != 0:
        return []
    return [int(x) for x in out.stdout.split() if x.strip().isdigit()]


def window_geo(display, wid):
    env = env_for(display)
    out = run(["xdotool", "getwindowgeometry", "--shell", str(wid)], env)
    geo = {}
    for line in out.stdout.splitlines():
        if "=" in line:
            k, v = line.split("=", 1)
            try:
                geo[k.strip()] = int(v.strip())
            except ValueError:
                pass
    return geo


def screen_size(display):
    env = env_for(display)
    out = run(["xdpyinfo"], env, timeout=6)
    m = re.search(r"dimensions:\s+(\d+)x(\d+)", out.stdout)
    if not m:
        return None
    return int(m.group(1)), int(m.group(2))


def resolve_region(args):
    """返回 (x, y, w, h)；来自 --region 或应用窗口 + margin。"""
    sw, sh = screen_size(args.display) or (1920, 1080)
    if args.region:
        vals = [int(v) for v in args.region.split(",")]
        if len(vals) != 4:
            die("--region 需要 x,y,w,h")
        x, y, w, h = vals
    else:
        wids = find_windows(args.display, args.window_name)
        if not wids:
            die("找不到窗口 name=%r（%s 上没有可见窗口）" % (args.window_name, args.display))
        geo = window_geo(args.display, wids[0])
        x, y, w, h = geo.get("X", 0), geo.get("Y", 0), geo.get("WIDTH", 0), geo.get("HEIGHT", 0)
        if w <= 0 or h <= 0:
            die("窗口几何无效: %r" % geo)
        m = args.margin
        x, y, w, h = x - m, y - m, w + 2 * m, h + 2 * m
    x = max(0, min(x, sw - 1))
    y = max(0, min(y, sh - 1))
    w = max(1, min(w, sw - x))
    h = max(1, min(h, sh - y))
    return x, y, w, h


def grab_frame(display, region, scale):
    shot = ImageGrab.grab(bbox=region, xdisplay=display)
    shot = shot.convert("RGB")
    if scale > 1:
        shot = shot.resize((max(1, shot.width // scale), max(1, shot.height // scale)),
                           Image.NEAREST)
    return shot


def changed_pixels(a, b):
    diff = ImageChops.difference(a, b).convert("L")
    hist = diff.histogram()
    return sum(hist[25:])  # 单像素亮度差 >=25 才算变化，滤掉光标闪烁


# ---------------------------------------------------------------- 输入事件监听
MASTER_PTR = re.compile(r"Virtual core pointer\s+id=(\d+)")
MASTER_KB = re.compile(r"Virtual core keyboard\s+id=(\d+)")
EVENT_HEAD = re.compile(r"EVENT type (\d+) \((\w+)\)")
DEVICE_FIELD = re.compile(r"^\s*device: (\d+)")
DETAIL_FIELD = re.compile(r"^\s*detail: (\d+)")
ROOT_FIELD = re.compile(r"^\s*root: ([\d.]+)/([\d.]+)")


def master_ids(display):
    env = env_for(display)
    out = run(["xinput", "--list", "--short"], env)
    ptr = kb = None
    for line in out.stdout.splitlines():
        m = MASTER_PTR.search(line)
        if m:
            ptr = int(m.group(1))
        m = MASTER_KB.search(line)
        if m:
            kb = int(m.group(1))
    return ptr, kb


def keycode_names(display):
    env = env_for(display)
    out = run(["xmodmap", "-pke"], env, timeout=8)
    names = {}
    for line in out.stdout.splitlines():
        m = re.match(r"keycode\s+(\d+)\s*=\s*(\S+)", line)
        if m:
            names[int(m.group(1))] = m.group(2)
    return names


class TriggerReader(threading.Thread):
    """用 xinput test-xi2 --root 监听 master 设备的按键/点击。"""

    def __init__(self, display, master_ptr, master_kb, keymap, out_queue, debounce_ms):
        super().__init__(daemon=True)
        self.display = display
        self.env = env_for(display)
        self.master_ptr = master_ptr
        self.master_kb = master_kb
        self.keymap = keymap
        self.q = out_queue
        self.debounce = debounce_ms / 1000.0
        self.last_t = 0.0
        self.last_xy = (None, None)
        self.error = None
        self.proc = None

    def run(self):
        env = env_for(self.display)
        cmd = ["xinput", "test-xi2", "--root"]
        if shutil.which("stdbuf"):
            cmd = ["stdbuf", "-oL"] + cmd
        try:
            self.proc = subprocess.Popen(
                cmd, env=env, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                text=True, bufsize=1,
            )
        except Exception as exc:  # pragma: no cover
            self.error = str(exc)
            return
        cur = None
        try:
            for line in self.proc.stdout:
                line = line.rstrip("\n")
                m = EVENT_HEAD.match(line)
                if m:
                    if cur:
                        self._dispatch(cur)
                    cur = {"type": int(m.group(1)), "name": m.group(2),
                           "t": time.perf_counter()}
                    continue
                if cur is None:
                    continue
                m = DEVICE_FIELD.match(line)
                if m and "device" not in cur:
                    cur["device"] = int(m.group(1))
                    continue
                m = DETAIL_FIELD.match(line)
                if m:
                    cur["detail"] = int(m.group(1))
                    continue
                m = ROOT_FIELD.match(line)
                if m:
                    cur["x"] = float(m.group(1))
                    cur["y"] = float(m.group(2))
            if cur:
                self._dispatch(cur)
        except Exception as exc:  # pragma: no cover
            self.error = str(exc)
        finally:
            try:
                if self.proc:
                    self.proc.kill()
            except Exception:
                pass

    def _dispatch(self, ev):
        etype = ev.get("type")
        dev = ev.get("device")
        if etype == 6:  # Motion：记住最近指针位置，raw 事件本身不带坐标
            if "x" in ev and "y" in ev:
                self.last_xy = (ev["x"], ev["y"])
            return
        kind = None
        # 用 raw 事件：目标窗口自己选择了输入时，普通 ButtonPress 不会送到 root 监听端；
        # raw 事件（XInput2 XI_RawButtonPress=15 / XI_RawKeyPress=13）对所有客户端可见。
        if etype == 15 and dev == self.master_ptr:
            kind = "button"
        elif etype == 13 and dev == self.master_kb:
            kind = "key"
        if not kind:
            return
        t = ev["t"]
        if t - self.last_t < self.debounce:
            return
        self.last_t = t
        detail = ev.get("detail")
        label = ""
        if kind == "key" and detail is not None:
            label = self.keymap.get(detail, "keycode_%s" % detail)
        x, y = self.last_xy
        if kind == "button":
            # raw 事件不带坐标；按下瞬间查一次指针位置（8 步流程里每轮只有 8 次，开销可忽略）
            got = self._pointer_xy()
            if got[0] is not None:
                x, y = got
        self.q.put({
            "t": t, "kind": kind, "detail": detail, "label": label,
            "x": x, "y": y,
        })

    def _pointer_xy(self):
        try:
            out = run(["xdotool", "getmouselocation", "--shell"], self.env, timeout=2)
            vals = {}
            for line in out.stdout.splitlines():
                if "=" in line:
                    k, v = line.split("=", 1)
                    vals[k.strip()] = v.strip()
            return (float(vals["X"]), float(vals["Y"]))
        except Exception:
            return (None, None)

    def stop(self):
        try:
            if self.proc and self.proc.poll() is None:
                self.proc.kill()
        except Exception:
            pass


# ---------------------------------------------------------------- 计时核心
def first_change_after(samples, t0, threshold):
    """samples: [(t, metric)]，返回第一个 metric>=threshold 且 t>t0 的 t。"""
    for t, metric in samples:
        if t > t0 and metric >= threshold:
            return t
    return None


def median(values):
    vals = [v for v in values if v is not None]
    return statistics.median(vals) if vals else None


def grade(value, green_max, yellow_max):
    if value is None:
        return "未测"
    if value <= green_max:
        return "可接受"
    if value <= yellow_max:
        return "偏慢"
    return "不可用"


def fmt_ms(v):
    return "—" if v is None else "%.1f" % v


# ---------------------------------------------------------------- check
def cmd_check(args):
    problems = []
    print("== rdp-lag-bench check ==")
    print("display=%s  window_name=%r" % (args.display, args.window_name))

    env = env_for(args.display)
    out = run(["xdpyinfo"], env, timeout=8)
    if out.returncode != 0:
        problems.append("display %s 不可用: %s" % (args.display, out.stderr.strip()[:200]))
        print("FAIL display")
    else:
        m = re.search(r"dimensions:\s+(\d+)x(\d+)", out.stdout)
        print("PASS display %s" % (m.group(0) if m else "unknown"))

    wids = find_windows(args.display, args.window_name)
    if not wids:
        problems.append("找不到窗口 %r" % args.window_name)
        print("FAIL window")
    else:
        geo = window_geo(args.display, wids[0])
        print("PASS window id=%s %sx%s+%s+%s" % (
            wids[0], geo.get("WIDTH"), geo.get("HEIGHT"), geo.get("X"), geo.get("Y")))

    ptr, kb = master_ids(args.display)
    if ptr is None or kb is None:
        problems.append("xinput 找不到 master pointer/keyboard")
        print("FAIL master devices")
    else:
        print("PASS master pointer=%d keyboard=%d" % (ptr, kb))

    if not shutil.which("xinput"):
        problems.append("缺 xinput")
        print("FAIL xinput")
    else:
        print("PASS xinput %s" % shutil.which("xinput"))

    # 抓屏速度（5 帧，不注入）
    try:
        t0 = time.perf_counter()
        n = 5
        for _ in range(n):
            grab_frame(args.display, (0, 0, 200, 200), 1)
        per = (time.perf_counter() - t0) / n * 1000.0
        print("PASS grab %.1f ms/帧（全屏抓取后裁剪，Pillow XCB）" % per)
    except Exception as exc:
        problems.append("抓屏失败: %s" % exc)
        print("FAIL grab: %s" % exc)

    # inotify 实例余量（暂存/取消暂存步骤的前置；K-1306 记录 124/128 时暂存失败）
    try:
        inst_max = int(Path("/proc/sys/fs/inotify/max_user_instances").read_text().strip())
        watch_max = int(Path("/proc/sys/fs/inotify/max_user_watches").read_text().strip())
        used_inst = 0
        for fd in Path("/proc").iterdir():
            if not fd.name.isdigit():
                continue
            try:
                for item in (fd / "fd").glob("*"):
                    try:
                        if os.readlink(item) == "anon_inode:inotify":
                            used_inst += 1
                    except OSError:
                        continue
            except OSError:
                continue
        ratio = used_inst / inst_max if inst_max else 0
        print("%s inotify instances used~%d / %d（%.1f%%；watches max=%d）" % (
            "WARN" if ratio > 0.8 else "PASS", used_inst, inst_max, ratio * 100, watch_max))
        if ratio > 0.8:
            problems.append("inotify instances 余量不足，暂存步骤可能失败（K-1306：124/128）")
    except Exception as exc:
        print("WARN inotify 检查跳过: %s" % exc)

    print("RESULT %s" % ("PASS" if not problems else "FAIL"))
    for p in problems:
        print("  - " + p)
    return 0 if not problems else 2


# ---------------------------------------------------------------- record
def cmd_record(args):
    scenario = load_json(args.scenario)
    steps_meta = scenario.get("steps", [])
    expected = args.inputs or scenario.get("expected_inputs", len(steps_meta) or 8)
    out_dir = Path(args.out).resolve()
    (out_dir / "screens").mkdir(parents=True, exist_ok=True)

    region = resolve_region(args) if not args.full_screen else (0, 0) + (screen_size(args.display) or (1920, 1080))
    if args.full_screen:
        region = (0, 0, region[2], region[3])
    wids0 = find_windows(args.display, args.window_name) if args.window_name else []
    app_wid = wids0[0] if wids0 else None
    if args.window_name and not app_wid:
        die("找不到窗口 %r，先确认应用在跑（check 子命令可只读自检）" % args.window_name)
    ptr, kb = master_ids(args.display)
    if ptr is None or kb is None:
        die("xinput 读不到 master 设备")
    keymap = keycode_names(args.display)

    q = queue.Queue()
    reader = TriggerReader(args.display, ptr, kb, keymap, q, args.debounce_ms)
    reader.start()
    time.sleep(0.35)  # 让 xinput 挂上 XI2 选择
    if reader.error:
        die("事件监听启动失败: %s" % reader.error)

    scale = args.scale
    prev = grab_frame(args.display, region, scale)
    area = prev.width * prev.height
    min_px = args.min_changed_px or max(120, int(area * args.min_changed_ratio))
    t_start = time.perf_counter()
    started_at = datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")

    frames_path = out_dir / "frames.csv"
    events_path = out_dir / "events.csv"
    frames_fh = open(frames_path, "w", newline="", encoding="utf-8")
    fw = csv.writer(frames_fh)
    fw.writerow(["t_ms", "changed_px_vs_prev"])

    steps = []
    extra_inputs = 0
    frame_count = 0
    reasons = []
    last_window_check = t_start

    def save(im, name):
        try:
            im.save(out_dir / "screens" / name)
        except Exception:
            pass

    try:
        while True:
            t = time.perf_counter()
            im = grab_frame(args.display, region, scale)
            ch_prev = changed_pixels(prev, im)
            fw.writerow(["%.1f" % ((t - t_start) * 1000.0), ch_prev])
            frame_count += 1

            # 收集新触发
            while True:
                try:
                    tr = q.get_nowait()
                except queue.Empty:
                    break
                if len(steps) >= expected:
                    extra_inputs += 1
                    continue
                st = {
                    "idx": len(steps) + 1,
                    "t0": tr["t"],
                    "t0_ms": (tr["t"] - t_start) * 1000.0,
                    "kind": tr["kind"],
                    "detail": tr["detail"],
                    "label": tr["label"],
                    "x": tr["x"],
                    "y": tr["y"],
                    "baseline": prev.copy(),
                    "react_ms": None,
                    "frames": 0,
                }
                steps.append(st)
                save(prev, "step%02d_before.png" % st["idx"])

            # 评估尚未响应的步
            for st in steps:
                if st["react_ms"] is not None or t <= st["t0"]:
                    continue
                st["frames"] += 1
                if changed_pixels(st["baseline"], im) >= min_px:
                    st["react_ms"] = (t - st["t0"]) * 1000.0
                    save(im, "step%02d_react.png" % st["idx"])

            prev = im

            # 关窗口=关主窗口：窗口消失即收尾（8 步里第 8 步），不靠输入计数兜底
            if (args.stop_on_window_close and args.window_name and app_wid and steps
                    and (t - last_window_check) > 1.0):
                last_window_check = t
                if not find_windows(args.display, args.window_name):
                    reasons.append("应用窗口已关闭，停止记录（第 8 步）")
                    break

            if len(steps) >= expected:
                last = steps[-1]
                waited = (t - last["t0"]) * 1000.0
                if last["react_ms"] is not None and waited > args.post_settle_ms:
                    break
                if waited > args.step_timeout_ms:
                    reasons.append("第 %d 步 %.0f ms 内无可见变化（超时）" % (last["idx"], waited))
                    break
            if (t - t_start) > args.max_seconds:
                reasons.append("达到 --max-seconds=%s 仍未收齐 %d 个输入（实收 %d）" % (
                    args.max_seconds, expected, len(steps)))
                break
            if args.poll_sleep > 0:
                time.sleep(args.poll_sleep)
    finally:
        reader.stop()
        frames_fh.close()

    elapsed = time.perf_counter() - t_start
    with open(events_path, "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["idx", "t0_ms", "kind", "detail", "key", "root_x", "root_y",
                    "react_ms", "frames_to_react"])
        for st in steps:
            w.writerow([
                st["idx"], "%.1f" % st["t0_ms"], st["kind"], st["detail"], st["label"],
                "" if st["x"] is None else "%.1f" % st["x"],
                "" if st["y"] is None else "%.1f" % st["y"],
                "" if st["react_ms"] is None else "%.1f" % st["react_ms"],
                st["frames"],
            ])

    total = sum(st["react_ms"] for st in steps if st["react_ms"] is not None)
    missing = [st["idx"] for st in steps if st["react_ms"] is None]
    if len(steps) < expected:
        reasons.append("只收到 %d/%d 个输入事件" % (len(steps), expected))
    if missing:
        reasons.append("无响应步骤: %s" % missing)

    meta = {
        "tool": "rdp-lag-bench.py",
        "version": "1.1",
        "display": args.display,
        "window_name": args.window_name,
        "app_window_id": app_wid,
        "subjective": args.subjective,
        "region": {"x": region[0], "y": region[1], "w": region[2], "h": region[3]},
        "scale": scale,
        "min_changed_px": min_px,
        "expected_inputs": expected,
        "received_inputs": len(steps),
        "extra_inputs": extra_inputs,
        "frame_count": frame_count,
        "avg_frame_ms": round(elapsed * 1000.0 / max(1, frame_count), 1),
        "started_at": started_at,
        "elapsed_s": round(elapsed, 2),
        "reasons": reasons,
        "steps": steps_meta,
        "reader_error": reader.error,
    }
    with open(out_dir / "meta.json", "w", encoding="utf-8") as fh:
        json.dump(meta, fh, ensure_ascii=False, indent=2)

    print("== record ==")
    print("region=%dx%d+%d+%d scale=%d min_changed_px=%d frames=%d avg=%.1fms" % (
        region[2], region[3], region[0], region[1], scale, min_px,
        frame_count, meta["avg_frame_ms"]))
    print("步骤  t0(ms)     类型        触发            T_react(ms)")
    for st in steps:
        trig = "button1" if st["kind"] == "button" else ("key " + (st["label"] or str(st["detail"])))
        pos = "" if st["x"] is None else " @%.0f,%.0f" % (st["x"], st["y"])
        print("  %2d  %10.1f  %-10s  %-14s  %s" % (
            st["idx"], st["t0_ms"], st["kind"], trig + pos, fmt_ms(st["react_ms"])))
    print("总响应时长(有响应步之和) = %.1f ms" % total)
    if reasons:
        print("WARN: " + "；".join(reasons))
    print("raw: %s" % out_dir)

    if reader.error:
        return 2
    if len(steps) < expected:
        return 3
    if missing:
        return 4
    return 0


# ---------------------------------------------------------------- report
def load_run(path):
    path = Path(path)
    meta = load_json(path / "meta.json")
    rows = []
    with open(path / "events.csv", newline="", encoding="utf-8") as fh:
        for row in csv.DictReader(fh):
            react = row.get("react_ms", "")
            rows.append({
                "idx": int(row["idx"]),
                "kind": row["kind"],
                "key": row.get("key", ""),
                "react_ms": float(react) if react not in ("", None) else None,
            })
    return meta, rows


def cmd_report(args):
    scenario = load_json(args.scenario)
    criteria = load_json(args.criteria)
    steps_meta = scenario["steps"]
    runs = [load_run(p) for p in args.runs]
    n_runs = len(runs)
    if n_runs == 0:
        die("没有输入 run 目录")
    baseline = args.phase == "baseline"

    print("== rdp-lag-bench report ==")
    print("phase=%s  runs=%d  scenario=%s" % (args.phase, n_runs, args.scenario))
    print("测量口径：服务端响应 T_s = 输入到达 X server → 应用窗口首个可见变化；")
    print("           不含 RDP 客户端→服务端输入传输与画面回传（客户端环境不可控）。")
    print("合计口径：每轮 8 步 T_react 之和 → 3 轮取中位数；不是各步中位数相加。")
    subs = [m.get("subjective", "") or "未填" for m, _ in runs]
    print("用户主观（每轮）：%s" % " / ".join(
        "run%d=%s" % (i + 1, s) for i, s in enumerate(subs)))

    max_steps = max(len(rows) for _, rows in runs)
    results = []
    complete = True
    for i in range(1, max_steps + 1):
        name = steps_meta[i - 1]["name"] if i <= len(steps_meta) else "输入#%d" % i
        cls = steps_meta[i - 1].get("class", "ui") if i <= len(steps_meta) else "ui"
        vals = []
        for _, rows in runs:
            react = next((r["react_ms"] for r in rows if r["idx"] == i), None)
            vals.append(react)
        med = median(vals)
        c = criteria["per_step"].get(cls, criteria["per_step"]["ui"])
        g = grade(med, c["green_max_ms"], c["yellow_max_ms"])
        if med is None:
            complete = False
        results.append({"idx": i, "name": name, "class": cls,
                        "values": vals, "median": med, "grade": g})

    totals = []
    for _, rows in runs:
        vals = [r["react_ms"] for r in rows if r["react_ms"] is not None]
        totals.append(sum(vals) if vals else None)
    total_med = median(totals)
    if total_med is None:
        complete = False
    tc = criteria["total"]
    total_grade = grade(total_med, tc["green_max_ms"], tc["yellow_max_ms"])

    # 稳定性：任一步 max > max(spike_factor*median, spike_floor_ms)
    spikes = []
    sc = criteria.get("stability", {})
    for r in results:
        vals = [v for v in r["values"] if v is not None]
        if len(vals) >= 2 and r["median"]:
            mx = max(vals)
            if mx > sc.get("spike_factor", 2.0) * r["median"] and mx > sc.get("spike_floor_ms", 300):
                spikes.append((r["idx"], r["name"], mx, r["median"]))

    print("")
    if baseline:
        print("| 步 | 步骤 | 类 | 3 轮原始 T_react (ms) | 中位数 |")
        print("|---:|---|---|---|---:|")
    else:
        print("| 步 | 步骤 | 类 | 3 轮原始 T_react (ms) | 中位数 | 分档 |")
        print("|---:|---|---|---|---:|---|")
    for r in results:
        raw = " / ".join("—" if v is None else "%.1f" % v for v in r["values"])
        if baseline:
            print("| %d | %s | %s | %s | %s |" % (
                r["idx"], r["name"], r["class"], raw, fmt_ms(r["median"])))
        else:
            print("| %d | %s | %s | %s | %s | %s |" % (
                r["idx"], r["name"], r["class"], raw, fmt_ms(r["median"]), r["grade"]))
    raw_tot = " / ".join("—" if v is None else "%.1f" % v for v in totals)
    if baseline:
        print("| — | **合计（每轮 8 步之和）** | — | %s | %s |" % (raw_tot, fmt_ms(total_med)))
    else:
        print("| — | **合计（每轮 8 步之和）** | — | %s | %s | %s |" % (
            raw_tot, fmt_ms(total_med), total_grade))

    print("")
    if baseline:
        print("RESULT BASELINE（首轮只作基线，不判档；数据完整=%s）" % ("是" if complete else "否"))
        verdict = "基线"
    else:
        verdict = "可接受"
        grades = [r["grade"] for r in results] + [total_grade]
        if "不可用" in grades or any(v is None for v in totals):
            verdict = "不可用"
        elif "偏慢" in grades or len(spikes) > sc.get("max_spike_steps", 1):
            verdict = "偏慢"
        print("RESULT %s（%d 轮中位数；合计 %.1f ms）" % (verdict, n_runs, total_med or -1))
    if spikes:
        print("稳定性尖峰: " + "；".join(
            "%s(max %.0f / median %.0f)" % (s[1], s[2], s[3]) for s in spikes))
    for meta, rows in runs:
        if meta.get("reasons"):
            print("WARN run %s: %s" % (meta["started_at"], "；".join(meta["reasons"])))

    report = {
        "phase": args.phase,
        "verdict": verdict,
        "runs": n_runs,
        "scope": "server-side T_s only; no RDP client input/return path",
        "total_rule": "median of per-run sums (not sum of step medians)",
        "subjective": subs,
        "steps": results,
        "totals": totals,
        "total_median": total_med,
        "total_grade": total_grade,
        "spikes": spikes,
        "criteria_version": criteria.get("version"),
        "scenario": scenario.get("name"),
    }
    if args.out:
        Path(args.out).write_text(
            json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print("report json: %s" % Path(args.out).resolve())
    if baseline:
        return 0 if complete else 1
    return 0 if complete and verdict != "不可用" else 1


# ---------------------------------------------------------------- selftest
def cmd_selftest(args):
    ok = True
    print("== rdp-lag-bench selftest ==")

    # 1) 帧→时间换算：注入已知延迟，采样 25ms，误差不得超过一个采样周期
    latencies = [20, 45, 80, 120, 200, 260, 400, 700]
    period = 25
    for lat in latencies:
        t0 = 1000.0
        samples = [(t0 + k * period, 0) for k in range(0, 40)]
        change_at = t0 + lat
        samples = [(t, 1 if t >= change_at else 0) for t, _ in samples]
        got = first_change_after(samples, t0, 1)
        err = None if got is None else (got - t0) - lat
        good = err is not None and 0 <= err < period
        ok &= good
        print("%s first_change_after lat=%dms -> measured=%s err=%sms" % (
            "PASS" if good else "FAIL", lat,
            "None" if got is None else "%.0f" % (got - t0),
            "None" if err is None else "%.0f" % err))

    # 2) 判档边界
    cases = [
        (100, 100, 300, "可接受"), (100.1, 100, 300, "偏慢"),
        (300, 100, 300, "偏慢"), (300.1, 100, 300, "不可用"),
        (None, 100, 300, "未测"),
    ]
    for val, g, y, want in cases:
        got = grade(val, g, y)
        good = got == want
        ok &= good
        print("%s grade(%r) -> %s (want %s)" % ("PASS" if good else "FAIL", val, got, want))

    # 3) 中位数
    med_cases = [([10, 20, 30], 20), ([10, 20], 15), ([], None)]
    for vals, want in med_cases:
        got = median(vals)
        good = got == want
        ok &= good
        print("%s median(%r) -> %r (want %r)" % ("PASS" if good else "FAIL", vals, got, want))

    print("RESULT %s" % ("PASS" if ok else "FAIL"))
    return 0 if ok else 1


# ---------------------------------------------------------------- CLI
def build_parser():
    p = argparse.ArgumentParser(description="RDP 8 步流程计时器（真实输入）")
    sub = p.add_subparsers(dest="cmd")

    def common(sp):
        sp.add_argument("--display", default=":10")
        sp.add_argument("--window-name", default="Sourcetree")
        sp.add_argument("--margin", type=int, default=0)

    c = sub.add_parser("check", help="只读自检")
    common(c)
    c.set_defaults(func=cmd_check)

    r = sub.add_parser("record", help="记录一轮人工 8 步流程")
    common(r)
    r.add_argument("--scenario", default=str(DEFAULT_SCENARIO))
    r.add_argument("--out", required=True)
    r.add_argument("--inputs", type=int, default=None)
    r.add_argument("--region", default=None, help="x,y,w,h（缺省=窗口+margin）")
    r.add_argument("--scale", type=int, default=2, help="抓屏缩放，默认 2")
    r.add_argument("--min-changed-px", type=int, default=None)
    r.add_argument("--min-changed-ratio", type=float, default=0.0008)
    r.add_argument("--debounce-ms", type=int, default=250)
    r.add_argument("--poll-sleep", type=float, default=0.004)
    r.add_argument("--max-seconds", type=float, default=180)
    r.add_argument("--post-settle-ms", type=float, default=2500)
    r.add_argument("--step-timeout-ms", type=float, default=5000)
    r.add_argument("--full-screen", action="store_true",
                   help="整屏抓取（主窗口最大化流程用）")
    r.add_argument("--stop-on-window-close", dest="stop_on_window_close",
                   action="store_true", default=True)
    r.add_argument("--no-stop-on-window-close", dest="stop_on_window_close",
                   action="store_false")
    r.add_argument("--subjective", default="", help="用户主观：卡 / 不卡（每轮一条）")
    r.set_defaults(func=cmd_record)

    rep = sub.add_parser("report", help="3 轮汇总 + 判档")
    rep.add_argument("--runs", nargs="+", required=True)
    rep.add_argument("--scenario", default=str(DEFAULT_SCENARIO))
    rep.add_argument("--criteria", default=str(DEFAULT_CRITERIA))
    rep.add_argument("--phase", choices=["baseline", "final"], default="baseline",
                     help="baseline=首轮只作基线不判档（默认）；final=判档")
    rep.add_argument("--out", default=None)
    rep.set_defaults(func=cmd_report)

    s = sub.add_parser("selftest", help="离线自检测量数学")
    s.set_defaults(func=cmd_selftest)
    return p


def main():
    args = build_parser().parse_args()
    if not getattr(args, "cmd", None):
        build_parser().print_help()
        return 2
    try:
        return args.func(args)
    except KeyboardInterrupt:
        print("interrupted")
        return 130


if __name__ == "__main__":
    sys.exit(main())
