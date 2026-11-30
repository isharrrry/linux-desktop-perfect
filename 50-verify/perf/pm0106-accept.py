#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""pm0106-accept.py v4（重写版）— PM-0106 挂死/abort + PM-0111 abort 复验

判据（大肥鱼 2026-11-17 定）：
  1) `:10` 连续 N 个悬停周期不挂死、不 abort：
     process-died / main-window-gone / popup-stuck / GC delegate /
     application is terminating / "Operation is not valid..." 全 0
  2) tooltip 真的弹出：每个周期出现 override-redirect 小窗、出现→消失；
     合格周期数 >= --min-cycles
  3) UI 线程连续阻塞 <2s：watchdog 直测（WPF_LINUX_WATCHDOG_MS<=2000，
     基线之后新增 [WATCHDOG] stall= 行必须 0）；XSYNC dt 仅作辅助
  4) 不出现 fail-fast 关键字；非法行为（0x80131535）只告警，与 fatal 同现才红
  5) 单副本（/proc/pid/maps 里 libwpfwin32 不同 inode 数=1）
  6) 版本闸门 --expect-shim-sha

用法：
  python3 pm0106-accept.py --display :10 --pid auto --cycles 30 --min-cycles 25 \
      --mode manual --app-log /tmp/pm0106-:10.log --diag-log /tmp/pm0106-:10.log \
      --expect-shim-sha <sha> --out <dir>

退出码：0 PASS / 1 FAIL / 2 前置不满足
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

BASE = Path("/home/links-dev/netTest/GitProj/linux-desktop-perfect/50-verify/perf")

RE_ENTRY = re.compile(r"\[XSYNC\]\s*entry\b")
RE_TERM = re.compile(r"\[XSYNC\]\s*(exit|cache hit)\b")
RE_CACHE_HIT = re.compile(r"\[XSYNC\]\s*cache hit\b")
RE_DT = re.compile(r"\bdt=(\d+(?:\.\d+)?)\s*ms")
RE_D_ATTRS = re.compile(r"\bd_attrs=(\d+(?:\.\d+)?)")
RE_D_SYNC = re.compile(r"\bd_sync=(\d+(?:\.\d+)?)")
RE_TSYNC = re.compile(r"\btsync=(\d+(?:\.\d+)?)")
RE_AGE = re.compile(r"\bage=(\d+(?:\.\d+)?)\s*ms")
RE_WATCHDOG = re.compile(r"\[WATCHDOG\].*?(?:stall|blocked|ms)[=:\s]+(\d+(?:\.\d+)?)\s*ms")
RE_WATCHDOG_ANY = re.compile(r"\[WATCHDOG\]")

# 致命关键字（出现即 FAIL）
FAILFAST_KEYWORDS = [
    "a callback was made on a garbage collected delegate",
    "application is terminating",
    "unhandled exception",
    "operation is not valid due to the current state",
    "hwndsubclass.subclasswndproc",
    "0x80131535",
    "0xffffffff80131535",
    "synchronizationlockexception",
    "write lock is being released without being held",
    "read lock is being released without being held",
    "sigabrt",
    "core dumped",
    "renderTransform.ScaleX".lower(),
    "keynotfoundexception",
]

# 只告警不判红
WARN_KEYWORDS = ["invalidoperationexception"]

# 空句柄被影子表写入（观察项，不判 FAIL）
RE_NULL_HWND = re.compile(
    r"\[(?:SETWNDLONG-SHADOW|WNDPROC-SET)\][^\n]*?hwnd=(?:\(nil\)|0x0)(?![0-9a-fA-F])")

DIAG_FORBIDDEN = ["WPF_LINUX_UIA_DIAG", "WPF_LINUX_WNDPROC_DIAG", "WPF_LINUX_GLYPH_CENSUS",
                  "WPF_LINUX_DRAW_CENSUS", "WPF_LINUX_CREATE_DIAG", "WPF_LINUX_KEY_DIAG"]


