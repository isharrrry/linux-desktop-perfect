#!/usr/bin/env bash
# pm0138-fx 取件脚本（发布清理 M1：4 件框架 DLL 已移出仓库，不再随仓分发）
#
# 用法（本机取件：自编快照，逐件比对 SOURCES.txt 的 sha256）：
#   bash fetch.sh [<目标目录>]                  # 取 4 件到目标目录（缺省 = 本脚本所在目录），取后逐件校验 sha256
#   bash fetch.sh --check [<目标目录>]          # 只校验：打印 4 件期望值与找到的实际值，不写任何文件
#   bash fetch.sh --from <源目录> [<目标目录>]   # 指定源目录（优先于默认候选）
#
# 用法（NuGet 官方件：微软发布件，**跳过**自编快照 sha 校验）：
#   bash fetch.sh --from-nuget                  # 引用程序集 → $HOME/.cache/ldp/pm0138-fx
#   bash fetch.sh --from-nuget --runtime        # win-x64 实现程序集（同一目标目录）
#   bash fetch.sh --from-nuget --version 10.0.12 --out /tmp/ldp-fx
#
# 源候选（本机取件模式，按序，逐件单独判定）：
#   1) --from <源目录>
#   2) ${LDP_FX}（缺省 $HOME/.local/share/ldp/dotnet/shared/Microsoft.WindowsDesktop.App/10.0.11）
#   3) 40-build/wpf-port/out（自编 FX 重建产物；重建入口 node 40-build/wpf-port/build-port.mjs --map）
#   4) 本目录 out-moved（仓库外的本机暂存副本，按原样保留）
#
# NuGet 模式（--from-nuget）：
#   包 id  = microsoft.windowsdesktop.app.ref（--ref，缺省）| microsoft.windowsdesktop.app.runtime.win-x64（--runtime）
#   URL    = https://api.nuget.org/v3-flatcontainer/<包id>/<版本>/<包id>.<版本>.nupkg（flatcontainer，免认证）
#   解包   = ref/net10.0/*.dll（--ref）| runtimes/win-x64/lib/net10.0/*.dll（--runtime）
#   目标   = $HOME/.cache/ldp/pm0138-fx（**仓外**，不入库；--out 可覆盖）；nupkg 缓存在 <目标>/.nupkg/
#   校验   = **不比对** SOURCES.txt 的自编快照 sha；下载件的 sha256/字节打印并写 <目标>/SHA256SUMS.downloaded
#
# 校验口径（本机取件模式）：字节数 + sha256 逐件比对 SOURCES.txt 的「取件后校验值」；任一不符 ⇒ 打印期望/实际并 exit 1。
# 说明：那 4 件是「本仓自编 FX 的旧快照」（ProductVersion=10.0.11-wpf-linux），不是微软官方原件；
#       NuGet 官方件与它们必然不同 sha（引用程序集只有元数据，实现程序集是 win-x64 的 R2R/IL 件）；
#       重建链逐字节不可复现，所以「重建产物」通常也对不上 —— 这是真读数，不是脚本 bug。
set -u

HERE=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
ROOT=$(cd -- "$HERE/../../.." && pwd)
LDP_FX=${LDP_FX:-$HOME/.local/share/ldp/dotnet/shared/Microsoft.WindowsDesktop.App/10.0.11}
REBUILD_OUT=$ROOT/40-build/wpf-port/out
DEFAULT_NUGET_OUT=$HOME/.cache/ldp/pm0138-fx

# 期望值（与 SOURCES.txt 的 file: 行一致；只用于本机取件模式）
NAMES=(PresentationCore.dll PresentationFramework.dll WindowsBase.dll System.Xaml.dll)
BYTES=(3609088 6188544 1108480 613888)
SHAS=(
  ca0a2e6e0b685746acb6763f6dcd09435c3cb4842810b23324d122e01f11c5a2
  db2dd06b1a122427fbe570d6646bb3b740d997d4f768687ed149e514d2d7b50f
  06c470e05dab76efa18c4b0460476a3963a7763440e66f38b79198570b1cdd9e
  41a91420e3098cfd28830feae701ddd36c99fbfdf296c15afe96beb4b8129e2e
)

