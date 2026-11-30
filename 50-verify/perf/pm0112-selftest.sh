#!/bin/bash
# pm0112-selftest.sh — 判定器端到端自检（Xvfb + GTK 靶机）
# 正例：悬停行 → 工具栏变近透明 → 期望 FAIL（rc=1）
# 信号拆分：frame_bytes 设成极大值 → 无渲染证据，faded 与 no_repaint 应同时 true
# 负例：悬停中性点 → 工具栏不变 → 期望 PASS（rc=0）
set -u
P=/home/links-dev/netTest/GitProj/linux-desktop-perfect/50-verify/perf
D=:407
Xvfb $D -screen 0 1280x1024x24 -nolisten tcp >/tmp/pm0112-xvfb.log 2>&1 &
XV=$!
sleep 1
DISPLAY=$D GDK_BACKEND=x11 python3 /tmp/fx-toolbar-target.py >/tmp/pm0112-target.log 2>&1 &
AP=$!
sleep 2

WID=$(DISPLAY=$D xdotool search --name SourcetreeToolbarTest | head -1)
echo "wid=$WID app_pid=$AP"
eval "$(DISPLAY=$D xdotool getwindowgeometry --shell "$WID")"
echo "geo X=$X Y=$Y ${WIDTH}x${HEIGHT}"
NEU="$((X+30)),$((Y+200))"
echo "neutral=$NEU"

echo "== POSITIVE (expect FAIL rc=1) =="
python3 "$P/pm0112-toolbar-accept.py" --display $D --pid "$AP" --cycles 2 \
  --hover-offset 300,320 --neutral-xy "$NEU" --wait-s 1.0 --settle-s 0.4 \
  --min-tooltip 0 --min-conclusive 2 --calibrate 3 --out /tmp/pm0112-pos
echo "POS_RC=$?"

echo "== SIGNAL SPLIT: faded 与 no_repaint 应同时为 true =="
python3 "$P/pm0112-toolbar-accept.py" --display $D --pid "$AP" --cycles 2 \
  --hover-offset 300,320 --neutral-xy "$NEU" --wait-s 1.0 --settle-s 0.4 \
  --frame-bytes 1000000000000 --min-tooltip 0 --min-conclusive 2 --out /tmp/pm0112-split
echo "SPLIT_RC=$?"

echo "== NEGATIVE (expect PASS rc=0) =="
python3 "$P/pm0112-toolbar-accept.py" --display $D --pid "$AP" --cycles 2 \
  --hover-xy "$NEU" --neutral-xy "$NEU" --wait-s 1.0 --settle-s 0.4 \
  --min-tooltip 0 --min-conclusive 2 --calibrate 3 --out /tmp/pm0112-neg
echo "NEG_RC=$?"

echo "== STICKY: 移开后仍退化，但重绘刺激能恢复（faded=True, no_recovery=False）=="
kill "$AP" 2>/dev/null
sleep 1
DISPLAY=$D GDK_BACKEND=x11 python3 /tmp/fx-toolbar-target.py 1 >/tmp/pm0112-target2.log 2>&1 &
AP2=$!
sleep 2
python3 "$P/pm0112-toolbar-accept.py" --display $D --pid "$AP2" --cycles 1 \
  --hover-offset 300,320 --neutral-xy "$NEU" --wait-s 1.0 --settle-s 0.4 \
  --frame-bytes 1000000000000 --min-tooltip 0 --min-conclusive 1 --out /tmp/pm0112-sticky
echo "STICKY_RC=$?"
kill "$AP2" 2>/dev/null

echo "== STICKY-HARD: 重绘刺激也不恢复（no_recovery=True，独立信号）=="
kill "$AP2" 2>/dev/null
sleep 1
DISPLAY=$D GDK_BACKEND=x11 python3 /tmp/fx-toolbar-target.py 2 >/tmp/pm0112-target3.log 2>&1 &
AP3=$!
sleep 2
python3 "$P/pm0112-toolbar-accept.py" --display $D --pid "$AP3" --cycles 1 \
  --hover-offset 300,320 --neutral-xy "$NEU" --wait-s 1.0 --settle-s 0.4 \
  --frame-bytes 1000000000000 --min-tooltip 0 --min-conclusive 1 --out /tmp/pm0112-stickyhard
echo "STICKYHARD_RC=$?"
kill "$AP3" 2>/dev/null

kill "$XV" 2>/dev/null
echo "done"
