#!/bin/bash
# pm0111-diagfix-run.sh — 在独立 display 上按三组组合验收「UIA_DIAG 纯日志 + 影子表拒 NULL」
#
# 用法: pm0111-diagfix-run.sh <候选 shim.so> <私有运行时根> [display] [每组合秒数] [输出目录]
# 规则: 私有根单副本（装成 $FX/libwpfwin32.so），不设 WPF_LINUX_WIN32_SHIM；
#       串行跑三组（避免单实例互顶）；每组必须先认窗（IsViewable）才算有效数据。
set -u
SHIM=$1
ROOT=$2
D=${3:-:408}
SECS=${4:-55}
OUT=${5:-/tmp/pm0111-matrix}
V=/home/links-dev/netTest/GitProj/linux-desktop-perfect/50-verify/perf/pm0111-diagfix-verify.py
APP=/tmp/stpkg/SourceTree/app-3.4.15
FX=$ROOT/shared/Microsoft.WindowsDesktop.App/10.0.11
TAG=${D//:/}
mkdir -p "$OUT"

echo "== env =="
echo "shim_in=$SHIM root=$ROOT display=$D secs=$SECS out=$OUT"

if ! xdpyinfo -display "$D" >/dev/null 2>&1; then
  Xvfb "$D" -screen 0 1400x1000x24 -nolisten tcp >"/tmp/qa-xvfb$TAG.log" 2>&1 &
  sleep 1
  echo "xvfb started"
fi
if ! DISPLAY=$D wmctrl -m >/dev/null 2>&1; then
  DISPLAY=$D openbox >"/tmp/qa-ob$TAG.log" 2>&1 &
  sleep 1
  echo "openbox started"
fi

echo "== install single copy shim =="
cp "$SHIM" "$FX/libwpfwin32.so.qa.tmp" && mv "$FX/libwpfwin32.so.qa.tmp" "$FX/libwpfwin32.so"
sha256sum "$FX/libwpfwin32.so"

run_combo() {
  label=$1
  shift
  log="$OUT/$label.log"
  : > "$log"
  env "$@" \
    DOTNET_ROOT="$ROOT" \
    LD_LIBRARY_PATH="$FX/native:$FX:" \
    PATH="$HOME/bin:$PATH" \
    DISPLAY="$D" \
    XAUTHORITY="$HOME/.Xauthority" \
    LANG=zh_CN.UTF-8 \
    DOTNET_ReadyToRun=0 \
    WPF_LINUX_ATSPI=0 \
    "$ROOT/dotnet" "$APP/SourceTree.exe" /tmp/stgit-arch > "$log" 2>&1 &
  P=$!
  echo "[$label] started pid=$P log=$log"
  python3 "$V" --pid "$P" --log "$log" --seconds "$SECS" --label "$label" \
    --display "$D" --window-wait 40 --out "$OUT/$label"
  rc=$?
  echo "RC_$label=$rc"
  if kill -0 "$P" 2>/dev/null; then
    wid=$(DISPLAY=$D xdotool search --pid "$P" 2>/dev/null | head -1)
    ino=$(grep -a libwpfwin32 "/proc/$P/maps" 2>/dev/null | awk '{print $5}' | sort -u | wc -l)
    echo "[$label] pid=$P wid=${wid:-none} inode=$ino"
  fi
  kill "$P" 2>/dev/null
  sleep 5
  kill -9 "$P" 2>/dev/null
  return 0
}

run_combo uia_only WPF_LINUX_UIA_DIAG=1
run_combo uia_wnd WPF_LINUX_UIA_DIAG=1 WPF_LINUX_WNDPROC_DIAG=1
run_combo no_diag

echo "== done =="
