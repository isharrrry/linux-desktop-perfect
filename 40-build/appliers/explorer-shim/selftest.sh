#!/bin/bash
# PM-0119 launcher 鍗曟祴锛氱敤 stub 椤舵浛 gdbus/nautilus/xdg-open锛岄獙璇?#   鈶?涓ょ鍏ュ弬瑙ｆ瀽锛坄/select, "<path>"` 涓庤８璺緞锛?#   鈶?涓夌骇闄嶇骇椤哄簭涓庛€屽叏澶辫触閫€鍑?1銆?#   鈶?姣忔閮藉啓瀹¤鏃ュ織锛堣皝鑳界湅鍒板懡涓簡鍝竴绾э級
set -u
SHIM="${SHIM:-/home/links-dev/bin/wpf-explorer-shim}"
T=/tmp/pm0119-stub
LOG=/tmp/wpf-explorer-shim.log
rm -rf "$T"; mkdir -p "$T/bin" "$T/log"

mk() {  # mk <name> <exitcode>
    printf '#!/bin/bash\necho "%s $*" >> %s/log/calls.txt\nexit %s\n' "$1" "$T" "$2" > "$T/bin/$1"
    chmod +x "$T/bin/$1"
}

PASS=0; FAIL=0
chk() { # chk <desc> <expected> <actual>
    if [ "$2" = "$3" ]; then echo "PASS $1 ($3)"; PASS=$((PASS+1)); else echo "FAIL $1 expected=$2 actual=$3"; FAIL=$((FAIL+1)); fi
}

# 鈹€鈹€ 鈶?鍏ュ弬瑙ｆ瀽锛坉ry-run锛屼笉璋冭捣浠讳綍涓滆タ锛?鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€
out=$(WPF_EXPLORER_DRY=1 "$SHIM" '/select, "/tmp/stgit/a.txt"')
chk "dry/select-mode"   "DRY MODE=select TARGET=/tmp/stgit/a.txt" "$(echo "$out" | sed 's/ DIR=.*//')"
out=$(WPF_EXPLORER_DRY=1 "$SHIM" '/tmp/stgit')
chk "dry/open-mode"     "DRY MODE=open TARGET=/tmp/stgit"         "$(echo "$out" | sed 's/ DIR=.*//')"

# 鈹€鈹€ 鈶?闄嶇骇椤哄簭 鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€
run_case() { # run_case <name> <gdbus_rc> <nautilus_rc> <xdg_rc> <expected_rc> <expected_tier>
    rm -f "$T/log/calls.txt"
    mk gdbus "$2"; mk nautilus "$3"; mk xdg-open "$4"
    PATH="$T/bin:$PATH" "$SHIM" '/select, "/tmp/stgit/a.txt"' >/dev/null 2>&1
    rc=$?
    calls=$(awk '{print $1}' "$T/log/calls.txt" 2>/dev/null | tr '\n' ',' )
    tier=$(tail -1 "$LOG" 2>/dev/null | awk '{print $NF}' | sed 's/RESULT=//')
    chk "$1/rc"   "$5" "$rc"
    chk "$1/tier" "$6" "$tier"
    echo "    calls=$calls"
}

run_case "tier1-ok"      0 0 0  0 ok_tier1_filemanager1
run_case "tier2-ok"      1 0 0  0 ok_tier2_nautilus_select
run_case "tier3-ok"      1 1 0  0 ok_tier3_xdg_open
run_case "all-fail"      1 1 1  1 1_all_tiers_failed

# 鈹€鈹€ 鈶?鍏ㄥけ璐ユ椂纭疄璇曡繃涓夌骇 鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€鈹€
echo "    (all-fail 鐨勮皟鐢ㄥ簭鍒楄涓婁竴琛?calls=)"

echo "SUMMARY pass=$PASS fail=$FAIL"
[ "$FAIL" = "0" ] || exit 1
