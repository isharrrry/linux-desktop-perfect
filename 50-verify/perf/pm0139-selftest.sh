#!/bin/bash
# pm0139-selftest.sh -- PM-0139 采样/批报脚本红测（全合成夹具，不需要 :10）
# 口径（大肥鱼 11-19 签）：warmup 按「每轮」剔；双门（<3ms 绝对 0.2ms / >=3ms 相对 5%）；
#   动作桶 hover|scroll 各自过 20% 极差门；quiet 桶只报不判；代表性不足判 INSUFFICIENT。
# T7 是守卫拿掉对照（证明 T2 的 FAIL 来自硬门本身）
set -u
DIR="${DIR:-/home/links-dev/deploy-artifacts/pm0139/selftest-$(date +%Y%m%d-%H%M%S)}"
COL="${COL:-/home/links-dev/netTest/GitProj/linux-desktop-perfect/50-verify/perf/pm0139-collect.py}"
REP="${REP:-/home/links-dev/netTest/GitProj/linux-desktop-perfect/50-verify/perf/pm0139-report.py}"
mkdir -p "$DIR" || exit 9
FAIL=0
ok(){ printf 'PASS  %s\n' "$*"; }
ng(){ printf 'FAIL  %s\n' "$*"; FAIL=$((FAIL+1)); }

python3 - "$DIR" <<'PY'
import os, sys
d = sys.argv[1]
TS0 = 1000000

def frame(i, a, b, c, fx, s1_override=None, env="e111", view="private-494"):
    ts = TS0 + i * 1000
    s1 = a + b + c + fx if s1_override is None else s1_override
    p = ("[PRESENT] ts_us=%d total_ms=%.2f s1_draw_ms=%.2f s2_readback_ms=0.05 "
         "s3_xfer_ms=0.08 damage=0,0,600,518" % (ts, s1 + 0.13, s1))
    s = ("[S1_SPLIT] ts_us=%d a_ms=%.2f b_ms=%.2f c_ms=%.2f fixed_ms=%.2f visuals=37 "
         "drawcalls=61 view=%s content_state=full env_hash=%s win_w=600 win_h=518"
         % (ts, a, b, c, fx, view, env))
    return p + "\n" + s + "\n"

def write(name, text):
    open(os.path.join(d, name), "w", encoding="utf-8", newline="\n").write(text)

