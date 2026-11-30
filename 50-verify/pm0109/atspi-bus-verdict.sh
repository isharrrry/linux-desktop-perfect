#!/bin/bash
# atspi-bus-verdict.sh —— a11y 总线「能不能用」的单一判据（只读，不改任何东西）
# 为什么需要它：PM-0155 的判据「地址来自 $AT_SPI_BUS_ADDRESS」不足以判过——
#   地址写死、socket 实体被 unlink，应用照样报 `[ATSPI] 连接失败: No such file or directory`。
#   本脚本判的是两件事：socket 实体在不在、能不能真连上做一次方法调用；
#   registry 是否已激活只作为信息报告（新总线在首个客户端请求前就是 absent）。
# 用法：
#   bash atspi-bus-verdict.sh [--bus unix:path=/run/user/1000/at-spi/bus] [--log <sourcetree.log>]
#                             [--require-registry]
# 判据：socket 实体存在 + 能建立连接并完成一次方法调用 ⇒ PASS。
#   registry 是否已激活默认只报不判：新重绑的总线在第一个客户端请求前 registry=absent，
#   拿它判会假红（02:04 私有总线实测 pass=0）。要连 registry 一起判就加 --require-registry。
# 退出码：0=PASS  2=FAIL  3=USAGE_ERROR（用法/参数错，不打判定行）
set -u
BUS_DEFAULT="unix:path=/run/user/1000/at-spi/bus"
BUS="${AT_SPI_BUS_ADDRESS:-$BUS_DEFAULT}"
LOG=""
REQ_REG=0

usage() { echo "USAGE_ERROR $*"; exit 3; }

while [ $# -gt 0 ]; do
  case "$1" in
    --bus)   [ $# -ge 2 ] || usage "missing_value=--bus";   BUS="$2"; shift 2 ;;
    --log)   [ $# -ge 2 ] || usage "missing_value=--log";   LOG="$2"; shift 2 ;;
    --require-registry) REQ_REG=1; shift ;;
    -h|--help) echo "usage: atspi-bus-verdict.sh [--bus ADDR] [--log FILE] [--require-registry]"; exit 3 ;;
    *)       usage "unknown_arg=$1" ;;
  esac
done
[ -n "$BUS" ] || usage "empty_bus"

# ① socket 实体：把 unix:path= 解出来看文件在不在（这是本故障的关键那一项）
case "$BUS" in
  unix:path=*) P="${BUS#unix:path=}"
               if [ -S "$P" ]; then path_state=present; else path_state=missing; fi ;;
  *)           P=""; path_state=non_path ;;
esac

# ② 真连一次：能建立连接并完成一次方法调用才算通（只查属性不算）
out=$(timeout 5 gdbus call --address "$BUS" \
        --dest org.freedesktop.DBus --object-path /org/freedesktop/DBus \
        --method org.freedesktop.DBus.NameHasOwner org.a11y.atspi.Registry 2>&1)
rc=$?
if [ $rc -ne 0 ]; then
  connect=fail; registry="error:rc=$rc"
elif printf '%s' "$out" | grep -q 'true'; then
  connect=ok;   registry=active
elif printf '%s' "$out" | grep -q 'false'; then
  connect=ok;   registry=absent
else
  connect=ok;   registry="error:unparsed"
fi

# ③ 应用日志侧（可选）：数「连接失败」行，只报不判——日志是累计的，历史行不该让当前判据变红
log_fail="-"
if [ -n "$LOG" ]; then
  if [ -r "$LOG" ]; then
    log_fail=$(grep -c '连接失败' "$LOG" 2>/dev/null || true)
    [ -n "$log_fail" ] || log_fail=0
  else
    log_fail="unreadable"
  fi
fi

if [ "$path_state" = present ] && [ "$connect" = ok ]; then
  pass=1; rc_out=0
else
  pass=0; rc_out=2
fi
if [ "$REQ_REG" = 1 ] && [ "$registry" != active ]; then
  pass=0; rc_out=2
fi

echo "ATSPI_BUS_VERDICT bus=$BUS path=$path_state connect=$connect registry=$registry req_registry=$REQ_REG log_fail=$log_fail pass=$pass"
exit "$rc_out"
