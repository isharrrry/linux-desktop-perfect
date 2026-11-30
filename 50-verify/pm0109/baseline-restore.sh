#!/usr/bin/env bash
# baseline-restore.sh —— 重启后用一条命令把「档 2 基线」恢复到位，再用前置门复验。
#
# 背景（运维 10:10 查实）：关闭窗口时应用把「最后视图」写进活动 profile 的 Startup.Profile，
# 重启后原样恢复。上一轮停在「文件状态」，所以重启出来就是「文件状态选中、History 未选中」——
# 与档 2 判据要求的起点（History 选中）相反。手动点一下只是当前实例临时状态，
# 下次关窗又会按当时视图保存，所以每次重启都要重新对齐。
#
# 做法：先跑前置门；已 PASS 就什么都不动。不 PASS 且判定为「视图反了」时，
#       真实点击一次原视图行（History），再用前置门复验。不做别的改动。
#
# 用法: bash baseline-restore.sh [--display :10] [--xauth PATH]
#                              [--expect 600x518+144,96] [--client-point 124,166] [--base-point 60,190]
# 退出码: 0=PASS(含修复后) 2=仍不满足
set -uo pipefail

TOOLS=/home/links-dev/netTest/GitProj/linux-desktop-perfect/50-verify/pm0109
DISP=:10
XAUTH=/home/links-dev/.Xauthority
EXPECT=600x518+144,96
CPT=124,166
BPT=60,190
TO=history

while [ $# -gt 0 ]; do
  case "$1" in
    --display) DISP=$2; shift 2 ;;
    --xauth) XAUTH=$2; shift 2 ;;
    --expect) EXPECT=$2; shift 2 ;;
    --client-point) CPT=$2; shift 2 ;;
    --base-point) BPT=$2; shift 2 ;;
    --to) TO=$2; shift 2 ;;
    -h|--help) sed -n '2,20p' "$0"; exit 0 ;;
    *) echo "未知参数: $1" >&2; exit 2 ;;
  esac
done

if [ "$TO" = "filestatus" ]; then TPT="$CPT"; CST=SELECTED_BLUE; BST=ROW_GREY; else TPT="$BPT"; CST=ROW_GREY; BST=SELECTED_BLUE; fi

run_preflight(){ bash "$TOOLS/tier2-preflight.sh" --display "$DISP" --xauth "$XAUTH" --client-state "$CST" --base-state "$BST" \
                 --expect "$EXPECT" --client-point "$CPT" --base-point "$BPT" 2>&1 | tail -1; }

P1=$(run_preflight)
echo "$P1"
case "$P1" in
  *preflight=PASS*) echo "BASELINE=OK 无需修复"; exit 0 ;;
esac

# 只有「视图反了」才自动修：目标行已选中、原视图行未选中
case "$P1" in
  *client_state=SELECTED_BLUE*|*base_state=SELECTED_BLUE*) : ;;
  *) echo "BASELINE=INVALID 两个视图行都不是选中蓝，不是可自动修复的形态，交人工"; exit 2 ;;
esac

WIDS=$(env DISPLAY=$DISP XAUTHORITY=$XAUTH xdotool search --onlyvisible --name Sourcetree 2>/dev/null)
BEST=""; BESTA=0
for w in $WIDS; do
  eval "$(env DISPLAY=$DISP XAUTHORITY=$XAUTH xdotool getwindowgeometry --shell "$w" 2>/dev/null)"
  A=$((WIDTH * HEIGHT))
  if [ "$A" -gt "$BESTA" ]; then BESTA=$A; BEST=$w; BX=$X; BY=$Y; fi
done
[ -n "$BEST" ] || { echo "BASELINE=INVALID no_window"; exit 2; }

SX=$((BX + ${TPT%,*})); SY=$((BY + ${TPT#*,}))
echo "RESTORE 目标视图=$TO 真实点击 client=$TPT screen=$SX,$SY"
env DISPLAY=$DISP XAUTHORITY=$XAUTH xdotool mousemove "$SX" "$SY" sleep 0.2 click 1 2>&1
sleep 2.5
P2=$(run_preflight)
case "$P2" in
  *preflight=PASS*) echo "$P2"; echo "BASELINE=RESTORED 已切到 $TO 并复验通过"; exit 0 ;;
esac
# 首帧可能还没重绘完（大肥鱼 11-19 经验：切换/重启后要等 1 秒再复采），再等 2 秒复采一次
echo "RECHECK 首次复采未通过，等 2s 复采"
sleep 2
P2=$(run_preflight)
echo "$P2"
case "$P2" in
  *preflight=PASS*) echo "BASELINE=RESTORED 已切到 $TO 并复验通过（复采）"; exit 0 ;;
  *) echo "BASELINE=STILL_INVALID 复采仍不满足，交人工"; exit 2 ;;
esac
