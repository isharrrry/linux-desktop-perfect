#!/usr/bin/env python3
"""pm0139-collect.py -- PM-0139 Day1 采样：原始 stderr 日志 -> JSONL（一帧一行）。

规格：50-verify/perf/PM-0139-Day1-probe-spec.md v2 第4节字段表
输入两类行（都在 stderr）：
  [PRESENT] ts_us=.. total_ms=.. s1_draw_ms=.. s2_readback_ms=.. s3_xfer_ms=.. damage=x,y,w,h[;..]
      —— PresentPhaseTimers.cs:66，格式已冻结，不许加字段
  [S1_SPLIT] ts_us=.. a_ms=.. b_ms=.. c_ms=.. fixed_ms=.. [visuals=.. drawcalls=.. view=.. content_state=.. env_hash=.. win_w=.. win_h=..]
      —— 新行，必须在同帧 EndFrame 内紧跟 [PRESENT] 输出，且 ts_us 取同一个值

配对规则（硬）：**配对键 = ts_us 完全相等**，绝不按行序配对。
  同一 ts_us 出现多条同类行 = duplicate，该帧作废，不猜。
  未配对的帧不写 JSONL（避免下游拿半帧算），只计数并在 stderr/--stats 里报。

字段：第4节的 18 个字段原样；扩展字段一律 x_ 前缀，判据不使用
  x_s2_readback_ms / x_s3_xfer_ms —— present 链，不进 S1、不进自洽分母

退出码：0 正常；2 一个配对帧都没有；3 有 malformed 行但仍有配对帧（照出并告警）
用法：
  python3 pm0139-collect.py app.log --out run1.jsonl --view 文件状态 --content-state clean --win 600x518
"""
import argparse
import json
import re
import statistics
import sys

PRESENT_RE = re.compile(
    r"^\[PRESENT\] ts_us=(\d+) total_ms=([0-9.]+) s1_draw_ms=([0-9.]+) "
    r"s2_readback_ms=([0-9.]+) s3_xfer_ms=([0-9.]+) damage=(\S*)\s*$")
SPLIT_RE = re.compile(r"^\[S1_SPLIT\]\s+(\S.*?)\s*$")
REQ_SPLIT = ("ts_us", "a_ms", "b_ms", "c_ms", "fixed_ms")


def parse_damage(s):
    """'x,y,w,h[;x,y,w,h]' -> (面积, 矩形列表)"""
    rects = []
    for part in (s or "").split(";"):
        part = part.strip()
        if not part:
            continue
        f = part.split(",")
        if len(f) != 4:
            raise ValueError("damage 段不是 4 个数: %r" % part)
        rects.append(tuple(int(x) for x in f))
    area = sum(max(0, r[2]) * max(0, r[3]) for r in rects)
    return area, rects


