#!/bin/bash
# probe-guard-selftest.sh -- 探针参数守卫红测（大肥鱼 2026-11-19 定）
# 测什么：
#   1) 漏 --find：必须 exit!=0、stderr 有 missing_required_arg=--find、stdout 不许有 PROBE_VERDICT；
#   2) --extents 与 --find 不同名：必须 exit=2、stderr 有 extents_mismatch；
#   3) 正例对照：参数齐时仍 pass=1（证明守卫没把正常用法拦掉）；
#   4) 红测本体：把守卫拿掉的副本跑同一命令，stderr 必须【没有】missing_required_arg
#      —— 即第 1 条一旦失去守卫就会变红，证明它不是恒真。
set -u
PROBE="${PROBE:-/home/links-dev/netTest/GitProj/linux-desktop-perfect/50-verify/pm0109/pyatspi_probe.py}"
BUS="${BUS:-unix:path=/run/user/1000/at-spi/bus}"
NAME="${NAME:-文件状态}"
OUT="${OUT:-/home/links-dev/deploy-artifacts/pm0109-probe-guard/$(date +%Y%m%d-%H%M%S)}"
mkdir -p "$OUT" || exit 9
FAIL=0
ok(){ printf 'PASS  %s\n' "$*"; }
ng(){ printf 'FAIL  %s\n' "$*"; FAIL=$((FAIL+1)); }

# ---- 1) 漏 --find ----
python3 "$PROBE" --bus "$BUS" > "$OUT/t1.out" 2> "$OUT/t1.err"; RC=$?
[ "$RC" -ne 0 ] && ok "T1_exit rc=$RC (期望非 0)" || ng "T1_exit rc=0 漏 --find 竟然成功"
grep -q 'missing_required_arg=--find' "$OUT/t1.err" && ok "T1_msg 有 missing_required_arg=--find" || ng "T1_msg stderr 没有说明原因"
grep -q 'PROBE_VERDICT' "$OUT/t1.out" && ng "T1_verdict 无读数却打了 PROBE_VERDICT" || ok "T1_verdict 未打印 PROBE_VERDICT"

# ---- 2) --extents 与 --find 不同名 ----
python3 "$PROBE" --bus "$BUS" --find "$NAME" --extents 标题栏 > "$OUT/t2.out" 2> "$OUT/t2.err"; RC=$?
[ "$RC" -eq 2 ] && ok "T2_exit rc=2" || ng "T2_exit rc=$RC (期望 2)"
grep -q 'extents_mismatch' "$OUT/t2.err" && ok "T2_msg 有 extents_mismatch" || ng "T2_msg 缺 extents_mismatch"

# ---- 3) 正例对照 ----
python3 "$PROBE" --bus "$BUS" --find "$NAME" --extents "$NAME" > "$OUT/t3.out" 2> "$OUT/t3.err"; RC=$?
[ "$RC" -eq 0 ] && ok "T3_exit rc=0" || ng "T3_exit rc=$RC 正常用法被拦"
grep -q 'PROBE_VERDICT.*pass=1' "$OUT/t3.out" && ok "T3_verdict pass=1" || ng "T3_verdict 没拿到 pass=1"

# ---- 4) 红测本体：拿掉守卫的副本 ----
COPY="$OUT/probe-noguard.py"
python3 - "$PROBE" "$COPY" <<'PY'
import io, sys
src = io.open(sys.argv[1], encoding="utf-8").read()
a = "    if not args.find:\n"
assert src.count(a) == 1, "anchor count=%d" % src.count(a)
src = src.replace(a, "    if False and not args.find:\n", 1)
io.open(sys.argv[2], "w", encoding="utf-8", newline="\n").write(src)
print("NEUTERED")
PY
python3 "$COPY" --bus "$BUS" > "$OUT/t4.out" 2> "$OUT/t4.err"; RC=$?
if grep -q 'missing_required_arg' "$OUT/t4.err"; then
  ng "T4_bite 守卫拿掉后仍报 missing_required_arg（说明 T1 恒真、不测任何东西）"
else
  ok "T4_bite 守卫拿掉后不再报 missing_required_arg rc=$RC（T1 会在缺守卫时变红）"
fi
[ "$RC" -le 3 ] && ok "T4_ran rc=$RC 副本确实跑到主流程" || ng "T4_ran rc=$RC 异常"

printf '\nSELFTEST=%s fail=%d out=%s\n' "$([ "$FAIL" -eq 0 ] && echo PASS || echo FAIL)" "$FAIL" "$OUT"
exit "$([ "$FAIL" -eq 0 ] && echo 0 || echo 1)"