def sh(cmd, timeout=8, env=None):
    try:
        return subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                              text=True, timeout=timeout, env=env)
    except Exception:
        return subprocess.CompletedProcess(cmd, 1, "", "")


def env_for(display):
    env = os.environ.copy()
    env["DISPLAY"] = display
    xa = os.environ.get("XAUTHORITY") or str(Path.home() / ".Xauthority")
    if Path(xa).exists():
        env["XAUTHORITY"] = xa
    return env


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


def shim_maps(pid):
    try:
        text = Path("/proc/%d/maps" % pid).read_text(errors="replace")
    except OSError:
        return {"segments": 0, "copies": 0, "inodes": {}, "shas": {}}
    m = parse_maps_text(text)
    shas = {}
    for paths in m["inodes"].values():
        for p in paths:
            shas[p] = sha256_of(p)
    m["shas"] = shas
    return m


def parse_maps_text(text):
    segs, inodes = 0, {}
    for line in (text or "").splitlines():
        if "libwpfwin32" not in line:
            continue
        segs += 1
        parts = line.split()
        if len(parts) < 6:
            continue
        ino, path = parts[4], parts[5]
        if path.endswith(" (deleted)"):
            path = path[: -len(" (deleted)")]
        inodes.setdefault(ino, set()).add(path)
    return {"segments": segs, "copies": len(inodes),
            "inodes": {k: sorted(v) for k, v in inodes.items()}}


def sha256_of(path):
    try:
        h = hashlib.sha256()
        with open(path, "rb") as f:
            for chunk in iter(lambda: f.read(1 << 20), b""):
                h.update(chunk)
        return h.hexdigest()
    except OSError:
        return None


def find_pid(display):
    for name in sorted(os.listdir("/proc")):
        if not name.isdigit():
            continue
        try:
            cmd = Path("/proc/%s/cmdline" % name).read_bytes().replace(b"\0", b" ").decode("utf-8", "replace")
        except OSError:
            continue
        if "SourceTree.exe" not in cmd:
            continue
        env = proc_env(int(name))
        if display and env.get("DISPLAY") and env["DISPLAY"] != display:
            continue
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


def grab(display, wid, out_png):
    from PIL import ImageGrab
    g = geo(display, wid)
    im = ImageGrab.grab(bbox=(g.get("X", 0), g.get("Y", 0),
                              g.get("X", 0) + g.get("WIDTH", 800),
                              g.get("Y", 0) + g.get("HEIGHT", 600)),
                        xdisplay=display).convert("RGB")
    out_png.parent.mkdir(parents=True, exist_ok=True)
    im.save(out_png)
    top = im.crop((0, 0, im.width, min(180, im.height)))
    top.resize((top.width * 2, top.height * 2)).save(out_png.with_name(out_png.stem + "-top-2x.png"))
    return str(out_png)


def xwininfo_override(display, wid):
    out = sh(["xwininfo", "-id", str(wid)], env=env_for(display)).stdout
    for line in out.splitlines():
        if "Override Redirect" in line:
            return line.split(":", 1)[-1].strip().lower() == "yes"
    return None


def pointer_pos(display):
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
    return d


def file_size(p):
    if not p:
        return 0
    try:
        return os.path.getsize(p)
    except OSError:
        return 0


def file_lines(p):
    if not p:
        return 0
    try:
        with open(p, "rb") as f:
            return f.read().count(b"\n")
    except OSError:
        return 0


def read_from(path, offset):
    if not path:
        return None, False, 0
    try:
        size = os.path.getsize(path)
    except OSError:
        return None, False, 0
    try:
        with open(path, "rb") as f:
            reset = size < offset
            f.seek(0 if reset else offset)
            data = f.read()
    except OSError:
        return None, False, 0
    return data.decode("utf-8", "replace"), reset, size


