#!/usr/bin/env bash
# pm0115-x-hang-capture.sh — PM-0115 取证辅助：只读探测 + 私有根判据自测
#
# 用法:
#   pm0115-x-hang-capture.sh detect   [--display :10] [--pid N] [--out DIR]
#   pm0115-x-hang-capture.sh selftest [--out DIR] [--gap 3]
#
# 定位（重要）:
#   * 本脚本**不是**正式抓栈执行器。正式抓栈用 11-21 冻结件
#     pm0115-capture.sh = 14fcbef8…（它自己置 ptrace_scope=0 → gdb -p 全线程 bt full → 恢复 1，
#     并把 PTRACE_SCOPE_BEFORE/AFTER 写进 META.txt；密码只从 stdin 第一行读）。
#     正式判据 = pm0115-judge.py = 267ff21d…，判读规程 = b364900b…。
#   * detect 只读：xdpyinfo + /proc 快照（wchan/state/线程数），不改 :10、不动任何窗口内文件。
#   * selftest 只在私有显示 :56–:59 上跑，验证判据能分辨：真死锁 / SIGSTOP 暂停 / 空闲 epoll /
#     attach 被拒；跑完清理，不碰 :10。
#   * 输出只写 --out（默认 ~/deploy-artifacts/pm0115/<mode>-YYYYmmdd-HHMMSS）。
#   * 判定末行固定: VERDICT=<档位>  EXIT=<0|4>（0=判定成立，4=不可断言）
set -u -o pipefail

