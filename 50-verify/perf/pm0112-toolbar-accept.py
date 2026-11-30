#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""pm0112-toolbar-accept.py v2 — ④b/PM-0112：弹层打开时工具栏文字残墨（可复跑验收）

主判据（大肥鱼 2026-11-17 定，架构给量化）：
  相对残墨比  r = (255 - min_hover) / (255 - min_base)
    r >= 0.5  ⇒ 清晰（PASS）
    r <  0.2  ⇒ 退化（FAIL）
    0.2 <= r < 0.5 ⇒ 灰区，报大肥鱼裁定（不算 PASS）
  基线 min 必须 < 150，否则「先修环境再测」（退出码 2）。
  AE 只作辅助/定位，**不能当主判据**：工具栏自身 hover 高亮 AE 可达 1913，但文字清楚（min=61）。

其它口径：
  - 测「悬停中」，不测移开后；移开后再测一次恢复。
  - 工具栏条带**现场标定**：默认用清晰基线的垂直投影自动找文字带；也可 --strip-y0/--strip-y1 覆盖。
  - 工程验证可 xdotool 自动 30 周期（--mode auto）；最终一枪用户亲手，判定器只采样（--mode manual）。

用法：
  # 自动跑 N 个周期
  python3 pm0112-toolbar-accept.py --display :10 --pid auto --cycles 10 \
      --hover-xy 270,324 --out <dir>
  # 人工悬停，判定器只采样
  python3 pm0112-toolbar-accept.py --display :10 --pid auto --mode manual \
      --hover-region 240,400,600,430 --manual-s 180 --out <dir>
  # 离线判一对图（只用残墨）
  python3 pm0112-toolbar-accept.py --ae-pair base.png hover.png

