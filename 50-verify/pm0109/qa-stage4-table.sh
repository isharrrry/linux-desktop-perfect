#!/usr/bin/env bash
# qa-stage4-table.sh —— 机器生成 PM-0109 阶段 4「件一致性表」行（禁止手抄 sha/PID/几何）
#
# 为什么有它：上一轮三档分别跑在 d8d9920b / 2679f210 / c3622c16 上，靠人手写表，
# 出现过「该件未跑测试」这类错记。本脚本把每行的件 sha、字节、inode、PID、[LAUNCH]、
# 几何、判定一次取齐并追加成 markdown 行；同一件同一档可逐轮追加。
#
# 用法：
#   qa-stage4-table.sh --tier d0 --tag r1 --run      # 实跑档 0 判定（qa-pm0109-d0.sh）
#   qa-stage4-table.sh --tier t1 --tag a1 --run      # 实跑档 1 枚举 + 7 项判定
#   qa-stage4-table.sh --tier t2 --tag a1 --verdict <verdict.json>   # 只记录档 2 结论
#   qa-stage4-table.sh --tier d0 --tag r1 --verdict <verdict.json>   # 复用已有结论
#   qa-stage4-table.sh --tier t2 --tag x --verdict v.json --pid 778876 \
#       --launch 'N:[LAUNCH] ...' --geom 600x518+144,96 \
#       --shim-sha <sha24> --shim-bytes <n> --shim-inode <n> --note '...'
#   ↑ 事后补挂已退出实例：实例已死不读 /proc，必须给全 shim 三项；脚本拒绝猜值
#     （2026-11-19 加，供阶段 4 补档 2 行；不带这些参数时行为与旧版完全一致）
# 输出：<OUT>/table.md（追加一行）、<OUT>/row-<ts>.json；stdout 打印该行。
set -uo pipefail

DISP=:10
XAUTH=/home/links-dev/.Xauthority
APP_LOG=/home/links-dev/app-x10.log
OUT=/home/links-dev/deploy-artifacts/pm0109-table
R=/home/links-dev/netTest/GitProj/linux-desktop-perfect
TIER=""; TAG=""; RUN=0; VERDICT_JSON=""; NOTE=""; OVRMETA=""
OVR_PID=""; OVR_LAUNCH=""; OVR_GEOM=""; OVR_SHA=""; OVR_BYTES=""; OVR_INODE=""

while [ $# -gt 0 ]; do
  case "$1" in
    --display) DISP=$2; shift 2 ;;
    --xauth) XAUTH=$2; shift 2 ;;
    --app-log) APP_LOG=$2; shift 2 ;;
    --out) OUT=$2; shift 2 ;;
    --tier) TIER=$2; shift 2 ;;
    --tag) TAG=$2; shift 2 ;;
    --run) RUN=1; shift ;;
    --verdict) VERDICT_JSON=$2; shift 2 ;;
    --pid) OVR_PID=$2; shift 2 ;;
    --launch) OVR_LAUNCH=$2; shift 2 ;;
    --geom) OVR_GEOM=$2; shift 2 ;;
    --shim-sha) OVR_SHA=$2; shift 2 ;;
    --shim-bytes) OVR_BYTES=$2; shift 2 ;;
    --shim-inode) OVR_INODE=$2; shift 2 ;;
    --note) NOTE=$2; shift 2 ;;
    -h|--help) sed -n '2,26p' "$0"; exit 0 ;;
    *) echo "未知参数: $1" >&2; exit 2 ;;
  esac
done

[ -n "$TIER" ] || { echo "缺 --tier d0|t1|t2" >&2; exit 2; }
[ -n "$TAG" ] || TAG=$(date +%H%M%S)
mkdir -p "$OUT"
TS=$(date +%Y-%m-%d_%H:%M:%S)
export DISPLAY="$DISP" XAUTHORITY="$XAUTH"

WID=$(xdotool search --onlyvisible --name SourceTree 2>/dev/null | head -1)
[ -n "${WID:-}" ] || { echo "TABLE=FAIL reason=no_window"; exit 3; }
PID=$(xdotool getwindowpid "$WID" 2>/dev/null || echo 0)
[ "$PID" != "0" ] || { echo "TABLE=FAIL reason=no_pid"; exit 3; }
if [ -n "$OVR_PID" ]; then
  OVRMETA="${OVRMETA}pid=$OVR_PID(live=$PID);"
  PID=$OVR_PID
fi

# 只读主窗几何（隐藏辅助窗是 800x600+0,0，必须按 WID 取）
GM=$(xdotool getwindowgeometry --shell "$WID" 2>/dev/null)
GX=$(printf '%s\n' "$GM" | sed -n 's/^X=//p')
GY=$(printf '%s\n' "$GM" | sed -n 's/^Y=//p')
GW=$(printf '%s\n' "$GM" | sed -n 's/^WIDTH=//p')
GH=$(printf '%s\n' "$GM" | sed -n 's/^HEIGHT=//p')
GEOM="${GW}x${GH}+${GX},${GY}"
if [ -n "$OVR_GEOM" ]; then
  OVRMETA="${OVRMETA}geom=$OVR_GEOM;"
  GEOM=$OVR_GEOM
fi

SHIM=$(awk '/libwpfwin32/ {print $6; exit}' "/proc/$PID/maps" 2>/dev/null)
if [ -n "${SHIM:-}" ] && [ -f "$SHIM" ]; then
  SHA=$(sha256sum "$SHIM" | cut -c1-24)
  BYTES=$(stat -c%s "$SHIM")
  INODE=$(stat -c%i "$SHIM")
