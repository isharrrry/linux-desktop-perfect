#!/bin/bash
# PM-0271 补丁三 上窗前置：运行时自死锁门（质量，2026-11-22）
#
# 大肥鱼 18:0x 定的第二道门：只看**外部现象**，不靠读源码判定：
#   A 探针：一次 Cache.GetItems（或任意指定探针命令）必须在 900 ms 内回包；
#   B tick：应用日志里必须有 `[UIA] tick=... controls>0`（控件枚举真的在跑）。
# 同一脚本必须「在补丁二上卡死/超时（红）、在补丁三上跑通（绿）」——所以本脚本自带
# 一对最小样例（自死锁 / 正常）来证明自己**能判红**，不需要先装真件。
#
# 用法：
#   pm0271-runtime-gate.sh --selftest                     # 红/绿样例自证（不碰 :10）
#   pm0271-runtime-gate.sh --out DIR                       # 判真实环境（默认 gdbus 探针）
#   pm0271-runtime-gate.sh --out DIR --probe 'cmd' --ticks-log FILE --ticks-min 1
# 退出：0 PASS；1 FAIL；2 用法/样例缺失
set -u
TIMEOUT_MS=900
TICKS_LOG=${TICKS_LOG:-/home/links-dev/app-x10.log}
TICKS_MIN=1
OUT=""
PROBE=""
SELFTEST=0
while [ $# -gt 0 ]; do
  case "$1" in
    --out) OUT=${2:?}; shift 2 ;;
    --probe) PROBE=${2:?}; shift 2 ;;
    --timeout-ms) TIMEOUT_MS=${2:?}; shift 2 ;;
    --ticks-log) TICKS_LOG=${2:?}; shift 2 ;;
    --ticks-min) TICKS_MIN=${2:?}; shift 2 ;;
    --selftest) SELFTEST=1; shift ;;
    *) echo "BAD_ARG=$1"; exit 2 ;;
  esac
done

now_ms() { date +%s%3N; }
say() { printf '%s\n' "$*"; }

default_probe() {
  local bus=${AT_SPI_BUS_ADDRESS:-unix:path=/run/user/1000/at-spi/bus}
  local dest=${AT_SPI_DEST:-org.a11y.atspi.SourceTree}
  printf "gdbus call --address %s --dest %s --object-path /org/a11y/atspi/cache --method org.a11y.atspi.Cache.GetItems" "$bus" "$dest"
}

run_probe() {
  # $1 = 命令；返回 rc，并打印耗时
  local t0 t1 rc
  t0=$(now_ms)
  timeout "$(awk -v ms="$TIMEOUT_MS" 'BEGIN{printf "%.3f", ms/1000.0}')" bash -c "$1" >/dev/null 2>&1
  rc=$?
  t1=$(now_ms)
  PROBE_MS=$((t1 - t0))
  return $rc
}

ticks_count() {
  [ -f "$TICKS_LOG" ] || { echo 0; return; }
  tail -c 4000000 "$TICKS_LOG" 2>/dev/null | grep -a -c -E '\[UIA\] tick=.*controls=[1-9][0-9]*' || true
}

verdict_run() {
  local p="$1" ticks rc
  [ -n "$p" ] || p=$(default_probe)
  say "PROBE_CMD=$p"
  run_probe "$p"; rc=$?
  ticks=$(ticks_count); [ -n "$ticks" ] || ticks=0
  say "PROBE_RC=$rc PROBE_MS=$PROBE_MS TIMEOUT_MS=$TIMEOUT_MS"
  say "TICKS_LOG=$TICKS_LOG TICKS=$ticks TICKS_MIN=$TICKS_MIN"
  if [ "$rc" -ne 0 ]; then
    say "VERDICT=RUNTIME_GATE_FAIL"
    say "REASON=探针 $( [ "$rc" -eq 124 ] && echo "超时（${TIMEOUT_MS}ms 内无回包，症状与自死锁一致）" || echo "失败 rc=$rc" )"
    say "EXIT=1"
    return 1
  fi
  if [ "$ticks" -lt "$TICKS_MIN" ]; then
    say "VERDICT=RUNTIME_GATE_FAIL"
    say "REASON=[UIA] tick 里 controls>0 的行数 $ticks < $TICKS_MIN（控件枚举没在跑）"
    say "EXIT=1"
    return 1
  fi
  say "VERDICT=RUNTIME_GATE_PASS"
  say "REASON=探针 ${PROBE_MS}ms 回包（≤${TIMEOUT_MS}ms）且 tick 有数（$ticks≥$TICKS_MIN）"
  say "EXIT=0"
  return 0
}

