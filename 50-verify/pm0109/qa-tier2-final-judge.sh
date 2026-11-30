#!/usr/bin/env bash
# qa-tier2-final-judge.sh — 档 2 最终判定（质量侧，只读；不改任何现场）
#
# 判据（大肥鱼 11-19 定 + 质量预登记协议）：
#   1) 截图必须是 600×518 客户区裁剪（不是 625×540 全窗图）；
#   2) before 目标点 ROW_GREY、after 目标点 SELECTED_BLUE；
#   3) 内容区（x≥270,y≥103）AE ≥ --min-ae（默认 5000）；
#   4) 进程存活（kill -0 PID，PID 必须非 0）；
#   5) 日志：最新一条 [ATSPI-XTEST] 行必须满足 screen-origin=client、warp_screen==bounds_screen、
#      且 client == 目标点；该次没有 “ACTION_XY 兜底” 行（有则整次 INVALID）。
#
# 用法：
#   qa-tier2-final-judge.sh --run <run_dir> --pid <pid> [--app-log /home/links-dev/app-x10.log] \
#        [--target 124,166] [--history 60,190] [--min-ae 5000] [--window 600x518]
set -uo pipefail

RUN=""; PID=""; APPLOG=/home/links-dev/app-x10.log
TP="124,166"; HP="60,190"; MINAE=5000; WIN="600x518"
PS=/home/links-dev/deploy-artifacts/pm0109/qa-pointstate.py

while [ $# -gt 0 ]; do
  case "$1" in
    --run) RUN=$2; shift 2 ;;
    --pid) PID=$2; shift 2 ;;
    --app-log) APPLOG=$2; shift 2 ;;
    --target) TP=$2; shift 2 ;;
    --history) HP=$2; shift 2 ;;
    --min-ae) MINAE=$2; shift 2 ;;
    --window) WIN=$2; shift 2 ;;
    -h|--help) sed -n '2,20p' "$0"; exit 0 ;;
    *) echo "未知参数: $1" >&2; exit 2 ;;
  esac
done
[ -n "$RUN" ] || { echo "缺 --run"; exit 2; }
B="$RUN/before.png"; A="$RUN/after.png"
[ -s "$B" ] && [ -s "$A" ] || { echo "NO_SHOTS run=$RUN"; exit 2; }

fail=0; reasons=""
add(){ reasons="$reasons${reasons:+","}$1"; fail=1; }

# 1) 尺寸必须是客户区裁剪
BS=$(identify -format "%wx%h" "$B" 2>/dev/null); AS=$(identify -format "%wx%h" "$A" 2>/dev/null)
[ "$BS" = "$WIN" ] || add "before_size_${BS}_ne_${WIN}"
[ "$AS" = "$WIN" ] || add "after_size_${AS}_ne_${WIN}"

# 2) 点位
TX=${TP%,*}; TY=${TP#*,}; HX=${HP%,*}; HY=${HP#*,}
PB=$(python3 "$PS" "$B" "$TX" "$TY" 2>/dev/null | sed -n 's/.*state=\([A-Z_]*\).*/\1/p' | tail -1)
PA=$(python3 "$PS" "$A" "$TX" "$TY" 2>/dev/null | sed -n 's/.*state=\([A-Z_]*\).*/\1/p' | tail -1)
HB=$(python3 "$PS" "$B" "$HX" "$HY" 2>/dev/null | sed -n 's/.*state=\([A-Z_]*\).*/\1/p' | tail -1)
HA=$(python3 "$PS" "$A" "$HX" "$HY" 2>/dev/null | sed -n 's/.*state=\([A-Z_]*\).*/\1/p' | tail -1)
[ "$PB" = "ROW_GREY" ] || add "before_target_${PB:-missing}_ne_ROW_GREY"
[ "$PA" = "SELECTED_BLUE" ] || add "after_target_${PA:-missing}_ne_SELECTED_BLUE"

# 3) 内容区 AE
W=${WIN%x*}; H=${WIN#*x}
CW=$(( W - 270 )); CH=$(( H - 103 ))
convert "$B" -crop "${CW}x${CH}+270+103" +repage "$RUN/.judge-b.png" 2>/dev/null
convert "$A" -crop "${CW}x${CH}+270+103" +repage "$RUN/.judge-a.png" 2>/dev/null
AE=$(compare -metric AE "$RUN/.judge-b.png" "$RUN/.judge-a.png" null: 2>&1 | head -1 | tr -dc '0-9')
AE=${AE:-0}
[ "$AE" -ge "$MINAE" ] || add "content_ae_${AE}_lt_${MINAE}"
rm -f "$RUN/.judge-b.png" "$RUN/.judge-a.png"

# 4) 进程存活
ALIVE=no
if [ -n "$PID" ] && [ "$PID" != "0" ] && kill -0 "$PID" 2>/dev/null; then ALIVE=yes; else add "process_dead_or_no_pid"; fi

# 5) 日志：三数自洽 + client==目标点 + 无兜底
XLINE=$(grep -a "\[ATSPI-XTEST\]" "$APPLOG" 2>/dev/null | tail -1)
XYFB=$(tail -n 400 "$APPLOG" 2>/dev/null | grep -ac "ACTION_XY 兜底")
C3="missing"; CLI=""
if [ -n "${XLINE:-}" ]; then
  SCR=$(printf '%s' "$XLINE" | sed -n 's/.*bounds_screen=\([0-9-]*,[0-9-]*\).*/\1/p')
  ORG=$(printf '%s' "$XLINE" | sed -n 's/.*origin=\([0-9-]*,[0-9-]*\).*/\1/p')
  CLI=$(printf '%s' "$XLINE" | sed -n 's/.*client=\([0-9-]*,[0-9-]*\).*/\1/p')
  WAR=$(printf '%s' "$XLINE" | sed -n 's/.*warp_screen=\([0-9-]*,[0-9-]*\).*/\1/p')
  SX=${SCR%,*}; SY=${SCR#*,}; OX=${ORG%,*}; OY=${ORG#*,}
  if [ "$((SX-OX)),$((SY-OY))" = "$CLI" ] && [ "$WAR" = "$SCR" ] && [ "$CLI" = "$TP" ]; then C3="ok"; else C3="mismatch"; fi
  [ "$C3" = "ok" ] || add "c3_${C3}"
else
  add "c3_xtest_line_missing"
fi
[ "${XYFB:-0}" -eq 0 ] || add "action_xy_fallback_present"

V=FAIL; [ "$fail" -eq 0 ] && V=PASS
printf '{"run":"%s","pid":"%s","before_size":"%s","after_size":"%s","target_before":"%s","target_after":"%s","history_before":"%s","history_after":"%s","content_ae":%s,"min_ae":%s,"alive":"%s","c3":"%s","c3_client":"%s","action_xy_fallback":%s,"verdict":"%s","reasons":"%s"}\n' \
  "$RUN" "$PID" "$BS" "$AS" "$PB" "$PA" "$HB" "$HA" "$AE" "$MINAE" "$ALIVE" "$C3" "$CLI" "${XYFB:-0}" "$V" "${reasons:-ok}" | tee "$RUN/qa-judge.json"
echo "TIER2_JUDGE=$V reasons=${reasons:-ok}"
[ "$V" = "PASS" ] && exit 0 || exit 1
