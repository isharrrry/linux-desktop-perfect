#!/bin/sh
# applier：把 SourceTree 的「资源管理器」按钮从 Windows 的 `explorer.exe` 改到 Linux shim。
#
# 为什么要 applier：`SourceTree.Api.UI.Wpf.dll` 被重新部署/重装后手工 patch 会丢 ⇒
#   「资源管理器」按钮又变回报错。本 applier 与 loglabel-brush / commit-minreq / seticon-ret
#   同构、幂等，改同一个 DLL；**必须排在它们三个之后**（基线 sha 按"已打三补丁"的部署件标）。
#
# 硬门禁：EXPECT_SHA 与实件 sha 不相等 ⇒ 直接退出 9，不备份、不写盘。
#   EXPECT_SHA 取 2026-11-17 现场部署件（已含 loglabel-brush/commit-minreq/seticon-ret）的 sha。
#   app 升级或重装后 sha 会变：先跑前三个 applier，再用新 sha 更新本文件 EXPECT_SHA。
#
# 用法：
#   APP=/tmp/stpkg/SourceTree/app-3.4.15 sh 40-build/appliers/explorer-shim/apply.sh --check
#   APP=/tmp/stpkg/SourceTree/app-3.4.15 sh 40-build/appliers/explorer-shim/apply.sh
#
# 幂等：方法体两条 ldstr 已是 shim 路径 ⇒ ALREADY_PATCHED，零写入。
# 备份：首次执行 `cp -a` 到 `<dll>.pre-explorer-shim.bak`（不动其它 applier 的备份）。

set -e
ROOT=$(cd "$(dirname "$0")/../../.." && pwd)
APP="${APP:?必须指定 APP=<SourceTree app 目录>（如 APP=/tmp/stpkg/SourceTree/app-3.4.15）}"
DLL="$APP/SourceTree.Api.UI.Wpf.dll"
BAK="$DLL.pre-explorer-shim.bak"
SHIM="${SHIM:-/home/links-dev/bin/wpf-explorer-shim}"
SHIM_SRC="$ROOT/40-build/appliers/explorer-shim/wpf-explorer-shim"
EXPECT_SHA="${EXPECT_SHA:-3b09162bfbb0f5145f975b39742c0f515c5eee7b6a9196ca19d7b5537cd220aa}"
DOTNET_BIN="${DOTNET_BIN:-$(command -v dotnet || echo /usr/bin/dotnet)}"
TOOL_DIR="$ROOT/40-build/appliers/explorer-shim"
MODE="${1:-}"

die() { echo "FAIL $*" >&2; exit 9; }

find_tool() {
    find "$TOOL_DIR/bin/Release/net10.0" -name explorer-shim-patcher.dll 2>/dev/null | head -1
}

[ -f "$DLL" ] || die "缺 $DLL"

echo "DLL=$DLL"
echo "DLL_SIZE=$(stat -c%s "$DLL")"
SHA_NOW=$(sha256sum "$DLL" | cut -d' ' -f1)
echo "DLL_SHA=$SHA_NOW"
echo "EXPECT_SHA=$EXPECT_SHA"

TOOL=$(find_tool)
if [ -z "$TOOL" ]; then
    echo "构建 patcher ..."
    ( cd "$TOOL_DIR" && "$DOTNET_BIN" build -c Release --nologo -v q ) || die "patcher 构建失败"
    TOOL=$(find_tool)
fi
[ -n "$TOOL" ] || die "找不到 explorer-shim-patcher.dll"
echo "TOOL=$TOOL"

STATE=$("$DOTNET_BIN" "$TOOL" "$DLL" "$SHIM" --dump 2>/dev/null | grep '^ldstr ' || true)
echo "STATE=$STATE"
case "$STATE" in
    *"shim=2"*"explorer.exe=0"*) PATCHED=1 ;;
    *)                           PATCHED=0 ;;
esac

if [ "$MODE" = "--check" ]; then
    [ -f "$SHIM" ] && echo "SHIM_OK $SHIM" || echo "SHIM_MISSING $SHIM（apply 时会从 $SHIM_SRC 安装）"
    if [ "$PATCHED" = "1" ]; then echo "STATUS=ALREADY_PATCHED"; else echo "STATUS=NOT_PATCHED"; fi
    if [ "$SHA_NOW" = "$EXPECT_SHA" ] || [ "$PATCHED" = "1" ]; then echo "SHA_OK"; else echo "SHA_MISMATCH"; fi
    exit 0
fi

# 安装 shim（幂等；内容不同则覆盖并备份旧件）
if [ -f "$SHIM_SRC" ]; then
    if ! cmp -s "$SHIM_SRC" "$SHIM"; then
        mkdir -p "$(dirname "$SHIM")"
        [ -f "$SHIM" ] && cp -a "$SHIM" "$SHIM.bak-$(date +%Y%m%d-%H%M%S)"
        cp "$SHIM_SRC" "$SHIM"
        chmod 0755 "$SHIM"
        echo "SHIM_INSTALLED=$SHIM"
    else
        echo "SHIM_UNCHANGED=$SHIM"
    fi
else
    echo "WARN 缺 $SHIM_SRC，不安装 shim（假定系统里已有 $SHIM）"
fi
[ -x "$SHIM" ] || die "shim 不可执行：$SHIM"

if [ "$PATCHED" = "1" ]; then
    echo "ALREADY_PATCHED（零写入）"
    exit 0
fi

if [ "$SHA_NOW" != "$EXPECT_SHA" ]; then
    die "SHA_MISMATCH 实件 $SHA_NOW != 期望 $EXPECT_SHA（app 升级/重装过，先跑前三个 applier 再更新 EXPECT_SHA）"
fi

if [ ! -f "$BAK" ]; then
    cp -a "$DLL" "$BAK"
    echo "BACKUP=$BAK"
else
    echo "BACKUP_EXISTS=$BAK"
fi

"$DOTNET_BIN" "$TOOL" "$DLL" "$SHIM" || die "patcher 失败"
SHA_AFTER=$(sha256sum "$DLL" | cut -d' ' -f1)
echo "DLL_SHA_AFTER=$SHA_AFTER"
echo "SHIM=$SHIM"
echo "NOTE=应用需重启才会加载新 DLL（运行中的实例仍持有旧 inode）"
echo "PATCH_OK"
