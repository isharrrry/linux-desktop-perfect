#!/usr/bin/env python3
"""pm0139-report.py -- PM-0139 Day1 批报 + 自洽校验（规格 v2 第3/5/6节）。

输入：pm0139-collect.py 产出的 JSONL（一帧一行）
做四件事，任何一件不成立都按规格作废该批，不拿“看起来正常”的数字交差：
  1) 自洽校验（硬门）：同帧 A+B+C+fixed vs 同帧 s1_draw，|偏差|<=5%；超了该批作废
  2) 划批：同 run+view+content_state+env_hash+几何+mode；预热 10 帧丢弃；>=60 帧
  3) 分布：每段 p50/p95 绝对毫秒 + 占比；极差 (max-min)/median >20% 只报区间
  4) 脏区：<5% / 5-25% / 25-100% 分桶；全窗时直接写「C 上界增益=0」
present 链（x_s2/x_s3）单列，不进自洽分母；n<10 只报区间。

退出码：0 全部可判；2 帧数不足；3 自洽校验失败；4 极差超限；5 输入坏/跨环境混比
用法：
  python3 pm0139-report.py run1.jsonl [--warmup 10] [--min-frames 60] [--min-s1-ms 0.5] [--json out.json]
"""
import argparse
import json
import sys


def pct(vals, p):
    if not vals:
        return None
    s = sorted(vals)
    if len(s) == 1:
        return s[0]
    k = (len(s) - 1) * p
    lo, hi = int(k), min(int(k) + 1, len(s) - 1)
    return s[lo] + (s[hi] - s[lo]) * (k - lo)


def f2(x):
    return "n/a" if x is None else ("%.3f" % x)