PROG=${0##*/}
MODE=${1:-}
if [ -n "${1:-}" ]; then shift; fi

DISPLAY_TARGET=:10
OUT=
PID=
ALLOW_SCOPE0=0
FORCE=0
GAP=3
FRAME_LIMIT=40
GDB_TIMEOUT=30
BASELINE=
SUDO=""
NEED_SUDO=0
SCOPE_BEFORE=
SCOPE_CHANGED=0
SUMMARY=
XVFB_PID=
CLEANUP_DISPLAY=
TARGET_PIDS=" "
ALL_OK=1

usage() {
  cat <<'USAGE'
pm0115-x-hang-capture.sh — PM-0115 取证辅助（只读探测 + 私有根自测）
  detect   [--display :10] [--pid N] [--out DIR]  只读：显示是否应答 + /proc 快照，不改任何东西
  selftest [--out DIR] [--gap 3]                  私有显示 :5x 上验判据（含红例），不碰 :10

正式抓栈不走本脚本：用冻结件 pm0115-capture.sh（sha 14fcbef8…）
  printf '%s\n' "$PW" | bash pm0115-capture.sh --evidence <DIR> --xvfb-pid <pid> --app-pid <pid>
它自己置 ptrace_scope=0 → gdb -p 全线程 bt full → 恢复 1，并把 BEFORE/AFTER 写进 META.txt。
USAGE
}

die() { echo "REFUSED: $*" >&2; [ -n "$SUMMARY" ] && log_kv REFUSED "$*"; exit 16; }

log_kv() { [ -n "${SUMMARY:-}" ] && printf '%s=%s\n' "$1" "$2" >> "$SUMMARY"; }

pget() { awk -F= -v k="$2" '$1==k{print substr($0, index($0,"=")+1); exit}' "$1" 2>/dev/null; }

now_iso() { date '+%Y-%m-%dT%H:%M:%S%z'; }

# ---------- 进程 / 环境探测 ----------

server_pid_for_display() {
  local d=$1 n pid
  for n in Xvfb Xorg Xdummy; do
    pid=$(pgrep -f "$n ${d}([[:space:]]|$)" 2>/dev/null | head -1)
    [ -n "$pid" ] && { echo "$pid"; return 0; }
  done
  return 0
}

probe_display() { timeout 5 xdpyinfo -display "$1" >/dev/null 2>&1; echo $?; }

snap_proc() { # pid tag dir
  local pid=$1 tag=$2 dir=$3
  local f="$3/proc-$tag.txt"
  local st ut stt wch sysc nth nfd ctxt
  st=$(awk '{print $3}' "/proc/$pid/stat" 2>/dev/null || echo NA)
  ut=$(awk '{print $14}' "/proc/$pid/stat" 2>/dev/null || echo NA)
  stt=$(awk '{print $15}' "/proc/$pid/stat" 2>/dev/null || echo NA)
  wch=$(timeout 5 cat "/proc/$pid/wchan" 2>/dev/null || echo NA)
  sysc=$(timeout 5 cat "/proc/$pid/syscall" 2>/dev/null || echo NA)
  nth=$(ls "/proc/$pid/task" 2>/dev/null | wc -l)
  nfd=$(ls "/proc/$pid/fd" 2>/dev/null | wc -l)
  ctxt=$(awk -F: '/voluntary_ctxt_switches|nonvoluntary_ctxt_switches/{k=$1; v=$2; gsub(/[ \t]/,"",k); gsub(/[ \t]/,"",v); printf "%s=%s;", k, v}' "/proc/$pid/status" 2>/dev/null)
  {
    echo "TAG=$tag"
    echo "TS=$(now_iso)"
    echo "PID=$pid"
    echo "STATE=$st"
    echo "UTIME=$ut"
    echo "STIME=$stt"
    echo "WCHAN=$wch"
    echo "SYSCALL=$sysc"
    echo "NTHREADS=$nth"
    echo "NFDS=$nfd"
    echo "CTXT=$ctxt"
  } > "$f"
}

kernel_stacks() { # pid tag dir（需 root 才能读 task/*/stack；非 root 记 KERNEL_PRIV=0）
  local pid=$1 tag=$2 dir=$3
  local f="$3/kernel-$tag.txt" t st sysc
  : > "$f"
  for t in $(ls "/proc/$pid/task" 2>/dev/null); do
    st=$(awk '{print $3}' "/proc/$pid/task/$t/stat" 2>/dev/null || echo NA)
    sysc=$(timeout 5 cat "/proc/$pid/task/$t/syscall" 2>/dev/null | awk '{print $1}' 2>/dev/null || echo NA)
    {
      printf '== TID=%s state=%s syscall=%s wchan=%s\n' "$t" "$st" "$sysc" "$(timeout 5 cat "/proc/$pid/task/$t/wchan" 2>/dev/null)"
      timeout 5 cat "/proc/$pid/task/$t/stack" 2>&1 | sed 's/^/    /'
    } >> "$f"
  done
}

# ---------- gdb ----------

gdb_grab() { # pid tag dir -> rc
  local pid=$1 tag=$2 dir=$3 rc=0
  local f="$3/stack-$tag.txt"
  # shellcheck disable=SC2086
  timeout "$GDB_TIMEOUT" $SUDO gdb -q -batch \
    -ex 'set pagination off' -ex 'set confirm off' \
    -ex 'set height 0' -ex 'set width 0' \
    -ex 'info threads' \
    -ex "thread apply all bt full $FRAME_LIMIT" \
    -p "$pid" > "$f" 2>&1 || rc=$?
  printf 'GRAB tag=%s rc=%s bytes=%s pid=%s\n' "$tag" "$rc" "$(stat -c%s "$f" 2>/dev/null || echo 0)" "$pid" >> "$dir/grabs.txt"
  kill -CONT "$pid" 2>/dev/null || true
  echo "$rc"
}

fingerprint() { # 每线程 #0 帧（去地址、压空白）→ 排序文本
  awk '
    /^Thread /{ t=$2 }
    /^#0 /{ line=$0; gsub(/0x[0-9a-f]+/,"ADDR",line); gsub(/[ \t]+/," ",line); print t ":" line }
  ' "$1" 2>/dev/null | sort
}

count_top_match() { # file ere
  awk -v pat="$2" '/^#0 /{ if ($0 ~ pat) n++ } END{ print n+0 }' "$1" 2>/dev/null
}

main_top() { # file pid
  awk -v pid="$2" '
    /^Thread /{ inblk = ($0 ~ ("LWP " pid "\\)")) }
    inblk && /^#0 /{ line=$0; gsub(/0x[0-9a-f]+/,"ADDR",line); gsub(/[ \t]+/," ",line); print line; exit }
  ' "$1" 2>/dev/null
}

collect_case() { # dir pid gap
  local dir=$1 pid=$2 gap=$3
  mkdir -p "$dir"
  snap_proc "$pid" A "$dir"
  kernel_stacks "$pid" A "$dir"
  gdb_grab "$pid" A "$dir" > "$dir/grab-A.rc"
  ss_capture A "$dir"
  sleep "$gap"
  snap_proc "$pid" B "$dir"
  kernel_stacks "$pid" B "$dir"
  gdb_grab "$pid" B "$dir" > "$dir/grab-B.rc"
}

ss_capture() { # tag dir
  local tag=$1 dir=$2 f="$2/ss-x-$1.txt"
  if [ -n "$SUDO" ]; then
    timeout 5 $SUDO ss -xnp > "$f" 2>&1 || true
  else
    timeout 5 ss -x > "$f" 2>&1 || true
  fi
}

# ---------- 判定 ----------

judge_case() { # dir detect_rc pid -> 写 judge.txt，返回 EXIT 码
  local cdir=$1 drc=$2 pid=$3 jf="$1/judge.txt"
  local stA utA stimA utB stimB progress=-1
  local gdbok=0 stable=NA lwA=0 idleA=0 kD=0 kpriv=1 syscall_main=NA
  local mtopA="" blocking=0 fingerprint_n=0

  stA=$(pget "$cdir/proc-A.txt" STATE)
  utA=$(pget "$cdir/proc-A.txt" UTIME)
  stimA=$(pget "$cdir/proc-A.txt" STIME)
  utB=$(pget "$cdir/proc-B.txt" UTIME)
  stimB=$(pget "$cdir/proc-B.txt" STIME)
  case "$utA$stimA$utB$stimB" in
    *[!0-9]*|"") progress=-1 ;;
    *) progress=$(( (utB + stimB) - (utA + stimA) )) ;;
  esac

  grep -q '^#0 ' "$cdir/stack-A.txt" 2>/dev/null && gdbok=1
  if [ "$gdbok" = 1 ] && grep -q '^#0 ' "$cdir/stack-B.txt" 2>/dev/null; then
    fingerprint_n=$(fingerprint "$cdir/stack-A.txt" | wc -l)
    if [ "$(fingerprint "$cdir/stack-A.txt" | sha256sum)" = "$(fingerprint "$cdir/stack-B.txt" | sha256sum)" ]; then
      stable=1
    else
      stable=0
    fi
  fi

  lwA=$(count_top_match "$cdir/stack-A.txt" '(__lll_lock_wait|pthread_mutex_lock|pthread_rwlock_lock|__futex|futex_wait|pthread_join|__pthread_clockjoin)')
  idleA=$(count_top_match "$cdir/stack-A.txt" '(epoll_wait|__epoll_wait|__poll|__select|select)')
  mtopA=$(main_top "$cdir/stack-A.txt" "$pid"); [ -n "$mtopA" ] || mtopA="<none>"
  syscall_main=$(pget "$cdir/proc-A.txt" SYSCALL | awk '{print $1}' 2>/dev/null); [ -n "$syscall_main" ] || syscall_main=NA
  case "$syscall_main" in 1|16|17|18|19|20|74|75) blocking=1 ;; esac
  if [ -f "$cdir/kernel-A.txt" ] && grep -q 'Permission denied\|权限不够' "$cdir/kernel-A.txt" 2>/dev/null; then
    kpriv=0
  fi
  kD=$(grep -c 'state=D' "$cdir/kernel-A.txt" 2>/dev/null || true); [ -n "$kD" ] || kD=0

  local v=UNASSERTABLE code=4 reason=""
  if [ "$stA" = T ] || [ "$stA" = t ]; then
    v=PROCESS_STOPPED_NOT_STUCK; code=0; reason="STATE=$stA（被暂停，不是死锁）"
  elif [ "$drc" = 0 ]; then
    v=RESPONSIVE_NOT_HUNG; code=16; reason="xdpyinfo rc=0（显示有应答，拒抓）"
  elif [ "$gdbok" = 0 ]; then
    v=UNASSERTABLE; code=4; reason="NO_USER_STACK"
    if grep -qE 'Could not attach to process|Operation not permitted|ptrace_scope|ptrace:' "$cdir/stack-A.txt" 2>/dev/null; then
      reason="ATTACH_DENIED"
    fi
  elif [ "$progress" -gt 0 ]; then
    v=BUSY_NOT_STUCK; code=0; reason="utime+stime 本拍增量=$progress ticks（在跑，不是卡点）"
  elif [ "$stable" != 1 ]; then
    v=STACK_MOVING; code=4; reason="两样本 #0 帧不一致（采样抖动，作废重抓）"
  else
    case "$mtopA" in
      *epoll_wait*|*__poll*|*__select*|*select*)
        if [ "$lwA" -le 1 ]; then
          v=X_IDLE_MAIN_LOOP; code=0; reason="主线程在 poll 家族等待，无进展 ⇒ X 不在卡点，请求没进 X 或在别处"
        else
          v=MAIN_IDLE_LOCKS_PRESENT; code=4; reason="主线程空闲但另有 $lwA 个锁等待（可能是线程池，不判）"
        fi ;;
      *lock_wait*|*pthread_mutex*|*futex*|*pthread_join*|*clockjoin*)
        if [ "$lwA" -ge 2 ]; then
          v=USERSPACE_LOCK_STUCK; code=0; reason="$lwA 个线程卡在锁等待、无进展（环未证）"
        else
          v=USERSPACE_LOCK_STUCK; code=0; reason="主线程卡在锁等待、无进展（持有者未证）"
        fi ;;
      *)
        if [ "$blocking" = 1 ]; then
          v=X_BLOCKED_ON_WRITE; code=0; reason="主线程阻塞 syscall=$syscall_main（写/ioctl 回压）"
        elif [ "$kD" -gt 0 ]; then
          v=KERNEL_STALL; code=0; reason="$kD 个任务处于 D 态（内核/驱动阻塞）"
        else
          v=STABLE_UNKNOWN_FRAME; code=4; reason="主线程停在未知帧、无进展（缺符号不可分类）"
        fi ;;
    esac
  fi

  {
    echo "JUDGE_TS=$(now_iso)"
    echo "XDPYINFO_RC=$drc"
    echo "STATE_A=$stA"
    echo "UTIME_A=$utA"
    echo "STIME_A=$stimA"
    echo "UTIME_B=$utB"
    echo "STIME_B=$stimB"
    echo "PROGRESS_TICKS=$progress"
    echo "GDB_OK=$gdbok"
    echo "TOP_FRAMES=$fingerprint_n"
    echo "TOP_STABLE=$stable"
    echo "MAIN_TOP=$mtopA"
    echo "LOCK_WAITERS=$lwA"
    echo "IDLE_WAITERS=$idleA"
    echo "KERNEL_D_STATE=$kD"
    echo "KERNEL_PRIV=$kpriv"
    echo "MAIN_SYSCALL=$syscall_main"
    echo "BLOCKING_SYSCALL=$blocking"
    echo "REASON=$reason"
    echo "VERDICT=$v"
    echo "EXIT=$code"
  } > "$jf"
  return "$code"
}

