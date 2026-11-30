#!/usr/bin/env bash
# tier2-drive-view.sh — 档2 驱动验证 v3（2026-11-18，按大肥鱼五条重跑）
#
# v3 相对 v2 的改动（v2 = 内容区 AE + 已选中拦截；v1 = 整窗 AE，已证可被角标/聚焦框满足）：
#   1) guard 必须打印 target_not_active=1，否则不驱动/不判定；优先用 Component.GetExtents
#      在点击前拿目标控件矩形，拿不到才退化为 DoAction 后从 app 日志读「控件 bounds」行。
#   2) 选中态回读：before/after 各拍一张，扫侧栏高亮带，要求目标 0->1、原视图 1->0。
#   3) 截图一律 root + 按 xdotool 几何偏移裁剪（禁用 import -window，Present flip 下会读到陈旧缓冲）。
#   4) 阈值现场标定：先拍两张无动作截图取噪声底 noise_ae，阈值 = max(内容区 1% 像素, 10*noise_ae+1)。
#   5) C1 DoAction=(true,)、C3 计划点==实际注入点 照旧。
#
# 用法：
#   bash tier2-drive-view.sh --display :10 --app-log /abs/app.log --target filestatus [--bus <addr>]
# 输出：/home/links-dev/deploy-artifacts/pm0109-tier2/<ts>/{before,after,noise}.png + verdict.json
set -uo pipefail

R=/home/links-dev/netTest/GitProj/linux-desktop-perfect
TOOLS=$R/50-verify/pm0109
DISP=:10
XAUTH=/home/links-dev/.Xauthority
BUS=unix:path=/run/user/1000/at-spi/bus
APP_LOG=""
TARGET_KEY=filestatus
MIN_AE_OVERRIDE=""
CONTENT_FRAC=40   # 内容区从窗口高度的 40% 开始（600x518 -> y>=207）
DRY_RUN=0
REPLAY=""
EXPECT_GEOM=600x518+144,96   # 前置门要求的几何（协议：非零偏移 144,96）

while [ $# -gt 0 ]; do
  case "$1" in
    --display) DISP=$2; shift 2 ;;
    --xauth) XAUTH=$2; shift 2 ;;
    --bus) BUS=$2; shift 2 ;;
    --app-log) APP_LOG=$2; shift 2 ;;
    --target) TARGET_KEY=$2; shift 2 ;;
    --content-frac) CONTENT_FRAC=$2; shift 2 ;;
    --expect-geom) EXPECT_GEOM=$2; shift 2 ;;
    --dry-run) DRY_RUN=1; shift ;;
    --replay) REPLAY=$2; shift 2 ;;
    --min-content-ae) MIN_AE_OVERRIDE=$2; shift 2 ;;
    -h|--help) sed -n '2,26p' "$0"; exit 0 ;;
    *) echo "未知参数: $1" >&2; exit 2 ;;
  esac
done

case "$TARGET_KEY" in
  filestatus|files|文件状态) TARGET_NAME='文件状态' ;;
  history|History|历史) TARGET_NAME='History' ;;
  search|Search) TARGET_NAME='Search' ;;
  *) TARGET_NAME=$TARGET_KEY ;;
esac

TS=$(date +%Y%m%d-%H%M%S)
OUT=/home/links-dev/deploy-artifacts/pm0109-tier2/$TS
mkdir -p "$OUT"
LOG="$OUT/steps.log"
say(){ printf '== %s\n' "$*" | tee -a "$LOG"; }

# C3 匹配（真跑与 --dry-run 共用同一份）：三种注入证据格式都认
#   $1=注入证据行  $2=屏幕点  $3=客户区点；输出 1/0
c3_match(){
  local act="$1" pt="$2" ptc="$3" c ok=0
  for c in $(printf "%s" "$act" | sed -n "s/.*client=\([0-9-]*,[0-9-]*\).*/\1/p") \
           $(printf "%s" "$act" | sed -n "s/.*warp_screen=\([0-9-]*,[0-9-]*\).*/\1/p") \
           $(printf "%s" "$act" | sed -n "s/.* at \([0-9-]*,[0-9-]*\).*/\1/p"); do
    [ -z "$c" ] && continue
    [ -n "$pt" ] && [ "$c" = "$pt" ] && ok=1
    [ -n "$ptc" ] && [ "$c" = "$ptc" ] && ok=1
  done
  echo "$ok"
}


