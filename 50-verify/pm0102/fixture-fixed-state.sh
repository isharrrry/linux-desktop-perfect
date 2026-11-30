#!/usr/bin/env bash
# fixture-fixed-state.sh — PM-0102 阶段3「固定起始态 + 固定负载」夹具
#
# 起始态与负载口径由系统与底层 11-18 18:2x 定死（数字照搬，不许改默认值）：
#   窗口 600x518 @144,96；仓库 /tmp/stgit；页面「文件状态」（窗内 y≈169）；不进 History；
#   选中第一行 a.txt；按 Home 把 diff 滚到顶；鼠标停窗口外 (1500,950)；静置 3s。
#   负载（一遍≈9s）：预热3s → 滚轮下30×50ms → 滚轮上30×50ms → Down 20×50ms
#                    → 切「文件状态↔History」×3（400ms）→ 空闲1s
#   统计窗口 = 预热结束到负载结束；每步单独 p50，最后整轮。
#
# 用法：
#   bash fixture-fixed-state.sh                         # 单窗口
#   bash fixture-fixed-state.sh --windows 5             # 同一实例连跑 5 个窗口（方差实验）
#   bash fixture-fixed-state.sh --dry-run
#   bash fixture-fixed-state.sh --repo /home/links-dev/stgit-l2   # L2（需 UI 打开仓库，见注）
#
# 纪律：只杀自己起的 PID（.pids）；resize 后硬校验几何；不用 pkill -f 宽匹配。

set -uo pipefail

FX_DEFAULT=/home/links-dev/fx-pm0117/dotnet
DISP_DEFAULT=:527
APP_DEFAULT=/home/links-dev/stpkg/SourceTree/app-3.4.15
REPO_DEFAULT=/tmp/stgit
SIZE=600x518
WINDOWS=1
DRY=0
# 相对窗口客户区的坐标（系统与底层 11-18 从 :10 实拍量取，勿估）
FILE_STATUS_DX=60;  FILE_STATUS_DY=169
HISTORY_DY=194
FIRST_ROW_DX=250;   FIRST_ROW_DY=309   # a.txt 行文字 y≈309，x 取文件名区（别取 x≈400 的 + 图标列）
DIFF_DX=480;        DIFF_DY=250        # 右栏 x405-595 / y120-390，滚这里才有效
DIFF_X0=405; DIFF_Y0=120; DIFF_W=190; DIFF_H=270   # 右侧 diff 区（用于空态校验）
OUTSIDE_X=1500; OUTSIDE_Y=950

FX=$FX_DEFAULT; DISP=$DISP_DEFAULT; APP=$APP_DEFAULT; REPO=$REPO_DEFAULT
while [ $# -gt 0 ]; do
  case "$1" in
    --fx) FX=$2; shift 2 ;;
    --display) DISP=$2; shift 2 ;;
    --app) APP=$2; shift 2 ;;
    --repo) REPO=$2; shift 2 ;;
    --size) SIZE=$2; shift 2 ;;
    --windows) WINDOWS=$2; shift 2 ;;
    --dry-run) DRY=1; shift ;;
    -h|--help) sed -n '2,22p' "$0"; exit 0 ;;
    *) echo "未知参数: $1" >&2; exit 2 ;;
  esac
done

NAT="$FX/shared/Microsoft.WindowsDesktop.App/10.0.11"
TS=$(date +%Y%m%d-%H%M%S)
OUT=${OUT:-/home/links-dev/deploy-artifacts/pm0102-fixture/$TS}   # 持久盘：/tmp 每次开机被 systemd 清空
mkdir -p "$OUT"
PIDFILE="$OUT/.pids"
LOG="$OUT/app.log"

say(){ printf '== %s\n' "$*"; }
die(){ printf 'FATAL: %s\n' "$*" >&2; cleanup; exit 1; }
cleanup(){
  [ -f "$PIDFILE" ] || return 0
  while read -r p; do [ -n "$p" ] && kill -TERM "$p" 2>/dev/null; done < "$PIDFILE"
  sleep 1
  while read -r p; do [ -n "$p" ] && kill -KILL "$p" 2>/dev/null; done < "$PIDFILE"
  rm -f "$PIDFILE"
}
trap cleanup EXIT INT TERM