def parse_diag_text(text):
    r = {"xsync_lines": 0, "calls": 0, "cache_hits": 0, "real_probes": 0,
         "durations_ms": [], "max_ms": 0.0, "orphan_terminal": 0,
         "reentrant_entry": 0, "open_at_end": 0, "watchdog_lines": 0,
         "watchdog_ms": [], "watchdog_max_ms": 0.0, "cache_hit_ages_ms": []}
    pending = False
    for line in (text or "").splitlines():
        if RE_WATCHDOG_ANY.search(line):
            r["watchdog_lines"] += 1
            m = RE_WATCHDOG.search(line)
            if m:
                r["watchdog_ms"].append(float(m.group(1)))
        if not (RE_ENTRY.search(line) or RE_TERM.search(line) or "[XSYNC]" in line):
            continue
        r["xsync_lines"] += 1
        if RE_ENTRY.search(line):
            if pending:
                r["reentrant_entry"] += 1
            pending = True
        elif RE_TERM.search(line):
            r["calls"] += 1
            is_cache = bool(RE_CACHE_HIT.search(line))
            if is_cache:
                r["cache_hits"] += 1
                pending = False
                m_age = RE_AGE.search(line)
                if m_age:
                    r["cache_hit_ages_ms"].append(round(float(m_age.group(1)), 1))
            else:
                r["real_probes"] += 1
                if not pending:
                    r["orphan_terminal"] += 1
                else:
                    pending = False
            dur = None
            m = RE_DT.search(line)
            if m:
                dur = float(m.group(1))
            else:
                a, s, t = RE_D_ATTRS.search(line), RE_D_SYNC.search(line), RE_TSYNC.search(line)
                if a and s:
                    dur = float(a.group(1)) + float(s.group(1))
                elif t:
                    dur = float(t.group(1))
            if dur is not None:
                r["durations_ms"].append(round(dur, 1))
                r["max_ms"] = max(r["max_ms"], dur)
    if pending:
        r["open_at_end"] = 1
    if r["watchdog_ms"]:
        r["watchdog_max_ms"] = max(r["watchdog_ms"])
    r["diag_unmatched"] = r["orphan_terminal"] + r["reentrant_entry"]
    return r


def scan_keywords(text):
    low = (text or "").lower()
    return {kw: low.count(kw) for kw in FAILFAST_KEYWORDS if low.count(kw)}


def scan_warnings(text):
    low = (text or "").lower()
    return {kw: low.count(kw) for kw in WARN_KEYWORDS if low.count(kw)}


def scan_null_hwnd(text):
    return len(RE_NULL_HWND.findall(text or ""))


def judge_block(diag, watchdog_ok, limit_ms):
    if not watchdog_ok:
        return False
    if diag["watchdog_lines"] != 0:
        return False
    if diag["diag_unmatched"] != 0:
        return False
    if diag["max_ms"] and diag["max_ms"] >= limit_ms:
        return False
    return True


