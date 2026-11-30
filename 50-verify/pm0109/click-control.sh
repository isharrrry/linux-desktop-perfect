#!/usr/bin/env bash
# click-control.sh —— 控制实验：用真实 X11 指针点击（xdotool mousemove+click）点同一目标行，
# 与档 2 的 shim 合成点击（WM_LBUTTONDOWN/UP，无 WM_MOUSEMOVE）对照。
#
# 目的：切开两种可能
#   A) 应用侧根本不会因这个点击切页（控件/命中测试问题）
#   B) 应用能切，但 shim 的合成点击不被执行为用户点击（候选① 缺 WM_MOUSEMOVE）
#
# 判据：目标行窗口坐标点 before=ROW_GREY、after=SELECTED_BLUE 即「应用能切」。
#
# 用法：bash click-control.sh [--display :10] [--screen-point 268,262] [--client-point 124,166]
set -uo pipefail

TOOLS=/home/links-dev/netTest/GitProj/linux-desktop-perfect/50-verify/pm0109
QA=/home/links-dev/deploy-artifacts/pm0109/qa-pointstate.py
DISP=:10
XAUTH=/home/links-dev/.Xauthority
SPT=""; CPT=""

while [ $# -gt 0 ]; do
  case "$1" in
    --display) DISP=$2; shift 2 ;;
    --xauth) XAUTH=$2; shift 2 ;;
    --screen-point) SPT=$2; shift 2 ;;
    --client-point) CPT=$2; shift 2 ;;
    -h|--help) sed -n '2,20p' "$0"; exit 0 ;;
    *) echo "未知参数: $1" >&2; exit 2 ;;
  esac
done

TS=$(date +%Y%m%d-%H%M%S)
OUT=/home/links-dev/deploy-artifacts/pm0109-control/$TS
mkdir -p "$OUT"
LOG=$OUT/steps.log
say(){ printf '== %s\n' "$*" | tee -a "$LOG"; }

WIDS=$(env DISPLAY=$DISP XAUTHORITY=$XAUTH xdotool search --onlyvisible --name Sourcetree 2>/dev/null)
N=$(printf '%s\n' "$WIDS" | grep -c .)
say "display=$DISP 主窗候选数=$N"
[ "$N" -ge 1 ] || { say "CTRL=BLOCKED reason=no_window"; echo "READINGS=$OUT"; exit 2; }
# 主窗 = 面积最大的那个（应用有 4 个 800x600 隐藏辅助窗）
BEST=""; BESTA=0
for w in $WIDS; do
  eval "$(env DISPLAY=$DISP XAUTHORITY=$XAUTH xdotool getwindowgeometry --shell "$w" 2>/dev/null)"
  A=$((WIDTH * HEIGHT))
  if [ "$A" -gt "$BESTA" ]; then BESTA=$A; BEST=$w; BW=$WIDTH; BH=$HEIGHT; BX=$X; BY=$Y; fi
done
WID=$BEST
PID=$(env DISPLAY=$DISP XAUTHORITY=$XAUTH xdotool getwindowpid "$WID" 2>/dev/null)
say "主窗 WID=$WID PID=$PID geom=${BW}x${BH}+${BX},${BY}"
[ -n "$SPT" ] || SPT="$((BX + 124)),$((BY + 166))"
[ -n "$CPT" ] || CPT="124,166"
say "真实点击屏幕点=$SPT 目标行窗口点=$CPT"

shot(){
  local out=$1 raw="$OUT/.raw.$$.png"
  env DISPLAY=$DISP XAUTHORITY=$XAUTH import -window root "$raw" 2>/dev/null
  [ -s "$raw" ] || return 1
  convert "$raw" -crop "${BW}x${BH}+${BX}+${BY}" +repage "$out" 2>/dev/null
  rm -f "$raw"
  [ -s "$out" ]
}

shot "$OUT/before.png" || { say "CTRL=BLOCKED reason=before_shot_failed"; echo "READINGS=$OUT"; exit 2; }
say "before 截图完成"
python3 "$QA" "$OUT/before.png" ${CPT%,*} ${CPT#*,} 2>/dev/null | tee -a "$LOG"

say "真实 X11 点击：mousemove $SPT + click 1"
env DISPLAY=$DISP XAUTHORITY=$XAUTH xdotool mousemove "${SPT%,*}" "${SPT#*,}" sleep 0.15 click 1 2>&1 | tee -a "$LOG"
sleep 1.5
shot "$OUT/after.png" || { say "CTRL=BLOCKED reason=after_shot_failed"; echo "READINGS=$OUT"; exit 2; }
python3 "$QA" "$OUT/after.png" ${CPT%,*} ${CPT#*,} 2>/dev/null | tee -a "$LOG"

CMP=$(python3 "$TOOLS/viewstate.py" compare "$OUT/before.png" "$OUT/after.png" \
      --rect "0,0,$((BW/2)),$BH" --point "$CPT" 2>&1)
echo "$CMP" | tee -a "$LOG"
PD=$(python3 "$TOOLS/pixdiff.py" "$OUT/before.png" "$OUT/after.png" --content-y 103 2>&1)
echo "$PD" | tee -a "$LOG"

B_ST=$(python3 "$QA" "$OUT/before.png" ${CPT%,*} ${CPT#*,} 2>/dev/null | sed -n 's/.*state=\([A-Z_]*\).*/\1/p')
A_ST=$(python3 "$QA" "$OUT/after.png"  ${CPT%,*} ${CPT#*,} 2>/dev/null | sed -n 's/.*state=\([A-Z_]*\).*/\1/p')
CAE=$(printf "%s\n" "$PD" | sed -n "s/.*CONTENT y>=\([0-9]*\) AE=\([0-9]*\).*/\2/p")
BANDS_B=$(printf "%s\n" "$CMP" | sed -n "s/^BANDS_BEFORE=//p")
BANDS_A=$(printf "%s\n" "$CMP" | sed -n "s/^BANDS_AFTER=//p")
say "目标行状态 before=$B_ST after=$A_ST content_ae=${CAE:-?}"
say "MACHINE display=$DISP pid=$PID wid=$WID geom=${BW}x${BH}+${BX},${BY} screen_point=$SPT client_point=$CPT before=$B_ST after=$A_ST content_ae=${CAE:-?} bands_before=$BANDS_B bands_after=$BANDS_A"
if [ "$A_ST" = "SELECTED_BLUE" ]; then
  say "CTRL=APP_SWITCHES 真实点击能让目标行变选中蓝 ⇒ 应用侧能切页；缺口在 shim 合成点击链"
else
  say "CTRL=APP_NO_SWITCH 真实点击也没让目标行变蓝 ⇒ 不是注入链问题，查控件/命中测试"
fi
echo "READINGS=$OUT"