MODE=local
CHECK=0
FROM=
TARGET=
NUGET_VER=10.0.11
PKG_KIND=ref
while [ $# -gt 0 ]; do
  case "$1" in
    --check|-c)   CHECK=1; shift ;;
    --from|-f)    FROM=${2:-}; shift 2 ;;
    --from-nuget) MODE=nuget; shift ;;
    --version)    NUGET_VER=${2:-}; shift 2 ;;
    --ref)        PKG_KIND=ref; shift ;;
    --runtime)    PKG_KIND=runtime; shift ;;
    --out|-o)     TARGET=${2:-}; [ -n "$TARGET" ] || { echo "--out 需要目录" >&2; exit 2; }; shift 2 ;;
    -h|--help)    awk 'NR>1 && /^#/ {sub(/^# ?/, ""); print; next} NR>1 {exit}' "${BASH_SOURCE[0]}"; exit 0 ;;
    -*)           echo "未知选项：$1（--help 看用法）" >&2; exit 2 ;;
    *)            TARGET=$1; shift ;;
  esac
done

case "$NUGET_VER" in
  ''|*[!0-9A-Za-z.+-]*) echo "版本号不合法：$NUGET_VER" >&2; exit 2 ;;
esac
if [ -z "${TARGET:-}" ]; then
  if [ "$MODE" = "nuget" ]; then TARGET=$DEFAULT_NUGET_OUT; else TARGET=$HERE; fi
fi

say() { printf '%s\n' "$*"; }
size_of() { stat -c '%s' "$1" 2>/dev/null; }
sha_of() { sha256sum "$1" 2>/dev/null | cut -d' ' -f1; }

# ------------------------------------------------------------------ NuGet 模式
nuget_kind_vars() {
  case "$PKG_KIND" in
    ref)
      PKG_ID=microsoft.windowsdesktop.app.ref
      PKG_INNER=ref/net10.0
      PKG_LABEL='引用程序集（Ref 包：只有元数据/无方法体）'
      ;;
    runtime)
      PKG_ID=microsoft.windowsdesktop.app.runtime.win-x64
      PKG_INNER=runtimes/win-x64/lib/net10.0
      PKG_LABEL='实现程序集（Runtime 包：win-x64 的 R2R/IL 件）'
      ;;
  esac
}

