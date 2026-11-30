#!/bin/bash
# pm0139-baseline.sh -- PM-0139 Day1 基线采样壳 v4（规格 v3 第5节；大肥鱼 20:1x 方案 A、21:0x 双门口径）
#
# 只串流程，不重写任何一件已有工具：
#   起实例     -> 运维的 restart-10-guarded.sh（不自己造 launch/kill/等窗）
#   归一化几何 -> wmctrl（非用户路径，报告头里必须写「经过归一化」）
#   采样/解析   -> pm0139-collect.py / pm0139-report.py（同目录）
#
# v3 相对 v2 的改动（只增记录，不动采样逻辑）：
#   1) 每次激励脉冲记 CLOCK_MONOTONIC 微秒起止 -> OUT/stim-pulses.log，并按轮汇总进 header.md
#      （平台 20:1x：没有激励窗口就没法把 stim / post-stim 分桶；大肥鱼 20:0x 同要求）
#   2) header.md 增加「配对核对」段：每轮 present/split/paired/orphan/duplicate/malformed 原样落笔
#   3) v2 的方案 A 固定激励、ROTATED 保护、content_state 不盖戳，全部保留不动
#   v4（大肥鱼 11-19 21:0x 签的双门口径 + 报头要求）：
#   1) 批报 warmup=2（前 2 帧剔除并报 n），判定走解析器的双门（<3ms 绝对 0.2ms / >=3ms 相对 5%）
#   2) header.md 增「环境与几何」段：按 env_hash + win_w×win_h 分列，最大化帧自成一桶
#
# 用法：
#   bash pm0139-baseline.sh --dry-run
#   bash pm0139-baseline.sh --out /home/links-dev/deploy-artifacts/pm0139/base-<ts> --view filestatus
#   bash pm0139-baseline.sh --attach 0x00c00008 --no-stimulus --out ...   # 只采样已在跑的实例
# 退出码：0 全通过；2 前置不满足；3 起实例失败；4 帧数不足；其余沿用子脚本
set -u
LAUNCHER=${LAUNCHER:-/home/links-dev/deploy-scripts/launch-10-7env-atspi1.sh}
RESTART=${RESTART:-/home/links-dev/deploy-scripts/restart-10-guarded.sh}
PREF=${PREF:-/home/links-dev/deploy-scripts/preflight-launch.sh}
HERE=$(cd "$(dirname "$0")" && pwd)
COL=$HERE/pm0139-collect.py
REP=$HERE/pm0139-report.py
SHAFILE=/home/links-dev/deploy-scripts/expected-shim.sha
BUS_SOCK=/run/user/1000/at-spi/bus
LOG=${X10_LOG:-/home/links-dev/app-x10.log}
OUT=""; VIEW=""; CS=""; ROUNDS=3; FRAMES=60; NEED=9; WAIT=90; DRY=0
ATTACH=""; STIM=1; POLL_TIMEOUT=180

now_us() { date +%s%6N; }
# 与 [PRESENT]/[S1_SPLIT] 的 ts_us 同一时钟（CLOCK_MONOTONIC 微秒）——
# 质量 20:2x 指出：激励窗口必须和 ts_us 同钟，否则分桶要事后估偏移，不严谨。
mono_us() { python3 -c 'import time;print(time.clock_gettime_ns(time.CLOCK_MONOTONIC)//1000)'; }

while [ $# -gt 0 ]; do
  case "$1" in
    --out) OUT=$2; shift 2 ;;
    --view) VIEW=$2; shift 2 ;;
    --content-state) CS=$2; shift 2 ;;
    --rounds) ROUNDS=$2; shift 2 ;;
    --frames) FRAMES=$2; shift 2 ;;
    --launcher) LAUNCHER=$2; shift 2 ;;
    --need) NEED=$2; shift 2 ;;
    --wait) WAIT=$2; shift 2 ;;
    --attach) ATTACH=$2; shift 2 ;;
    --poll-timeout) POLL_TIMEOUT=$2; shift 2 ;;
    --no-stimulus) STIM=0; shift ;;
    --dry-run) DRY=1; shift ;;
    *) echo "BAD_ARG $1"; exit 2 ;;
  esac