def main():
    ap = argparse.ArgumentParser(description="PM-0106/PM-0111 挂死与 abort 复验")
    ap.add_argument("--display", default=":10")
    ap.add_argument("--pid", default="auto")
    ap.add_argument("--cycles", type=int, default=30)
    ap.add_argument("--min-cycles", type=int, default=25)
    ap.add_argument("--max-pointer-dist", type=int, default=200)
    ap.add_argument("--mode", choices=["manual", "auto"], default="manual")
    ap.add_argument("--hover-cmd", default=None)
    ap.add_argument("--cycle-gap", type=float, default=1.5)
    ap.add_argument("--popup-min-w", type=int, default=20)
    ap.add_argument("--popup-max-w", type=int, default=400)
    ap.add_argument("--popup-min-h", type=int, default=20)
    ap.add_argument("--popup-max-h", type=int, default=400)
    ap.add_argument("--stuck-s", type=float, default=5.0)
    ap.add_argument("--overall-timeout", type=float, default=600.0)
    ap.add_argument("--block-limit-ms", type=float, default=2000.0)
    ap.add_argument("--diag-log", default=None)
    ap.add_argument("--app-log", default=None)
    ap.add_argument("--expect-shim-sha", default=None)
    ap.add_argument("--out", default=None)
    args = ap.parse_args()

    out = Path(args.out).resolve() if args.out else (
        BASE / "readings" / ("pm0106-%s" % datetime.now().strftime("%Y%m%d-%H%M%S")))
    out.mkdir(parents=True, exist_ok=True)

    pid = int(args.pid) if str(args.pid).isdigit() else find_pid(args.display)
    if not pid or not Path("/proc/%d" % pid).exists():
        print("FATAL: 找不到 %s 上的 SourceTree" % args.display)
        return 2
    main_wid = find_main(args.display, pid)
    if not main_wid:
        print("FATAL: 找不到主窗口")
        return 2

    env = proc_env(pid)
    force_reprobe = bool(env.get("WPF_LINUX_FORCE_REPROBE"))
    startup_hooks = env.get("DOTNET_STARTUP_HOOKS") or None
    diag_forbidden = {k: env.get(k) for k in DIAG_FORBIDDEN
                      if env.get(k) not in (None, "", "0")}
    wd_raw = env.get("WPF_LINUX_WATCHDOG_MS")
    wd_env = None
    if wd_raw:
        try:
            wd_env = int(float(wd_raw))
        except ValueError:
            wd_env = None
    watchdog_ok = wd_env is not None and wd_env <= int(args.block_limit_ms)
    shim = shim_maps(pid)
    shim_shas = sorted({v for v in shim["shas"].values() if v})
    shim_sha = shim_shas[0] if shim_shas else None
    copies_ok = shim["copies"] == 1
    build_ok = None
    if args.expect_shim_sha:
        build_ok = args.expect_shim_sha.lower() in [s.lower() for s in shim_shas]

    diag_off = file_size(args.diag_log)
    diag_lines0 = file_lines(args.diag_log)
    app_off = file_size(args.app_log)
    app_lines0 = file_lines(args.app_log)

    start_shot = grab(args.display, main_wid, out / "start-full.png")

    t0 = time.perf_counter()
    cycles, open_popups = [], {}
    tooltip_png = None
    stuck = None
    main_miss = 0
    last_action = t0
    while True:
        if time.perf_counter() - t0 > args.overall_timeout:
            break
        if not Path("/proc/%d" % pid).exists():
            stuck = {"reason": "process-died"}
            break
        cur = set(windows_of(args.display, pid))
        if main_wid not in cur:
            nm = find_main(args.display, pid)
            if nm and nm in cur:
                main_wid = nm
                main_miss = 0
            else:
                main_miss += 1
                if main_miss >= 10:
                    stuck = {"reason": "main-window-gone", "misses": main_miss}
                    break
                time.sleep(0.1)
                continue
        else:
            main_miss = 0
        now = time.perf_counter()
        for wid in cur - set(open_popups) - {main_wid}:
            g = geo(args.display, wid)
            w, h = g.get("WIDTH", 0), g.get("HEIGHT", 0)
            if (args.popup_min_w <= w <= args.popup_max_w
                    and args.popup_min_h <= h <= args.popup_max_h):
                orr = xwininfo_override(args.display, wid)
                pos = pointer_pos(args.display)
                dist = None
                if pos:
                    dist = max(abs(g.get("X", 0) - pos.get("X", 0)),
                               abs(g.get("Y", 0) - pos.get("Y", 0)))
                open_popups[wid] = (now, w, h, orr, dist)
                if tooltip_png is None:
                    try:
                        tooltip_png = grab(args.display, wid, out / "tooltip-first.png")
                    except Exception:
                        tooltip_png = None
        for wid in list(open_popups):
            if wid not in cur:
                appear, w, h, orr, dist = open_popups.pop(wid)
                cycles.append({"appear": round(appear - t0, 3), "gone": round(now - t0, 3),
                               "dur_ms": round((now - appear) * 1000.0, 1),
                               "w": w, "h": h, "override": orr, "dist_px": dist})
        for wid, (appear, w, h, orr, dist) in open_popups.items():
            if now - appear > args.stuck_s:
                stuck = {"reason": "popup-stuck", "wid": wid, "size": [w, h],
                         "dur_s": round(now - appear, 1)}
                break
        if stuck:
            break
        if args.mode == "auto" and args.hover_cmd and len(cycles) < args.cycles:
            if now - last_action > args.cycle_gap:
                subprocess.run(args.hover_cmd, shell=True, env=env_for(args.display),
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                last_action = now
        if len(cycles) >= args.cycles:
            break
        time.sleep(0.1)

    end_shot = grab(args.display, main_wid, out / "end-full.png")

    diag_text, diag_reset, _ = read_from(args.diag_log, diag_off)
    app_text, app_reset, _ = read_from(args.app_log, app_off)
    diag = parse_diag_text(diag_text)
    kw_hits = scan_keywords(app_text)
    warn_hits = scan_warnings(app_text)
    null_hwnd = scan_null_hwnd(app_text)
    alive = Path("/proc/%d" % pid).exists() and find_main(args.display, pid) is not None

    block_ok = None
    if diag_text is not None:
        block_ok = judge_block(diag, watchdog_ok, args.block_limit_ms)

    or_cycles = [c for c in cycles if c.get("override") is True
                 and c.get("dist_px") is not None and c["dist_px"] <= args.max_pointer_dist]
    tooltip_ok = len(or_cycles) >= args.min_cycles
    cycle_max = max([c["dur_ms"] for c in cycles], default=0.0)
    slow_cycle = bool(cycles) and cycle_max > args.block_limit_ms

    ok = (tooltip_ok and alive and stuck is None and block_ok is True
          and not kw_hits and build_ok is not False and copies_ok
          and not force_reprobe and not startup_hooks and not diag_forbidden)
    verdict = "PASS"
    if not ok:
        verdict = "NEED-DIAG" if (block_ok is None and tooltip_ok and alive
                                  and stuck is None and not kw_hits) else "FAIL"

    summary = {
        "kind": "pm0106-accept", "version": 4,
        "pid": pid, "display": args.display, "mode": args.mode,
        "instance": {
            "shim_shas": shim_shas, "shim_sha256": shim_sha,
            "shim_maps": {"segments": shim["segments"], "copies": shim["copies"],
                          "inodes": shim["inodes"], "copies_ok": copies_ok},
            "expect_shim_sha256": args.expect_shim_sha, "build_ok": build_ok,
            "config": {"force_reprobe": force_reprobe, "startup_hooks": startup_hooks,
                       "diag_forbidden": sorted(diag_forbidden),
                       "watchdog_env_ms": wd_env, "watchdog_env_ok": watchdog_ok,
                       "ok": (not force_reprobe and not startup_hooks and not diag_forbidden)},
            "env": {k: env.get(k) for k in (
                "DISPLAY", "WPF_LINUX_XSYNC_DIAG", "WPF_LINUX_FORCE_REPROBE",
                "WPF_LINUX_ATSPI", "DOTNET_STARTUP_HOOKS", "WPF_LINUX_WIN32_SHIM",
                "WPF_LINUX_WATCHDOG_MS", "WPF_LINUX_SKIP_EMPTY_COMMIT",
                "WPF_LINUX_SKIP_EMPTY_EVERY")},
        },
        "cycles_target": args.cycles, "cycles_done": len(cycles),
        "min_cycles_required": args.min_cycles,
        "cycles_qualified": len(or_cycles),
        "cycle_durations_ms": [c["dur_ms"] for c in cycles],
        "cycle_popup_sizes": sorted({"%dx%d" % (c["w"], c["h"]) for c in cycles}),
        "cycle_max_ms": round(cycle_max, 1), "slow_cycle_warning": slow_cycle,
        "tooltip": {"first_png": tooltip_png, "unique_wids": len(cycles),
                    "override_redirect_cycles": sum(1 for c in cycles if c.get("override") is True),
                    "evidence_ok": tooltip_ok},
        "stuck": stuck, "alive_at_end": alive,
        "baseline": {"diag_bytes": diag_off, "diag_lines": diag_lines0,
                     "app_bytes": app_off, "app_lines": app_lines0},
        "diag": {"log": args.diag_log, "rotated": diag_reset,
                 "xsync_lines": diag["xsync_lines"], "real_probes": diag["real_probes"],
                 "cache_hits": diag["cache_hits"], "max_ms": round(diag["max_ms"], 1),
                 "unmatched": diag["diag_unmatched"], "open_at_end": diag["open_at_end"],
                 "watchdog_lines": diag["watchdog_lines"],
                 "watchdog_max_ms": round(diag["watchdog_max_ms"], 1),
                 "block_limit_ms": args.block_limit_ms, "block_lt_limit": block_ok},
        "app_log": {"log": args.app_log, "rotated": app_reset,
                    "keyword_hits": kw_hits, "warning_hits": warn_hits,
                    "null_hwnd_shadow": null_hwnd},
        "shots": {"start": start_shot, "end": end_shot},
        "verdict": verdict,
        "note": ("block_lt_limit（大肥鱼 2026-11-17）：:10 不带 XSYNC_DIAG，"
                 "以 WPF_LINUX_WATCHDOG_MS<=2000 且基线后 [WATCHDOG] 行=0 为直测判据；"
                 "XSYNC dt 仅在日志里有探针行时作辅助。无日志文件时该项未观测，不能判 PASS。"),
    }
    (out / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2),
                                      encoding="utf-8")

    lines = [
        "# PM-0106 挂死复验（v4）", "",
        "- pid=%s display=%s mode=%s shim=%s" % (pid, args.display, args.mode, (shim_sha or "?")[:12]),
        "- 修复版核对：expect=%s ⇒ %s" % (args.expect_shim_sha, build_ok),
        "- shim 副本数：%d（必须=1）segments=%d inodes=%s" % (
            shim["copies"], shim["segments"], list(shim["inodes"])),
        "- 配置核对：FORCE_REPROBE=%s STARTUP_HOOKS=%s diag禁止项=%s ⇒ %s" % (
            force_reprobe, startup_hooks, sorted(diag_forbidden),
            "ok" if (not force_reprobe and not startup_hooks and not diag_forbidden) else "不合格"),
        "- tooltip 周期：合格 %d/%d（目标 ≥%d）；尺寸=%s" % (
            len(or_cycles), len(cycles), args.min_cycles, summary["cycle_popup_sizes"]),
        "- 卡死/异常：%s；结束存活：%s" % (stuck or "无", alive),
        "- 周期最长：%sms" % round(cycle_max, 1),
        "- watchdog：env=%sms ok=%s lines=%d（只算基线之后）" % (
            wd_env, watchdog_ok, diag["watchdog_lines"]),
        "- 关键字：%s；告警(不判红)：%s；空句柄影子表写入：%d" % (
            kw_hits or "0", warn_hits or "0", null_hwnd),
        "- 截图：`%s`、`%s`" % (start_shot, end_shot),
        "", "**RESULT %s**" % verdict,
    ]
    (out / "summary.md").write_text("\n".join(lines) + "\n", encoding="utf-8")

    print("== pm0106-accept v4 ==")
    print("pid=%s shim=%s build_ok=%s copies=%d" % (pid, (shim_sha or "?")[:16], build_ok, shim["copies"]))
    print("cycles=%d/%d qualified=%d stuck=%s alive=%s" % (
        len(cycles), args.cycles, len(or_cycles), stuck, alive))
    print("diag real_probes=%d cache_hits=%d max_ms=%s unmatched=%d watchdog=%d" % (
        diag["real_probes"], diag["cache_hits"],
        round(diag["max_ms"], 1) if diag_text is not None else "—",
        diag["diag_unmatched"], diag["watchdog_lines"]))
    print("watchdog_env=%sms ok=%s" % (wd_env, watchdog_ok))
    print("app_keywords=%s warn=%s" % (kw_hits or "0", warn_hits or "0"))
    print("RESULT %s" % verdict)
    print("raw: %s" % out)
    return 0 if verdict == "PASS" else 1


if __name__ == "__main__":
    sys.exit(main())
