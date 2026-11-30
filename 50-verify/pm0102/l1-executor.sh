#!/usr/bin/env bash
# l1-executor.sh — L1（8 步真实路径）执行器 v2：按视图定位 + 每步验证 + 不可达不顶替
#
# 背景：旧 L1 用一套坐标硬套所有视图，切到 History/提交页后坐标全错，读数变成
# "负载没生效"的假数据。本执行器：
#   1) 每个视图（文件状态 / History / 提交页）各有自己的锚点，不共用一套；
#   2) 每笔操作前后截图比对，无变化记 UNREACHABLE 并存图，**不换别的视图坐标顶替**；
#   3) 坐标还没从实拍量取的，明确记 COORDS_MISSING，不猜。
#
# 用法：
#   bash l1-executor.sh --display :10 --window 0x03200008
#   bash l1-executor.sh --dry-run
# 输出：/home/links-dev/deploy-artifacts/pm0102-fixture/l1-<ts>/{steps.log,step*-*.png}
#
# 坐标：客户区坐标；脚本自动从 xwininfo 取窗口左上角偏移。

set -uo pipefail
DISP=":10"; WID=""; OUT=""; DRY=0; WX=""; WY=""; GEOM="600x518"

while [ $# -gt 0 ]; do
  case "$1" in
    --display) DISP=$2; shift 2 ;;
    --window) WID=$2; shift 2 ;;
    --out) OUT=$2; shift 2 ;;
    --geometry) GEOM=$2; shift 2 ;;
    --dry-run) DRY=1; shift ;;
    -h|--help) sed -n '2,18p' "$0"; exit 0 ;;
    *) echo "未知参数: $1" >&2; exit 2 ;;
  esac
done

TS=$(date +%Y%m%d-%H%M%S)
OUT=${OUT:-/home/links-dev/deploy-artifacts/pm0102-fixture/l1-$TS}
mkdir -p "$OUT"
LOG="$OUT/steps.log"

# ── 视图锚点表（客户区坐标，两套几何不可混用）──────────────────────
# 600×518：系统与底层 11-18 从 :10 实例 417566 实拍（/tmp/l1-coords.png）
# max    ：质量 11-18 在 :10 最大化 1600×973 下实拍并验证生效
case "$GEOM" in
  600x518)
    A_PROJECT_TAB="40,40";   A_COMMIT="32,75";  A_FILE_STATUS="60,131"
    A_HISTORY="60,157";      A_STAGE_ALL="289,474"
    A_FIRST_STAGED="250,400";A_UNSTAGE_ALL="257,373"
    ;;
  max|1600x973)
    A_PROJECT_TAB="47,47";   A_COMMIT="34,75";  A_FILE_STATUS="60,169"
    A_HISTORY="60,199";      A_STAGE_ALL="775,512"
    A_FIRST_STAGED="253,193";A_UNSTAGE_ALL="780,167"
    ;;
  *) echo "未知几何: $GEOM（支持 600x518 / max）" >&2; exit 2 ;;
esac

say(){ printf '== %s\n' "$*"; }
log(){ echo "$*" | tee -a "$LOG"; }
snap(){ DISPLAY=$DISP import -window root "$1" 2>/dev/null; }
sha(){ sha256sum "$1" 2>/dev/null | cut -d' ' -f1; }

# 探针：窗口是否还在（第 8 步关窗口用）
win_alive(){ DISPLAY=$DISP xwininfo -id "$WID" >/dev/null 2>&1; }

click_at(){ DISPLAY=$DISP xdotool mousemove "$((WX+$1))" "$((WY+$2))" click 1 2>/dev/null; }

run_step(){ # $1=step 名；其余=命令
  local step=$1; shift
  local b="$OUT/$step-before.png" a="$OUT/$step-after.png"
  snap "$b"
  "$@" >/dev/null 2>&1
  sleep 0.9
  snap "$a"
  local s1 s2; s1=$(sha "$b"); s2=$(sha "$a")
  if [ -z "$s1" ] || [ -z "$s2" ]; then log "STEP $step UNREACHABLE reason=shot_failed"; return 1; fi
  if [ "$s1" = "$s2" ]; then log "STEP $step UNREACHABLE reason=no_visual_change"; return 1; fi
  log "STEP $step OK"; return 0
}

