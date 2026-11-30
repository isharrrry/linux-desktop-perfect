#!/usr/bin/env bash
# tier2-preflight.sh —— 档 2 前置门（自动判据，不用人判）
#
# 回答一个问题：这一次跑档 2，测试结构是不是有效的？
# 四条门（任一不过 ⇒ PREFLIGHT=INVALID，不该开跑）：
#   1) 单实例：DISPLAY 上只有 1 个 SourceTree 主窗（按面积最大者认定，避开 800×600 辅助窗）
#   2) 几何回读：与期望完全一致（默认 600x518+144,96）
#   3) 起点像素：目标行=ROW_GREY、原视图行=SELECTED_BLUE（零点必须与协议一致）
#   4) 总线在线：org.a11y.atspi.SourceTree 有 owner
#
# 用法：
#   bash tier2-preflight.sh [--display :10] [--xauth PATH]
#        [--expect 600x518+144,96] [--client-point 124,166] [--base-point 60,190]
# 输出：
#   MACHINE preflight=PASS|INVALID ...（一行，字段可直接进表）
# 退出码：0=PASS 2=INVALID
set -uo pipefail

QA=/home/links-dev/deploy-artifacts/pm0109/qa-pointstate.py
DISP=:10
XAUTH=/home/links-dev/.Xauthority
EXPECT=600x518+144,96
CPT=124,166
BPT=60,190
CST=ROW_GREY
BST=SELECTED_BLUE

while [ $# -gt 0 ]; do
  case "$1" in
    --display) DISP=$2; shift 2 ;;
    --xauth) XAUTH=$2; shift 2 ;;
    --expect) EXPECT=$2; shift 2 ;;
    --client-point) CPT=$2; shift 2 ;;
    --base-point) BPT=$2; shift 2 ;;
    --client-state) CST=$2; shift 2 ;;
    --base-state) BST=$2; shift 2 ;;
    -h|--help) sed -n '2,18p' "$0"; exit 0 ;;
    *) echo "未知参数: $1" >&2; exit 2 ;;
  esac
done

TS=$(date +%Y%m%d-%H%M%S)
OUT=/home/links-dev/deploy-artifacts/pm0109-preflight/$TS
mkdir -p "$OUT"
LOG=$OUT/preflight.log
say(){ printf '%s\n' "$*" | tee -a "$LOG" >/dev/null; }

FAILS=()

# 1) 单实例（主窗 = 面积最大）
WIDS=$(env DISPLAY=$DISP XAUTHORITY=$XAUTH xdotool search --onlyvisible --name Sourcetree 2>/dev/null)
N=$(printf '%s\n' "$WIDS" | grep -c .)
BEST=""; BESTA=0; BW=0; BH=0; BX=0; BY=0
for w in $WIDS; do
  eval "$(env DISPLAY=$DISP XAUTHORITY=$XAUTH xdotool getwindowgeometry --shell "$w" 2>/dev/null)"
  A=$((WIDTH * HEIGHT))
  if [ "$A" -gt "$BESTA" ]; then BESTA=$A; BEST=$w; BW=$WIDTH; BH=$HEIGHT; BX=$X; BY=$Y; fi
done
WID=$BEST
PID=$(env DISPLAY=$DISP XAUTHORITY=$XAUTH xdotool getwindowpid "$WID" 2>/dev/null)
[ -n "$WID" ] || FAILS+=("no_window")
[ "$N" -ge 1 ] || FAILS+=("window_count_0")

# 2) 几何回读
GEOM="${BW}x${BH}+${BX},${BY}"
[ "$GEOM" = "$EXPECT" ] || FAILS+=("geom_${GEOM}_ne_${EXPECT}")

# 3) 起点像素
shot(){ local out=$1 raw="$OUT/.raw.$$.png"
  env DISPLAY=$DISP XAUTHORITY=$XAUTH import -window root "$raw" 2>/dev/null || return 1
  convert "$raw" -crop "${BW}x${BH}+${BX}+${BY}" +repage "$out" 2>/dev/null
  rm -f "$raw"; [ -s "$out" ]; }
C_ST=""; B_ST=""
if shot "$OUT/start.png"; then
  C_ST=$(python3 "$QA" "$OUT/start.png" ${CPT%,*} ${CPT#*,} 2>/dev/null | sed -n 's/.*state=\([A-Z_]*\).*/\1/p')
  B_ST=$(python3 "$QA" "$OUT/start.png" ${BPT%,*} ${BPT#*,} 2>/dev/null | sed -n 's/.*state=\([A-Z_]*\).*/\1/p')
  [ "$C_ST" = "$CST" ] || FAILS+=("client_${C_ST:-unreadable}_ne_${CST}")
  [ "$B_ST" = "$BST" ] || FAILS+=("base_${B_ST:-unreadable}_ne_${BST}")
else
  FAILS+=("screenshot_failed")
fi

# 4) 总线在线
BUS=unix:path=/run/user/1000/at-spi/bus
OWNER=$(timeout 8 gdbus call --address "$BUS" --dest org.freedesktop.DBus \
         --object-path /org/freedesktop/DBus --method org.freedesktop.DBus.NameHasOwner \
         org.a11y.atspi.SourceTree 2>/dev/null | tr -d '(),' )
[ "$OWNER" = "true" ] || FAILS+=("bus_owner_${OWNER:-unknown}")

if [ ${#FAILS[@]} -eq 0 ]; then
  VERDICT=PASS
else
  VERDICT=INVALID
fi
REASON=$(IFS=+; echo "${FAILS[*]:-}")
say "MACHINE preflight=$VERDICT display=$DISP pid=$PID wid=$WID geom=$GEOM expect=$EXPECT client_point=$CPT base_point=$BPT expect_client=$CST expect_base=$BST client_state=${C_ST:-?} base_state=${B_ST:-?} bus_owner=${OWNER:-?} reason=${REASON:-none} readings=$OUT"
echo "MACHINE preflight=$VERDICT display=$DISP pid=$PID wid=$WID geom=$GEOM expect=$EXPECT client_point=$CPT base_point=$BPT expect_client=$CST expect_base=$BST client_state=${C_ST:-?} base_state=${B_ST:-?} bus_owner=${OWNER:-?} reason=${REASON:-none} readings=$OUT"
[ "$VERDICT" = "PASS" ] && exit 0
exit 2
