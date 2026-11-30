#!/bin/bash
# pm0139-baseline-offline.sh -- v3 的离线集成测试（不碰 :10、不动鼠标）
# 用假日志持续喂 [PRESENT]+[S1_SPLIT] 配对行，用替身 xdotool（只 sleep）走完激励计时与配对核对
# 判据：header.md 有激励窗口段与配对核对段；stim-pulses.log 有真实脉冲行；BASELINE=PASS
set -u
P=/home/links-dev/netTest/GitProj/linux-desktop-perfect/50-verify/perf
D=/home/links-dev/deploy-artifacts/pm0139/offline-$(date +%Y%m%d-%H%M%S)
mkdir -p "$D/bin" || exit 9
cat > "$D/bin/xdotool" <<'X'
#!/bin/bash
sleep 0.01
exit 0
X
chmod +x "$D/bin/xdotool"
FAKE=$D/fake-app.log
: > "$FAKE"
# 帧 ts_us 用真实 CLOCK_MONOTONIC 微秒（与应用同钟），否则测不出「窗口与帧同钟」这条
MONO0=$(python3 -c "import time;print(time.clock_gettime_ns(time.CLOCK_MONOTONIC)//1000)")
python3 - "$FAKE" <<'PYW' &
import sys, time
fh = open(sys.argv[1], "a", encoding="utf-8")
for _ in range(1600):
    ts = time.clock_gettime_ns(time.CLOCK_MONOTONIC) // 1000
    fh.write("[PRESENT] ts_us=%d total_ms=48.13 s1_draw_ms=48.00 s2_readback_ms=0.05 s3_xfer_ms=0.08 damage=0,0,600,518\n" % ts)
    fh.write("[S1_SPLIT] ts_us=%d a_ms=25.00 b_ms=15.00 c_ms=6.00 fixed_ms=2.00 visuals=37 drawcalls=61 env_hash=e111 win_w=600 win_h=518\n" % ts)
    fh.flush()
    time.sleep(0.02)
PYW
WPID=$!
PATH="$D/bin:$PATH" X10_LOG=$FAKE bash "$P/pm0139-baseline.sh" \
  --attach 0 --rounds 2 --frames 20 --poll-timeout 30 --out "$D/run" > "$D/run.out" 2>&1
RC=$?
kill "$WPID" 2>/dev/null || true
echo "---- run.out 末 8 行 ----"
tail -8 "$D/run.out"
echo "---- 判据 ----"
grep -q '激励窗口' "$D/run/header.md" && echo "PASS header 有激励窗口段" || echo "FAIL header 缺激励窗口段"
grep -q '配对核对' "$D/run/header.md" && echo "PASS header 有配对核对段" || echo "FAIL header 缺配对核对段"
PL=$(grep -c 'start_us=' "$D/run/stim-pulses.log" 2>/dev/null || true)
echo "pulse_lines=$PL"
[ "${PL:-0}" -ge 1 ] && echo "PASS 脉冲起止已落盘" || echo "FAIL 没有脉冲行"
grep -q 'BASELINE=PASS' "$D/run.out" && echo "PASS BASELINE=PASS" || echo "FAIL BASELINE 没通过"
echo "---- header 尾部 ----"
tail -14 "$D/run/header.md"
python3 - "$D/run/all.jsonl" <<PYCHK
import json, sys, time, statistics
rows = [json.loads(l) for l in open(sys.argv[1], encoding="utf-8") if l.strip()]
ts = [r["ts"] for r in rows]
now = time.clock_gettime_ns(time.CLOCK_MONOTONIC) // 1000
med = statistics.median(ts)
print("CLOCK_DOMAIN median_ts=%d mono_now=%d delta=%d us" % (med, now, med - now))
print("PASS 帧与 CLOCK_MONOTONIC 同钟（|delta|<120s）" if abs(med - now) < 120000000 else "FAIL 帧时间戳不在 CLOCK_MONOTONIC 域")
PYCHK
grep -q "start_mono_us=" "$D/run/stim-pulses.log" && echo "PASS 脉冲行含 start_mono_us" || echo "FAIL 脉冲行仍是 epoch"
grep -q "window_mono_us=" "$D/run/header.md" && echo "PASS header 含 window_mono_us" || echo "FAIL header 缺 window_mono_us"
echo "rc=$RC dir=$D"
