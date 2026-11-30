#!/usr/bin/env bash
# pm0138-fx 取件脚本（发布清理 M1：4 件框架 DLL 已移出仓库，不再随仓分发）
#
# 用法：
#   bash fetch.sh [<目标目录>]                 # 取 4 件到目标目录（缺省 = 本脚本所在目录），取后逐件校验 sha256
#   bash fetch.sh --check [<目标目录>]         # 只校验：打印 4 件期望值与找到的实际值，不写任何文件
#   bash fetch.sh --from <源目录> [<目标目录>]  # 指定源目录（优先于默认候选）
#
# 源候选（按序，逐件单独判定）：
#   1) --from <源目录>
#   2) ${LDP_FX}（缺省 $HOME/.local/share/ldp/dotnet/shared/Microsoft.WindowsDesktop.App/10.0.11）
#   3) 40-build/wpf-port/out（自编 FX 重建产物；重建入口 node 40-build/wpf-port/build-port.mjs --map）
#   4) 本目录 out-moved（仓库外的本机暂存副本，按原样保留）
#
# 校验口径：字节数 + sha256 逐件比对 SOURCES.txt 的「取件后校验值」；任一不符 ⇒ 打印期望/实际并 exit 1。
# 说明：这 4 件是「本仓自编 FX 的旧快照」（ProductVersion=10.0.11-wpf-linux），不是微软官方原件；
#       重建链逐字节不可复现，所以「重建产物」通常对不上 sha256 —— 这是真读数，不是脚本 bug。
set -u

HERE=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
ROOT=$(cd -- "$HERE/../../.." && pwd)
LDP_FX=${LDP_FX:-$HOME/.local/share/ldp/dotnet/shared/Microsoft.WindowsDesktop.App/10.0.11}
REBUILD_OUT=$ROOT/40-build/wpf-port/out

# 期望值（与 SOURCES.txt 的 file: 行一致）
NAMES=(PresentationCore.dll PresentationFramework.dll WindowsBase.dll System.Xaml.dll)
BYTES=(3609088 6188544 1108480 613888)
SHAS=(
  ca0a2e6e0b685746acb6763f6dcd09435c3cb4842810b23324d122e01f11c5a2
  db2dd06b1a122427fbe570d6646bb3b740d997d4f768687ed149e514d2d7b50f
  06c470e05dab76efa18c4b0460476a3963a7763440e66f38b79198570b1cdd9e
  41a91420e3098cfd28830feae701ddd36c99fbfdf296c15afe96beb4b8129e2e
)

CHECK=0
FROM=
TARGET=$HERE
while [ $# -gt 0 ]; do
  case "$1" in
    --check|-c) CHECK=1; shift ;;
    --from|-f)  FROM=${2:-}; shift 2 ;;
    -h|--help)  sed -n '2,22p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'; exit 0 ;;
    -*)         echo "未知选项：$1（--help 看用法）" >&2; exit 2 ;;
    *)          TARGET=$1; shift ;;
  esac
done
[ -n "${TARGET:-}" ] || { echo "目标目录为空" >&2; exit 2; }

say() { printf '%s\n' "$*"; }
size_of() { stat -c '%s' "$1" 2>/dev/null; }
sha_of() { sha256sum "$1" 2>/dev/null | cut -d' ' -f1; }

# 源目录候选：只保留存在的目录，保持优先级
CANDIDATES=()
[ -n "$FROM" ] && CANDIDATES+=("$FROM")
CANDIDATES+=("$LDP_FX" "$REBUILD_OUT" "$HERE/out-moved")

