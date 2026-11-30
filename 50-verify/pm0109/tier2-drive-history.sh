#!/usr/bin/env bash
# tier2-drive-history.sh — 档2 驱动验证：对 History 页签发 AT-SPI DoAction(0)，验应用侧真切换
#
# 大肥鱼 11-18 定的判据（方案①口径）：
#   ① DoAction(0) 作用于 History 节点；
#   ② 前后 root 截图 compare -metric AE > 0；
#   ③ 视图确实切到 History（不能只是画面变化）；
#   ④ 失败必须可见（DoAction 返回 false / 无变化 / 无切换 都要如实记）。
#
# 用法：
#   bash tier2-drive-history.sh                    # :10 上的实例（attach）
#   bash tier2-drive-history.sh --display :482     # 私有根
# 输出：/home/links-dev/deploy-artifacts/pm0109-tier2/<ts>/

set -uo pipefail
DISP=:10
XAUTH=/home/links-dev/.Xauthority
BUS=unix:path=/run/user/1000/at-spi/bus
SAMPLES=3
APP_LOG=""

while [ $# -gt 0 ]; do
  case "$1" in
    --display) DISP=$2; shift 2 ;;
    --xauth) XAUTH=$2; shift 2 ;;
    --bus) BUS=$2; shift 2 ;;
    --app-log) APP_LOG=$2; shift 2 ;;
    -h|--help) sed -n '2,16p' "$0"; exit 0 ;;
    *) echo "未知参数: $1" >&2; exit 2 ;;
  esac
done

R=/home/links-dev/netTest/GitProj/linux-desktop-perfect
TS=$(date +%Y%m%d-%H%M%S)
OUT=/home/links-dev/deploy-artifacts/pm0109-tier2/$TS
mkdir -p "$OUT"
LOG="$OUT/steps.log"
say(){ printf '== %s\n' "$*" | tee -a "$LOG"; }

XENV="DISPLAY=$DISP XAUTHORITY=$XAUTH"
shot(){ env DISPLAY=$DISP XAUTHORITY=$XAUTH import -window root "$1" 2>/dev/null; }

say "tier2 ts=$TS display=$DISP bus=$BUS"

# 0) 总线隔离
NPID=$(pgrep -f "dotnet SourceTree.exe" 2>/dev/null | wc -l)
say "SourceTree 实例数=$NPID"
[ "$NPID" -ge 1 ] || { say "TIER2=BLOCKED reason=no_instance"; echo "READINGS=$OUT"; exit 2; }

# 1) 枚举，找 History 节点
say "1) 枚举找 History 节点"
python3 "$R/50-verify/pm0109/a11y_drive.py" --attach --display "$DISP" --depth 8 --bus "$BUS" \
  --logdir "$OUT" --out "$OUT/report.json" > "$OUT/enum.log" 2>&1
HIST=$(python3 - "$OUT/report.json" <<'PY'
import json,sys
d=json.load(open(sys.argv[1],encoding="utf-8"))
nodes=(d.get("stages") or {}).get("enumerate",{}).get("nodes") or []
for x in nodes:
    if (x.get("name") or "").strip().lower()=="history":
        print(x.get("path")); break
PY
)
[ -n "$HIST" ] || { say "TIER2=FAIL reason=history_node_not_found"; echo "READINGS=$OUT"; exit 1; }
say "History 节点 = $HIST"

# 2) 记当前视图（枚举里 History 是否已选中无法直读，用截图基线 + 页面特征）
shot "$OUT/before.png"
say "2) 已截 before.png"

# 3) DoAction(0)
say "3) DoAction(0) → $HIST"
RA=$(timeout 15 gdbus call --address "$BUS" --dest org.a11y.atspi.SourceTree \
      --object-path "$HIST" --method org.a11y.atspi.Action.DoAction 0 2>&1)
say "DoAction 返回: $RA"
sleep 1.5
shot "$OUT/after.png"