# ---------- ptrace_scope ----------

scope_now() { cat /proc/sys/kernel/yama/ptrace_scope 2>/dev/null || echo ABSENT; }

restore_scope() {
  [ "${SCOPE_CHANGED:-0}" = 1 ] || return 0
  local rc=0 now
  # shellcheck disable=SC2086
  $SUDO sysctl -w "kernel.yama.ptrace_scope=$SCOPE_BEFORE" >/dev/null 2>&1 || rc=$?
  now=$(scope_now)
  log_kv PTRACE_SCOPE_AFTER "$now"
  if [ "$now" = "$SCOPE_BEFORE" ] && [ "$rc" = 0 ]; then
    log_kv SCOPE_RESTORE_OK 1
    SCOPE_CHANGED=0
  else
    SCOPE_RESTORE_OK=0
    log_kv SCOPE_RESTORE_OK 0
    echo "FATAL: ptrace_scope 未恢复（now=$now want=$SCOPE_BEFORE）——立刻手工 sysctl -w kernel.yama.ptrace_scope=1" >&2
  fi
}

cleanup() {
  local rc=$?
  restore_scope
  [ "${SCOPE_CHANGED:-0}" = 0 ] || rc=20
  local p
  for p in ${TARGET_PIDS:-}; do
    kill -CONT "$p" 2>/dev/null || true
    kill "$p" 2>/dev/null || true
  done
  if [ -n "${XVFB_PID:-}" ]; then
    kill -CONT "$XVFB_PID" 2>/dev/null || true
    kill "$XVFB_PID" 2>/dev/null || true
    wait "$XVFB_PID" 2>/dev/null || true
  fi
  if [ -n "${CLEANUP_DISPLAY:-}" ]; then
    rm -f "/tmp/.X11-unix/X${CLEANUP_DISPLAY#:}" "/tmp/.X${CLEANUP_DISPLAY#:}-lock" 2>/dev/null || true
  fi
  exit "$rc"
}
trap cleanup EXIT INT TERM

