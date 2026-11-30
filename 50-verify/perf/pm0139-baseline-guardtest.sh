#!/bin/bash
# pm0139-baseline-guardtest.sh -- 离线验证采样壳的轮转保护（不碰 :10、不起实例）
# 做法：X10_LOG 指向假日志，--attach 0 跳过重启/归一化，--no-stimulus 不动鼠标；
#       后台在 3 秒后把假日志截断成 5 行，模拟日志轮转。
# 判据：输出里必须出现 ROTATED（且 baseline 没把这个当成「帧数够」）
set -u
P=/home/links-dev/netTest/GitProj/linux-desktop-perfect/50-verify/perf
D=/home/links-dev/deploy-artifacts/pm0139/guardtest-$(date +%Y%m%d-%H%M%S)
mkdir -p "$D" || exit 9
FAKE=$D/fake-app.log
python3 - "$FAKE" <<'PY'
import sys
with open(sys.argv[1], "w", encoding="utf-8", newline="\n") as fh:
    for i in range(100):
        fh.write("[PRESENT] ts_us=%d total_ms=1.00 s1_draw_ms=1.00 s2_readback_ms=0.05 "
                 "s3_xfer_ms=0.08 damage=0,0,600,518\n" % (1000000 + i))
        fh.write("[S1_SPLIT] ts_us=%d a_ms=0.60 b_ms=0.30 c_ms=0.15 fixed_ms=0.05 "
                 "visuals=37 drawcalls=61 env_hash=e111 win_w=600 win_h=518\n" % (1000000 + i))
print("FAKE_OK")
PY
( sleep 3; head -5 "$FAKE" > "$FAKE.tmp"; mv "$FAKE.tmp" "$FAKE"; echo "TRUNCATED_AT_3S lines=$(wc -l < "$FAKE")" >> "$D/watcher.txt" ) &
X10_LOG=$FAKE bash "$P/pm0139-baseline.sh" --attach 0 --no-stimulus --rounds 1 --frames 60 \
  --poll-timeout 8 --out "$D/run" > "$D/run.out" 2>&1
RC=$?
wait
echo "---- 采样壳输出（末 12 行） ----"
tail -12 "$D/run.out"
echo "---- 判据 ----"
if grep -q 'ROTATED' "$D/run.out"; then echo "PASS 轮转保护触发（ROTATED）"; else echo "FAIL 没检测到 ROTATED"; fi
if grep -q 'INSUFFICIENT\|POLL_TIMEOUT' "$D/run.out"; then echo "PASS 截断后没有假装帧数够"; else echo "FAIL 截断后仍判帧数够"; fi
echo "guardtest_rc=$RC dir=$D"
