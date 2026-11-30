#!/usr/bin/env bash
# tier0-consistency.sh — PM-0109 档0 验收：ATSPI=1 下窗口正常、UI 不卡死、N 次一致
#
# 判据（大肥鱼 11-18 定）：
#   ① 每次都能出窗口（记录耗时）
#   ② 进程存活，且 UI 不卡死：X 层响应 <2s（xdotool getwindowgeometry）+ 截图成功
#   ③ N 次枚举的节点数一致（±0）
# 任一不满足 → 该次 FAIL；三次里有 FAIL → 整体 FAIL，不写通过。
#
# 用法：
#   bash tier0-consistency.sh                      # 默认私有 FX + :482 + 3 次
#   bash tier0-consistency.sh --runs 3 --fx /home/links-dev/fx-private/dotnet --display :482
#   bash tier0-consistency.sh --shim /path/to/libwpfwin32.so
# 输出：/home/links-dev/deploy-artifacts/pm0109-tier0/<ts>/{runN.log,summary.txt}

set -uo pipefail
FX=/home/links-dev/fx-private/dotnet
DISP=:482
APP=/home/links-dev/stpkg/SourceTree/app-3.4.15
REPO=/tmp/stgit
RUNS=3
SHIM=""

while [ $# -gt 0 ]; do
  case "$1" in
    --fx) FX=$2; shift 2 ;;
    --display) DISP=$2; shift 2 ;;
    --app) APP=$2; shift 2 ;;
    --repo) REPO=$2; shift 2 ;;
    --runs) RUNS=$2; shift 2 ;;
    --shim) SHIM=$2; shift 2 ;;
    -h|--help) sed -n '2,16p' "$0"; exit 0 ;;
    *) echo "未知参数: $1" >&2; exit 2 ;;
  esac
done

NAT="$FX/shared/Microsoft.WindowsDesktop.App/10.0.11"
[ -n "$SHIM" ] || SHIM="$NAT/libwpfwin32.so"
TS=$(date +%Y%m%d-%H%M%S)
OUT=/home/links-dev/deploy-artifacts/pm0109-tier0/$TS
mkdir -p "$OUT"
SUMMARY="$OUT/summary.txt"

say(){ printf '== %s\n' "$*" | tee -a "$SUMMARY"; }
log(){ echo "$*" | tee -a "$SUMMARY"; }

[ -f "$SHIM" ] || { echo "FATAL 缺 shim: $SHIM"; exit 2; }
[ -f "$APP/SourceTree.exe" ] || { echo "FATAL 缺 app"; exit 2; }

# 确保 X + WM
if ! timeout 5 xdpyinfo -display "$DISP" >/dev/null 2>&1; then
  Xvfb "$DISP" -screen 0 1600x1000x24 -nolisten tcp -ac >"$OUT/xvfb.log" 2>&1 &
  echo $! >> "$OUT/.pids"; sleep 3
fi
DISPLAY=$DISP timeout 3 wmctrl -m >/dev/null 2>&1 || { DISPLAY=$DISP openbox >"$OUT/openbox.log" 2>&1 & echo $! >> "$OUT/.pids"; sleep 2; }

log "tier0 consistency ts=$TS runs=$RUNS shim=$(sha256sum "$SHIM" | cut -c1-16) disp=$DISP"

FAIL=0
declare -a NODES
for i in $(seq 1 "$RUNS"); do
  RLOG="$OUT/run$i.log"; : > "$RLOG"
  cd "$APP" || exit 2
  T0=$(date +%s.%N)
  env DISPLAY=$DISP HOME=/home/links-dev PATH=/home/links-dev/bin:/usr/bin:/bin \
    DOTNET_ROOT=$FX DOTNET_ReadyToRun=0 LD_LIBRARY_PATH="$NAT/native:$NAT" \
    WPF_LINUX_WIN32_SHIM="$SHIM" WPF_LINUX_ATSPI=1 WPF_LINUX_PRESENT3=1 \
    WPF_LINUX_UI_FONT="Noto Sans CJK SC" \
    "$FX/dotnet" SourceTree.exe "$REPO" >>"$RLOG" 2>&1 &
  sleep 0
  APPPID=$!
  WIN=""; WIN_T=""
  for k in $(seq 1 45); do
    sleep 1
    kill -0 "$APPPID" 2>/dev/null || break
    WIN=$(DISPLAY=$DISP wmctrl -lp 2>/dev/null | awk '$NF=="Sourcetree" && $3>0 {print $1; exit}')
    [ -n "$WIN" ] && { WIN_T=$(awk -v a=$T0 -v b=$(date +%s.%N) 'BEGIN{printf "%.1f", b-a}'); break; }
  done
  if [ -z "$WIN" ]; then
    log "run$i FAIL no_window alive=$(kill -0 $APPPID 2>/dev/null && echo Y || echo N)"
    FAIL=1; kill -9 "$APPPID" 2>/dev/null; continue
  fi
  sleep 3
  # 不卡死检测：X 响应 <2s
  if timeout 2 env DISPLAY=$DISP xdotool getwindowgeometry "$WIN" >/dev/null 2>&1; then XOK=Y; else XOK=N; fi
  # 截图成功检测
  if timeout 5 env DISPLAY=$DISP import -window root "$OUT/run$i-shot.png" 2>/dev/null; then SHOT=Y; else SHOT=N; fi
  # 枚举节点数（走 a11y_enum.py）
  ENUM=$(python3 "$(dirname "$0")/a11y_enum.py" --depth 1 --only SourceTree 2>/dev/null | grep -a "TOTAL_NODES" | awk '{print $2}')
  [ -z "$ENUM" ] && ENUM=NA
  NODES+=("$ENUM")
  ALIVE=$(kill -0 "$APPPID" 2>/dev/null && echo Y || echo N)
  log "run$i win=$WIN win_t=${WIN_T}s alive=$ALIVE x_resp=$XOK shot=$SHOT nodes=$ENUM"
  [ "$ALIVE" = "Y" ] && [ "$XOK" = "Y" ] && [ "$SHOT" = "Y" ] || FAIL=1
  kill -TERM "$APPPID" 2>/dev/null; sleep 1; kill -KILL "$APPPID" 2>/dev/null; sleep 2
done

# 三次一致性
UNIQ=$(printf '%s\n' "${NODES[@]}" | sort -u | wc -l)
log "nodes_per_run=${NODES[*]} 唯一值数=$UNIQ"
[ "$UNIQ" = "1" ] || { log "INCONSISTENT 节点数在 $RUNS 次之间不一致"; FAIL=1; }

[ -f "$OUT/.pids" ] && { while read -r p; do kill -TERM "$p" 2>/dev/null; done < "$OUT/.pids"; }
if [ "$FAIL" = "0" ]; then log "TIER0_VERDICT=PASS runs=$RUNS nodes=$UNIQ"; echo "READINGS=$OUT"; exit 0
else log "TIER0_VERDICT=FAIL"; echo "READINGS=$OUT"; exit 1; fi