# ---------- 模式：detect ----------

do_detect() {
  mkdir -p "$OUT" || exit 16
  SUMMARY="$OUT/summary.txt"; : > "$SUMMARY"
  local pid=${PID:-$(server_pid_for_display "$DISPLAY_TARGET")}
  local drc
  drc=$(probe_display "$DISPLAY_TARGET")
  log_kv MODE detect
  log_kv TS "$(now_iso)"
  log_kv DISPLAY "$DISPLAY_TARGET"
  log_kv SERVER_PID "${pid:-NONE}"
  log_kv XDPYINFO_RC "$drc"
  [ "$DISPLAY_TARGET" = ":10" ] && log_kv X10_RC "$drc"
  if [ -n "$pid" ]; then
    snap_proc "$pid" DET "$OUT"
    kernel_stacks "$pid" DET "$OUT"
    log_kv SERVER_STATE "$(pget "$OUT/proc-DET.txt" STATE)"
    log_kv SERVER_WCHAN "$(pget "$OUT/proc-DET.txt" WCHAN)"
    log_kv SERVER_THREADS "$(pget "$OUT/proc-DET.txt" NTHREADS)"
    if grep -q 'Permission denied\|权限不够' "$OUT/kernel-DET.txt" 2>/dev/null; then
      log_kv KERNEL_PRIV 0
    else
      log_kv KERNEL_PRIV 1
    fi
  fi
  local v code
  if [ "$drc" = 0 ]; then v=RESPONSIVE; code=0; else v=NO_RESPONSE; code=0; fi
  log_kv VERDICT "$v"
  log_kv EXIT "$code"
  echo "VERDICT=$v"
  echo "EXIT=$code"
  return "$code"
}