elif [ -n "$OVR_SHA" ] && [ -n "$OVR_BYTES" ] && [ -n "$OVR_INODE" ]; then
  SHA=$OVR_SHA; BYTES=$OVR_BYTES; INODE=$OVR_INODE
  OVRMETA="${OVRMETA}shim=override;"
else
  echo "TABLE=FAIL reason=no_maps_for_pid_$PID" >&2
  echo "实例已退出时不能读 /proc；必须给全 --shim-sha/--shim-bytes/--shim-inode，拒绝猜值" >&2
  exit 3
fi

LAUNCH_LINE=$(grep -naF "[LAUNCH]" "$APP_LOG" 2>/dev/null | tail -1 | cut -c1-200)
if [ -z "${LAUNCH_LINE:-}" ]; then LAUNCH_LINE="NO_LAUNCH"; fi
if [ -n "$OVR_LAUNCH" ]; then
  OVRMETA="${OVRMETA}launch=explicit;"
  LAUNCH_LINE=$OVR_LAUNCH
fi

VERDICT="NOT_RUN"; DETAIL=""
if [ "$RUN" = "1" ]; then
  if [ "$TIER" = "d0" ]; then
    J=$(bash /home/links-dev/deploy-freeze/qa-pm0109/qa-pm0109-d0.sh "$WID" "$TAG" 2>&1)
    RC=$?
    echo "$J" | tee "$OUT/d0-$TAG.json" >/dev/null
    V=$(printf '%s' "$J" | sed -n 's/.*"verdict":"\([A-Z]*\)".*/\1/p')
    VERDICT=${V:-UNKNOWN}
    DETAIL="d0_rc=$RC $(printf '%s' "$J" | cut -c1-220)"
  elif [ "$TIER" = "t1" ]; then
    D="$OUT/t1-$TAG"
    mkdir -p "$D"
    python3 "$R/50-verify/pm0109/${QA_ENUM:-a11y_drive.py}" --attach --display "$DISP" --depth 8 \
      --logdir "$D" --out "$D/report.json" > "$D/enum.log" 2>&1
    ERC=$?
    J=$(python3 "$R/50-verify/pm0109/qa-enum-format.py" "$D/report.json" 2>&1 | tail -4)
    echo "$J" > "$D/judge.txt"
    H=$(printf '%s' "$J" | sed -n 's/.*HIT=\([0-9]*\/[0-9]*\).*/\1/p')
    V=$(printf '%s' "$J" | sed -n 's/.*TIER1_VERDICT=\([A-Z]*\).*/\1/p')
    VERDICT=${V:-UNKNOWN}
    DETAIL="enum_rc=$ERC HIT=${H:-?} "
    DETAIL="$DETAIL$(printf '%s' "$J" | grep -a 'HIT=' | tail -1 | cut -c1-120)"
  elif [ "$TIER" = "t2" ]; then
    echo "档 2 需要驱动，不提供 --run；用 --verdict 挂 tier2 脚本产出的 verdict.json" >&2
    exit 2
  else
    echo "未知 --tier $TIER" >&2
    exit 2
  fi
fi

if [ -n "$VERDICT_JSON" ] && [ -f "$VERDICT_JSON" ]; then
  V=$(python3 - "$VERDICT_JSON" <<'PY'
import json,sys
d=json.load(open(sys.argv[1],encoding="utf-8"))
print(d.get("verdict","UNKNOWN"))
PY
)
  [ -n "${V:-}" ] && VERDICT=$V
  DETAIL="$DETAIL verdict_json=$VERDICT_JSON"
fi
if [ -n "$NOTE" ]; then DETAIL="$DETAIL note=$NOTE"; fi

# 表头（只写一次）
TABLE="$OUT/table.md"
if [ ! -f "$TABLE" ]; then
  {
    echo "# PM-0109 阶段 4 件一致性表（qa-stage4-table.sh 生成，勿手改）"
    echo ""
    echo "| 档 | 标签 | 时间 | shim sha | 字节 | inode | PID | 几何 | 判定 | 详情 |"
    echo "|---|---|---|---|---|---|---|---|---|---|"
  } >> "$TABLE"
fi

ROW="| $TIER | $TAG | $TS | $SHA | $BYTES | $INODE | $PID | $GEOM | $VERDICT | ${DETAIL//|/\\|} |"
printf '%s\n' "$ROW" | tee -a "$TABLE"

python3 - "$OUT/row-$(date +%Y%m%d-%H%M%S).json" "$TIER" "$TAG" "$TS" "$SHA" "$BYTES" "$INODE" "$PID" "$GEOM" "$VERDICT" "$DETAIL" "$DISP" "$WID" "$LAUNCH_LINE" "$OVRMETA" <<'PY'
import json,sys
(p,tier,tag,ts,sha,by,ino,pid,geom,verdict,detail,disp,wid,launch,ovr)=sys.argv[1:]
json.dump({"tier":tier,"tag":tag,"time":ts,"shim_sha":sha,"shim_bytes":int(by),
           "shim_inode":int(ino),"pid":int(pid),"geometry":geom,"verdict":verdict,
           "detail":detail,"display":disp,"wid":wid,"launch":launch,
           "meta_override":ovr},
          open(p,"w",encoding="utf-8"),ensure_ascii=False,indent=2)
print("WROTE %s" % p)
PY

case "$VERDICT" in
  PASS) exit 0 ;;
  NOT_RUN) exit 0 ;;
  *) exit 1 ;;
esac