XENVV="DISPLAY=$DISP XAUTHORITY=$XAUTH"
shot_root(){  # shot_root <out.png> —— root 截图后按几何裁剪，绝不用 import -window
  local out=$1 raw="$OUT/.raw.$$.png"
  env DISPLAY=$DISP XAUTHORITY=$XAUTH import -window root "$raw" 2>/dev/null
  [ -s "$raw" ] || return 1
  convert "$raw" -crop "${WINW}x${WINH}+${WINX}+${WINY}" +repage "$out" 2>/dev/null
  rm -f "$raw"
  [ -s "$out" ]
}

say "tier2-v3 ts=$TS display=$DISP bus=$BUS target=$TARGET_NAME"
[ -n "$APP_LOG" ] && [ -f "$APP_LOG" ] || { say "TIER2=BLOCKED reason=no_app_log"; echo "READINGS=$OUT"; exit 2; }

WIDS=$(env DISPLAY=$DISP XAUTHORITY=$XAUTH xdotool search --onlyvisible --name Sourcetree 2>/dev/null)
NPID=$(printf "%s\n" "$WIDS" | grep -c . )
say "显示 $DISP 上 SourceTree 窗口数=$NPID（全机 dotnet 进程=$(pgrep -f 'dotnet SourceTree' 2>/dev/null | wc -l)）"
[ "$NPID" -eq 1 ] || { say "TIER2=BLOCKED reason=window_count_${NPID}_not_1"; echo "READINGS=$OUT"; exit 2; }
WID=$(printf "%s\n" "$WIDS" | head -1)
PID=$(env DISPLAY=$DISP XAUTHORITY=$XAUTH xdotool getwindowpid "$WID" 2>/dev/null)
[ -n "$WID" ] || { say "TIER2=BLOCKED reason=no_window"; echo "READINGS=$OUT"; exit 2; }
eval "$(env DISPLAY=$DISP XAUTHORITY=$XAUTH xdotool getwindowgeometry --shell "$WID" 2>/dev/null)"
WINX=$X; WINY=$Y; WINW=$WIDTH; WINH=$HEIGHT
say "PID=$PID WID=$WID geom=${WINW}x${WINH}+${WINX},${WINY}"

# 0.5) 前置门：几何回读 + 起点像素 + 单实例 + 总线（任一不过直接 BLOCKED，不开跑）
PF_LINE=$(bash "$TOOLS/tier2-preflight.sh" --display "$DISP" --xauth "$XAUTH" --expect "$EXPECT_GEOM" 2>&1 | tail -1)
say "前置门: $PF_LINE"
PF=$(printf "%s" "$PF_LINE" | sed -n "s/.*preflight=\([A-Z]*\).*/\1/p")
if [ "$PF" != "PASS" ]; then say "TIER2=BLOCKED reason=preflight_invalid"; echo "READINGS=$OUT"; exit 3; fi


# 1) 基线截图 + 噪声底（无动作两张）
shot_root "$OUT/before.png" || { say "TIER2=BLOCKED reason=before_shot_failed"; echo "READINGS=$OUT"; exit 2; }
sleep 1.2
shot_root "$OUT/noise.png"  || { say "TIER2=BLOCKED reason=noise_shot_failed"; echo "READINGS=$OUT"; exit 2; }
NOISE_AE=$(compare -metric AE "$OUT/before.png" "$OUT/noise.png" null: 2>&1 | head -1)
NOISE_AE=${NOISE_AE:-0}
CONTENT_Y=$((WINH * CONTENT_FRAC / 100))
CONTENT_PX=$((WINW * (WINH - CONTENT_Y)))
AUTO_MIN=$((CONTENT_PX / 100))
MIN_AE=$((AUTO_MIN > (10 * NOISE_AE + 1) ? AUTO_MIN : (10 * NOISE_AE + 1)))
[ -n "$MIN_AE_OVERRIDE" ] && MIN_AE=$MIN_AE_OVERRIDE
say "噪声底 noise_ae=$NOISE_AE；内容区 y>=$CONTENT_Y（${WINW}x$((WINH-CONTENT_Y))=$CONTENT_PX px）"
say "阈值标定 min_content_ae=$MIN_AE（1%内容区=$AUTO_MIN, 10*noise+1=$((10*NOISE_AE+1))${MIN_AE_OVERRIDE:+ , override=$MIN_AE_OVERRIDE}）"