click_anchor(){ # $1=锚点 "dx,dy"
  [ -z "$1" ] && return 1
  click_at "${1%,*}" "${1#*,}"
  return 0
}

do_view_step(){ # $1=step名 $2=锚点名 $3=锚点值
  local step=$1 name=$2 anchor=$3
  if [ -z "$anchor" ]; then log "STEP $step COORDS_MISSING（$name 未量取，不猜不顶替）"; return 1; fi
  run_step "$step" click_anchor "$anchor"
}

: > "$LOG"
log "L1 executor ts=$TS display=$DISP wid=${WID:-<none>}"

if [ "$DRY" = "1" ]; then
  cat <<EOF
--- L1 8 步（dry-run，几何 $GEOM，客户区坐标）---
1 fullscreen    : wmctrl -i -r <WID> -b toggle,fullscreen
2 项目 tab      : $A_PROJECT_TAB
3 History       : $A_HISTORY
4 提交页        : $A_COMMIT （工具栏「提交」按钮；600×518 布局无独立提交页签，按 UNREACHABLE 记）
5 暂存所有      : $A_STAGE_ALL
6 第一个暂存项  : $A_FIRST_STAGED
7 取消所有暂存  : $A_UNSTAGE_ALL
8 关窗口        : wmctrl -i -c <WID>（判据：窗口消失）
附：文件状态 nav=$A_FILE_STATUS（视图切换用）
每步：截图→动作→截图→sha 比对；无变化=UNREACHABLE reason=no_visual_change，不顶替。
两套几何坐标互不通用，跑前用 --geometry 选对。
EOF
  exit 0
fi

[ -n "$WID" ] || { echo "FATAL 缺 --window"; exit 2; }
DISPLAY=$DISP timeout 3 xdpyinfo >/dev/null 2>&1 || { echo "FATAL display $DISP 不可用"; exit 2; }
G=$(DISPLAY=$DISP xwininfo -id "$WID" 2>/dev/null) || { echo "FATAL 窗口 $WID 不存在"; exit 2; }
WX=${WX:-$(echo "$G" | awk '/Absolute upper-left X/{print $4}')}
WY=${WY:-$(echo "$G" | awk '/Absolute upper-left Y/{print $4}')}
log "resolved offset=$WX,$WY"

say "1/8 全屏"
run_step step1_fullscreen env DISPLAY=$DISP wmctrl -i -r "$WID" -b toggle,fullscreen || true

say "2/8 项目 tab"
do_view_step step2_project_tab project_tab "$A_PROJECT_TAB" || true

say "3/8 History"
do_view_step step3_history history "$A_HISTORY" || true

say "4/8 提交页"
do_view_step step4_commit commit_button "$A_COMMIT" || true

say "5/8 暂存所有"
do_view_step step5_stage_all stage_all "$A_STAGE_ALL" || true

say "6/8 第一个暂存项"
do_view_step step6_first_staged first_staged "$A_FIRST_STAGED" || true

say "7/8 取消所有暂存"
do_view_step step7_unstage_all unstage_all "$A_UNSTAGE_ALL" || true

say "8/8 关窗口"
if win_alive; then
  DISPLAY=$DISP wmctrl -i -c "$WID" 2>/dev/null
  sleep 2
  if win_alive; then log "STEP step8_close UNREACHABLE reason=window_still_alive"; else log "STEP step8_close OK（窗口已消失）"; fi
else
  log "STEP step8_close SKIP reason=window_already_gone"
fi

say "汇总"
awk '{print}' "$LOG" | grep -c "OK" | xargs -I{} echo "OK 步数={}"
grep -c "UNREACHABLE" "$LOG" | xargs -I{} echo "UNREACHABLE 步数={}"
grep -c "COORDS_MISSING" "$LOG" | xargs -I{} echo "COORDS_MISSING 步数={}"
echo "READINGS=$OUT"
