#!/usr/bin/env bash
# run481.sh — 在 :481 私有根起 ATSPI=1 实例，递归枚举 AT-SPI 树（PM-0109 档 1 探路）
#
# 用法：
#   bash 50-verify/pm0109/run481.sh                 # 默认 :481 + /tmp/stpkg/SourceTree/app-3.4.15
#   APP=/path/to/app DISP=:482 bash .../run481.sh   # 换 app 目录 / display
#   --cleanup                                       # 跑完关掉本次自起的 Xvfb/openbox/实例
#
# 导出：读数目录（report.json + run.log），最后一行打印 CONCL（能枚举到控件 / 部分 / 完全不行）
set -uo pipefail
R="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
DISP="${DISP:-:481}"
APP="${APP:-/tmp/stpkg/SourceTree/app-3.4.15}"
FX="${FX:-$HOME/.local/share/ldp/dotnet/shared/Microsoft.WindowsDesktop.App/10.0.11}"
DEPTH="${DEPTH:-8}"
SHIM="${SHIM:-$FX/libwpfwin32.so}"
REPO="${REPO:-}"
export A11Y_SETTLE="${SETTLE:-2}"
export A11Y_WAIT_UIA="${WAIT_UIA:-0}"
export A11Y_FX="$FX"
export A11Y_DOTNET="${DOTNET:-/home/links-dev/.local/share/ldp/dotnet/dotnet}"
CLEANUP=0
for a in "$@"; do [ "$a" = "--cleanup" ] && CLEANUP=1; done

ts=$(date +%Y%m%d-%H%M%S)
OUT="${OUT:-$R/50-verify/pm0109/读数/档1-$ts}"
mkdir -p "$OUT"
LOG="$OUT/run.log"
exec > >(tee -a "$LOG") 2>&1

echo "== PM-0109 档1 枚举 @ $DISP  $(date '+%F %T')"
[ -f "$APP/SourceTree.exe" ] || { echo "FATAL app 目录缺 SourceTree.exe: $APP（先跑 40-build/appliers/sourcetree-boot/rebuild.sh）"; exit 2; }
[ -f "$FX/libwpfwin32.so" ] || { echo "FATAL 缺 shim: $FX/libwpfwin32.so"; exit 2; }
echo "app=$APP"
echo "shim=$(sha256sum "$SHIM" | cut -d' ' -f1)"
[ -f "$SHIM" ] || { echo "FATAL 缺 shim: $SHIM"; exit 2; }

MYXVFB=""; MYOB=""
if ! timeout 5 xdpyinfo -display "$DISP" >/dev/null 2>&1; then
  echo "== 起 Xvfb $DISP"
  Xvfb "$DISP" -screen 0 1600x1000x24 >"$OUT/xvfb.log" 2>&1 &
  MYXVFB=$!
  for i in $(seq 1 20); do sleep 0.5; timeout 3 xdpyinfo -display "$DISP" >/dev/null 2>&1 && break; done
  timeout 3 xdpyinfo -display "$DISP" >/dev/null 2>&1 || { echo "FATAL Xvfb 起不来"; exit 2; }
else
  echo "== $DISP 已存在，复用"
fi
if ! DISPLAY="$DISP" timeout 3 wmctrl -m >/dev/null 2>&1; then
  echo "== 起 openbox（WPF 无 WM 会以 GetWindowRect 1400 退出）"
  DISPLAY="$DISP" openbox >"$OUT/openbox.log" 2>&1 &
  MYOB=$!
  sleep 2
fi

echo "== 起实例并枚举（depth=$DEPTH）"
EXTRA=()
[ -n "$REPO" ] && EXTRA+=(--repo "$REPO")
python3 "$R/50-verify/pm0109/a11y_drive.py" \
  --display "$DISP" --app-dir "$APP" --shim "$SHIM" \
  --depth "$DEPTH" --logdir "$OUT" --out "$OUT/report.json" --keep "${EXTRA[@]}"
rc=$?
echo "EXITCODE=$rc"

echo "== 7b 关窗口测试：close 后窗口应消失"
PID=$(python3 -c "import json;print((json.load(open('$OUT/report.json')).get('env') or {}).get('pid') or '')" 2>/dev/null)
W1=$(DISPLAY="$DISP" wmctrl -l 2>/dev/null | wc -l)
WID1=$(DISPLAY="$DISP" wmctrl -l 2>/dev/null | awk 'NR==1{print $1}')
echo "CLOSE_TEST wid=$WID1 windows_before=$W1"
[ -n "$WID1" ] && DISPLAY="$DISP" wmctrl -i -c "$WID1" 2>/dev/null
sleep 3
W2=$(DISPLAY="$DISP" wmctrl -l 2>/dev/null | wc -l)
echo "CLOSE_TEST before=$W1 after=$W2"
if [ "$W2" -lt "$W1" ]; then echo "CLOSE_VERDICT PASS"; else echo "CLOSE_VERDICT FAIL"; fi
[ -n "$PID" ] && kill "$PID" 2>/dev/null

python3 "$R/50-verify/pm0109/tier1-check.py" "$OUT/report.json"
t1rc=$?
echo "TIER1_EXITCODE=$t1rc"

if [ "$CLEANUP" = "1" ]; then
  echo "== cleanup"
  [ -n "$MYOB" ] && kill "$MYOB" 2>/dev/null
  [ -n "$MYXVFB" ] && kill "$MYXVFB" 2>/dev/null
fi
echo "READINGS=$OUT"