# ---------- 模式：selftest（私有 :5x，不碰 :10） ----------

start_xvfb() {
  local d=$1
  Xvfb "$d" -screen 0 800x600x24 -dpi 96 -ac > "$OUT/xvfb.log" 2>&1 &
  XVFB_PID=$!
  CLEANUP_DISPLAY=$d
  local i
  for i in $(seq 1 50); do
    [ "$(probe_display "$d")" = 0 ] && return 0
    sleep 0.1
  done
  return 1
}

pick_display() {
  local n
  for n in 57 56 58 59; do
    [ -e "/tmp/.X11-unix/X$n" ] && continue
    echo ":$n"; return 0
  done
  echo ""
}

start_target() { # outdir mode
  local dir=$1 mode=$2
  "$OUT/selftest-target" "$mode" > "$dir/target.log" 2>&1 &
  local p=$!
  TARGET_PIDS="$TARGET_PIDS $p"
  local i
  for i in $(seq 1 50); do
    [ -s "$dir/target.log" ] && { echo "$p"; return 0; }
    sleep 0.05
  done
  echo "$p"
}

run_case() { # label pid drc expect
  local label=$1 pid=$2 drc=$3 expect=$4
  local cdir="$OUT/case-$label"
  mkdir -p "$cdir"
  collect_case "$cdir" "$pid" "$GAP"
  judge_case "$cdir" "$drc" "$pid" >/dev/null 2>&1 || true
  local got ok=0
  got=$(pget "$cdir/judge.txt" VERDICT)
  [ "$got" = "$expect" ] && ok=1
  [ "$ok" = 1 ] || ALL_OK=0
  printf 'CASE=%s PID=%s DETECT_RC=%s EXPECT=%s GOT=%s OK=%s\n' "$label" "$pid" "$drc" "$expect" "$got" "$ok" >> "$OUT/selftest-result.txt"
}

