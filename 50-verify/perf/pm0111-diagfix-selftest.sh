#!/bin/bash
# pm0111-diagfix-verify 自检：4 份合成日志，验四态
set -u
V=/home/links-dev/netTest/GitProj/linux-desktop-perfect/50-verify/perf/pm0111-diagfix-verify.py
D=/tmp/pm0111-diagfix-cases
mkdir -p "$D"

cat > "$D/good.log" <<'EOF'
[SHADOW-NULL] hwnd=(nil) GWL_WNDPROC -> 0x7f1234567890 rejected（NULL 不落地，K-891）
[SHADOW-TABLE] entries=7 null_slots=0
EOF

cat > "$D/bad_null.log" <<'EOF'
[SETWNDLONG-SHADOW] hwnd=(nil) GWL_WNDPROC -> 0x7f1234567890 (影子表)
[SHADOW-TABLE] entries=8 null_slots=1
EOF

cat > "$D/bad_crash.log" <<'EOF'
[SHADOW-NULL] hwnd=(nil) GWL_WNDPROC -> 0x7f1 rejected
Unhandled exception. System.Threading.SynchronizationLockException: The write lock is being released without being held.
[SHADOW-TABLE] entries=7 null_slots=0
EOF

cat > "$D/need_evidence.log" <<'EOF'
[SHADOW-NULL] hwnd=(nil) GWL_WNDPROC -> 0x7f1 rejected
EOF

for c in good bad_null bad_crash need_evidence; do
  echo "== $c =="
  python3 "$V" --parse-only "$D/$c.log"
  echo "rc=$?"
done