def pulses(name, n, split=None, all_hover=False):
    """默认前一半 hover、后一半 scroll；all_hover=True 则整段归 hover"""
    if all_hover:
        parts = [(TS0 - 500, TS0 + n * 1000 + 500)]
        rows = ["round=1 idx=1 phase=hover start_mono_us=%d end_mono_us=%d" % parts[0]]
    else:
        mid = TS0 + (n // 2) * 1000
        rows = [
            "round=1 idx=1 phase=hover start_mono_us=%d end_mono_us=%d" % (TS0 - 500, mid - 500),
            "round=1 idx=1 phase=scroll start_mono_us=%d end_mono_us=%d" % (mid, TS0 + n * 1000 + 500),
        ]
    write(name, "\n".join(rows) + "\n")

def big(i, **kw):
    return frame(i, 25.0, 15.0, 8.0, 2.0, **kw)

N = 80
write("A-clean.log", "".join(big(i) for i in range(N)))
pulses("A.pulses", N)

write("B-double.log", "".join(big(i, s1_override=42.0) for i in range(N)))
pulses("B.pulses", N)

parts = []
for i in range(N):
    if i == 40:
        parts.append("[PRESENT] ts_us=9999999 total_ms=99.00 s1_draw_ms=99.00 "
                     "s2_readback_ms=0.00 s3_xfer_ms=0.00 damage=0,0,600,518\n")
    parts.append(big(i))
write("C-orphan.log", "".join(parts))
pulses("C.pulses", N)

parts = [frame(i, 50.0, 30.0, 16.0, 4.0) for i in range(2)]
parts += [big(i + 2) for i in range(78)]
write("D-warmup.log", "".join(parts))
pulses("D.pulses", N)

parts = []
for i in range(N):
    if i % 2 == 0:
        parts.append(frame(i, 20.0, 12.0, 6.0, 2.0))
    else:
        parts.append(frame(i, 40.0, 24.0, 12.0, 4.0))
write("E-range.log", "".join(parts))
pulses("E.pulses", N, all_hover=True)

write("F-envmix.log", "".join(big(i, env=("e111" if i < 40 else "e222")) for i in range(N)))
pulses("F.pulses", N)

write("G-malformed.log", "".join(big(i) for i in range(N))
      + "[PRESENT] ts_us=8888888 total_ms=1.00 damage=0,0,600,518\n")
pulses("G.pulses", N)

write("H-small.log", "".join(frame(i, 0.75, 0.45, 0.24, 0.06) for i in range(N)))
pulses("H.pulses", N)
print("FIXTURES_OK")
PY

run_pair() {  # $1=log $2=pulses $3=outname
  python3 "$COL" "$DIR/$1" --out "$DIR/$3.jsonl" --win 600x518 --run-id r1 \
    --stim-windows "$DIR/$2" > "$DIR/$3.collect" 2>&1
}
repp() { python3 "$REP" "$DIR/$1.jsonl" --warmup 2 --min-frames 5 "${@:2}" > "$DIR/$1.report" 2>&1; }

# T1 干净批
run_pair A-clean.log A.pulses a; RC1=$?
repp a; RC2=$?
[ "$RC1" -eq 0 ] && ok "T1_collect rc=$RC1" || ng "T1_collect rc=$RC1"
grep -q 'paired=80' "$DIR/a.collect" && ok "T1_paired=80" || ng "T1_paired 不是 80"
[ "$RC2" -eq 0 ] && ok "T1_report rc=$RC2" || ng "T1_report rc=$RC2 干净批不可判"
grep -q 'verdict=ok' "$DIR/a.report" && ok "T1_verdict ok" || ng "T1_verdict 不是 ok"
grep -q 'phase=hover' "$DIR/a.report" && grep -q 'phase=scroll' "$DIR/a.report" \
  && ok "T1 两动作桶都在" || ng "T1 缺动作桶"

# T2 重复计数（相对门）
run_pair B-double.log B.pulses b; repp b; RC=$?
[ "$RC" -eq 3 ] && ok "T2_exit rc=3 相对门拦下" || ng "T2_exit rc=$RC (期望 3)"
grep -q 'FIRST_VIOLATION\[rel\]' "$DIR/b.report" && ok "T2 走 rel 门" || ng "T2 没标 rel 门"

# T3 同帧配对
run_pair C-orphan.log C.pulses c; RC=$?
grep -q 'orphan_present=1' "$DIR/c.collect" && ok "T3_orphan_present=1" || ng "T3_orphan_present 不是 1"
grep -q 'paired=80' "$DIR/c.collect" && ok "T3_paired=80" || ng "T3_paired 不是 80"
repp c; RC=$?; [ "$RC" -eq 0 ] && ok "T3_report rc=0" || ng "T3_report rc=$RC"

# T4 预热按轮剔 2 帧
run_pair D-warmup.log D.pulses d
repp d
grep -q 'dropped_total=2' "$DIR/d.report" && ok "T4_warmup dropped_total=2" || ng "T4 预热没按轮剔"
grep -qE 's1_draw p50=50\.0' "$DIR/d.report" && ok "T4_p50=50.0" || ng "T4 p50 被污染：$(grep 's1_draw p50' "$DIR/d.report" | head -1)"

# T5 极差门（单桶内 40/80 交替）
run_pair E-range.log E.pulses e; repp e; RC=$?
[ "$RC" -eq 4 ] && ok "T5_exit rc=4 极差超限" || ng "T5_exit rc=$RC (期望 4)"
grep -q 'STOP 只报区间' "$DIR/e.report" && ok "T5_STOP 只报区间" || ng "T5 没标 STOP"

# T6 跨环境
run_pair F-envmix.log F.pulses f; repp f; RC=$?
[ "$RC" -eq 5 ] && ok "T6_exit rc=5 跨环境被拒" || ng "T6_exit rc=$RC (期望 5)"
grep -q 'env_mix' "$DIR/f.report" && ok "T6_msg env_mix" || ng "T6 没说明跨环境"

# T7 守卫拿掉对照
cp "$REP" "$DIR/rep-noguard.py"
python3 - "$DIR/rep-noguard.py" <<'PY'
import io, sys
p = sys.argv[1]
s = io.open(p, encoding="utf-8").read()
a = "        if fail_n:\n"
assert s.count(a) == 1, "anchor=%d" % s.count(a)
io.open(p, "w", encoding="utf-8", newline="\n").write(s.replace(a, "        if False and fail_n:\n", 1))
print("NEUTERED")
PY
python3 "$DIR/rep-noguard.py" "$DIR/b.jsonl" --warmup 2 --min-frames 5 > "$DIR/b.noguard" 2>&1; RC=$?
[ "$RC" -eq 0 ] && ok "T7_bite 拿掉守卫后 rc=0" || ng "T7_bite 拿掉守卫后 rc=$RC"
grep -q 'verdict=self_check_fail' "$DIR/b.noguard" && ng "T7_bite 拿掉守卫仍 FAIL" || ok "T7_bite 不再判 self_check_fail"

# T8 坏行
run_pair G-malformed.log G.pulses g; RC=$?
[ "$RC" -eq 3 ] && ok "T8_exit rc=3 有坏行" || ng "T8_exit rc=$RC (期望 3)"
grep -q 'malformed=1' "$DIR/g.collect" && ok "T8_malformed=1" || ng "T8_malformed 不是 1"
grep -q 'paired=80' "$DIR/g.collect" && ok "T8_好帧仍 80" || ng "T8 好帧被带走"

# T9 全小帧必须 INSUFFICIENT
run_pair H-small.log H.pulses h; repp h; RC=$?
[ "$RC" -eq 2 ] && ok "T9_exit rc=2 全小帧不判 PASS" || ng "T9_exit rc=$RC (期望 2)"
grep -q 'INSUFFICIENT' "$DIR/h.report" && ok "T9 标了 INSUFFICIENT" || ng "T9 没标 INSUFFICIENT"

printf '\nSELFTEST=%s fail=%d dir=%s\n' "$([ "$FAIL" -eq 0 ] && echo PASS || echo FAIL)" "$FAIL" "$DIR"
exit "$([ "$FAIL" -eq 0 ] && echo 0 || echo 1)"