do_selftest() {
  mkdir -p "$OUT" || exit 16
  SUMMARY="$OUT/summary.txt"; : > "$SUMMARY"
  local res="$OUT/selftest-result.txt"; : > "$res"
  log_kv MODE selftest
  log_kv TS "$(now_iso)"
  log_kv GAP "$GAP"

  local miss=""
  command -v gdb >/dev/null 2>&1 || miss="$miss gdb"
  command -v gcc >/dev/null 2>&1 || miss="$miss gcc"
  command -v Xvfb >/dev/null 2>&1 || miss="$miss Xvfb"
  command -v xdpyinfo >/dev/null 2>&1 || miss="$miss xdpyinfo"
  [ -z "$miss" ] || die "缺工具:$miss"

  cat > "$OUT/selftest-target.c" <<'CEOF'
/* PM-0115 selftest target: 一个真用户态死锁 + 一个空闲 epoll 停放 + 一个不可附加对照。
 * build: gcc -std=c11 -O0 -g -Wall -Wextra -Wpedantic -pthread -o selftest-target selftest-target.c
 * usage: selftest-target deadlock|idle|noptr
 */
#define _GNU_SOURCE
#include <errno.h>
#include <pthread.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/epoll.h>
#include <sys/prctl.h>
#include <unistd.h>

static pthread_mutex_t mu_a = PTHREAD_MUTEX_INITIALIZER;
static pthread_mutex_t mu_b = PTHREAD_MUTEX_INITIALIZER;

static void *lock_ab(void *arg)
{
    (void)arg;
    pthread_mutex_lock(&mu_a);
    usleep(200000);
    pthread_mutex_lock(&mu_b);
    pthread_mutex_unlock(&mu_b);
    pthread_mutex_unlock(&mu_a);
    return NULL;
}

static void *lock_ba(void *arg)
{
    (void)arg;
    pthread_mutex_lock(&mu_b);
    usleep(200000);
    pthread_mutex_lock(&mu_a);
    pthread_mutex_unlock(&mu_a);
    pthread_mutex_unlock(&mu_b);
    return NULL;
}

int main(int argc, char **argv)
{
    const char *mode = (argc > 1) ? argv[1] : "deadlock";

    if (strcmp(mode, "noptr") != 0) {
        if (prctl(PR_SET_PTRACER, PR_SET_PTRACER_ANY, 0, 0, 0) != 0) {
            perror("prctl");
            return 1;
        }
    }

    if (strcmp(mode, "idle") == 0) {
        int ep = epoll_create1(0);
        struct epoll_event ev;
        if (ep < 0) {
            perror("epoll_create1");
            return 1;
        }
        memset(&ev, 0, sizeof ev);
        printf("idle-parked\n");
        fflush(stdout);
        for (;;) {
            if (epoll_wait(ep, &ev, 1, -1) < 0 && errno != EINTR) {
                perror("epoll_wait");
                return 1;
            }
        }
    }

    {
        pthread_t t1, t2;
        if (pthread_create(&t1, NULL, lock_ab, NULL) != 0) {
            return 1;
        }
        if (pthread_create(&t2, NULL, lock_ba, NULL) != 0) {
            return 1;
        }
        printf("threads-started mode=%s\n", mode);
        fflush(stdout);
        pthread_join(t1, NULL);
        pthread_join(t2, NULL);
    }
    printf("unreachable\n");
    return 0;
}
CEOF

  local cflags="-std=c11 -O0 -g -Wall -Wextra -Wpedantic -pthread"
  # shellcheck disable=SC2086
  gcc $cflags -o "$OUT/selftest-target" "$OUT/selftest-target.c" > "$OUT/gcc.log" 2>&1 || die "gcc 失败（见 $OUT/gcc.log）"
  log_kv GCC_CMD "gcc $cflags -o selftest-target selftest-target.c"
  log_kv GCC_BIN_SHA "$(sha256sum "$OUT/selftest-target" | cut -d' ' -f1)"

  local d
  d=$(pick_display)
  [ -n "$d" ] || die "无空闲显示号（:56–:59）"
  log_kv PRIVATE_DISPLAY "$d"
  start_xvfb "$d" || die "Xvfb $d 起不来（见 $OUT/xvfb.log）"
  log_kv XVFB_PID "$XVFB_PID"
  log_kv XVFB_RESPONSIVE "$(probe_display "$d")"

  # case-1: 显示有应答（绿）
  printf 'CASE=responsive EXPECT=0 GOT=%s OK=%s\n' "$(probe_display "$d")" "$([ "$(probe_display "$d")" = 0 ] && echo 1 || echo 0)" >> "$res"
  [ "$(probe_display "$d")" = 0 ] || ALL_OK=0

  # case-2: SIGSTOP 的 X（应判 PROCESS_STOPPED_NOT_STUCK，不是死锁）
  kill -STOP "$XVFB_PID" 2>/dev/null
  sleep 0.3
  run_case stopped-x "$XVFB_PID" 124 PROCESS_STOPPED_NOT_STUCK
  kill -CONT "$XVFB_PID" 2>/dev/null
  sleep 0.2

  # case-3: 真用户态两锁死锁（应判 USERSPACE_LOCK_STUCK，且 #0 帧两样本一致）
  local tdir="$OUT/case-deadlock" tp
  mkdir -p "$tdir"
  tp=$(start_target "$tdir" deadlock)
  sleep 1.0
  run_case deadlock "$tp" 124 USERSPACE_LOCK_STUCK
  printf 'CASE=deadlock LOCK_WAITERS=%s TOP_STABLE=%s\n' "$(pget "$tdir/judge.txt" LOCK_WAITERS)" "$(pget "$tdir/judge.txt" TOP_STABLE)" >> "$res"
  kill -CONT "$tp" 2>/dev/null; kill "$tp" 2>/dev/null || true

  # case-4: 空闲 epoll 停放（应判 X_IDLE_MAIN_LOOP，不是卡点）
  local idir="$OUT/case-idle" ip
  mkdir -p "$idir"
  ip=$(start_target "$idir" idle)
  sleep 0.5
  run_case idle-epoll "$ip" 124 X_IDLE_MAIN_LOOP
  kill -CONT "$ip" 2>/dev/null; kill "$ip" 2>/dev/null || true

  # case-5: 未开 PR_SET_PTRACER 的对照（attach 应被 Yama 拒，判 UNASSERTABLE 并标 ATTACH_DENIED）
  local ndir="$OUT/case-noptr" np
  mkdir -p "$ndir"
  np=$(start_target "$ndir" noptr)
  sleep 1.0
  run_case noptr "$np" 124 UNASSERTABLE
  printf 'CASE=noptr ATTACH_DENIED=%s FALLBACK=scope0_required\n' "$(grep -cE 'Could not attach to process|ptrace:' "$ndir/stack-A.txt" 2>/dev/null || true)" >> "$res"
  kill -CONT "$np" 2>/dev/null; kill "$np" 2>/dev/null || true

  # :10 未被碰的核对（只读）
  local x10rc
  x10rc=$(probe_display ":10")
  log_kv X10_RC "$x10rc"
  log_kv TOUCHED_X10 0
  log_kv :10_XVFB "$(pgrep -af 'Xvfb :10 ' 2>/dev/null | head -1 | tr '\n' ';')"

  local pass=FAIL
  [ "$ALL_OK" = 1 ] && pass=PASS
  log_kv SELFTEST "$pass"
  printf 'SELFTEST=%s\n' "$pass" >> "$res"
  if [ "$pass" = PASS ]; then
    log_kv EXIT 0
    echo "SELFTEST=PASS"
    echo "EXIT=0"
    return 0
  fi
  log_kv EXIT 4
  echo "SELFTEST=FAIL"
  echo "EXIT=4"
  return 4
}

# ---------- 入口 ----------

case "$MODE" in
  detect)
    while [ $# -gt 0 ]; do
      case "$1" in
        --display) DISPLAY_TARGET=$2; shift 2 ;;
        --pid) PID=$2; shift 2 ;;
        --out) OUT=$2; shift 2 ;;
        -h|--help) usage; exit 0 ;;
        *) die "未知参数 $1" ;;
      esac
    done
    [ -n "$OUT" ] || OUT="$HOME/deploy-artifacts/pm0115/detect-$(date +%Y%m%d-%H%M%S)"
    do_detect
    ;;
  selftest)
    while [ $# -gt 0 ]; do
      case "$1" in
        --out) OUT=$2; shift 2 ;;
        --gap) GAP=$2; shift 2 ;;
        -h|--help) usage; exit 0 ;;
        *) die "未知参数 $1" ;;
      esac
    done
    [ -n "$OUT" ] || OUT="$HOME/deploy-artifacts/pm0115/selftest-$(date +%Y%m%d-%H%M%S)"
    do_selftest
    ;;
  ""|-h|--help)
    usage; exit 0 ;;
  *)
    die "未知模式 $MODE（只认 detect|capture|selftest）" ;;
esac