W=${SIZE%x*}; H=${SIZE#*x}
WX=144; WY=96
say "参数 fx=$FX disp=$DISP repo=$REPO size=$SIZE windows=$WINDOWS dry=$DRY"
[ -f "$NAT/libwpfwin32.so" ] || die "缺 shim: $NAT/libwpfwin32.so"
[ -f "$APP/SourceTree.exe" ] || die "缺 app"
[ -d "$REPO/.git" ] || die "repo 非 git: $REPO"
echo "shim_sha=$(sha256sum "$NAT/libwpfwin32.so" | cut -d' ' -f1)"
echo "repo_head=$(git -C "$REPO" log --format=%H -1 2>/dev/null || echo NA)"

if [ "$DRY" = "1" ]; then
  cat <<EOF
--- 起始态（dry-run 展开）---
click 文件状态页 ($((WX+FILE_STATUS_DX)),$((WY+FILE_STATUS_DY)))
click 第一行  ($((WX+FIRST_ROW_DX)),$((WY+FIRST_ROW_DY)))   # a.txt (250,309) 客户区
key Home;  mousemove $OUTSIDE_X $OUTSIDE_Y; sleep 3
（选行后裁右侧 diff 区比对，空态未变成 diff 则 SELECT_FAIL）
--- 负载（每窗口一遍）---
mousemove diff 区 ($((WX+DIFF_DX)),$((WY+DIFF_DY)))
STEP scroll_down 30x(50ms) / scroll_up 30x(50ms) / Down 20x(50ms)
切页 file_status->history->file_status x3 (each 400ms)
sleep 1
--- windows=$WINDOWS，每窗口统计 total/s1/s2/s3 p50，末尾整轮 ---
EOF
  exit 0
fi

say "1/6 起 Xvfb+openbox"
setsid Xvfb "$DISP" -screen 0 1600x1000x24 -nolisten tcp -ac >"$OUT/xvfb.log" 2>&1 </dev/null & echo $! >> "$PIDFILE"
for i in $(seq 1 20); do sleep 0.5; DISPLAY=$DISP timeout 3 xdpyinfo >/dev/null 2>&1 && break; done
DISPLAY=$DISP timeout 3 xdpyinfo >/dev/null 2>&1 || die "Xvfb 起不来"
DISPLAY=$DISP setsid openbox >"$OUT/openbox.log" 2>&1 </dev/null & echo $! >> "$PIDFILE"
sleep 2
DISPLAY=$DISP timeout 3 wmctrl -m >/dev/null 2>&1 || die "openbox 未就绪"

say "2/6 起实例"
: > "$LOG"
cd "$APP" || die "cd 失败"
env DISPLAY=$DISP HOME=/home/links-dev PATH=/home/links-dev/bin:/usr/bin:/bin \
  DOTNET_ROOT=$FX DOTNET_ReadyToRun=0 LD_LIBRARY_PATH="$NAT/native:$NAT" \
  WPF_LINUX_WIN32_SHIM="$NAT/libwpfwin32.so" WPF_LINUX_ATSPI=0 WPF_LINUX_PRESENT3=1 \
  WPF_LINUX_UI_FONT="Noto Sans CJK SC" \
  setsid "$FX/dotnet" SourceTree.exe "$REPO" >>"$LOG" 2>&1 </dev/null &
APPPID=$!; echo $APPPID >> "$PIDFILE"

say "3/6 等窗口"
WID=""
for i in $(seq 1 45); do
  WID=$(DISPLAY=$DISP wmctrl -lp 2>/dev/null | awk '$NF=="Sourcetree" && $3>0 {print $1; exit}')
  [ -n "$WID" ] && break
  kill -0 "$APPPID" 2>/dev/null || die "实例提前退出，见 $LOG"
  sleep 1
done
[ -n "$WID" ] || die "45s 无窗口"
sleep 5
echo "WID=$WID"

say "4/6 固定几何 + 校验"
DISPLAY=$DISP xdotool windowmove "$WID" "$WX" "$WY" 2>/dev/null
DISPLAY=$DISP xdotool windowsize "$WID" "$W" "$H" 2>/dev/null
sleep 2
GEO=$(DISPLAY=$DISP xwininfo -id "$WID" 2>/dev/null | awk '/Absolute upper-left X/{x=$4} /Absolute upper-left Y/{y=$4} /Width:/{w=$2} /Height:/{h=$2} END{print x","y" "w"x"h}')
READW=${GEO#* }; READW=${READW%x*}; READH=${GEO##*x}
echo "目标几何=${W}x${H} @$WX,$WY  实测=$GEO"
[ "$READW" = "$W" ] && [ "$READH" = "$H" ] || die "RESIZE_FAIL 实测 ${READW}x${READH} ≠ ${W}x${H}"

say "5/6 固定起始态"
discrop(){ DISPLAY=$DISP import -window root -crop "${DIFF_W}x${DIFF_H}+$((WX+DIFF_X0))+$((WY+DIFF_Y0))" +repage "$1" 2>/dev/null; }
DISPLAY=$DISP xdotool mousemove $((WX+FILE_STATUS_DX)) $((WY+FILE_STATUS_DY)) click 1 2>/dev/null; sleep 0.8
discrop "$OUT/diff-empty.png"
DISPLAY=$DISP xdotool mousemove $((WX+FIRST_ROW_DX)) $((WY+FIRST_ROW_DY)) click 1 2>/dev/null; sleep 1.0
discrop "$OUT/diff-selected.png"
S_EMPTY=$(sha256sum "$OUT/diff-empty.png" 2>/dev/null | cut -d' ' -f1)
S_SEL=$(sha256sum "$OUT/diff-selected.png" 2>/dev/null | cut -d' ' -f1)
echo "diff_empty_sha=${S_EMPTY:0:16} diff_selected_sha=${S_SEL:0:16}"
[ -n "$S_EMPTY" ] && [ "$S_EMPTY" = "$S_SEL" ] && die "SELECT_FAIL 选中后右侧没变化（空态未变成 diff），滚轮会打在空处"
[ -z "$S_EMPTY" ] && die "SELECT_FAIL 截图失败（import 不可用？）"
DISPLAY=$DISP xdotool key Home 2>/dev/null; sleep 0.4
DISPLAY=$DISP xdotool mousemove $OUTSIDE_X $OUTSIDE_Y 2>/dev/null; sleep 3
# 记录起始态截图 sha（归因需要）
DISPLAY=$DISP import -window root "$OUT/start-$(date +%H%M%S).png" 2>/dev/null
echo "start_shot=$(ls -t "$OUT"/start-*.png 2>/dev/null | head -1)"

stat_step(){ # $1=tag $2=起始行号
  local tag=$1 m0=$2
  tail -n +$((m0+1)) "$LOG" | grep -a "\[PRESENT\]" > "$OUT/step-$tag.txt"
  local n=$(wc -l < "$OUT/step-$tag.txt")
  local o="[$tag] frames=$n"
  for f in total_ms s1_draw_ms s2_readback_ms s3_xfer_ms; do
    sed -E "s/.*$f=([0-9.]+).*/\1/" "$OUT/step-$tag.txt" | sort -n > "$OUT/v.txt"
    local m=$(wc -l < "$OUT/v.txt")
    [ "$m" = "0" ] && { o="$o $f=NA"; continue; }
    o="$o $f.p50=$(awk -v n=$m 'NR==int(n*0.5)+1{print}' "$OUT/v.txt")"
  done
  echo "$o"
}

say "6/6 负载 × $WINDOWS 窗口"
ALL="$OUT/all-present.txt"; : > "$ALL"
for win in $(seq 1 "$WINDOWS"); do
  say "window $win/$WINDOWS"
  DISPLAY=$DISP xdotool mousemove $((WX+DIFF_DX)) $((WY+DIFF_DY)) 2>/dev/null; sleep 0.3
  local_m0=$(wc -l < "$LOG")
  # 预热 3s
  sleep 3
  local_m1=$(wc -l < "$LOG")
  # 1) 滚轮下 30
  for i in $(seq 1 30); do DISPLAY=$DISP xdotool click 5 2>/dev/null; sleep 0.05; done
  local_m2=$(wc -l < "$LOG"); stat_step "w${win}-scroll_down" $local_m1
  # 2) 滚轮上 30
  for i in $(seq 1 30); do DISPLAY=$DISP xdotool click 4 2>/dev/null; sleep 0.05; done
  local_m3=$(wc -l < "$LOG"); stat_step "w${win}-scroll_up" $local_m2
  # 3) Down 20
  for i in $(seq 1 20); do DISPLAY=$DISP xdotool key Down 2>/dev/null; sleep 0.05; done
  local_m4=$(wc -l < "$LOG"); stat_step "w${win}-down" $local_m3
  # 4) 切页 ×3
  for i in 1 2 3; do
    DISPLAY=$DISP xdotool mousemove $((WX+FILE_STATUS_DX)) $((WY+HISTORY_DY)) click 1 2>/dev/null; sleep 0.4
    DISPLAY=$DISP xdotool mousemove $((WX+FILE_STATUS_DX)) $((WY+FILE_STATUS_DY)) click 1 2>/dev/null; sleep 0.4
  done
  local_m5=$(wc -l < "$LOG"); stat_step "w${win}-page_switch" $local_m4
  sleep 1
  local_m6=$(wc -l < "$LOG")
  tail -n +$((local_m1+1)) "$LOG" | grep -a "\[PRESENT\]" >> "$ALL"
  stat_step "w${win}-TOTAL" $local_m1
  # 回起始态（鼠标移出）
  DISPLAY=$DISP xdotool mousemove $OUTSIDE_X $OUTSIDE_Y 2>/dev/null; sleep 0.5
done

say "整轮统计（$WINDOWS 窗口）"
N=$(wc -l < "$ALL"); echo "all_frames=$N"
for f in total_ms s1_draw_ms s2_readback_ms s3_xfer_ms; do
  sed -E "s/.*$f=([0-9.]+).*/\1/" "$ALL" | sort -n > "$OUT/v.txt"
  M=$(wc -l < "$OUT/v.txt"); [ "$M" = "0" ] && continue
  p50=$(awk -v n=$M 'NR==int(n*0.5)+1{print}' "$OUT/v.txt")
  p90=$(awk -v n=$M 'NR==int(n*0.9)+1{print}' "$OUT/v.txt")
  min=$(head -1 "$OUT/v.txt"); max=$(tail -1 "$OUT/v.txt")
  echo "$f p50=$p50 p90=$p90 min=$min max=$max"
done
echo "READINGS=$OUT"
