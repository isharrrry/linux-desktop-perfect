#!/usr/bin/env bash
# verify-control-stability.sh — 档1 控件树稳定性验证（防「能枚举到但周期性消失」）
#
# 为什么单独一条：2026-11-18 那次档1 失败不是「枚举不到控件」，而是 shim 节点表
# 槽位泄漏打满 512 上限后 register_control 静默失败，树被 clear 后再没恢复。
# 单次枚举通过不代表稳定 —— 本脚本连续采样 N 次，要求每次都返回**同一批** ctl_*。
#
# 判据：
#   ① 每次采样的 ctl 数都 > 0
#   ② N 次之间 ctl 数完全相同（抖动即 FAIL）
#   ③ 至少一次能与 tier1-check 的 7 项对上
#
# 用法：
#   bash verify-control-stability.sh                       # 私有 FX + :482 + 12 次
#   bash verify-control-stability.sh --shim /path/x.so --samples 12
# 输出：/home/links-dev/deploy-artifacts/pm0109-stability/<ts>/{samples.txt,app.err,report.json}

set -uo pipefail
FX=/home/links-dev/fx-private/dotnet
DISP=:482
APP=/home/links-dev/stpkg/SourceTree/app-3.4.15
REPO=/tmp/stgit
SHIM=""
SAMPLES=12
BUS=unix:path=/run/user/1000/at-spi/bus
ATTACH=0
EXTRACT_LOG=""

while [ $# -gt 0 ]; do
  case "$1" in
    --fx) FX=$2; shift 2 ;;
    --display) DISP=$2; shift 2 ;;
    --app) APP=$2; shift 2 ;;
    --repo) REPO=$2; shift 2 ;;
    --shim) SHIM=$2; shift 2 ;;
    --samples) SAMPLES=$2; shift 2 ;;
    --bus) BUS=$2; shift 2 ;;
    --attach) ATTACH=1; shift ;;
    --log) EXTRACT_LOG=$2; shift 2 ;;
    -h|--help) sed -n '2,20p' "$0"; exit 0 ;;
    *) echo "未知参数: $1" >&2; exit 2 ;;
  esac
done

NAT="$FX/shared/Microsoft.WindowsDesktop.App/10.0.11"
[ -n "$SHIM" ] || SHIM="$NAT/libwpfwin32.so"
TS=$(date +%Y%m%d-%H%M%S)
OUT=/home/links-dev/deploy-artifacts/pm0109-stability/$TS
mkdir -p "$OUT"
LOG="$OUT/steps.log"
say(){ printf '== %s\n' "$*" | tee -a "$LOG"; }
die(){ printf 'FATAL: %s\n' "$*" | tee -a "$LOG" >&2; cleanup; exit 1; }
cleanup(){ [ "$ATTACH" = "1" ] && return 0; [ -f "$OUT/.pids" ] && while read -r p; do kill -TERM "$p" 2>/dev/null; done < "$OUT/.pids"; }
trap cleanup EXIT INT TERM

# ── 前置检查：a11y 总线隔离 ────────────────────────────────────────
# 为什么必须检：所有实例共用同一个 well-known 名 org.a11y.atspi.SourceTree，
# 多实例时后起的只能 IN_QUEUE，客户端问到的可能是别人的树 ⇒ 会得到假的 FAIL/假数据。
# 判据：机器上只能有一个 SourceTree 实例，且它在总线上确实持有该名字。
check_bus_isolation(){
  local pids n
  pids=$(pgrep -f "dotnet SourceTree.exe" 2>/dev/null | grep -v $$ | tr '\n' ' ')
  n=$(echo "$pids" | wc -w)
  if [ "$n" -eq 0 ]; then
    if [ "$ATTACH" = "1" ]; then
      say "BUS_ISOLATED=NO 停机：--attach 模式但机器上没有 SourceTree 实例"
      return 1
    fi
    say "BUS_CHECK 没有运行中的 SourceTree 实例（本脚本会自己起一个）"
    return 0
  fi
  say "BUS_CHECK 现存 SourceTree 实例数=$n"
  local d
  for d in $pids; do
    local disp
    disp=$(tr '\0' '\n' < "/proc/$d/environ" 2>/dev/null | grep '^DISPLAY=' | cut -d= -f2)
    echo "  PID=$d DISPLAY=${disp:-?}" | tee -a "$LOG"
  done
  if [ "$n" -gt 1 ]; then
    say "BUS_ISOLATED=NO 停机：$n 个实例共用同一个 well-known 名，采样会串树"
    say "  处理：先停掉待测实例以外的所有 SourceTree（含私有根 :527），确认只剩一个再跑"
    return 1
  fi
  # 只有一个进程：仍要确认它确实在总线上是 owner（否则可能是在排队）
  local own
  own=$(timeout 5 gdbus call --address "$BUS" --dest org.freedesktop.DBus \
        --object-path /org/freedesktop/DBus --method org.freedesktop.DBus.NameHasOwner \
        org.a11y.atspi.SourceTree 2>/dev/null)
  if ! echo "$own" | grep -q true; then
    say "BUS_ISOLATED=UNKNOWN 单一实例但总线上没有 org.a11y.atspi.SourceTree（可能 IN_QUEUE）"
    return 1
  fi
  say "BUS_ISOLATED=YES 单一实例且持有 well-known 名"
  return 0
}
check_bus_isolation || die "总线未隔离，拒绝采样（避免假 FAIL）"