# 找某件：返回第一个 sha256 命中的路径（stdout）；把「找到但不符」的读数写到 stderr
find_match() {
  local name=$1 want=$2 d p
  for d in "${CANDIDATES[@]}"; do
    p=$d/$name
    [ -f "$p" ] || continue
    if [ "$(sha_of "$p")" = "$want" ]; then
      printf '%s' "$p"
      return 0
    fi
    say "  [候选不符·跳过] $p  期望 $(printf '%s' "$want" | cut -c1-16)…  实际 $(sha_of "$p" | cut -c1-16)…  字节 $(size_of "$p") / 期望 $3" >&2
  done
  return 1
}

say "== pm0138-fx 取件（4 件 / 合计 11,520,000 B）=="
say "目标：$TARGET"
say "候选源：" "${CANDIDATES[@]}"
say ""

if [ "$CHECK" = "1" ]; then
  fail=0
  for i in "${!NAMES[@]}"; do
    n=${NAMES[$i]}; b=${BYTES[$i]}; s=${SHAS[$i]}
    p=$TARGET/$n
    if [ -f "$p" ]; then
      ab=$(size_of "$p"); as=$(sha_of "$p")
      if [ "$ab" = "$b" ] && [ "$as" = "$s" ]; then
        say "OK   $n  $ab B  ${as:0:16}…  （$p）"
        continue
      fi
      say "FAIL $n  $p"
      say "     期望 $b B / $s"
      say "     实际 $ab B / $as"
      fail=$((fail + 1))
      continue
    fi
    found=$(find_match "$n" "$s" "$b" )
    if [ -n "$found" ]; then
      say "OK   $n  $(size_of "$found") B  $(sha_of "$found" | cut -c1-16)…  （命中 $found；未在目标目录）"
    else
      say "MISS $n  期望 $b B / $s（目标目录无此件，候选源里也没有 sha256 命中项）"
      fail=$((fail + 1))
    fi
  done
  say ""
  if [ "$fail" = "0" ]; then
    say "结果：4/4 全部命中期望 sha256（只校验，未写文件）"
    exit 0
  fi
  say "结果：$fail 件未命中期望值；取件命令：bash $0$([ -n "$FROM" ] && echo " --from $FROM") $TARGET"
  say "提示：4 件是自编 FX 旧快照，重建产物与现役部署位通常对不上 sha256（逐字节不可复现）；缺件时按 SOURCES.txt 的「来源」段取同快照。"
  exit 1
fi

mkdir -p "$TARGET" || { echo "建目录失败：$TARGET" >&2; exit 1; }
fail=0
for i in "${!NAMES[@]}"; do
  n=${NAMES[$i]}; b=${BYTES[$i]}; s=${SHAS[$i]}
  dst=$TARGET/$n
  if [ -f "$dst" ] && [ "$(sha_of "$dst")" = "$s" ] && [ "$(size_of "$dst")" = "$b" ]; then
    say "OK   $n  （已在目标目录，sha256 与字节均吻合，不覆盖）"
    continue
  fi
  src=$(find_match "$n" "$s" "$b" )
  if [ -z "$src" ]; then
    say "FAIL $n  无匹配源"
    say "     期望 $b B / $s"
    fail=$((fail + 1))
    continue
  fi
  if [ "$src" != "$dst" ]; then
    cp -f -- "$src" "$dst" || { say "FAIL $n  复制失败：$src -> $dst"; fail=$((fail + 1)); continue; }
  fi
  ab=$(size_of "$dst"); as=$(sha_of "$dst")
  if [ "$ab" = "$b" ] && [ "$as" = "$s" ]; then
    say "OK   $n  $ab B  ${as:0:16}…  （取件 $src）"
  else
    say "FAIL $n  $dst 取件后校验不符"
    say "     期望 $b B / $s"
    say "     实际 $ab B / $as"
    fail=$((fail + 1))
  fi
done
say ""
if [ "$fail" = "0" ]; then
  say "结果：4/4 取件并校验通过（字节 + sha256）"
  exit 0
fi
say "结果：$fail 件失败（期望/实际见上）。4 件不入库，缺件时按 SOURCES.txt 的「来源」段取同快照。"
exit 1