done

fail() { echo "BLOCKED reason=$1"; exit 2; }
echo "CHECK launcher = $LAUNCHER"
[ -f "$LAUNCHER" ] || fail launcher_missing
[ -f "$RESTART" ] || fail restart_missing
[ -f "$COL" ] || fail collector_missing
[ -f "$REP" ] || fail reporter_missing
command -v xdotool >/dev/null 2>&1 || echo "CHECK xdotool = missing（激励需要它；可用 --no-stimulus 跳过）"
command -v wmctrl >/dev/null 2>&1 || fail wmctrl_missing

S1SPLIT=$(grep -c '^export WPF_LINUX_S1_SPLIT=1' "$LAUNCHER" 2>/dev/null || true)
PRESENT3=$(grep -c '^export WPF_LINUX_PRESENT3=1' "$LAUNCHER" 2>/dev/null || true)
echo "CHECK present3_env = $((PRESENT3 > 0)) (1=ok，关掉会让帧全变 orphan)"
echo "CHECK s1_split_env = $((S1SPLIT > 0)) (1=ok)"
if [ -S "$BUS_SOCK" ]; then echo "CHECK a11y_bus = ok"; else echo "CHECK a11y_bus = missing"; fi
SHA=$(cat "$SHAFILE" 2>/dev/null || true)
echo "CHECK expected_shim = ${SHA:0:16}... len=${#SHA}"

if [ -z "$ATTACH" ]; then
  echo "--- 运维 preflight（只读） ---"
  bash "$PREF" "$LAUNCHER" "$NEED" "$SHA"; PRC=$?
  [ "$PRC" -eq 0 ] || { echo "BLOCKED reason=preflight_failed rc=$PRC"; exit 2; }
fi

if [ "$S1SPLIT" -lt 1 ] && [ -z "$ATTACH" ]; then
  echo "BLOCKED reason=s1_split_env_missing（平台尚未发 [S1_SPLIT]；此时采到的帧全是 orphan，不许假装有数据）"
  echo "  要补的一行：export WPF_LINUX_S1_SPLIT=1   # 在 $LAUNCHER 的 WPF_LINUX_PRESENT3 旁边"
  exit 2
fi

if [ "$DRY" -eq 1 ] && [ -z "$OUT" ]; then
  OUT=/home/links-dev/deploy-artifacts/pm0139/base-$(date +%Y%m%d-%H%M%S)
fi
[ -n "$OUT" ] || { echo "BAD_ARG 缺 --out（读数目录）"; exit 2; }

if [ "$DRY" -eq 1 ]; then
  if [ -n "$ATTACH" ]; then echo "PLAN attach: 不重启，直接用 WID=$ATTACH"; else
    echo "PLAN restart: bash $RESTART $LAUNCHER $NEED $WAIT $SHA"
    echo "PLAN normalize: wmctrl -i -r <WID> -b remove,maximized_vert,maximized_horz && wmctrl -i -r <WID> -e 0,144,96,600,518"
    echo "PLAN settle: >=8s 且连续 3 次几何读数一致"
  fi
  if [ "$STIM" -eq 1 ]; then
    echo "PLAN stimulus（方案 A，固定顺序，只移动/滚轮、不点击）: xdotool windowactivate -> 工具栏 2 行 x 12 列悬停 -> 文件列表区上下各 6 格滚轮；每轮脉冲直到帧数达标"
  else
    echo "PLAN stimulus: 关闭（--no-stimulus，静置不产帧，只用于离线测试）"
  fi
  echo "PLAN rotation guard: 轮内 当前行数 < 起始行号 ⇒ ROTATED，重取基线"
  echo "PLAN pulse timing: 每次脉冲记 CLOCK_MONOTONIC 微秒 -> $OUT/stim-pulses.log，并按轮汇总进 header.md"
  echo "PLAN pairing check: 每轮采集器的 present/split/paired/orphan/duplicate/malformed 写进 header.md"
  echo "PLAN capture: $ROUNDS 轮 x >=$FRAMES 帧 -> $OUT/roundN.log（poll-timeout=${POLL_TIMEOUT}s/轮）"
  echo "PLAN parse: python3 $COL $OUT/roundN.log --out $OUT/roundN.jsonl --run-id rN"
  echo "PLAN report: python3 $REP $OUT/all.jsonl --warmup 2 --min-frames $FRAMES"
  echo "DRYRUN=PASS（未起实例、未改任何现场）"
  exit 0