def load(path):
    frames = []
    bad = 0
    with open(path, encoding="utf-8") as fh:
        for ln, line in enumerate(fh, 1):
            line = line.strip()
            if not line:
                continue
            try:
                fr = json.loads(line)
            except ValueError:
                bad += 1
                continue
            need = ("frame_id", "s1_draw_ms", "a_ms", "b_ms", "c_ms", "fixed_ms")
            if any(k not in fr for k in need):
                bad += 1
                continue
            frames.append(fr)
    return frames, bad


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("jsonl")
    ap.add_argument("--warmup", type=int, default=2,
                    help="预热帧丢弃数（大肥鱼 11-19 签：前 2 帧剔除并报 n）")
    ap.add_argument("--min-frames", type=int, default=60)
    ap.add_argument("--min-s1-ms", type=float, default=0.5,
                    help="s1 太小(<该值)时 2 位小数舍入误差会放大成假偏差，跳过并计数")
    ap.add_argument("--gate-pct", type=float, default=5.0,
                    help="s1>=small-frame-ms 的帧用相对门")
    ap.add_argument("--abs-gate-ms", type=float, default=0.2,
                    help="s1<small-frame-ms 的帧用绝对门")
    ap.add_argument("--small-frame-ms", type=float, default=3.0,
                    help="分界线：低于此值的帧走绝对门，且不进 p95 与占比")
    ap.add_argument("--range-pct", type=float, default=20.0)
    ap.add_argument("--floor-ms", type=float, default=5.0,
                    help="低于该帧时长的帧视为不具代表性（只报告，不放宽 5%% 门）")
    ap.add_argument("--allow-env-mix", action="store_true")
    ap.add_argument("--json", default="")
    args = ap.parse_args()

    frames, bad = load(args.jsonl)
    if not frames:
        print("REPORT_FAIL no_frames bad_lines=%d" % bad)
        return 5

    envs = sorted({(f.get("env_hash") or "") for f in frames})
    if len(envs) > 1 and not args.allow_env_mix:
        print("REPORT_FAIL env_mix=%s（跨环境混比被拒；确实要比请显式 --allow-env-mix）"
              % json.dumps(envs, ensure_ascii=False))
        return 5

    # warmup 必须按「轮」剔，不能按桶剔：分桶后每个桶的第一帧往往是动作触发的首帧，
    # 不是启动热身（质量预登记 §7；20:2x 实测按批剔会少掉 scroll 2 帧并翻转 r2 的门结论）。
    frames_in = len(frames)
    by_run = {}
    for f in frames:
        by_run.setdefault(f.get("run_id", ""), []).append(f)
    kept = []
    for _rid, g in by_run.items():
        g.sort(key=lambda x: x["frame_id"])
        kept.extend(g[args.warmup:])
    frames = kept
    warm_dropped = frames_in - len(frames)

    groups = {}
    for f in frames:
        key = (f.get("run_id", ""), f.get("view", ""), f.get("content_state", ""),
               f.get("env_hash", ""), f.get("win_w", 0), f.get("win_h", 0),
               f.get("mode", ""), f.get("x_phase", ""))
        groups.setdefault(key, []).append(f)

    results = []
    rc = 0
    for gi, (key, g) in enumerate(sorted(groups.items(), key=lambda kv: str(kv[0])), 1):
        g.sort(key=lambda x: x["frame_id"])
        run, view, cs, env, w, h, mode, phase = key
        counted, tiny = [], 0
        for f in g:
            if f["s1_draw_ms"] < args.min_s1_ms:
                tiny += 1
                continue
            counted.append(f)

        print("BATCH#%d run=%s view=%s content=%s env=%s mode=%s win=%dx%d phase=%s"
              % (gi, run or "-", view or "-", cs or "-", env or "-", mode or "-", w, h,
                 phase or "-"))
        print("  frames total=%d warmup_scope=round(dropped_total=%d) tiny_skip=%d counted=%d bad_lines=%d"
              % (len(g), warm_dropped, tiny, len(counted), bad))

        if len(counted) < args.min_frames:
            print("  STATUS=INSUFFICIENT counted=%d < min_frames=%d"
                  % (len(counted), args.min_frames))
            results.append({"batch": gi, "status": "insufficient", "counted": len(counted)})
            rc = max(rc, 2)
            continue

        gaps = [(f["a_ms"] + f["b_ms"] + f["c_ms"] + f["fixed_ms"]) - f["s1_draw_ms"]
                for f in counted]
        pair = list(zip(counted, gaps))
        small_frames = [(f, g) for f, g in pair if f["s1_draw_ms"] < args.small_frame_ms]
        large_frames = [(f, g) for f, g in pair if f["s1_draw_ms"] >= args.small_frame_ms]
        sm_fail = [(f, g) for f, g in small_frames if abs(g) > args.abs_gate_ms]
        lg_fail = [(f, g) for f, g in large_frames
                   if f["s1_draw_ms"] and abs(g) / f["s1_draw_ms"] * 100.0 > args.gate_pct]

        print("  SELF_CHECK 双门（每帧只走一套；大肥鱼 11-19 签）")
        print("    abs_gate s1<%.1fms |gap|<=%.2fms : n=%d ok=%d fail=%d max|gap|=%s"
              % (args.small_frame_ms, args.abs_gate_ms, len(small_frames),
                 len(small_frames) - len(sm_fail), len(sm_fail),
                 f2(max((abs(g) for _, g in small_frames), default=None))))
        print("    rel_gate s1>=%.1fms |delta|<=%.1f%% : n=%d ok=%d fail=%d max|delta|=%s"
              % (args.small_frame_ms, args.gate_pct, len(large_frames),
                 len(large_frames) - len(lg_fail), len(lg_fail),
                 f2(max((abs(g) / f["s1_draw_ms"] * 100.0 for f, g in large_frames), default=None))))
        fail_n = len(sm_fail) + len(lg_fail)
        print("    TOTAL counted=%d fail=%d" % (len(counted), fail_n))
        if fail_n:
            if sm_fail:
                f1, g1 = sm_fail[0]
                print("    FIRST_VIOLATION[abs] frame_id=%s s1=%.3f gap=%.3f"
                      % (f1["frame_id"], f1["s1_draw_ms"], g1))
            if lg_fail:
                f1, g1 = lg_fail[0]
                print("    FIRST_VIOLATION[rel] frame_id=%s s1=%.3f delta=%.3f%% a=%.3f b=%.3f c=%.3f fixed=%.3f"
                      % (f1["frame_id"], f1["s1_draw_ms"], abs(g1) / f1["s1_draw_ms"] * 100.0,
                         f1["a_ms"], f1["b_ms"], f1["c_ms"], f1["fixed_ms"]))
            print("    提示：delta 明显 >0 通常是 B 包住了 DrawPath，C 被算两遍（规格第1节）")
            results.append({"batch": gi, "status": "self_check_fail", "fail": fail_n})
            rc = max(rc, 3)
            continue

        if phase == "quiet":
            print("  QUIET_BUCKET 只报不判（动作桶=hover/scroll；本桶 n=%d）" % len(counted))
            results.append({"batch": gi, "status": "quiet_reported", "counted": len(counted)})
            continue

        if not large_frames:
            print("  STATUS=INSUFFICIENT 无 s1>=%.1fms 的帧（不具代表性，不判 PASS/FAIL）"
                  % args.small_frame_ms)
            results.append({"batch": gi, "status": "insufficient_small_frames"})
            rc = max(rc, 2)
            continue

        rep_ok = all(f["s1_draw_ms"] >= args.floor_ms for f, _ in large_frames)
        print("  REPRESENTATIVE 目标工况>=%.1fms : %s（large=%d）%s"
              % (args.floor_ms, "yes" if rep_ok else "no", len(large_frames),
                 "" if rep_ok else "——该批不足目标工况，按大肥鱼口径记 INSUFFICIENT，不判 PASS/FAIL"))
        if not rep_ok:
            results.append({"batch": gi, "status": "not_representative"})
            rc = max(rc, 2)
            continue

        stat_frames = [f for f, _ in large_frames]
        s1 = [f["s1_draw_ms"] for f in stat_frames]
        p50 = pct(s1, 0.5)
        rng = (max(s1) - min(s1)) / p50 * 100.0 if p50 else 0.0
        seg = {}
        for name in ("a_ms", "b_ms", "c_ms", "fixed_ms"):
            v = [f[name] for f in stat_frames]
            seg[name] = (pct(v, 0.5), pct(v, 0.95), pct(v, 0.5) / p50 * 100.0 if p50 else 0.0)
        print("  DIST ms  s1_draw p50=%s p95=%s [%s,%s]"
              % (f2(p50), f2(pct(s1, 0.95)), f2(min(s1)), f2(max(s1))))
        for name in ("a_ms", "b_ms", "c_ms", "fixed_ms"):
            m, p95, share = seg[name]
            print("           %-9s p50=%s p95=%s share=%5.1f%%" % (name, f2(m), f2(p95), share))

        buckets = {"<5%": 0, "5-25%": 0, "25-100%": 0, "na": 0}
        for f in stat_frames:
            if f.get("win_w") and f.get("win_h"):
                r = f["dirty_area_px"] / float(f["win_w"] * f["win_h"])
                buckets["<5%" if r < 0.05 else ("5-25%" if r < 0.25 else "25-100%")] += 1
            else:
                buckets["na"] += 1
        full = buckets["25-100%"] >= 0.999 * len(stat_frames)
        print("  DAMAGE buckets <5%%=%d 5-25%%=%d 25-100%%=%d na=%d full_window=%s"
              % (buckets["<5%"], buckets["5-25%"], buckets["25-100%"], buckets["na"],
                 "yes" if full else "no"))
        print("    C 上界增益=0（dirty/full=1，damage 只在 map/resize/expose 发）" if full
              else "    C 上界增益 = C×(1-dirty/full)，不含 A/B 固定成本（规格第6节）")

        s2 = [f["x_s2_readback_ms"] for f in stat_frames if "x_s2_readback_ms" in f]
        s3 = [f["x_s3_xfer_ms"] for f in stat_frames if "x_s3_xfer_ms" in f]
        def chain(vals, nm):
            n = len(vals)
            if n == 0:
                return "%s n=0" % nm
            if n < 10:
                return "%s n=%d [%s,%s]（n<10 只报区间）" % (nm, n, f2(min(vals)), f2(max(vals)))
            return "%s n=%d p50=%s p95=%s" % (nm, n, f2(pct(vals, 0.5)), f2(pct(vals, 0.95)))
        print("  PRESENT %s  %s  （不进自洽分母）" % (chain(s2, "s2_readback"), chain(s3, "s3_xfer")))

        stop = rng > args.range_pct
        print("  RANGE (max-min)/median=%.2f%% gate=%.1f%% => %s"
              % (rng, args.range_pct, "STOP 只报区间" if stop else "ok"))
        results.append({"batch": gi, "status": "range_stop" if stop else "ok",
                        "counted": len(counted), "s1_p50": p50, "s1_p95": pct(s1, 0.95),
                        "range_pct": round(rng, 2), "full_window": full,
                        "share": {k: round(v[2], 1) for k, v in seg.items()}})
        if stop:
            rc = max(rc, 4)

    ok_n = sum(1 for r in results if r["status"] == "ok")
    if ok_n == 0 and rc == 0:
        rc = 2
    if rc == 0:
        verdict = "ok"
    elif rc == 2:
        verdict = "insufficient"
    elif rc == 3:
        verdict = "self_check_fail"
    elif rc == 4:
        verdict = "range_stop"
    else:
        verdict = "input_fail"
    print("\nPM0139_VERDICT batches=%d ok=%d verdict=%s bad_lines=%d exit=%d"
          % (len(results), ok_n, verdict, bad, rc))
    if args.json:
        with open(args.json, "w", encoding="utf-8", newline="\n") as fh:
            json.dump({"batches": results, "verdict": verdict, "exit": rc},
                      fh, ensure_ascii=False, indent=1, sort_keys=True)
            fh.write("\n")
    return rc


if __name__ == "__main__":
    sys.exit(main())