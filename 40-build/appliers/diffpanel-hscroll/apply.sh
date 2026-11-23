#!/bin/sh
# applier：给 SourceTree.View.Repo.DiffViewPanel 开水平滚动条（diff 面板 192px 过窄的修法）。
#
# 为什么需要：
#   DiffViewPanel 里承载 diff 列表的 ItemsControl 外层 ScrollViewer 用 WPF 默认值
#   `HorizontalScrollBarVisibility=Disabled`，600px 窗口下 diff 面板只有 192px 宽：
#   行号列 54px + 内容视口 135px，`ExtentWidth == ViewportWidth == 192`、`ScrollableWidth == 0`
#   ⇒ 无水平滚动条，长行被裁切。实测读数见交付记录（Extent 192→33136、ComputedH Collapsed→Visible）。
#
# 修法：
#   1) Cecil 在 `SourceTree.View.Repo.DiffViewPanel..ctor` 末尾插入
#        DiffPanelFix.Hook.Apply(this);
#   2) 把 `DiffPanelFix.dll` 拷进 app 目录；
#   3) Hook 在面板 Loaded/LayoutUpdated 时找到 Content 为 ItemsPresenter 的 ScrollViewer，
#      把 HorizontalScrollBarVisibility 从 Disabled 改成 Auto。
#
# 幂等：patcher 看到 .ctor 里已有 `call DiffPanelFix.Hook::Apply` 就输出 ALREADY_PATCHED 并跳过；
#       重复执行不会重复插桩，md5 不变。
# 备份：首次执行把目标 DLL `cp -a` 成 `<dll>.pre-diffpanel-hscroll.bak`（不动既有 .orig/.pre-* 备份）。
#
# 用法：
#   APP=/tmp/stpkg/SourceTree/app-3.4.15 sh 40-build/appliers/diffpanel-hscroll/apply.sh --check
#   APP=/tmp/stpkg/SourceTree/app-3.4.15 sh 40-build/appliers/diffpanel-hscroll/apply.sh
set -e
ROOT=$(cd "$(dirname "$0")/../../.." && pwd)
APP="${APP:?必须指定 APP=<SourceTree app 目录>（如 APP=/tmp/stpkg/SourceTree/app-3.4.15）}"
FX="${FX:-$HOME/.local/share/ldp/dotnet/shared/Microsoft.WindowsDesktop.App/10.0.11}"
DOTNET_BIN="${DOTNET_BIN:-$(command -v dotnet || echo /usr/share/dotnet/dotnet)}"
SRC="$APP/SourceTree.Api.UI.Wpf.dll"
BAK="$APP/SourceTree.Api.UI.Wpf.dll.pre-diffpanel-hscroll.bak"
TOOL_DIR="$ROOT/40-build/appliers/diffpanel-hscroll"
FIX_SRC="$TOOL_DIR/fix/bin/Release/net10.0/DiffPanelFix.dll"

if [ "$1" = "--check" ]; then
    [ -f "$SRC" ] && echo "OK   $SRC ($(stat -c%s "$SRC") 字节)" || { echo "缺 $SRC"; exit 1; }
    [ -d "$FX" ] && echo "OK   $FX" || { echo "缺 $FX"; exit 1; }
    [ -f "$TOOL_DIR/Program.cs" ] && echo "OK   $TOOL_DIR/Program.cs" || { echo "缺 $TOOL_DIR/Program.cs"; exit 1; }
    [ -f "$TOOL_DIR/fix/Hook.cs" ] && echo "OK   $TOOL_DIR/fix/Hook.cs" || { echo "缺 $TOOL_DIR/fix/Hook.cs"; exit 1; }
    exit 0
fi

[ -f "$SRC" ] || { echo "缺 $SRC"; exit 1; }
[ -f "$BAK" ] || cp -a "$SRC" "$BAK"

# ---- 1) 构建托管修法件 DiffPanelFix.dll ----
cd "$TOOL_DIR/fix"
rm -rf bin obj
"$DOTNET_BIN" build -c Release --nologo 2>&1 | grep -E "error|已用时间|Elapsed" | head -5
[ -f "$FIX_SRC" ] || FIX_SRC="$TOOL_DIR/fix/bin/Release/net10.0/linux-x64/DiffPanelFix.dll"
[ -f "$FIX_SRC" ] || { echo "找不到构建产物 DiffPanelFix.dll" >&2; exit 1; }

# ---- 2) 构建并执行 Cecil patcher ----
cd "$TOOL_DIR"
rm -rf bin obj
"$DOTNET_BIN" build -c Release --nologo 2>&1 | grep -E "error|已用时间|Elapsed" | head -5
DLL="$TOOL_DIR/bin/Release/net10.0/diffpanel-hscroll-patcher.dll"
[ -f "$DLL" ] || DLL="$TOOL_DIR/bin/Release/net10.0/linux-x64/diffpanel-hscroll-patcher.dll"
[ -f "$DLL" ] || { echo "找不到构建产物 diffpanel-hscroll-patcher.dll" >&2; exit 1; }

if "$DOTNET_BIN" "$DLL" --verify "$SRC" --app "$APP" --fx "$FX" 2>/dev/null | grep -q "ALREADY_PATCHED"; then
    echo "已 patch 过（幂等跳过）: $SRC ($(stat -c%s "$SRC") 字节)"
    cp -f "$FIX_SRC" "$APP/DiffPanelFix.dll"
    exit 0
fi

OUT="$SRC.tmp.$$"
"$DOTNET_BIN" "$DLL" "$BAK" "$OUT" --app "$APP" --fx "$FX" || {
    echo "patch 失败" >&2; rm -f "$OUT"; exit 1
}
[ -f "$OUT" ] || { echo "patch 未产出 $OUT" >&2; exit 1; }
mv "$OUT" "$SRC"
cp -f "$FIX_SRC" "$APP/DiffPanelFix.dll"
echo "已 patch: $SRC ($(stat -c%s "$SRC") 字节)；DiffPanelFix.dll 已部署到 $APP/"