fi

mkdir -p "$OUT" || { echo "OUT_FAIL $OUT"; exit 2; }
: > "$OUT/stim-pulses.log"
export DISPLAY=:10 XAUTHORITY=/home/links-dev/.Xauthority

if [ -n "$ATTACH" ]; then
  WID=$ATTACH
  echo "ATTACH wid=$WID（不重启、不归一化；几何按现状记录）"
else
  echo "--- 起实例（运维链路） ---"
  RLOG=$OUT/restart.log
  bash "$RESTART" "$LAUNCHER" "$NEED" "$WAIT" "$SHA" > "$RLOG" 2>&1; RRC=$?
  grep -E 'WINDOW=|NO_WINDOW|LAUNCHER_DIED|REFUSE_START|PREFLIGHT_FAIL' "$RLOG" || true
  [ "$RRC" -eq 0 ] || { echo "START_FAIL rc=$RRC（详见 $RLOG）"; exit 3; }
  WID=$(sed -n 's/^WINDOW=\([^ ]*\).*/\1/p' "$RLOG" | head -1)
  [ -n "$WID" ] || { echo "START_FAIL no_window_in_log"; exit 3; }
  echo "WID=$WID"
  echo "--- 归一化几何（非用户路径，报告里要写明） ---"
  wmctrl -i -r "$WID" -b remove,maximized_vert,maximized_horz 2>/dev/null || true
  sleep 1
  wmctrl -i -r "$WID" -e 0,144,96,600,518 2>/dev/null || true
  echo "--- 落定检查（>=8s 且连续 3 次一致） ---"
  geo() { wmctrl -lG 2>/dev/null | awk -v w="$WID" 'tolower($1)==tolower(w) {print $3,$4,$5,$6}' | head -1; }
  T0=$(date +%s); last=""; same=0; el=0
  while :; do
    g=$(geo)
    if [ "$g" = "144 96 600 518" ]; then
      if [ "$g" = "$last" ]; then same=$((same+1)); else same=1; fi
    else
      same=0
    fi
    last=$g
    el=$(( $(date +%s) - T0 ))
    if [ "$same" -ge 3 ] && [ "$el" -ge 8 ]; then break; fi
    if [ "$el" -gt 60 ]; then echo "SETTLE_FAIL geo=${g:-none} elapsed=${el}s"; exit 3; fi
    sleep 2
  done
  echo "SETTLE=ok geo=$(geo) elapsed=${el}s"
fi

# 固定激励（方案 A）：只移动鼠标/滚轮，不点击、不切视图 ⇒ 不改应用状态
# v6（大肥鱼 21:xx 定）：把 hover / scroll 拆成两段分别计时，帧按窗口归桶；
#   20% 极差门按桶判，不按混合池判——悬停是局部重绘、滚动是整屏重绘，混算没有可比性。
stim_hover() {
  local w=$1 row x
  xdotool windowactivate --sync "$w" 2>/dev/null || true
  for row in 136 160; do
    for x in 170 218 266 314 362 410 458 506 554 602 650 698; do
      xdotool mousemove "$x" "$row" 2>/dev/null || true
      sleep 0.20
    done
  done
}
stim_scroll() {
  local w=$1 i
  xdotool mousemove 444 476 2>/dev/null || true
  for i in 1 2 3 4 5 6; do xdotool click 5 2>/dev/null || true; sleep 0.12; done
  for i in 1 2 3 4 5 6; do xdotool click 4 2>/dev/null || true; sleep 0.12; done
  sleep 0.8
}