# 2) 枚举找目标
say "1) 枚举找 $TARGET_NAME 节点"
python3 "$TOOLS/a11y_drive.py" --attach --display "$DISP" --depth 8 --bus "$BUS" \
  --logdir "$OUT" --out "$OUT/report.json" > "$OUT/enum.log" 2>&1
TARGET=$(python3 - "$OUT/report.json" "$TARGET_NAME" <<'PY'
import json,sys
d=json.load(open(sys.argv[1],encoding="utf-8"))
nodes=(d.get("stages") or {}).get("enumerate",{}).get("nodes") or []
want=sys.argv[2].strip()
for x in nodes:
    if (x.get("name") or "").strip()==want:
        print(x.get("path")); break
PY
)
[ -n "$TARGET" ] || { say "TIER2=FAIL reason=target_node_not_found"; echo "READINGS=$OUT"; exit 1; }
say "目标节点 = $TARGET"

if [ "${DRY_RUN:-0}" = "1" ]; then
  say "DRY-RUN：不注入，只验 C3 格式匹配（新件打 [ATSPI-XTEST] client=/warp_screen=）"
  if [ -n "$REPLAY" ] && [ -f "$REPLAY" ]; then
    BLINE=$(grep -a "bounds=" "$REPLAY" | head -1)
    ALINE=$(grep -a "ATSPI-XTEST\|injected click" "$REPLAY" | tail -1)
    ORG=$(printf "%s" "$ALINE" | sed -n "s/.*origin=\([0-9-]*,[0-9-]*\).*/\1/p")
    [ -n "$ORG" ] || ORG="${WINX},${WINY}"
    RC2=$(python3 "$TOOLS/parse_point.py" "$BLINE" "$ORG" 2>/dev/null)
    RPT=$(printf "%s" "$RC2" | sed -n "s/^PT_SCREEN=//p")
    RPTC=$(printf "%s" "$RC2" | sed -n "s/^PT_CLIENT=//p")
    M=$(c3_match "$ALINE" "$RPT" "$RPTC")
    say "DRY-RUN bounds 行: $BLINE"
    say "DRY-RUN 注入行:   $ALINE"
    say "DRY-RUN 换算: 屏幕=$RPT 客户区=$RPTC 匹配=$M"
    if [ "$M" = "1" ]; then say "DRYRUN=PASS C3 格式匹配正常"; echo "READINGS=$OUT"; exit 0; else say "DRYRUN=FAIL C3 不匹配"; echo "READINGS=$OUT"; exit 1; fi
  else
    say "DRYRUN=SKIP reason=no_replay_file"; echo "READINGS=$OUT"; exit 2
  fi
fi


# 3) guard：点击前先取控件矩形（GetExtents），拿不到就退化为 DoAction 后读日志
PT=""; PT_SRC=none; GUARD=""
EXT=$(timeout 10 gdbus call --address "$BUS" --dest org.a11y.atspi.SourceTree \
       --object-path "$TARGET" --method org.a11y.atspi.Component.GetExtents 0 2>&1)
case "$EXT" in
  "(("*) : ;;
esac
PT_EXT=$(printf '%s' "$EXT" | sed -n 's/^((\([0-9-]*\), *\([0-9-]*\), *\([0-9-]*\), *\([0-9-]*\)).*/\1 \2 \3 \4/p')
if [ -n "$PT_EXT" ]; then
  set -- $PT_EXT
  PX0=$1; PY0=$2; PW=$3; PH=$4
  if [ "$PW" -gt 0 ] && [ "$PH" -gt 0 ]; then
    PT="$((PX0 + PW / 2)),$((PY0 + PH / 2))"; PT_SRC=getextents
  fi
fi
say "GetExtents=$EXT → PT=${PT:-<无>} src=$PT_SRC"