退出码：0 PASS / 1 FAIL（含灰区 REVIEW）/ 2 前置不满足（环境/基线不清）。
"""

import argparse
import json
import subprocess
import sys
import time
from pathlib import Path

BASE = Path("/home/links-dev/netTest/GitProj/linux-desktop-perfect/50-verify/perf")
CLEAR_MIN_MAX = 150      # 基线 min 必须低于它
R_CLEAR = 0.5            # r >= 0.5 清晰
R_FADED = 0.2            # r < 0.2 退化


def sh(cmd, timeout=8, env=None):
    try:
        return subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                              text=True, timeout=timeout, env=env)
    except Exception:
        return subprocess.CompletedProcess(cmd, 1, "", "")


def env_for(display):
    import os
    env = os.environ.copy()
    env["DISPLAY"] = display
    xa = os.environ.get("XAUTHORITY") or str(Path.home() / ".Xauthority")
    if Path(xa).exists():
        env["XAUTHORITY"] = xa
    return env


def find_pid(display):
    import os
    for name in sorted(os.listdir("/proc")):
        if not name.isdigit():
            continue
        try:
            cmd = Path("/proc/%s/cmdline" % name).read_bytes().replace(b"\0", b" ").decode("utf-8", "replace")
        except OSError:
            continue
        if "SourceTree.exe" not in cmd:
            continue
        try:
            raw = Path("/proc/%s/environ" % name).read_bytes()
        except OSError:
            continue
        for item in raw.split(b"\0"):
            if item.startswith(b"DISPLAY="):
                d = item.split(b"=", 1)[1].decode("utf-8", "replace")
                if d and d != display:
                    break
                return int(name)
        else:
            return int(name)
    return None


def windows_of(display, pid):
    out = sh(["xdotool", "search", "--onlyvisible", "--pid", str(pid)], env=env_for(display))
    return [int(x) for x in out.stdout.split() if x.strip().isdigit()]


def geo(display, wid):
    out = sh(["xdotool", "getwindowgeometry", "--shell", str(wid)], env=env_for(display))
    d = {}
    for line in out.stdout.splitlines():
        if "=" in line:
            k, v = line.split("=", 1)
            try:
                d[k.strip()] = int(v.strip())
            except ValueError:
                pass
    return d


def find_main(display, pid):
    for wid in windows_of(display, pid):
        n = sh(["xdotool", "getwindowname", str(wid)], env=env_for(display)).stdout
        if "Sourcetree" in n:
            return wid
    w = windows_of(display, pid)
    return w[0] if w else None


def move(display, xy):
    sh(["xdotool", "mousemove", str(xy[0]), str(xy[1])], env=env_for(display))


def pointer(display):
    out = sh(["xdotool", "getmouselocation", "--shell"], env=env_for(display)).stdout
    d = {}
    for line in out.splitlines():
        if "=" in line:
            k, v = line.split("=", 1)
            if k in ("X", "Y"):
                try:
                    d[k] = int(v)
                except ValueError:
                    pass
    return (d.get("X"), d.get("Y"))


def capture(display, g):
    from PIL import ImageGrab
    return ImageGrab.grab(bbox=(g.get("X", 0), g.get("Y", 0),
                                g.get("X", 0) + g.get("WIDTH", 800),
                                g.get("Y", 0) + g.get("HEIGHT", 600)),
                          xdisplay=display).convert("RGB")


def min_gray(img):
    g = img.convert("L")
    return min(g.getdata())


def ae(a, b):
    if a.size != b.size:
        return None
    pa, pb = a.tobytes(), b.tobytes()
    n = 0
    for i in range(0, len(pa), 3):
        if pa[i:i + 3] != pb[i:i + 3]:
            n += 1
    return n


def ratio(min_base, min_cur):
    if min_base >= CLEAR_MIN_MAX:
        return None
    denom = 255 - min_base
    if denom <= 0:
        return None
    return (255 - min_cur) / denom


def classify(r):
    if r is None:
        return "PRECHECK"
    if r >= R_CLEAR:
        return "CLEAR"
    if r < R_FADED:
        return "FADED"
    return "REVIEW"


def find_band(img, top_frac=0.10, bottom_frac=0.45, min_dark=6, min_h=6, max_frac=0.5,
              margin=4):
    """用清晰基线的垂直投影找工具栏文字带（返回窗口内 y0,y1）。

    - 跳过窗口边框列（margin）与整行背景（maxdark 超过宽度一半的行）。
    - 在 top..bottom 之间取**最上面**一段满足高度/密度的暗行 = 工具栏文字。
    """
    g = img.convert("L")
    w, h = g.size
    g = g.crop((margin, 0, max(margin + 1, w - margin), h))
    w2 = g.width
    px = list(g.getdata())
    dark = [0] * h
    for y in range(h):
        row = px[y * w2:(y + 1) * w2]
        dark[y] = sum(1 for v in row if v < 128)
    y_from, y_to = int(h * top_frac), int(h * bottom_frac)
    runs, cur = [], None
    for y in range(y_from, y_to):
        if dark[y] >= min_dark:
            cur = y if cur is None else cur
        else:
            if cur is not None:
                runs.append((cur, y - 1, max(dark[cur:y])))
                cur = None
    if cur is not None:
        runs.append((cur, y_to - 1, max(dark[cur:y_to])))
    runs = [r for r in runs
            if r[1] - r[0] + 1 >= min_h and r[2] <= max_frac * w2]
    if not runs:
        return None
    best = runs[0]
    return (best[0], best[1] + 1)


def find_text_region(img, margin=4):
    """自动找工具栏**文字块** (x0,x1,y0,y1)。

    先按行投影找文字带（跳过整行背景与窗口边框），再在带内按列投影找最宽的一段
    连续暗列（合并 ≤4px 的字缝）——这样不会把图标/分隔线/边框算进残墨。
    """
    band = find_band(img, margin=margin)
    if not band:
        return None
    y0, y1 = band
    g = img.convert("L").crop((margin, y0, max(margin + 1, img.width - margin), y1))
    w, h = g.size
    px = list(g.getdata())
    coldark = [0] * w
    for y in range(h):
        row = px[y * w:(y + 1) * w]
        for x, v in enumerate(row):
            if v < 128:
                coldark[x] += 1
    runs, cur = [], None
    for x in range(w):
        if coldark[x] > 0:
            cur = x if cur is None else cur
        else:
            if cur is not None:
                runs.append([cur, x - 1])
                cur = None
    if cur is not None:
        runs.append([cur, w - 1])
    merged = []
    for r in runs:
        if merged and r[0] - merged[-1][1] <= 4:
            merged[-1][1] = r[1]
        else:
            merged.append(r)
    merged = [m for m in merged if m[1] - m[0] + 1 >= 12]
    if not merged:
        return None
    best = max(merged, key=lambda m: m[1] - m[0])
    return (max(0, best[0] + margin - 2), min(img.width, best[1] + margin + 3), y0, y1)


def proc_env(pid):
    d = {}
    try:
        raw = Path("/proc/%d/environ" % pid).read_bytes()
    except OSError:
        return d
    for item in raw.split(b"\0"):
        if b"=" in item:
            k, v = item.split(b"=", 1)
            d[k.decode("utf-8", "replace")] = v.decode("utf-8", "replace")
    return d


def io_stats(pid):
    d = {}
    try:
        for line in Path("/proc/%d/io" % pid).read_text().splitlines():
            k, v = line.split(":", 1)
            d[k.strip()] = int(v.strip())
    except (OSError, ValueError):
        return None
    return d


def popup_wids(display, pid, main_wid):
    """该 PID 下除主窗口外的小窗口集合（tooltip/菜单）。"""
    return {w for w in windows_of(display, pid) if w != main_wid}


def slot_write(pid):
    """只取 /proc/<pid>/io 的 wchar（写字节数）；syscw 只记录不判定。"""
    d = io_stats(pid)
    if not d:
        return None
    return d.get("wchar", 0)


def census_frames(path):
    """读 census 日志里最后一个 frame= 值（无日志返回 None）。"""
    if not path:
        return None
    try:
        txt = Path(path).read_text(errors="replace")
    except OSError:
        return None
    last = None
    for line in txt.splitlines():
        if "frame=" in line:
            try:
                last = int(line.split("frame=", 1)[1].split()[0])
            except (IndexError, ValueError):
                pass
    return last


def resize_stimulus(display, wid, g, env):
    """窗口 +1px 再改回：强制一次重绘（用于标定单帧 wchar 成本 / 造渲染活动）。"""
    w, h = g.get("WIDTH", 600), g.get("HEIGHT", 500)
    sh(["xdotool", "windowsize", str(wid), str(w + 1), str(h)], env=env)
    time.sleep(0.25)
    sh(["xdotool", "windowsize", str(wid), str(w), str(h)], env=env)
    time.sleep(0.25)


def strip(img, y0, y1, x0, x1):
    x1 = img.width if x1 is None or x1 < 0 else min(x1, img.width)
    return img.crop((x0, max(0, y0), x1, min(y1, img.height)))


def parse_xy(s):
    x, y = s.split(",")
    return (int(x), int(y))


def parse_region(s):
    v = [int(x) for x in s.split(",")]
    return (v[0], v[1], v[2], v[3])


def in_region(pos, region):
    if not pos or pos[0] is None or not region:
        return False
    x, y = pos
    return region[0] <= x <= region[2] and region[1] <= y <= region[3]


def main():
    ap = argparse.ArgumentParser(description="PM-0112 ④b：工具栏残墨验收（主判据 r，AE 辅助）")
    ap.add_argument("--display", default=":10")
    ap.add_argument("--pid", default="auto")
    ap.add_argument("--mode", choices=["auto", "manual"], default="auto")
    ap.add_argument("--cycles", type=int, default=10)
    ap.add_argument("--hover-xy", default=None)
    ap.add_argument("--hover-offset", default=None,
                    help="窗口相对坐标 dx,dy（窗口移动后自动跟随；优先于 --hover-xy）")
    ap.add_argument("--neutral-xy", default=None)
    ap.add_argument("--hover-region", default=None, help="manual 模式：首行区域 x0,y0,x1,y1")
    ap.add_argument("--region-offset", default=None,
                    help="manual 模式的窗口相对区域 x0,y0,x1,y1（优先于 --hover-region）")
    ap.add_argument("--manual-s", type=float, default=180.0)
    ap.add_argument("--sample-s", type=float, default=0.25)
    ap.add_argument("--strip-y0", type=int, default=-1, help="-1 = 自动标定")
    ap.add_argument("--strip-y1", type=int, default=-1)
    ap.add_argument("--strip-x0", type=int, default=0)
    ap.add_argument("--strip-x1", type=int, default=-1)
    ap.add_argument("--wait-s", type=float, default=2.0)
    ap.add_argument("--settle-s", type=float, default=0.6)
    ap.add_argument("--ae-fail", type=int, default=200, help="仅辅助记录，不参与判定")
    ap.add_argument("--min-conclusive", type=int, default=25,
                    help="有渲染证据（/proc/<pid>/io 增量）的周期数下限，不足记 INCONCLUSIVE")
    ap.add_argument("--min-tooltip", type=int, default=25,
                    help="tooltip 窗口出现的周期数下限，不足记 INCONCLUSIVE（工程自检可设 0）")
    ap.add_argument("--frame-bytes", type=int, default=0,
                    help="标定过的单帧 wchar 字节成本；0 = 未标定 ⇒ 渲染证据不可用")
    ap.add_argument("--calibrate", type=int, default=0,
                    help="用 N 次窗口 resize 刺激标定单帧 wchar 成本（取正增量的最小值）")
    ap.add_argument("--census-log", default=None,
                    help="可选：census 日志（[GLYPH_CENSUS] frame=N），用于第二证据")
    ap.add_argument("--out", default=None)
    ap.add_argument("--ae-pair", nargs=2, default=None,
                    help="离线：base.png hover.png，用残墨 r 判定")
    ap.add_argument("--pair-strip", default="auto",
                    help="离线模式裁条带：auto = 用 base 的垂直投影自动找；或 y0,y1 显式指定")
    args = ap.parse_args()

    from datetime import datetime
    out = Path(args.out).resolve() if args.out else (
        BASE / "readings" / ("pm0112-%s" % datetime.now().strftime("%Y%m%d-%H%M%S")))
    out.mkdir(parents=True, exist_ok=True)

    # ---------------- 离线：一对图 ----------------
    if args.ae_pair:
        from PIL import Image
        a = Image.open(args.ae_pair[0]).convert("RGB")
        b = Image.open(args.ae_pair[1]).convert("RGB")
        band = None
        band_src = "none"
        if args.pair_strip and args.pair_strip != "none":
            if args.pair_strip == "auto":
                reg = find_text_region(a)
                if reg:
                    band = (reg[2], reg[3])
                    band_src = "auto-textblock x=%d..%d" % (reg[0], reg[1])
                else:
                    band_src = "auto-failed"
            else:
                y0, y1 = [int(v) for v in args.pair_strip.split(",")]
                band = (y0, y1)
                band_src = "explicit"
        if band and a.height > band[1] and b.height > band[1]:
            x0, x1 = (reg[0], reg[1]) if band_src.startswith("auto-textblock") else (0, -1)
            a = strip(a, band[0], band[1], x0, x1)
            b = strip(b, band[0], band[1], x0, x1)
        mb, mh = min_gray(a), min_gray(b)
        r = ratio(mb, mh)
        cls = classify(r)
        ae_v = ae(a, b)
        print("band=%s(%s) min_base=%d min_hover=%d r=%s class=%s AE=%s size=%s/%s" % (
            band, band_src, mb, mh, None if r is None else round(r, 3), cls, ae_v,
            a.size, b.size))
        print("RESULT " + ("PASS" if cls == "CLEAR" else ("FAIL" if cls == "FADED" else "REVIEW")))
        return 0 if cls == "CLEAR" else 1

    if args.mode == "auto" and not (args.hover_xy or args.hover_offset):
        print("FATAL: auto 模式 --hover-xy 或 --hover-offset 必填")
        return 2
    if args.mode == "manual" and not (args.hover_region or args.region_offset):
        print("FATAL: manual 模式 --hover-region 或 --region-offset 必填")
        return 2

    pid = int(args.pid) if str(args.pid).isdigit() else find_pid(args.display)
    if not pid or not Path("/proc/%d" % pid).exists():
        print("FATAL: 找不到 %s 上的进程" % args.display)
        return 2
    wid = find_main(args.display, pid)
    if not wid:
        print("FATAL: 找不到主窗口")
        return 2
    g = geo(args.display, wid)
    if not g.get("WIDTH"):
        print("FATAL: 主窗口几何取不到")
        return 2

    # 验收实例不得带 diag 开关（大肥鱼 2026-11-17：没洗清之前不许进任何验收跑法）
    p_env = proc_env(pid)
    diag_flags = {k: p_env.get(k) for k in ("WPF_LINUX_UIA_DIAG", "WPF_LINUX_WNDPROC_DIAG",
                                            "WPF_LINUX_CREATE_DIAG", "WPF_LINUX_KEY_DIAG",
                                            "WPF_LINUX_GLYPH_CENSUS", "WPF_LINUX_DRAW_CENSUS")}
    bad_flags = {k: v for k, v in diag_flags.items() if v not in (None, "", "0")}
    if bad_flags:
        print("PRECHECK: 实例带着 diag 开关 %s —— 验收跑法禁止使用，先干净重起" % bad_flags)
        return 2

    hover = parse_xy(args.hover_xy) if args.hover_xy else None
    region = parse_region(args.hover_region) if args.hover_region else None
    # 窗口相对坐标：窗口移动后自动跟随（部署/重启后窗口位置可能变）
    if args.hover_offset:
        dx, dy = parse_xy(args.hover_offset)
        hover = (g.get("X", 0) + dx, g.get("Y", 0) + dy)
    if args.region_offset:
        x0, y0, x1, y1 = parse_region(args.region_offset)
        region = (g.get("X", 0) + x0, g.get("Y", 0) + y0,
                  g.get("X", 0) + x1, g.get("Y", 0) + y1)
    if args.neutral_xy:
        neutral = parse_xy(args.neutral_xy)
    else:
        gd = sh(["xdotool", "getdisplaygeometry"], env=env_for(args.display)).stdout.split()
        neutral = (int(gd[0]) - 5, int(gd[1]) - 5) if len(gd) >= 2 else (5, 5)

    # 条带/文字块：显式给 or 自动标定（清晰基线上做投影）
    if args.strip_y0 >= 0 and args.strip_y1 > args.strip_y0:
        band = (args.strip_y0, args.strip_y1)
        reg_x = (args.strip_x0, args.strip_x1)
        band_src = "explicit"
    else:
        move(args.display, neutral)
        time.sleep(args.settle_s)
        reg = find_text_region(capture(args.display, g))
        if not reg:
            print("FATAL: 自动标定失败，请用 --strip-y0/--strip-y1 指定")
            return 2
        reg_x = (reg[0], reg[1])
        band = (reg[2], reg[3])
        band_src = "auto-textblock"
    # 工具栏中点（强制重绘用）
    tb_xy = (g.get("X", 0) + max(10, g.get("WIDTH", 600) // 2),
             g.get("Y", 0) + int((band[0] + band[1]) / 2))

    def snap():
        return strip(capture(args.display, g), band[0], band[1], reg_x[0], reg_x[1])

    # ---- 单帧 wchar 成本标定（大肥鱼：不许用 Δ>0，先标定一次）----
    frame_bytes = args.frame_bytes
    calib = {"requested": args.calibrate, "deltas": [], "frame_bytes": frame_bytes}
    if frame_bytes <= 0 and args.calibrate > 0:
        env = env_for(args.display)
        for _ in range(args.calibrate):
            w0 = slot_write(pid)
            resize_stimulus(args.display, wid, g, env)
            w1 = slot_write(pid)
            if w0 is not None and w1 is not None:
                # 一次刺激 = 「+1px」+「改回」= 两次整帧重绘 ⇒ 单帧成本按 Δ/2 折算
                calib["deltas"].append((w1 - w0) // 2)
        pos = [d for d in calib["deltas"] if d > 0]
        if pos:
            frame_bytes = min(pos)
        calib["frame_bytes"] = frame_bytes

    def ensure_clear(tries=5):
        last = None
        for _ in range(tries):
            move(args.display, neutral)
            time.sleep(args.settle_s)
            img = snap()
            last = min_gray(img)
            if last < CLEAR_MIN_MAX:
                return True, last, img
            # 强制重绘：指针进工具栏带再回中性点
            move(args.display, tb_xy)
            time.sleep(0.4)
        return False, last, None

    # 首次基线（**任何交互之前**）：架构那台实例没悬停过就是 242，
    # 用一个独立信号记下来，别被 ensure_clear 抹掉。
    move(args.display, neutral)
    time.sleep(args.settle_s)
    init_img = snap()
    initial = {"min": min_gray(init_img)}
    initial["faded"] = initial["min"] >= CLEAR_MIN_MAX

    # ---------------- manual：只采样 ----------------
    if args.mode == "manual":
        okb, mb, base_img = ensure_clear()
        if not okb:
            print("PRECHECK: 基线 min=%s ≥ %d（先修环境再测）" % (mb, CLEAR_MIN_MAX))
            return 2
        base_img.save(out / "baseline-strip.png")
        samples, visits = [], 0
        inside_prev = False
        episodes, cur_ep = [], None
        t0 = time.perf_counter()
        while time.perf_counter() - t0 < args.manual_s:
            pos = pointer(args.display)
            img = snap()
            mh = min_gray(img)
            r = ratio(mb, mh)
            cls = classify(r)
            inside = in_region(pos, region)
            st = io_stats(pid) or {}
            pops = popup_wids(args.display, pid, wid)
            if inside and not inside_prev:
                visits += 1
                cur_ep = {"t": round(time.perf_counter() - t0, 2), "io_start": st,
                          "pop_start": pops, "min": [], "class": []}
            if inside and cur_ep is not None:
                cur_ep["min"].append(mh)
                cur_ep["class"].append(cls)
                cur_ep["io_end"] = st
                cur_ep["pop_end"] = pops
            if not inside and inside_prev and cur_ep is not None:
                episodes.append(cur_ep)
                cur_ep = None
            samples.append({"t": round(time.perf_counter() - t0, 2), "pos": list(pos),
                            "min": mh, "r": None if r is None else round(r, 3),
                            "class": cls, "in_region": inside,
                            "wchar": st.get("wchar")})
            inside_prev = inside
            time.sleep(args.sample_s)
        if cur_ep is not None:
            episodes.append(cur_ep)
        for ep in episodes:
            io0, io1 = ep.get("io_start") or {}, ep.get("io_end") or {}
            ep["d_wchar"] = (io1.get("wchar", 0) - io0.get("wchar", 0)) if io0 and io1 else None
            ep["conclusive"] = bool(frame_bytes > 0 and ep["d_wchar"] is not None
                                    and ep["d_wchar"] >= frame_bytes)
            ep["faded"] = "FADED" in ep["class"]
            ep["grey"] = "REVIEW" in ep["class"]
            ep["tooltip_seen"] = bool(ep["pop_end"] - ep["pop_start"])
            for k in ("io_start", "io_end", "pop_start", "pop_end"):
                ep.pop(k, None)
        faded_n = sum(1 for e in episodes if e["faded"])
        grey_n = sum(1 for e in episodes if e["grey"])
        concl = [e for e in episodes if e["conclusive"]]
        tt = [e for e in episodes if e["tooltip_seen"]]
        if faded_n:
            verdict = "FAIL"
        elif (visits < args.cycles or len(concl) < args.min_conclusive
              or len(tt) < args.min_tooltip or grey_n):
            verdict = "INCONCLUSIVE"
        else:
            verdict = "PASS"
        summary = {"kind": "pm0112-toolbar-accept", "version": 2, "mode": "manual",
                   "display": args.display, "pid": pid, "wid": wid, "geo": g,
                   "band": {"y0": band[0], "y1": band[1], "x0": reg_x[0], "x1": reg_x[1],
                            "source": band_src},
                   "thresholds": {"clear_min_max": CLEAR_MIN_MAX, "r_clear": R_CLEAR,
                                  "r_faded": R_FADED, "min_conclusive": args.min_conclusive,
                                  "min_tooltip": args.min_tooltip, "frame_bytes": frame_bytes},
                   "min_base": mb, "initial_baseline": initial,
                   "region": region, "visits": visits,
                   "episodes": len(episodes), "episodes_conclusive": len(concl),
                   "episodes_tooltip": len(tt), "episodes_faded": faded_n,
                   "episodes_grey": grey_n, "samples": len(samples),
                   "verdict": verdict, "series": samples, "episode_detail": episodes}
        (out / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2),
                                          encoding="utf-8")
        print("manual: visits=%d episodes=%d conclusive=%d tooltip=%d faded=%d grey=%d samples=%d"
              % (visits, len(episodes), len(concl), len(tt), faded_n, grey_n, len(samples)))
        print("RESULT %s  raw=%s" % (verdict, out))
        return 0 if verdict == "PASS" else (3 if verdict == "INCONCLUSIVE" else 1)

    # ---------------- auto：N 个周期 ----------------
    okb, mb, base_img = ensure_clear()
    if not okb:
        print("PRECHECK: 基线 min=%s ≥ %d（先修环境再测）" % (mb, CLEAR_MIN_MAX))
        return 2
    base_img.save(out / "baseline-strip.png")

    cycles = []
    first = True
    for i in range(args.cycles):
        move(args.display, neutral)
        time.sleep(args.settle_s)
        base = snap()
        mb_i = min_gray(base)
        if mb_i >= CLEAR_MIN_MAX:
            okb2, mb_i, base = ensure_clear()
            if not okb2:
                cycles.append({"cycle": i + 1, "fail": ["baseline-not-clear"], "min_base": mb_i})
                continue
        # 悬停窗口内的外部渲染探针（只读 /proc + 可选 census；不用 diag env）
        io0 = io_stats(pid)
        pop0 = popup_wids(args.display, pid, wid)
        cen0 = census_frames(args.census_log)
        move(args.display, hover)
        # 悬停期间轮询 popup：单次快照会漏（实测 10 周期只抓到 1 次）
        seen = set()
        t_h = time.perf_counter()
        while time.perf_counter() - t_h < args.wait_s:
            seen |= popup_wids(args.display, pid, wid)
            time.sleep(0.2)
        hov = snap()
        mh = min_gray(hov)
        io1 = io_stats(pid)
        pop1 = seen
        cen1 = census_frames(args.census_log)
        move(args.display, neutral)
        time.sleep(args.settle_s)
        aft = snap()
        ma = min_gray(aft)
        io2 = io_stats(pid)
        if io1 and io2:
            d_wchar_after = io2.get("wchar", 0) - io1.get("wchar", 0)
        else:
            d_wchar_after = None
        render_after = bool(frame_bytes > 0 and d_wchar_after is not None
                            and d_wchar_after >= frame_bytes)
        r_h, r_a = ratio(mb_i, mh), ratio(mb_i, ma)
        c_h, c_a = classify(r_h), classify(r_a)
        tooltip_seen = len(pop1 - pop0) > 0
        if io0 and io1:
            d_wchar = io1.get("wchar", 0) - io0.get("wchar", 0)
            d_syscw = io1.get("syscw", 0) - io0.get("syscw", 0)
        else:
            d_wchar = d_syscw = None
        census_growth = (cen0 is not None and cen1 is not None and cen1 > cen0)
        # 渲染证据只认：wchar 增量 ≥ 标定单帧成本，或 census 整帧增长。
        # syscw/CPU 只记录，不判定（大肥鱼 2026-11-17 收口）。
        render = bool((frame_bytes > 0 and d_wchar is not None and d_wchar >= frame_bytes)
                      or census_growth)
        conclusive = bool(render)
        bad = []
        if c_h == "FADED":
            bad.append("faded-on-hover")
        if c_a == "FADED":
            bad.append("stuck-faded-after-move")
        if c_h == "REVIEW" or c_a == "REVIEW":
            bad.append("grey-zone-review")
        ae_h, ae_a = ae(base, hov), ae(base, aft)
        # 「不恢复」要可检验：给一次**已证明改变几何**的重绘刺激，再看还淡不淡
        recovery = {"needed": c_a == "FADED", "geo_changed": None,
                    "min_after_stimulus": None, "r_after_stimulus": None,
                    "class_after_stimulus": None}
        if recovery["needed"]:
            g0 = geo(args.display, wid)
            w0, h0 = g0.get("WIDTH"), g0.get("HEIGHT")
            env2 = env_for(args.display)
            sh(["xdotool", "windowsize", str(wid), str(w0 + 100), str(h0 + 60)], env=env2)
            time.sleep(0.8)
            g1 = geo(args.display, wid)
            recovery["geo_changed"] = (g1.get("WIDTH") != w0 or g1.get("HEIGHT") != h0)
            sh(["xdotool", "windowsize", str(wid), str(w0), str(h0)], env=env2)
            time.sleep(0.8)
            rec = strip(capture(args.display, geo(args.display, wid)),
                        band[0], band[1], reg_x[0], reg_x[1])
            mr = min_gray(rec)
            rr = ratio(mb_i, mr)
            recovery.update({"min_after_stimulus": mr,
                             "r_after_stimulus": None if rr is None else round(rr, 3),
                             "class_after_stimulus": classify(rr)})
            if recovery["class_after_stimulus"] == "FADED":
                bad.append("no-recovery-after-stimulus")
        cycles.append({"cycle": i + 1, "min_base": mb_i, "min_hover": mh, "min_after": ma,
                       "r_hover": None if r_h is None else round(r_h, 3),
                       "r_after": None if r_a is None else round(r_a, 3),
                       "class_hover": c_h, "class_after": c_a,
                       "ae_hover": ae_h, "ae_after": ae_a,
                       "tooltip_seen": tooltip_seen, "render_evidence": render,
                       "d_wchar": d_wchar, "d_syscw": d_syscw,
                       "d_wchar_after": d_wchar_after, "render_after": render_after,
                       "any_render": bool(render or render_after),
                       "presents_est": (round(d_wchar / frame_bytes, 2)
                                        if (frame_bytes > 0 and d_wchar is not None) else None),
                       "recovery": recovery,
                       "census_growth": census_growth,
                       "conclusive": conclusive, "fail": bad})
        if first:
            base.save(out / "cycle01-strip-base.png")
            hov.save(out / "cycle01-strip-hover.png")
            aft.save(out / "cycle01-strip-after.png")
            first = False
        print("cycle %02d/%02d min_base=%d min_hover=%d r=%s[%s] min_after=%d r=%s[%s] AEh=%s %s" % (
            i + 1, args.cycles, mb_i, mh, round(r_h, 3) if r_h is not None else None, c_h,
            ma, round(r_a, 3) if r_a is not None else None, c_a, ae_h,
            ("FAIL:" + ",".join(bad)) if bad else "ok"))

    move(args.display, neutral)
    failed = [c for c in cycles if c.get("fail")]
    faded = [c for c in cycles if ("faded-on-hover" in c.get("fail", [])
                                   or "stuck-faded-after-move" in c.get("fail", []))]
    review = [c for c in cycles if "grey-zone-review" in c.get("fail", [])]
    conclusive = [c for c in cycles if c.get("conclusive")]
    tooltip_cycles = [c for c in cycles if c.get("tooltip_seen")]
    # 大肥鱼 2026-11-17：退化 与 不重绘卡死 拆成两个独立信号，避免修好一个掩盖另一个
    norender = [c for c in cycles if not c.get("any_render")]
    norecovery = [c for c in cycles if "no-recovery-after-stimulus" in c.get("fail", [])]
    signals = {
        "faded": len(faded) > 0,
        "faded_cycles": len(faded),
        "startup_faded": initial["faded"],
        "startup_min": initial["min"],
        "no_recovery_after_stimulus": len(norecovery) > 0,
        "no_recovery_cycles": len(norecovery),
        "no_render_evidence_cycles": len(norender),
        "note": ("faded = 工具栏被重绘成近透明（判据 D 的 FAIL 依据）；"
                 "no_recovery_after_stimulus = 移开后仍退化，且给过**几何已变更**的重绘刺激后仍退化"
                 "（PM-0102 家族「不恢复」信号）；空闲不重绘属正常行为，不作为信号"),
    }
    n = len(cycles)
    if faded:
        verdict = "FAIL"
    elif (n < args.cycles or len(conclusive) < args.min_conclusive
          or len(tooltip_cycles) < args.min_tooltip):
        verdict = "INCONCLUSIVE"
    elif review:
        verdict = "INCONCLUSIVE"
    else:
        verdict = "PASS"
    summary = {
        "kind": "pm0112-toolbar-accept", "version": 2, "mode": "auto",
        "display": args.display, "pid": pid, "wid": wid, "geo": g,
        "band": {"y0": band[0], "y1": band[1], "x0": reg_x[0], "x1": reg_x[1],
                 "source": band_src},
        "thresholds": {"clear_min_max": CLEAR_MIN_MAX, "r_clear": R_CLEAR, "r_faded": R_FADED,
                       "wait_s": args.wait_s, "settle_s": args.settle_s,
                       "ae_fail_aux": args.ae_fail,
                       "min_conclusive": args.min_conclusive,
                       "min_tooltip": args.min_tooltip,
                       "frame_bytes": frame_bytes, "calibration": calib},
        "hover_xy": hover, "neutral_xy": neutral, "min_base": mb,
        "initial_baseline": initial,
        "cycles_done": n, "cycles_target": args.cycles,
        "cycles_failed": len(failed), "cycles_faded": len(faded),
        "presents_est_total": round(sum(c.get("presents_est") or 0 for c in cycles), 2),
        "cycles_grey": len(review), "cycles_conclusive": len(conclusive),
        "cycles_tooltip": len(tooltip_cycles),
        "signals": signals,
        "per_cycle": cycles, "verdict": verdict,
    }
    (out / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2),
                                      encoding="utf-8")
    print("band=%s(%s) x=%d..%d min_base=%d frame_bytes=%d d_wchar_deltas=%s" % (
        band, band_src, reg_x[0], reg_x[1], mb, frame_bytes, calib["deltas"]))
    print("cycles=%d/%d conclusive=%d tooltip=%d presents_est=%.2f faded=%d grey=%d" % (
        n, args.cycles, len(conclusive), len(tooltip_cycles),
        summary["presents_est_total"], len(faded), len(review)))
    print("signals: faded=%s(%d 周期) startup_faded=%s(min=%d) no_recovery_after_stimulus=%s(%d 周期) no_render_evidence=%d"
          % (signals["faded"], signals["faded_cycles"], signals["startup_faded"],
             signals["startup_min"], signals["no_recovery_after_stimulus"],
             signals["no_recovery_cycles"], signals["no_render_evidence_cycles"]))
    print("RESULT %s  raw=%s" % (verdict, out))
    return 0 if verdict == "PASS" else (3 if verdict == "INCONCLUSIVE" else 1)


if __name__ == "__main__":
    sys.exit(main())