# 报告头：激励内容与归一化都要写进去（大肥鱼要求）
HDR=$OUT/header.md
{
  echo "# PM-0139 基线采样记录"
  echo
  echo "- 时间：$(date '+%F %T %z')"
  echo "- 脚本：pm0139-baseline.sh v4（sha $(sha256sum "${BASH_SOURCE[0]}" | cut -d' ' -f1)）"
  echo "- launcher：$LAUNCHER"
  echo "- launcher sha：$(sha256sum "$LAUNCHER" 2>/dev/null | cut -d' ' -f1)"
  echo "- 预期 shim sha：$SHA"
  echo "- WID：$WID；几何：$(wmctrl -lG 2>/dev/null | awk -v w="$WID" 'tolower($1)==tolower(w) {print $3","$4" "$5"x"$6}' | head -1)"
  echo "- **几何经过归一化**（wmctrl 到 144,96 600x518），不是用户原始窗口状态"
  echo "- 最后一条 [LAUNCH]：$(grep '\[LAUNCH\]' "$LOG" 2>/dev/null | tail -1)"
  if [ "$STIM" -eq 1 ]; then
    echo "- **激励（方案 A，固定顺序）**：xdotool windowactivate → 工具栏两行（y=136/160）各 12 个点悬停 → 文件列表区 (444,476) 滚轮下 6 格、上 6 格；只移动/滚轮，不点击、不切视图"
    echo "- 每次脉冲拆两段（hover / scroll），起止见 \`stim-pulses.log\`：**start/end_mono_us 是 CLOCK_MONOTONIC 微秒，与 [PRESENT]/[S1_SPLIT] 的 ts_us 同一时钟**；每帧按窗口打 x_phase，20%% 极差门按桶判（大肥鱼 21:xx 口径）"
    echo "- content_state 由 [S1_SPLIT] 自带，壳不盖戳（激励段与静置段可能不同）"
  else
    echo "- 激励：关闭（--no-stimulus），本轮为静置采样"
  fi
  echo "- 门控：WPF_LINUX_S1_SPLIT=1 + WPF_LINUX_PRESENT3=1"
} > "$HDR"

: > "$OUT/all.jsonl"
FAILR=0; ROT=0; PULSES=0
declare -a R_STIM R_PUL R_COL R_FRM
for r in $(seq 1 "$ROUNDS"); do
  start=$(wc -l < "$LOG")
  echo "--- 第 $r 轮：从日志第 $((start+1)) 行起等 $FRAMES 帧 ---"
  t0=$(date +%s); got=0; el=0; rp=0; rst=""; ret=""; est=""; eet=""
  while :; do
    got=$(tail -n +$((start+1)) "$LOG" 2>/dev/null | grep -c '^\[S1_SPLIT\]' || true)
    [ "$got" -ge "$FRAMES" ] && break
    cur=$(wc -l < "$LOG")
    if [ "$cur" -lt "$start" ]; then
      echo "ROTATED round=$r old_start=$start new_lines=$cur（日志轮转，重取基线）"
      start=$cur; ROT=$((ROT+1)); t0=$(date +%s); continue
    fi
    el=$(( $(date +%s) - t0 ))
    [ "$el" -gt "$POLL_TIMEOUT" ] && { echo "POLL_TIMEOUT round=$r elapsed=${el}s frames=$got"; break; }
    if [ "$STIM" -eq 1 ]; then
      hs=$(mono_us); hes=$(now_us); stim_hover "$WID"; he=$(mono_us); hee=$(now_us)
      ss=$(mono_us); ses=$(now_us); stim_scroll "$WID"; se=$(mono_us); see=$(now_us)
      rp=$((rp+1))
      [ -z "$rst" ] && rst=$hs
      ret=$se
      echo "round=$r idx=$rp phase=hover start_mono_us=$hs end_mono_us=$he start_epoch_us=$hes end_epoch_us=$hee dur_ms=$(( (he-hs)/1000 )) wall=$(date '+%T')" >> "$OUT/stim-pulses.log"
      echo "round=$r idx=$rp phase=scroll start_mono_us=$ss end_mono_us=$se start_epoch_us=$ses end_epoch_us=$see dur_ms=$(( (se-ss)/1000 )) wall=$(date '+%T')" >> "$OUT/stim-pulses.log"
    fi
    sleep 1
  done
  PULSES=$((PULSES+rp))
  echo "ROUND $r frames=$got elapsed=${el}s stimulus_pulses=$rp"
  [ -n "$rst" ] && echo "- round$r: pulses=$rp window_mono_us=[$rst,$ret] window_epoch_us=[$est,$eet] window_ms=$(( (ret-rst)/1000 )) wall=$(date '+%T')" >> "$OUT/round$r.stim.txt" || true
  tail -n +$((start+1)) "$LOG" > "$OUT/round$r.log"
  python3 "$COL" "$OUT/round$r.log" --out "$OUT/round$r.jsonl" ${VIEW:+--view "$VIEW"} \
    ${CS:+--content-state "$CS"} --win 600x518 --run-id "r$r" --stim-windows "$OUT/stim-pulses.log" >> "$OUT/collect.log" 2>&1 || FAILR=$((FAILR+1))
  CLINE=$(tail -1 "$OUT/collect.log")
  if [ "$got" -lt "$FRAMES" ]; then echo "ROUND $r INSUFFICIENT frames=$got < $FRAMES"; FAILR=$((FAILR+1)); fi
  cat "$OUT/round$r.jsonl" >> "$OUT/all.jsonl" 2>/dev/null || true
  R_STIM[$r]="${rst:-na} ${ret:-na} ${est:-na} ${eet:-na}"; R_PUL[$r]=$rp; R_COL[$r]="$CLINE"; R_FRM[$r]=$got