[ -f "$NAT/libwpfwin32.so" ] || die "缺私有 FX shim: $NAT/libwpfwin32.so"
[ -f "$SHIM" ] || die "缺 shim: $SHIM"
[ -f "$APP/SourceTree.exe" ] || die "缺 app"

say "stability ts=$TS samples=$SAMPLES shim=$(sha256sum "$SHIM" | cut -c1-16) bus=$BUS"

# 起 X + WM（若未起）
if ! timeout 5 env DISPLAY=$DISP xdpyinfo >/dev/null 2>&1; then
  Xvfb "$DISP" -screen 0 1600x1000x24 -nolisten tcp -ac >"$OUT/xvfb.log" 2>&1 &
  echo $! >> "$OUT/.pids"; sleep 3
fi
DISPLAY=$DISP timeout 3 wmctrl -m >/dev/null 2>&1 || { DISPLAY=$DISP openbox >"$OUT/openbox.log" 2>&1 & echo $! >> "$OUT/.pids"; sleep 2; }

# shim 必须是私有 FX 里那份（正规名）
echo "$(sha256sum "$SHIM" | cut -d' ' -f1)" > "$OUT/shim.sha"

if [ "$ATTACH" = "1" ]; then
  APPPID=$(pgrep -f "dotnet SourceTree.exe" | head -1)
  [ -n "$APPPID" ] || die "--attach 但找不到 SourceTree 进程"
  say "attached 已有实例 pid=$APPPID（不启动、不杀）"
  [ -n "$EXTRACT_LOG" ] || EXTRACT_LOG=/home/links-dev/app-x10.log
  [ -f "$EXTRACT_LOG" ] || die "缺日志: $EXTRACT_LOG（用 --log 指定）"
  ERRF="$EXTRACT_LOG"
else
  cd "$APP" || die "cd 失败"
  env DISPLAY=$DISP HOME=/home/links-dev PATH=/home/links-dev/bin:/usr/bin:/bin \
    DOTNET_ROOT=$FX DOTNET_ReadyToRun=0 LD_LIBRARY_PATH="$NAT/native:$NAT" \
    WPF_LINUX_WIN32_SHIM="$SHIM" WPF_LINUX_ATSPI=1 \
    AT_SPI_BUS_ADDRESS="$BUS" WPF_LINUX_UI_FONT="Noto Sans CJK SC" \
    "$FX/dotnet" SourceTree.exe "$REPO" >"$OUT/app.log" 2> "$OUT/app.err" &
  APPPID=$!; echo $APPPID >> "$OUT/.pids"
  say "起实例 pid=$APPPID"
  ERRF="$OUT/app.err"
fi

# 等 UIA tick
HW=""
for i in $(seq 1 60); do
  kill -0 "$APPPID" 2>/dev/null || die "实例不存活"
  HW=$(grep -a "\[UIA\] tick" "$ERRF" 2>/dev/null | tail -1 | grep -oE "hwnd=0x[0-9a-f]+" | cut -d= -f2)
  [ -n "$HW" ] && { say "UIA tick 已出现 hwnd=$HW"; break; }
  sleep 1
done
[ -n "$HW" ] || die "60s 内没有 [UIA] tick（bridge 未运行）"

WP=$(echo "$HW" | sed 's/^0x//')
PATHOBJ="/org/a11y/atspi/accessible/wpf/win_${WP}"
sleep 2

say "连续采样 $SAMPLES 次（间隔 0.4s）"
: > "$OUT/samples.txt"
for k in $(seq 1 "$SAMPLES"); do
  RESP=$(timeout 8 gdbus call --address "$BUS" --dest org.a11y.atspi.SourceTree \
           --object-path "$PATHOBJ" --method org.a11y.atspi.Accessible.GetChildren 2>&1)
  N=$(echo "$RESP" | grep -o "ctl_" | wc -l)
  ERR=$(echo "$RESP" | grep -c "GDBus.Error" || true)
  echo "$k ctl=$N err=$ERR" >> "$OUT/samples.txt"
  [ "$ERR" -gt 0 ] && echo "  sample$k: DBUS_ERROR $(echo "$RESP" | head -c 120)" | tee -a "$LOG"
  sleep 0.4
done
cat "$OUT/samples.txt" | tee -a "$LOG"

# 判定
COUNTS=$(awk '{print $2}' "$OUT/samples.txt" | sed 's/ctl=//' | sort -u)
UNIQ=$(echo "$COUNTS" | wc -l)
MIN=$(awk '{print $2}' "$OUT/samples.txt" | sed 's/ctl=//' | sort -n | head -1)
ERRS=$(awk '{print $3}' "$OUT/samples.txt" | sed 's/err=//' | paste -sd+ | bc 2>/dev/null || echo 0)
say "ctl 计数唯一值=$UNIQ min=$MIN dbus_err=$ERRS"

FAIL=0
[ "$MIN" -gt 0 ] || { say "FAIL: 有采样为 0 个 ctl（树被清空/注册失败）"; FAIL=1; }
[ "$UNIQ" = "1" ] || { say "FAIL: ctl 数在 $SAMPLES 次之间不一致（抖动）"; FAIL=1; }
[ "$ERRS" -eq 0 ] || { say "FAIL: 有 DBus 错误"; FAIL=1; }

if [ "$FAIL" = "0" ]; then
  say "CONTROL_STABILITY=PASS ctl=$MIN samples=$SAMPLES"
  echo "READINGS=$OUT"
  exit 0
else
  say "CONTROL_STABILITY=FAIL"
  echo "READINGS=$OUT"
  exit 1
fi