selftest() {
  local d=${1:-/tmp/pm0271-runtime-gate-st}
  rm -rf "$d"; mkdir -p "$d" || exit 2
  cat > "$d/deadlock.c" <<'EOC'
/* 自死锁样例：非递归 mutex 重入（就是补丁二的形状） */
#include <pthread.h>
#include <stdio.h>
static pthread_mutex_t m = PTHREAD_MUTEX_INITIALIZER;
static void inner(void){ pthread_mutex_lock(&m); printf("inner\n"); fflush(stdout); pthread_mutex_unlock(&m); }
static void *body(void *x){ (void)x; pthread_mutex_lock(&m); inner(); pthread_mutex_unlock(&m); return NULL; }
int main(void){ pthread_t t; pthread_create(&t,NULL,body,NULL); pthread_join(t,NULL); printf("done\n"); return 0; }
EOC
  cat > "$d/ok.c" <<'EOC'
/* 正常样例：只加锁一次 */
#include <pthread.h>
#include <stdio.h>
static pthread_mutex_t m = PTHREAD_MUTEX_INITIALIZER;
static void inner(void){ printf("inner\n"); fflush(stdout); }
static void *body(void *x){ (void)x; pthread_mutex_lock(&m); inner(); pthread_mutex_unlock(&m); return NULL; }
int main(void){ pthread_t t; pthread_create(&t,NULL,body,NULL); pthread_join(t,NULL); printf("done\n"); return 0; }
EOC
  say "== 编译两个样例（gcc）"
  gcc -O0 -pthread -o "$d/deadlock" "$d/deadlock.c" 2>&1 || { say "GCC_MISSING_OR_FAIL"; return 2; }
  gcc -O0 -pthread -o "$d/ok" "$d/ok.c" 2>&1 || { say "GCC_MISSING_OR_FAIL"; return 2; }
  echo 'compiled' > "$d/ticks.log"; printf '[UIA] tick=3 controls=124\n' >> "$d/ticks.log"
  local rc fail=0
  say "== 红样例：必须判 FAIL（超时）"
  TIMEOUT_MS="$TIMEOUT_MS" TICKS_LOG="$d/ticks.log" TICKS_MIN=1 \
    verdict_run "$d/deadlock" > "$d/red.txt" 2>&1; rc=$?
  cat "$d/red.txt"
  [ "$rc" -eq 1 ] || { say "SELFTEST_CASE=red_sample_must_fail MISMATCH rc=$rc"; fail=1; }
  [ "$rc" -eq 1 ] && say "SELFTEST_CASE=red_sample_must_fail OK"
  say "== 绿样例：必须判 PASS"
  TIMEOUT_MS="$TIMEOUT_MS" TICKS_LOG="$d/ticks.log" TICKS_MIN=1 \
    verdict_run "$d/ok" > "$d/green.txt" 2>&1; rc=$?
  cat "$d/green.txt"
  [ "$rc" -eq 0 ] || { say "SELFTEST_CASE=green_sample_must_pass MISMATCH rc=$rc"; fail=1; }
  [ "$rc" -eq 0 ] && say "SELFTEST_CASE=green_sample_must_pass OK"
  say "== 无 tick 样例：必须判 FAIL"
  : > "$d/noticks.log"
  TIMEOUT_MS="$TIMEOUT_MS" TICKS_LOG="$d/noticks.log" TICKS_MIN=1 \
    verdict_run "$d/ok" > "$d/noticks.txt" 2>&1; rc=$?
  cat "$d/noticks.txt"
  [ "$rc" -eq 1 ] || { say "SELFTEST_CASE=no_ticks_must_fail MISMATCH rc=$rc"; fail=1; }
  [ "$rc" -eq 1 ] && say "SELFTEST_CASE=no_ticks_must_fail OK"
  say "SELFTEST_CASES=3 FAILURES=$fail"
  [ "$fail" -eq 0 ] && say "SELFTEST=PASS" || say "SELFTEST=FAIL"
  return "$fail"
}

if [ "$SELFTEST" -eq 1 ]; then
  selftest; exit $?
fi
[ -n "$OUT" ] && { mkdir -p "$OUT"; exec > >(tee -a "$OUT/runtime-gate.log") 2>&1; }
verdict_run "$PROBE"