done

{
  echo
  echo "## 激励窗口（每轮，CLOCK_MONOTONIC 微秒）"
  echo
  if [ "$STIM" -eq 1 ]; then
    for r in $(seq 1 "$ROUNDS"); do
      read -r m1 m2 e1 e2 <<< "${R_STIM[$r]}"
      echo "- round$r: pulses=${R_PUL[$r]} window_mono_us=[$m1,$m2] window_epoch_us=[$e1,$e2] frames=${R_FRM[$r]}"
    done
    echo "- 备注：起止只覆盖脉冲本身；脉冲之间的静置帧按时间戳落在窗口外，可按 \`stim-pulses.log\` 逐条切分"
  else
    echo "- 本批关闭激励（--no-stimulus），无激励窗口"
  fi
  echo
  echo "## 环境与几何（按 env_hash + win_w×win_h 分列，来自本轮帧）"
  echo
  python3 - "$OUT/all.jsonl" <<'PYENV'
import collections, json, sys
c = collections.OrderedDict()
for line in open(sys.argv[1], encoding="utf-8"):
    line = line.strip()
    if not line:
        continue
    r = json.loads(line)
    k = (r.get("env_hash") or "-", r.get("win_w"), r.get("win_h"), r.get("content_state"))
    c[k] = c.get(k, 0) + 1
for (env, w, h, cs), n in c.items():
    print("- env_hash=%s win=%sx%s content_state=%s frames=%d" % (env, w, h, cs, n))
print("- 说明：启动那 2 帧若仍是最大化尺寸，会因 win_w×win_h 不同自成一桶，不混进 600x518 的批")
PYENV
  echo
  echo "## 配对核对（每轮，采集器原样输出）"
  echo
  for r in $(seq 1 "$ROUNDS"); do
    echo "- round$r: \`${R_COL[$r]:-no-collect-line}\`"
  done
  echo "- 判读数：paired 必须等于该轮 present 与 split 的较小值；orphan_*/duplicate 非 0 时该轮不作数"
  echo
} >> "$HDR"

echo "--- 批报 ---"
python3 "$REP" "$OUT/all.jsonl" --warmup 2 --min-frames "$FRAMES" --json "$OUT/report.json" | tee "$OUT/report-body.txt"
RRC=${PIPESTATUS[0]}
cat "$HDR" "$OUT/report-body.txt" > "$OUT/report.txt"
echo "OUT=$OUT rounds=$ROUNDS frames_per_round=$FRAMES collect_fail=$FAILR rotated=$ROT pulses=$PULSES"
[ "$FAILR" -eq 0 ] || { echo "BASELINE=FAIL collect_fail=$FAILR"; exit 4; }
[ "$RRC" -eq 0 ] || { echo "BASELINE=FAIL report_rc=$RRC"; exit "$RRC"; }
echo "BASELINE=PASS"
exit 0