run_nuget() {
  nuget_kind_vars
  local url cache pkg n rc=0 missing=0 got=()
  url="https://api.nuget.org/v3-flatcontainer/$PKG_ID/$NUGET_VER/$PKG_ID.$NUGET_VER.nupkg"
  cache=$TARGET/.nupkg
  pkg=$cache/$PKG_ID.$NUGET_VER.nupkg

  say "== pm0138-fx 取件（NuGet：$PKG_LABEL）=="
  say "包：$PKG_ID $NUGET_VER"
  say "URL：$url"
  say "目标：$TARGET"
  say ""
  command -v curl >/dev/null 2>&1 || { say "FAIL 缺少 curl（本模式需要 curl 下载 NuGet 包）"; return 1; }
  command -v unzip >/dev/null 2>&1 || { say "FAIL 缺少 unzip（本模式需要 unzip 解包）"; return 1; }
  mkdir -p "$cache" || { say "FAIL 建目录失败：$cache"; return 1; }

  if [ -f "$pkg" ] && unzip -tqq "$pkg" >/dev/null 2>&1; then
    say "缓存命中：$pkg"
    say "           $(size_of "$pkg") B  sha256 $(sha_of "$pkg")（已存在，不重下）"
  else
    rm -f -- "$pkg.part"
    say "下载中：$url"
    if ! curl -fSL --retry 3 --retry-delay 2 --connect-timeout 20 --max-time 900 -o "$pkg.part" "$url"; then
      rm -f -- "$pkg.part"
      say "FAIL 下载失败：$url"
      say "     本机需能访问 api.nuget.org；离线环境改用本机取件模式（--from <目录> 或 --check）。"
      return 1
    fi
    mv -f -- "$pkg.part" "$pkg" || { say "FAIL 落盘失败：$pkg"; return 1; }
    say "下载完成：$(size_of "$pkg") B  sha256 $(sha_of "$pkg")"
  fi
  say ""

  for n in "${NAMES[@]}"; do
    if ! unzip -Z1 "$pkg" | grep -Fxq "$PKG_INNER/$n"; then
      if [ "$n" = "System.Xaml.dll" ]; then
        say "SKIP $n（包内无 $PKG_INNER/$n）"
        continue
      fi
      say "FAIL $n 包内无 $PKG_INNER/$n"
      missing=$((missing + 1))
      continue
    fi
    if ! unzip -p "$pkg" "$PKG_INNER/$n" > "$TARGET/$n"; then
      say "FAIL $n 解包失败（$PKG_INNER/$n）"
      missing=$((missing + 1))
      continue
    fi
    got+=("$n")
  done
  say ""

  {
    say "# pm0138-fx 下载件校验值（NuGet $PKG_ID $NUGET_VER；$PKG_LABEL）"
    say "# 来源：$url"
    say "# 包：$pkg"
    say "# 包 sha256：$(sha_of "$pkg")  包字节：$(size_of "$pkg")"
    say "# 这些是微软官方发布的程序集，不是本仓自编快照（ProductVersion=10.0.11-wpf-linux）；"
    say "# SOURCES.txt 里的自编快照 sha256 不适用于它们，fetch.sh --from-nuget 也不做该比对。"
    say "# 校验：cd $TARGET && sha256sum -c SHA256SUMS.downloaded"
    for n in "${got[@]}"; do
      printf '%s  %s\n' "$(sha_of "$TARGET/$n")" "$n"
    done
  } > "$TARGET/SHA256SUMS.downloaded" || { say "FAIL 写 SHA256SUMS.downloaded 失败"; return 1; }

  for n in "${got[@]}"; do
    say "OK   $n  $(size_of "$TARGET/$n") B  $(sha_of "$TARGET/$n")  （$PKG_INNER/$n）"
  done
  say ""
  say "说明：这是微软官方引用/实现程序集，不是本仓自编快照；仅用于编译期引用（运行期仍加载部署位 ${LDP_FX}）。"
  say "      下载件的 sha256/字节已写入 $TARGET/SHA256SUMS.downloaded。"
  say ""
  if [ "$missing" != "0" ]; then
    say "结果：$missing 件缺失（期望/实际见上），取到 $(( ${#got[@]} )) 件。"
    return 1
  fi
  say "结果：$(( ${#got[@]} ))/4 件已取到 $TARGET（来源=微软官方 NuGet 包，未比对自编快照 sha）"
  say "构建：PM0138_FX=$TARGET dotnet build $ROOT/40-build/appliers/pm0138fix/Pm0138Fix.csproj -c Release"
  say "注意：目标目录在仓外（缺省 \$HOME/.cache/ldp/pm0138-fx），DLL 一律不入库。"
  return 0
}

if [ "$MODE" = "nuget" ]; then
  run_nuget
  exit $?
fi

# ------------------------------------------------------------------ 本机取件模式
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
  say "      只求能编译时，可用微软官方件：bash $0 --from-nuget（目标 $DEFAULT_NUGET_OUT，跳过自编快照校验）。"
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
say "      只求能编译时，可用微软官方件：bash $0 --from-nuget（目标 $DEFAULT_NUGET_OUT，跳过自编快照校验）。"
exit 1