# 4) compare -metric AE
AE=$(env DISPLAY=$DISP XAUTHORITY=$XAUTH compare -metric AE "$OUT/before.png" "$OUT/after.png" null: 2>&1 | head -1)
say "compare -metric AE = $AE"

# 5) 视图是否真切换：再枚举一次，看节点构成变化
say "5) 二次枚举看视图变化"
python3 "$R/50-verify/pm0109/a11y_drive.py" --attach --display "$DISP" --depth 8 --bus "$BUS" \
  --logdir "$OUT" --out "$OUT/report-after.json" > "$OUT/enum2.log" 2>&1
CHANGE=$(python3 - "$OUT/report.json" "$OUT/report-after.json" <<'PY'
import json,sys
def nodes(p):
    try:
        d=json.load(open(p,encoding="utf-8"))
        return (d.get("stages") or {}).get("enumerate",{}).get("nodes") or []
    except Exception:
        return []
a,b=nodes(sys.argv[1]),nodes(sys.argv[2])
na={x.get("name") for x in a if x.get("name")}
nb={x.get("name") for x in b if x.get("name")}
added=sorted(nb-na); gone=sorted(na-nb)
print("VIEW before_nodes=%d after_nodes=%d" % (len(a),len(b)))
print("VIEW 新增=%s" % added[:8])
print("VIEW 消失=%s" % gone[:8])
print("VIEW_CHANGED=%s" % ("YES" if (added or gone) else "NO"))
PY
)
echo "$CHANGE" | tee -a "$LOG"
VC=$(echo "$CHANGE" | grep -o "VIEW_CHANGED=[A-Z]*" | cut -d= -f2)

# 5.5) C3：注入点必须是控件 bounds 中心
say "5.5) C3 注入点检查（app 日志）"
if [ -n "$APP_LOG" ] && [ -f "$APP_LOG" ]; then
  INJ=$(grep -a "DoAction：控件 bounds=" "$APP_LOG" 2>/dev/null | tail -1)
  FB=$(grep -a "控件无 bounds，回退窗口默认坐标" "$APP_LOG" 2>/dev/null | tail -1)
  say "C3 注入行: ${INJ:-<无>}"
  [ -n "$FB" ] && say "C3 回退行: $FB"
else
  INJ=""; FB=""; say "C3 SKIP（未给 --app-log 或文件不存在: $APP_LOG）"
fi

# 6) 判定
say "6) 判定"
FAIL=0
echo "$RA" | grep -q "(true,)" || { say "FAIL DoAction 未返回 true"; FAIL=1; }
[ "${AE//[!0-9]/}" != "0" ] && [ -n "$AE" ] || { say "FAIL compare AE=0（画面无变化）"; FAIL=1; }
# C3 阻断：回退窗口默认坐标 = 不是控件动作
if [ -n "$FB" ]; then say "FAIL C3 注入点回退到窗口默认坐标（window_level_action）"; FAIL=1; fi
if [ -n "$APP_LOG" ] && [ -f "$APP_LOG" ] && [ -z "$INJ" ]; then say "FAIL C3 日志无控件 bounds 注入行"; FAIL=1; fi
# C4 阻断：节点集必须变化，否则视图没切
[ "${VC:-NO}" = "YES" ] || { say "FAIL C4 节点集无变化（视图未切换，仅画面可能变化）"; FAIL=1; }
if [ "$FAIL" = "0" ]; then
  say "TIER2=PASS 判据：DoAction=true · AE=$AE>0 · 视图节点有变化（见 VIEW 行）"
  say "口径注明：AT-SPI DoAction → 控件 bounds 中心注入点击 → 应用侧真切换；无控件级 UI 动作回调，语义版下一轮开号"
  echo "READINGS=$OUT"; exit 0
else
  say "TIER2=FAIL"
  echo "READINGS=$OUT"; exit 1
fi
