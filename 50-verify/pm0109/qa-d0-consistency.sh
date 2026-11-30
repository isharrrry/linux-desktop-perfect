#!/bin/bash
# qa-d0-consistency.sh -- PM-0109 tier-0 cross-round consistency judge (QA)
#
# Pre-registered exclusion zones (frozen 2026-11-19, ruled by the project owner):
#   V1 = 301x16+69+8    title-bar menu row       (PM-0147 site #1, A/B state, 2447 px)
#   V2 = 14x12+585+145  clipped glyph, right edge(PM-0147 site #2, orthogonal, 108 px)
#
# Rule: outside V1 and V2 the AE must be 0. Any other difference makes the round
# invalid. The exclusion list must never be extended after a comparison was run.
#
# Usage: qa-d0-consistency.sh <a.png> <b.png>
# Exit: 0 = PASS (outside AE 0), 1 = FAIL (new difference outside zones), 2 = usage
set -u
A=${1:-}; B=${2:-}
if [ -z "$A" ] || [ -z "$B" ]; then
  echo "usage: $0 <a.png> <b.png>"
  exit 2
fi
V1=301x16+69+8
V2=14x12+585+145
MAXRAW=2555
TMP=$(mktemp -d)
trap 'rm -rf "$TMP"' EXIT

mask(){
  convert "$1" -fill white -draw "rectangle 69,8 369,23" \
                  -fill white -draw "rectangle 585,145 598,156" "$2"
}

cropae(){
  convert "$1" -crop "$3" +repage "$TMP/x.png"
  convert "$2" -crop "$3" +repage "$TMP/y.png"
  compare -metric AE "$TMP/x.png" "$TMP/y.png" null: 2>&1 | head -1 | tr -dc '0-9'
}

mask "$A" "$TMP/a.png"
mask "$B" "$TMP/b.png"
raw=$(compare -metric AE "$A" "$B" null: 2>&1 | head -1 | tr -dc '0-9'); raw=${raw:-0}
out=$(compare -metric AE "$TMP/a.png" "$TMP/b.png" null: 2>&1 | head -1 | tr -dc '0-9'); out=${out:-0}
v1=$(cropae "$A" "$B" "$V1"); v1=${v1:-0}
v2=$(cropae "$A" "$B" "$V2"); v2=${v2:-0}

echo "A=$A"
echo "B=$B"
echo "raw_AE=$raw v1_AE=$v1 v2_AE=$v2 outside_AE=$out zones=V1[${V1}] V2[${V2}]"
if [ "$out" = "0" ] && [ "$raw" -le "$MAXRAW" ]; then
  echo "VERDICT=PASS diff_only_in=excluded_zones"
  exit 0
fi
echo "VERDICT=FAIL outside_AE=$out raw_AE=$raw max_raw=$MAXRAW"
exit 1