def kv_parse(body):
    out = {}
    for tok in body.split():
        if "=" not in tok:
            raise ValueError("token 不是 k=v: %r" % tok)
        k, v = tok.split("=", 1)
        if k in out:
            raise ValueError("重复键 %r" % k)
        out[k] = v
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("logs", nargs="+")
    ap.add_argument("--out", required=True)
    ap.add_argument("--view", default="")
    ap.add_argument("--content-state", default="")
    ap.add_argument("--env-hash", default="")
    ap.add_argument("--win", default="", help="窗口 WxH（像素），算脏区占比用；S1_SPLIT 带 win_w/win_h 时优先")
    ap.add_argument("--run-id", default="r1")
    ap.add_argument("--stats", default="", help="把统计另存一份（JSON）")
    ap.add_argument("--stim-windows", default="",
                    help="激励窗口文件（stim-pulses.log）：按 phase 给每帧打 x_phase=hover|scroll|quiet")
    args = ap.parse_args()

    win_w = win_h = 0
    if args.win:
        m = re.fullmatch(r"(\d+)x(\d+)", args.win.strip())
        if not m:
            sys.exit("BAD_ARG --win 要 WxH，实际 %r" % args.win)
        win_w, win_h = int(m.group(1)), int(m.group(2))

    # 激励窗口：phase=hover|scroll start_mono_us=… end_mono_us=…（与 ts_us 同一时钟）
    windows = []
    if args.stim_windows:
        try:
            with open(args.stim_windows, encoding="utf-8") as wf:
                for line in wf:
                    f = dict(tok.split("=", 1) for tok in line.split() if "=" in tok)
                    if "phase" in f and "start_mono_us" in f and "end_mono_us" in f:
                        windows.append((int(f["start_mono_us"]), int(f["end_mono_us"]), f["phase"]))
        except OSError as exc:
            sys.exit("WINDOWS_READ_FAIL %s: %r" % (args.stim_windows, exc))
        windows.sort()

    def phase_of(ts):
        for a, b, ph in windows:
            if a <= ts <= b:
                return ph
        return "quiet"

    presents = {}   # ts_us -> [tuple,...]
    splits = {}     # ts_us -> [dict,...]
    st = {"present_lines": 0, "split_lines": 0, "malformed": 0,
          "duplicate": 0, "orphan_present": 0, "orphan_split": 0,
          "view_conflict": 0, "unknown_keys": 0}
    st["stim_windows"] = len(windows)
    mal = []

    for path in args.logs:
        try:
            fh = open(path, "rb")
        except OSError as exc:
            sys.exit("READ_FAIL %s: %r" % (path, exc))
        with fh:
            for ln, raw in enumerate(fh, 1):
                line = raw.decode("utf-8", "replace").rstrip("\r\n")
                if "[PRESENT]" in line:
                    m = PRESENT_RE.match(line)
                    if not m:
                        st["malformed"] += 1
                        mal.append("%s:%d PRESENT_FORMAT" % (path, ln))
                        continue
                    ts = int(m.group(1))
                    try:
                        area, rects = parse_damage(m.group(6))
                    except ValueError:
                        st["malformed"] += 1
                        mal.append("%s:%d DAMAGE_FORMAT" % (path, ln))
                        continue
                    st["present_lines"] += 1
                    presents.setdefault(ts, []).append(
                        {"ts": ts, "total": float(m.group(2)), "s1": float(m.group(3)),
                         "s2": float(m.group(4)), "s3": float(m.group(5)),
                         "dmg_area": area, "rects": rects})
                elif "[S1_SPLIT]" in line:
                    m = SPLIT_RE.match(line)
                    if not m:
                        st["malformed"] += 1
                        mal.append("%s:%d SPLIT_FORMAT" % (path, ln))
                        continue
                    try:
                        kv = kv_parse(m.group(1))
                    except ValueError:
                        st["malformed"] += 1
                        mal.append("%s:%d SPLIT_KV" % (path, ln))
                        continue
                    miss = [k for k in REQ_SPLIT if k not in kv]
                    if miss:
                        st["malformed"] += 1
                        mal.append("%s:%d SPLIT_MISSING:%s" % (path, ln, ",".join(miss)))
                        continue
                    try:
                        rec = {"ts": int(kv["ts_us"]),
                               "a": float(kv["a_ms"]), "b": float(kv["b_ms"]),
                               "c": float(kv["c_ms"]), "fix": float(kv["fixed_ms"]),
                               "visuals": int(kv["visuals"]) if "visuals" in kv else None,
                               "drawcalls": int(kv["drawcalls"]) if "drawcalls" in kv else None,
                               "view": kv.get("view", ""), "cs": kv.get("content_state", ""),
                               "env": kv.get("env_hash", ""),
                               "win_w": int(kv["win_w"]) if "win_w" in kv else 0,
                               "win_h": int(kv["win_h"]) if "win_h" in kv else 0}
                    except ValueError:
                        st["malformed"] += 1
                        mal.append("%s:%d SPLIT_VALUE" % (path, ln))
                        continue
                    known = set(REQ_SPLIT) | {"visuals", "drawcalls", "view",
                                              "content_state", "env_hash", "win_w", "win_h"}
                    st["unknown_keys"] += len(set(kv) - known)
                    st["split_lines"] += 1
                    splits.setdefault(rec["ts"], []).append(rec)
                else:
                    if line.lstrip().startswith("["):
                        continue  # 其它 [TAG] 行（[ATSPI]/[PRESENT3]/...）不算坏行

    frames = []
    fi = 0
    for ts in sorted(presents):
        ps, ss = presents[ts], splits.get(ts, [])
        if len(ps) > 1 or len(ss) > 1:
            st["duplicate"] += 1
            continue
        if len(ss) == 0:
            st["orphan_present"] += 1
            continue
        p, s = ps[0], ss[0]
        view = s["view"] or args.view
        cs = s["cs"] or args.content_state
        if s["view"] and args.view and s["view"] != args.view:
            st["view_conflict"] += 1
        if s["cs"] and args.content_state and s["cs"] != args.content_state:
            st["view_conflict"] += 1
        w = s["win_w"] or win_w
        h = s["win_h"] or win_h
        full = bool(w and h and p["dmg_area"] >= w * h)
        s1sum = s["a"] + s["b"] + s["c"] + s["fix"]
        delta = ((s1sum - p["s1"]) / p["s1"] * 100.0) if p["s1"] else 0.0
        fi += 1
        frames.append({
            "ts": ts, "run_id": args.run_id, "frame_id": fi,
            "mode": "tree" if full else "damage",
            "view": view, "content_state": cs,
            "s1_draw_ms": p["s1"], "a_ms": s["a"], "b_ms": s["b"],
            "c_ms": s["c"], "fixed_ms": s["fix"],
            "self_check_delta_pct": round(delta, 3),
            "visuals": s["visuals"], "drawcalls": s["drawcalls"],
            "dirty_area_px": p["dmg_area"], "win_w": w, "win_h": h,
            "env_hash": s["env"] or args.env_hash,
            "x_s2_readback_ms": p["s2"], "x_s3_xfer_ms": p["s3"],
            "x_phase": phase_of(ts),
        })
    st["orphan_split"] = sum(1 for ts in splits if ts not in presents)
    st["paired"] = len(frames)

    with open(args.out, "w", encoding="utf-8", newline="\n") as fh:
        for fr in frames:
            fh.write(json.dumps(fr, ensure_ascii=False, sort_keys=True) + "\n")

    if mal:
        for line in mal[:10]:
            sys.stderr.write("MALFORMED %s\n" % line)
        if len(mal) > 10:
            sys.stderr.write("MALFORMED ... 共 %d 条（只列前 10）\n" % len(mal))
    st["malformed_samples"] = mal[:50]
    line = ("COLLECT present=%d split=%d paired=%d orphan_present=%d orphan_split=%d "
            "duplicate=%d malformed=%d view_conflict=%d unknown_keys=%d out=%s"
            % (st["present_lines"], st["split_lines"], st["paired"], st["orphan_present"],
               st["orphan_split"], st["duplicate"], st["malformed"], st["view_conflict"],
               st["unknown_keys"], args.out))
    sys.stderr.write(line + "\n")
    print(line)
    if args.stats:
        with open(args.stats, "w", encoding="utf-8", newline="\n") as fh:
            json.dump(st, fh, ensure_ascii=False, indent=1, sort_keys=True)
            fh.write("\n")
    if st["paired"] == 0:
        return 2
    return 3 if st["malformed"] else 0


if __name__ == "__main__":
    sys.exit(main())