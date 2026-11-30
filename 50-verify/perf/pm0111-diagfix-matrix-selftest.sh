#!/bin/bash
# pm0111-diagfix 矩阵判定器自检：三组组合，正例 + 两个反例
set -u
V=/home/links-dev/netTest/GitProj/linux-desktop-perfect/50-verify/perf/pm0111-diagfix-verify.py
D=/tmp/pm0111-matrix-cases
mkdir -p "$D"

run_pos() {
  : > "$D/uia.log"; : > "$D/uiawnd.log"; : > "$D/nodiag.log"
  env WPF_LINUX_UIA_DIAG=1 sleep 20 & P1=$!
  env WPF_LINUX_UIA_DIAG=1 WPF_LINUX_WNDPROC_DIAG=1 sleep 20 & P2=$!
  sleep 20 & P3=$!
  python3 "$V" --seconds 3 --out /tmp/mx-pos \
    --case "uia_only|$P1|$D/uia.log" \
    --case "uia_wnd|$P2|$D/uiawnd.log" \
    --case "no_diag|$P3|$D/nodiag.log" &
  M=$!
  sleep 1
  printf '[SHADOW-NULL] hwnd=(nil) GWL_WNDPROC -> 0x7f1 rejected（NULL 不落地）\n[SHADOW-TABLE] entries=7 null_slots=0\n' >> "$D/uia.log"
  printf '[SHADOW-NULL] hwnd=(nil) GWL_WNDPROC -> 0x7f2 rejected\n[SHADOW-TABLE] entries=7 null_slots=0\n' >> "$D/uiawnd.log"
  printf 'normal startup\n' >> "$D/nodiag.log"
  wait $M; echo "POS_RC=$?"
  kill $P1 $P2 $P3 2>/dev/null
}

run_neg_null() {
  : > "$D/bad.log"
  env WPF_LINUX_UIA_DIAG=1 sleep 20 & P1=$!
  python3 "$V" --seconds 2 --out /tmp/mx-neg \
    --case "uia_only|$P1|$D/bad.log" &
  M=$!
  sleep 1
  printf '[SETWNDLONG-SHADOW] hwnd=(nil) GWL_WNDPROC -> 0x7f3 (影子表)\n[SHADOW-TABLE] entries=8 null_slots=1\n' >> "$D/bad.log"
  wait $M; echo "NEG_NULL_RC=$?"
  kill $P1 2>/dev/null
}

run_neg_env() {
  : > "$D/env.log"
  sleep 20 & P9=$!
  python3 "$V" --seconds 2 --out /tmp/mx-env \
    --case "uia_only|$P9|$D/env.log" &
  M=$!
  sleep 1
  printf '[SHADOW-NULL] hwnd=(nil) rejected\n[SHADOW-TABLE] entries=7 null_slots=0\n' >> "$D/env.log"
  wait $M; echo "NEG_ENV_RC=$?"
  kill $P9 2>/dev/null
}

echo "== POSITIVE (expect PASS rc=0) =="
run_pos
echo "== NEG: NULL landed (expect FAIL rc=1) =="
run_neg_null
echo "== NEG: env mismatch (expect FAIL rc=1) =="
run_neg_env