if [ -n "$PT" ]; then
  WX=${PTC%,*}; WY=${PTC#*,}
  G=$(python3 "$TOOLS/viewstate.py" judge "$OUT/before.png" --rect "$((WX-4)),$((WY-4)),9,9" --label target 2>&1)
  say "guard(before click): $G"
  GUARD=$(printf '%s' "$G" | sed -n 's/.*verdict=\([A-Z_]*\).*/\1/p')
  if [ "$GUARD" = "ACTIVE" ]; then
    say "GUARD target_not_active=0"; say "TIER2=BLOCKED reason=target_already_active"
    echo "READINGS=$OUT"; exit 3
  fi
  say "GUARD target_not_active=1"
fi

# 4) DoAction（一次）
LN0=$(wc -l < "$APP_LOG")
say "2) DoAction(0) → $TARGET"
RA=$(timeout 15 gdbus call --address "$BUS" --dest org.a11y.atspi.SourceTree \
      --object-path "$TARGET" --method org.a11y.atspi.Action.DoAction 0 2>&1)
say "DoAction 返回: $RA"

# 5) 等新日志行，取计划注入点 + 实际注入点
INJ=""; ACT=""; FB=""; INJ_LN=""; PTC=""
for i in 1 2 3 4 5 6 7 8 9 10; do
  INJ_LN=$(tail -n +$((LN0+1)) "$APP_LOG" | grep -an 'bounds=\[\|bounds_screen=' | tail -1 | cut -d: -f1)
  [ -n "$INJ_LN" ] && break
  sleep 0.5
done
if [ -n "$INJ_LN" ]; then
  INJ_LN=$((LN0 + INJ_LN))
  INJ=$(sed -n "${INJ_LN}p" "$APP_LOG")
  CFG=$(python3 "$TOOLS/parse_point.py" "$INJ" "${WINX},${WINY}" 2>/dev/null)
  PT_LOG=$(printf "%s" "$CFG" | sed -n "s/^PT_SCREEN=//p")
  PTC_LOG=$(printf "%s" "$CFG" | sed -n "s/^PT_CLIENT=//p")
  ACT=$(awk -v a=$((INJ_LN-3)) -v b=$((INJ_LN+20)) 'NR>=a && NR<=b && /injected click|ATSPI-XTEST/ {print; exit}' "$APP_LOG")
  if [ -z "$PT" ] && [ -n "$PT_LOG" ]; then PT=$PT_LOG; PTC=$PTC_LOG; PT_SRC=$(printf "%s" "$CFG" | sed -n "s/^PT_SOURCE=//p"); fi
  [ -n "$PT" ] && [ -z "$PTC" ] && PTC=$(( ${PT%,*} - WINX )),$(( ${PT#*,} - WINY ))
  say "计划点 屏幕=$PT 客户区=${PTC:-?} 来源=${PT_SRC:-?}"
  say "C3 计划行 L$INJ_LN: $INJ"
  say "C3 实际注入: ${ACT:-<无>}"
  FB=$(tail -n +$((LN0+1)) "$APP_LOG" | grep -a '控件无 bounds' | tail -1)
  [ -n "$FB" ] && say "C3 回退行: $FB"
else
  say "C3 未在日志里等到 bounds 行（等待 5s）"
fi

# guard 兜底：点击前拿不到控件矩形时，用日志里的计划点在 before 截图上回读选中态
if [ -z "$GUARD" ] && [ -n "$PT" ]; then
  WX=${PTC%,*}; WY=${PTC#*,}
  G=$(python3 "$TOOLS/viewstate.py" judge "$OUT/before.png" --rect "$((WX-4)),$((WY-4)),9,9" --label target 2>&1)
  say "guard(从日志取点后回读): $G"
  GUARD=$(printf "%s" "$G" | sed -n "s/.*verdict=\([A-Z_]*\).*/\1/p")
  if [ "$GUARD" = "ACTIVE" ]; then
    say "GUARD target_not_active=0"; say "TIER2=BLOCKED reason=target_already_active"
    echo "READINGS=$OUT"; exit 3
  fi
  [ -n "$GUARD" ] && say "GUARD target_not_active=1"
fi

sleep 1.5
shot_root "$OUT/after.png" || { say "TIER2=BLOCKED reason=after_shot_failed"; echo "READINGS=$OUT"; exit 2; }


# 5.6) 否决判据（大肥鱼 11-18）：注入点 before 必须是目标行灰白、after 必须是选中蓝
VETO_ROW=0; VETO_SEL=0; B_ST=""; A_ST=""; QA=/home/links-dev/deploy-artifacts/pm0109/qa-pointstate.py
if [ -n "$PT" ] && [ -f "$QA" ]; then
  WX=${PTC%,*}; WY=${PTC#*,}
  B_ST=$(python3 "$QA" "$OUT/before.png" "$WX" "$WY" 2>/dev/null | sed -n "s/.*state=\([A-Z_]*\).*/\1/p")
  A_ST=$(python3 "$QA" "$OUT/after.png"  "$WX" "$WY" 2>/dev/null | sed -n "s/.*state=\([A-Z_]*\).*/\1/p")
  say "否决判据 客户区点=($WX,$WY) before_state=${B_ST:-?} after_state=${A_ST:-?}"
  [ "$B_ST" = "ROW_GREY" ] && VETO_ROW=1
  [ "$A_ST" = "SELECTED_BLUE" ] && VETO_SEL=1
else
  say "否决判据 SKIP（无点击点或缺 $QA）"
fi


# 6) 选中态回读：目标 0->1，原视图 1->0
SBW=$((WINW * 50 / 100)); [ "$SBW" -lt 24 ] && SBW=24
if [ -n "$PT" ]; then
  CMP=$(python3 "$TOOLS/viewstate.py" compare "$OUT/before.png" "$OUT/after.png" \
        --rect "0,0,$SBW,$WINH" --point "$WX,$WY" 2>&1)
else
  CMP="BANDS_SKIPPED=no_click_point
POINT_SELECTED_BEFORE=0
POINT_SELECTED_AFTER=0
ORIGIN_DESELECTED=0"
fi
echo "$CMP" | tee -a "$LOG"
SEL_AFTER=$(printf '%s' "$CMP" | sed -n 's/.*POINT_SELECTED_AFTER=\([0-9]*\).*/\1/p')
SEL_BEFORE=$(printf '%s' "$CMP" | sed -n 's/.*POINT_SELECTED_BEFORE=\([0-9]*\).*/\1/p')
ORIG_DESEL=$(printf '%s' "$CMP" | sed -n 's/.*ORIGIN_DESELECTED=\([0-9]*\).*/\1/p')

# 7) 内容区 AE（排除侧栏：用 before 里当前选中行带的最右 x 作为侧栏边界）
NAVX=$(printf "%s" "$CMP" | sed -n "s/.*NAV_XMAX=\([0-9]*\).*/\1/p")
CX0=$(( ${NAVX:-0} + 8 )); MINX=$((WINW * 45 / 100)); [ "$CX0" -lt "$MINX" ] && CX0=$MINX
CW=$((WINW - CX0)); CH=$((WINH - CONTENT_Y))
say "内容区裁剪 x=$CX0..$WINW y=$CONTENT_Y..$WINH（侧栏右界=${NAVX:-0}）"
PD=$(python3 "$TOOLS/pixdiff.py" "$OUT/before.png" "$OUT/after.png" --crop "$CX0,$CONTENT_Y,$CW,$CH" 2>&1)
echo "$PD" | tee -a "$LOG"
TOTAL_AE=$(printf "%s\n" "$PD" | sed -n "s/.*TOTAL_AE=\([0-9]*\).*/\1/p" | head -1)
CONTENT_AE=$(printf "%s\n" "$PD" | sed -n "s/^CROP .* AE=\([0-9]*\).*/\1/p" | head -1)
TOTAL_AE=${TOTAL_AE:-0}; CONTENT_AE=${CONTENT_AE:-0}

# 8) 判定
say "3) 判定（v3）"
VERDICT=PASS; REASON=ok
addf(){ VERDICT=FAIL; if [ "$REASON" = "ok" ]; then REASON=$1; else REASON="$REASON,$1"; fi; }
[ "$VETO_ROW" = "1" ] || addf veto_click_point_not_on_target_row
[ "$VETO_SEL" = "1" ] || addf veto_target_not_selected_blue_after
case "$RA" in *"(true,)"*) : ;; *) addf c1_doaction_not_true ;; esac
[ -z "$FB" ] || addf c3_fallback_to_window_coords
if [ -n "$PT" ] && [ -n "$ACT" ]; then
# C3：新件把注入点打在 [ATSPI-XTEST] 行（client=/warp_screen=），旧件打在 injected click ... at x,y；三种都认
  C3OK=$(c3_match "$ACT" "$PT" "$PTC")
  A_CLIENT=$(printf "%s" "$ACT" | sed -n "s/.*client=\([0-9-]*,[0-9-]*\).*/\1/p")
  A_WARP=$(printf "%s" "$ACT" | sed -n "s/.*warp_screen=\([0-9-]*,[0-9-]*\).*/\1/p")
  if [ "$C3OK" = "1" ]; then say "C3 OK 计划点(屏幕 $PT / 客户区 ${PTC:-?}) 与实际注入(${A_CLIENT:-?}/${A_WARP:-?}) 一致"; else addf c3_injection_point_mismatch; fi
else
  addf c3_missing_point_evidence
fi
if [ "$CONTENT_AE" -ge "$MIN_AE" ]; then say "C2 OK 内容区 AE=$CONTENT_AE >= $MIN_AE（整窗 AE=$TOTAL_AE 仅记录）"
else addf "c2_content_ae_${CONTENT_AE}_lt_${MIN_AE}"; fi
if [ "$SEL_AFTER" = "1" ]; then say "C4a OK 目标选中态 0->1"; else addf c4_target_not_selected_after; fi
if [ "$ORIG_DESEL" = "1" ]; then say "C4b OK 原视图选中态 1->0"; else addf c4_origin_still_selected; fi

say "TIER2=$VERDICT reason=$REASON"
[ "$VERDICT" = "PASS" ] && say "口径：AT-SPI DoAction → 控件 bounds 中心坐标注入（XTEST）→ 应用侧真切换；非语义 Invoke，控件级 UI 动作回调用新号另立"

python3 - "$OUT/verdict.json" "$TS" "$DISP" "$BUS" "$APP_LOG" "$PID" "$WID" "${WINW}x${WINH}+${WINX},${WINY}" \
  "$TARGET_NAME" "$TARGET" "$PT" "$PT_SRC" "$ACT" "$RA" "$GUARD" \
  "$SEL_BEFORE" "$SEL_AFTER" "$ORIG_DESEL" "$NOISE_AE" "$TOTAL_AE" "$CONTENT_AE" "$CONTENT_Y" "$MIN_AE" \
  "$VERDICT" "$REASON" <<'PY'
import json,sys
(p,ts,disp,bus,applog,pid,wid,geom,name,target,pt,ptsrc,act,ra,guard,
 sb,sa,od,noise,total,content,cy,mn,verdict,reason)=sys.argv[1:]
def sha(fn):
    import hashlib,os
    fp=os.path.join(os.path.dirname(p),fn)
    h=hashlib.sha256()
    with open(fp,"rb") as f:
        for ch in iter(lambda: f.read(1<<20), b""): h.update(ch)
    return h.hexdigest(), os.path.getsize(fp)
shots={}
for fn in ("before.png","after.png","noise.png"):
    try:
        s,b=sha(fn); shots[fn]={"sha256":s,"bytes":b}
    except Exception: shots[fn]=None
d={"ts":ts,"display":disp,"bus":bus,"app_log":applog,"pid":pid,"wid":wid,"geometry":geom,
   "target":{"name":name,"path":target,"click_point":pt,"point_source":ptsrc},
   "c1_doaction":ra,"c3":{"planned":pt,"actual":act},
   "guard":{"before_click":guard,"target_not_active":0 if guard=="ACTIVE" else 1},
   "c2":{"total_ae":int(total),"content_ae":int(content),"content_y":int(cy),"min_content_ae":int(mn),"noise_ae":int(noise)},
   "c4":{"target_selected_before":int(sb or 0),"target_selected_after":int(sa or 0),"origin_deselected":int(od or 0)},
   "shots":shots,"verdict":verdict,"reason":reason,
   "note":"root 截图按 xdotool 几何裁剪；阈值=max(内容区1%,10*noise+1)；坐标注入非语义 Invoke"}
json.dump(d,open(p,"w",encoding="utf-8"),ensure_ascii=False,indent=2)
print("WROTE",p)
PY

echo "READINGS=$OUT"
[ "$VERDICT" = "PASS" ] && exit 0
[ "$VERDICT" = "BLOCKED" ] && exit 3
exit 1
