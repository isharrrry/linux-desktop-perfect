#!/bin/bash
# qa-stable-d0.sh —— 稳定帧门 + 档 0 机器行（质量侧）
#
# 11-19 修订：2 帧改 3 帧（1s 间隔、连续两对 AE=0），并要求进程已启动 ≥ --min-age 秒，
# 目的：把「标题栏菜单行晚稳定」这类中间态挡在门外（r1b 就栽在这，内容区 AE=0 但标题栏差 2,447）。
#
# 用法：
#   qa-stable-d0.sh --tag final-d0-r1b2-<pid> [--baseline <png>] [--deadline 90] [--min-age 60] [--frames 3]
set -u
export DISPLAY="${DISPLAY:-:10}"
export XAUTHORITY="${XAUTHORITY:-/home/links-dev/.Xauthority}"
TAG=""; BASE=/home/links-dev/deploy-artifacts/pm0109/d0/final-d0-r2-790720.win.png
DEADLINE=90; MINAGE=60; FRAMES=3
while [ $# -gt 0 ]; do
  case "$1" in
    --tag) TAG=$2; shift 2 ;;
    --baseline) BASE=$2; shift 2 ;;
    --deadline) DEADLINE=$2; shift 2 ;;
    --min-age) MINAGE=$2; shift 2 ;;
    --frames) FRAMES=$2; shift 2 ;;
    -h|--help) sed -n '2,14p' "$0"; exit 0 ;;
    *) echo "未知参数: $1" >&2; exit 2 ;;
  esac
done
[ -n "$TAG" ] || { echo "缺 --tag"; exit 2; }
OUT=/home/links-dev/deploy-artifacts/pm0109-table
mkdir -p "$OUT"

WID=$(xdotool search --onlyvisible --name SourceTree 2>/dev/null | head -1)
[ -n "${WID:-}" ] || { echo "STABLE=FAIL reason=no_window"; exit 3; }
PID=$(xdotool getwindowpid "$WID" 2>/dev/null || echo 0)
eval "$(xdotool getwindowgeometry --shell "$WID" 2>/dev/null)"
GEOM="${WIDTH:-?}x${HEIGHT:-?}+${X:-?},${Y:-?}"

shot(){ import -window root "$OUT/$TAG.f$1.root.png" 2>/dev/null
  convert "$OUT/$TAG.f$1.root.png" -crop "${WIDTH}x${HEIGHT}+${X}+${Y}" +repage "$OUT/$TAG.f$1.png" 2>/dev/null; }

cap(){ shot "$1"; }

T=0; STABLE=no; K=0; MAXAE=0; AGE=0
while [ "$T" -le "$DEADLINE" ]; do
  AGE=$(ps -o etimes= -p "$PID" 2>/dev/null | tr -d ' '); AGE=${AGE:-0}
  ok=1; prev=""
  i=1
  while [ "$i" -le "$FRAMES" ]; do
    cap "$i"
    k=$(identify -format %k "$OUT/$TAG.f$i.png" 2>/dev/null || echo 0)
    [ "${k:-0}" -gt 10 ] || ok=0; K=$k
    if [ -n "$prev" ]; then
      a=$(compare -metric AE "$OUT/$TAG.f$prev.png" "$OUT/$TAG.f$i.png" null: 2>&1 | head -1 | tr -dc '0-9'); a=${a:-1}
      [ "$a" -gt "$MAXAE" ] && MAXAE=$a
      [ "$a" = "0" ] || ok=0
    fi
    prev=$i
    sleep 1
    i=$((i+1))
  done
  if [ "$ok" = "1" ] && [ "$AGE" -ge "$MINAGE" ]; then STABLE=yes; break; fi
  T=$((T+1))
done
echo "STABLE=$STABLE colors=$K max_frame_ae=$MAXAE age_s=$AGE geom=$GEOM pid=$PID tries=$T frames=$FRAMES min_age=$MINAGE"
[ "$STABLE" = "yes" ] || { echo "STABLE=FAIL reason=unstable_or_too_young"; exit 4; }
cp -f "$OUT/$TAG.f$FRAMES.png" "$OUT/$TAG.win.png"

if [ -f "$BASE" ]; then
  BAE=$(compare -metric AE "$BASE" "$OUT/$TAG.win.png" null: 2>&1 | head -1 | tr -dc '0-9'); BAE=${BAE:-?}
  echo "VS_BASELINE_AE=$BAE baseline=$BASE"
fi
python3 /home/links-dev/deploy-artifacts/pm0109/qa-pointstate.py "$OUT/$TAG.win.png" 124 166 60 190

cd /home/links-dev/netTest/GitProj/linux-desktop-perfect/50-verify/pm0109 || exit 3
bash qa-stage4-table.sh --tier d0 --tag "$TAG" --run
exit $?
