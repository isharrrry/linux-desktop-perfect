#!/usr/bin/env bash
# 发行包制作：框架层 deb（第 2 层）+ 示例应用 deb（第 1 层）+ SHA256SUMS +（可选）AppImage 组树
#
# 用法：
#   bash 60-deliver/make-deb.sh                    # 全量：组树 → 写 DEBIAN/* → dpkg-deb --build
#   bash 60-deliver/make-deb.sh --skip-build       # 复用 60-deliver/dist/.publish 里已有的样本发布产物
#   bash 60-deliver/make-deb.sh --only framework   # 只出框架包
#   bash 60-deliver/make-deb.sh --only sample      # 只出示例包
#
# 产物（全部落在 60-deliver/dist/，60-deliver/dist/ 已 gitignore；脚本可重跑、幂等）：
#   60-deliver/dist/ldp-windowsdesktop-framework_10.0.11-preview3_amd64.deb
#   60-deliver/dist/ldp-sample-firstwindow_10.0.11-preview3_amd64.deb
#   60-deliver/dist/SHA256SUMS
#   60-deliver/dist/self-contained-attempt.log                   # self-contained 可行性尝试的原始输出（失败原文）
#   60-deliver/dist/appimage/LdpSampleFirstWindow.AppDir/        # 仅在 appimagetool 不可得时给组树 + 说明
#
# 依赖：dpkg-deb、node（跑 install-runtime.mjs）、unzip、dotnet（发样本）、ImageMagick convert（自产图标）
#   打包前需先跑 node 40-build/appliers/winforms-a11y/build.mjs：否则框架树里没有托管钩子，
#   install-runtime.mjs 只给 LDP-E-PACK-213 告警，包内 /opt/ldp/env.sh 也就不导出 DOTNET_STARTUP_HOOKS。
# 不联网、不 push、不提交；不写私有绝对路径（日志与打包树在做完路径归一后落地）。
set -euo pipefail

LDP_VERSION='10.0.11-preview3'
LDP_UPSTREAM_VERSION='10.0.11'          # Runtime pack / shared 目录的版本（无 preview 后缀）
LDP_ARCH='amd64'
PKG_FW='ldp-windowsdesktop-framework'
PKG_SAMPLE='ldp-sample-firstwindow'
LDP_FX_REL="shared/Microsoft.WindowsDesktop.App/${LDP_UPSTREAM_VERSION}"
LDP_SYS_DOTNET="${LDP_SYS_DOTNET:-/usr/share/dotnet}"
SOURCE_DATE_EPOCH="${SOURCE_DATE_EPOCH:-1700000000}"
export SOURCE_DATE_EPOCH

SELF_DIR=$(cd "$(dirname "$0")" && pwd)
REPO_ROOT=$(cd "$SELF_DIR/.." && pwd)
DIST="$REPO_ROOT/60-deliver/dist"
PKGROOT="$DIST/pkgroot"
CACHE="$DIST/.publish"
ASSETS="$DIST/.assets"

NUPKG_REF="$REPO_ROOT/40-build/pack/out/Microsoft.WindowsDesktop.App.Ref.${LDP_UPSTREAM_VERSION}.nupkg"
NUPKG_RT="$REPO_ROOT/40-build/pack/out/Microsoft.WindowsDesktop.App.Runtime.linux-x64.${LDP_UPSTREAM_VERSION}.nupkg"
INSTALL_RUNTIME="$REPO_ROOT/40-build/pack/install-runtime.mjs"
BRIDGE_PUB="$REPO_ROOT/40-build/milcore-bridge/bin/Release/net10.0/linux-x64/publish"
# wpfgfx_cor3.so 的重建件与登记值**逐字节不等**（versions.lock 的 note：「重建只到 partial」），
# 交付包必须用登记/冻结件，否则解包树 check-versions 会 FAIL（wpfgfx_cor3.so 有值但不符）。
# 优先 LDP_WPFGFX_SRC，其次冻结件目录，最后才回落到重建产物。
BRIDGE_SRC="${LDP_WPFGFX_SRC:-}"
if [ -z "$BRIDGE_SRC" ]; then
  for d in "$HOME/deploy-artifacts/pm-build/freeze/acc023-ink-wpfgfx-98006f9a"; do
    if [ -f "$d/wpfgfx_cor3.so" ]; then BRIDGE_SRC="$d"; break; fi
  done
fi
[ -n "$BRIDGE_SRC" ] || BRIDGE_SRC="$BRIDGE_PUB"
INSTALL_SHIMS="$REPO_ROOT/40-build/install-shims.sh"
SAMPLE_DIR="$REPO_ROOT/50-verify/samples/WpfFirstWindow"
SAMPLE_PUBLISH="$CACHE/firstwindow"
SAMPLE_PUBLISH_SC="$CACHE/firstwindow-sc"

SKIP_BUILD=0
ONLY=''

usage() {
  sed -n '2,20p' "$0" | sed 's/^# \{0,1\}//'
}
say()  { printf '%s\n' "$*"; }
step() { printf '\n=== %s\n' "$*"; }
die()  { printf 'ERROR %s\n' "$*" >&2; exit 1; }
need_cmd() { command -v "$1" >/dev/null 2>&1 || die "缺命令 $1（$2）"; }
need_file() { [ -s "$1" ] || die "缺文件 $1（$2）"; }

# ── 组树工具 ───────────────────────────────────────────────────────────────────
ROOT=''
new_root() { # <包名>：清掉并重建 60-deliver/dist/pkgroot/<包名>
  ROOT="$PKGROOT/$1"
  case "$ROOT" in "$PKGROOT"/*) ;; *) die "组树路径越界：$ROOT" ;; esac
  rm -rf "$ROOT"
  mkdir -p "$ROOT/DEBIAN"
}

install_text() { # <目标路径> <权限>（内容从 stdin 读）
  local dest="$1" mode="$2"
  mkdir -p "$(dirname "$dest")"
  cat > "$dest"
  chmod "$mode" "$dest"
}

installed_size() { # 不含 DEBIAN 的 KiB
  local total deb
  total=$(du -sk "$ROOT" | cut -f1)
  deb=$(du -sk "$ROOT/DEBIAN" | cut -f1)
  printf '%s' "$((total - deb))"
}

write_md5sums() {
  (
    cd "$ROOT"
    find . -type f ! -path './DEBIAN/*' -print0 \
      | LC_ALL=C sort -z \
      | xargs -0 -r md5sum
  ) | sed 's|  \./|  |' > "$ROOT/DEBIAN/md5sums"
}

freeze_mtimes() { # 固定时间戳 ⇒ 同样的输入产出字节相同的 deb（幂等可验）
  find "$ROOT" -depth -exec touch -h -d "@$SOURCE_DATE_EPOCH" {} +
}

build_deb() { # <目标 deb 路径>
  local deb="$1"
  freeze_mtimes
  dpkg-deb --build --root-owner-group "$ROOT" "$deb" >/dev/null
  say "  产物：$(basename "$deb")  $(stat -c '%s' "$deb") 字节"
}

sanitize_tree_paths() { # <替换成>：把组树里残留的构建根路径换成安装路径（不把私有绝对路径带进包）
  local target="$1" hit
  hit=$(grep -rIlF "$ROOT" "$ROOT" 2>/dev/null || true)
  if [ -n "$hit" ]; then
    printf '%s\n' "$hit" | while IFS= read -r f; do
      sed -i "s|$ROOT|$target|g" "$f"
    done
    say "  已归一构建根路径：$(printf '%s\n' "$hit" | wc -l) 个文本文件"
  fi
}

# ── 前置检查 ───────────────────────────────────────────────────────────────────
preflight_common() {
  need_cmd dpkg-deb 'Debian 打包工具（apt install dpkg-dev）'
  [ -d "$DIST" ] || mkdir -p "$DIST"
}

preflight_framework() {
  need_cmd node '组框架树要跑 40-build/pack/install-runtime.mjs'
  need_cmd unzip 'install-runtime.mjs 用 unzip 解 nupkg'
  need_file "$NUPKG_REF" '先跑 node 40-build/pack/build-pack.mjs'
  need_file "$NUPKG_RT" '先跑 node 40-build/pack/build-pack.mjs'
  need_file "$INSTALL_RUNTIME" '仓内安装器缺失'
  need_file "$BRIDGE_SRC/wpfgfx_cor3.so" '渲染桥缺失：node 40-build/milcore-bridge/build-bridge.mjs（或用 LDP_WPFGFX_SRC 指向登记件）'
  need_file "$BRIDGE_PUB/libSkiaSharp.so" '渲染桥依赖缺失：node 40-build/milcore-bridge/build-bridge.mjs'
  need_file "$INSTALL_SHIMS" 'shim 部署脚本缺失'
  need_file "$LDP_SYS_DOTNET/dotnet" '系统 .NET 宿主缺失（本包复用系统 host，可用 LDP_SYS_DOTNET 覆盖）'
}

preflight_sample() {
  need_cmd dotnet '.NET SDK（发样本）'
  need_cmd convert 'ImageMagick（自产图标）'
  need_file "$SAMPLE_DIR/WpfFirstWindow.csproj" '样本工程缺失'
  if [ "$SKIP_BUILD" -eq 1 ]; then
    need_file "$SAMPLE_PUBLISH/WpfFirstWindow.dll" '--skip-build 需要已有发布缓存（先不带 --skip-build 跑一次）'
  fi
}

# ── A. 第 2 层：框架包 ─────────────────────────────────────────────────────────
write_profile_d() {
  install_text "$ROOT/etc/profile.d/ldp-windowsdesktop.sh" 0644 <<'SH'
# ldp-windowsdesktop-framework：指向本包安装的 .NET 根（登录会话生效）
# 只在未设置时生效，不覆盖用户已有的 DOTNET_ROOT
if [ -z "${DOTNET_ROOT:-}" ]; then
    export DOTNET_ROOT=/opt/ldp
fi
SH
}

write_install_location() {
  install_text "$ROOT/etc/dotnet/install_location.d/ldp" 0644 <<'TXT'
/opt/ldp
TXT
}

write_root_env() { # /opt/ldp/env.sh：把打包树的根接到当前 shell（source 用）
  # 托管钩子（MOD-61/MOD-63）只在「打包前跑过 node 40-build/appliers/winforms-a11y/build.mjs」时
  # 才被 install-runtime.mjs 装进框架树；缺产物时它只告警 LDP-E-PACK-213、不装 $FX/winforms-a11y.dll。
  # 此时若硬写挂载点，source 这份 env.sh 的应用会因「启动钩子文件不存在」启动即崩，
  # 故按树里的实情二选一（缺件不静默：打包日志给同码告警）。
  local hook="$ROOT/opt/ldp/$LDP_FX_REL/winforms-a11y.dll"
  install_text "$ROOT/opt/ldp/env.sh" 0644 <<'SH'
# 由 ldp-windowsdesktop-framework 打包时生成（系统安装版；用户目录版见 40-build/pack/install-runtime.mjs）
# 用法：source /opt/ldp/env.sh
export DOTNET_ROOT=/opt/ldp
export PATH="/opt/ldp:$PATH"
FX=/opt/ldp/shared/Microsoft.WindowsDesktop.App/10.0.11
export LD_LIBRARY_PATH="$FX/native${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
export WPF_LINUX_WIN32_SHIM="$FX/libwpfwin32.so"
# 自产 pack 的 R2R 镜像在本机宿主上会 BadImageFormat（实测口径见仓内 50-verify 读数），故显式关掉
export DOTNET_ReadyToRun=0
SH
  if [ -f "$hook" ]; then
    cat >> "$ROOT/opt/ldp/env.sh" <<'SH'
# MOD-61/MOD-63：AT-SPI 桥的托管钩子（WinForms 控件名只能从托管侧取；见 40-build/appliers/winforms-a11y/README.md）
# 幂等：`source` 两次不能变成 "<路径>:<路径>"（.NET 会当成两个钩子重复加载）；已含该路径就跳过
_LDP_STARTUP_HOOK="$FX/winforms-a11y.dll"
case ":${DOTNET_STARTUP_HOOKS:-}:" in
  *":$_LDP_STARTUP_HOOK:"*) ;;
  *) export DOTNET_STARTUP_HOOKS="$_LDP_STARTUP_HOOK${DOTNET_STARTUP_HOOKS:+:$DOTNET_STARTUP_HOOKS}" ;;
esac
unset _LDP_STARTUP_HOOK
# 不想要这个桥就 `unset DOTNET_STARTUP_HOOKS`（WPF 不受影响；WinForms 控件名会退化为空）
SH
  else
    say "  WARN LDP-E-PACK-213 框架树里没有 winforms-a11y.dll：env.sh 不导出 DOTNET_STARTUP_HOOKS（打包前先跑 node 40-build/appliers/winforms-a11y/build.mjs）"
    cat >> "$ROOT/opt/ldp/env.sh" <<'SH'
# 托管钩子未安装（见 LDP-E-PACK-213），故不设 DOTNET_STARTUP_HOOKS；
# 需要时先跑 node 40-build/appliers/winforms-a11y/build.mjs，再重跑本脚本
SH
  fi
}

write_reinstall_wrapper() { # /opt/ldp/bin/ldp-install-runtime：从随包 nupkg 重装/升级框架
  install_text "$ROOT/opt/ldp/bin/ldp-install-runtime" 0755 <<'SH'
#!/bin/sh
# 重装/升级：从 /opt/ldp/nupkgs 里的自产 Runtime pack 重新铺出
#   /opt/ldp/shared/Microsoft.WindowsDesktop.App/<ver>
# 只动托管件与 native 子目录（wpfgfx_cor3.so / libSkiaSharp.so / Win32 库名软链由包安装时铺好，保留不动）。
# 用法：ldp-install-runtime            # 重装当前版本
#       LDP_PREFIX=<dir> ldp-install-runtime   # 装到别的根（自测用）
#       ldp-install-runtime --check    # 只检查，不写
set -eu

PREFIX="${LDP_PREFIX:-/opt/ldp}"
VERSION="${LDP_VERSION:-10.0.11}"
NUPKG="$PREFIX/nupkgs/Microsoft.WindowsDesktop.App.Runtime.linux-x64.$VERSION.nupkg"
FX="$PREFIX/shared/Microsoft.WindowsDesktop.App/$VERSION"
SYS_ROOT="${LDP_SYS_DOTNET:-/usr/share/dotnet}"

die() { printf 'ldp-install-runtime: %s\n' "$*" >&2; exit 1; }

check_only=0
case "${1:-}" in
  --check) check_only=1 ;;
  -h|--help) sed -n '2,9p' "$0"; exit 0 ;;
  '') ;;
  *) die "未知参数：$1（只支持 --check / --help）" ;;
esac

[ -f "$NUPKG" ] || die "缺 Runtime pack：$NUPKG（重装 ldp-windowsdesktop-framework 恢复）"
command -v unzip >/dev/null 2>&1 || die "缺 unzip（apt install unzip）"

if [ "$check_only" -eq 1 ]; then
  miss=0
  for f in PresentationFramework.dll PresentationCore.dll WindowsBase.dll libwpfwin32.so wpfgfx_cor3.so; do
    [ -f "$FX/$f" ] || { printf '缺 %s\n' "$FX/$f" >&2; miss=1; }
  done
  [ -x "$PREFIX/dotnet" ] || { printf '缺 %s\n' "$PREFIX/dotnet" >&2; miss=1; }
  [ "$miss" -eq 0 ] && printf 'ldp-install-runtime --check: %s 就绪（%s）\n' "$VERSION" "$PREFIX"
  exit "$miss"
fi

stage=$(mktemp -d "${TMPDIR:-/tmp}/ldp-install.XXXXXX")
trap 'rm -rf "$stage"' EXIT INT TERM
unzip -q -o "$NUPKG" -d "$stage"
src="$stage/runtimes/linux-x64/lib/net10.0"
[ -d "$src" ] || die "Runtime pack 内无 runtimes/linux-x64/lib/net10.0：$NUPKG"

mkdir -p "$FX" "$FX/native"
cp -a "$src"/. "$FX"/
if [ -d "$stage/runtimes/linux-x64/native" ]; then
  cp -a "$stage/runtimes/linux-x64/native"/. "$FX/native"/
  chmod 0755 "$FX"/native/* 2>/dev/null || true
fi
# shim 库在框架根也留一份（DllImportResolver 的搜索顺序包含框架目录）
# 注意：框架根那份由包安装时铺的 install-shims 产物覆盖过 native/ 里的旧件，
#       重装只补缺、不回退（否则会把新的 shim 换回 pack 里的旧件）
if [ ! -f "$FX/libwpfwin32.so" ] && [ -f "$FX/native/libwpfwin32.so" ]; then
  cp -f "$FX/native/libwpfwin32.so" "$FX/libwpfwin32.so"
fi

# host/fxr 与 host 复用系统 .NET（本包不重复分发 ~70 MB 的 Microsoft.NETCore.App）
if [ ! -x "$PREFIX/dotnet" ] || [ ! -d "$PREFIX/host/fxr" ]; then
  [ -x "$SYS_ROOT/dotnet" ] || die "缺系统 .NET 宿主：$SYS_ROOT/dotnet（用 LDP_SYS_DOTNET 指定）"
  cp -f "$SYS_ROOT/dotnet" "$PREFIX/dotnet"
  chmod 0755 "$PREFIX/dotnet"
  rm -rf "$PREFIX/host"
  mkdir -p "$PREFIX/host/fxr"
  for d in "$SYS_ROOT"/host/fxr/*; do [ -e "$d" ] && cp -a "$d" "$PREFIX/host/fxr/"; done
fi

# Microsoft.NETCore.App 共享框架：链接系统那份（不复制）
if [ ! -e "$PREFIX/shared/Microsoft.NETCore.App" ] && [ -d "$SYS_ROOT/shared/Microsoft.NETCore.App" ]; then
  mkdir -p "$PREFIX/shared"
  ln -s "$SYS_ROOT/shared/Microsoft.NETCore.App" "$PREFIX/shared/Microsoft.NETCore.App"
fi

printf 'ldp-install-runtime: 已重装 %s（托管件 %s 个）→ %s\n' \
  "$VERSION" "$(find "$FX" -maxdepth 1 -name '*.dll' | wc -l)" "$FX"
printf '用法：DOTNET_ROOT=%s %s/dotnet <应用>.dll\n' "$PREFIX" "$PREFIX"
SH
}

write_framework_control() {
  local size
  size=$(installed_size)
  install_text "$ROOT/DEBIAN/control" 0644 <<EOF
Package: $PKG_FW
Version: $LDP_VERSION
Architecture: $LDP_ARCH
Maintainer: LinuxDesktopPerfect packaging team <packaging@ldp.invalid>
Installed-Size: $size
Depends: libc6 (>= 2.35), libx11-6, libfontconfig1
Recommends: libatspi2.0-0, libharfbuzz0b, libfreetype6, libicu70
Section: libs
Priority: optional
Description: Self-built WindowsDesktop (WPF) runtime framework for Linux
 Microsoft.WindowsDesktop.App $LDP_UPSTREAM_VERSION runtime for Linux x64, installed under /opt/ldp
 (reuses the system .NET host and Microsoft.NETCore.App; no network access at install time).
 自产的 Microsoft.WindowsDesktop.App $LDP_UPSTREAM_VERSION 运行时装到 /opt/ldp，复用系统 .NET 宿主与 Microsoft.NETCore.App，安装期不联网。
EOF
}

write_framework_maintainer_scripts() {
  install_text "$ROOT/DEBIAN/postinst" 0755 <<'SH'
#!/bin/sh
# 只做本机检查与提示：不联网、不启动服务、不改 alternatives
set -e
case "${1:-}" in
  configure|abort-upgrade|abort-remove|abort-deconfigure) ;;
  *) exit 0 ;;
esac

FX=/opt/ldp/shared/Microsoft.WindowsDesktop.App/10.0.11
SYS_ROOT="${LDP_SYS_DOTNET:-/usr/share/dotnet}"

if [ -f "$FX/PresentationFramework.dll" ] && [ -x /opt/ldp/dotnet ]; then
    echo "ldp-windowsdesktop-framework: 运行时已就位（$FX）"
else
    echo "ldp-windowsdesktop-framework: 警告——运行时文件不完整，可执行 /opt/ldp/bin/ldp-install-runtime 重装" >&2
fi

# 本包复用系统 .NET 的 host/fxr 与 Microsoft.NETCore.App（不重复分发约 70 MB）
if [ ! -x "$SYS_ROOT/dotnet" ] || [ ! -d "$SYS_ROOT/shared/Microsoft.NETCore.App" ]; then
    echo "ldp-windowsdesktop-framework: 警告——未找到系统 .NET（$SYS_ROOT）；" >&2
    echo "  本包复用它作为 host 与 Microsoft.NETCore.App，请安装发行版 .NET 10 运行时，" >&2
    echo "  或用 LDP_SYS_DOTNET 指向已有安装后执行 /opt/ldp/bin/ldp-install-runtime" >&2
else
    # 本包的 Microsoft.NETCore.App 指向打包机的系统 .NET 根；目标机上若不同（悬空），这里对齐一次
    if [ ! -e /opt/ldp/shared/Microsoft.NETCore.App ]; then
        mkdir -p /opt/ldp/shared
        ln -sfn "$SYS_ROOT/shared/Microsoft.NETCore.App" /opt/ldp/shared/Microsoft.NETCore.App
        echo "ldp-windowsdesktop-framework: 已把共享框架链接对准 $SYS_ROOT/shared/Microsoft.NETCore.App"
    fi
fi

echo "ldp-windowsdesktop-framework: 首次使用前请重开登录会话，或执行 . /etc/profile.d/ldp-windowsdesktop.sh"
echo "  手工启用：export DOTNET_ROOT=/opt/ldp（未设置时才建议设置，已有值不覆盖）"
exit 0
SH

  install_text "$ROOT/DEBIAN/prerm" 0755 <<'SH'
#!/bin/sh
# 卸载/升级前提示：不联网、不动网络配置
set -e
case "${1:-}" in
  remove|upgrade|deconfigure) ;;
  *) exit 0 ;;
esac
echo "ldp-windowsdesktop-framework: 正在移除 /opt/ldp（依赖它的示例包应先卸载或随之升级）"
echo "  已打开的会话仍保留 DOTNET_ROOT=/opt/ldp；重开会话即恢复原状"
exit 0
SH
}

build_framework() {
  step "A 第 2 层：框架包 $PKG_FW"
  preflight_framework
  new_root "$PKG_FW"
  local root="$ROOT"

  mkdir -p "$root/opt/ldp/nupkgs" "$root/opt/ldp/bin" \
           "$root/etc/profile.d" "$root/etc/dotnet/install_location.d"
  cp -f "$NUPKG_REF" "$root/opt/ldp/nupkgs/"
  cp -f "$NUPKG_RT"  "$root/opt/ldp/nupkgs/"
  say "  nupkgs → opt/ldp/nupkgs（$(du -sh "$root/opt/ldp/nupkgs" | cut -f1)）"

  # 框架树：复用仓内安装器（host/fxr + NETCore 链接 + 自产 Microsoft.WindowsDesktop.App + native）
  say "  组框架树：install-runtime.mjs --root <pkgroot>/opt/ldp"
  node "$INSTALL_RUNTIME" --root "$root/opt/ldp" --sys "$LDP_SYS_DOTNET" \
    | sed "s|$root/opt/ldp|/opt/ldp|g"

  local fx="$root/opt/ldp/$LDP_FX_REL"
  [ -d "$fx" ] || die "框架树未生成：$fx"

  # 渲染桥（等价 build-bridge.mjs --install，但不重跑 AOT 构建）+ shim 库与 Win32 库名软链
  cp -f "$BRIDGE_SRC/wpfgfx_cor3.so" "$fx/wpfgfx_cor3.so"
  cp -f "$BRIDGE_SRC/wpfgfx_cor3.so" "$fx/wpfgfx_cor3.dll"   # DllImport 探测列表含裸名
  cp -f "$BRIDGE_PUB/libSkiaSharp.so" "$fx/libSkiaSharp.so"
  say "  渲染桥 → $(basename "$fx")/{wpfgfx_cor3.so,wpfgfx_cor3.dll,libSkiaSharp.so}"
  DOTNET_ROOT="$root/opt/ldp" sh "$INSTALL_SHIMS" | sed 's/^/  /'

  write_root_env
  sed -i "s|$root/opt/ldp|/opt/ldp|g" "$root/opt/ldp/install-manifest.json"
  # install-runtime 的 netcore_app 字段按字典序取版本（会把 10.0.12 排到 9.0.4 之前），这里按版本序纠正
  local ncver
  ncver=$(ls -1 "$LDP_SYS_DOTNET/shared/Microsoft.NETCore.App" 2>/dev/null | sort -V | tail -1 || true)
  if [ -n "$ncver" ]; then
    sed -i "s/\"netcore_app\": \"[^\"]*\"/\"netcore_app\": \"$ncver\"/" "$root/opt/ldp/install-manifest.json"
  fi
  write_reinstall_wrapper
  write_profile_d
  write_install_location
  write_framework_control
  write_framework_maintainer_scripts
  sanitize_tree_paths /opt/ldp

  local deb="$DIST/${PKG_FW}_${LDP_VERSION}_${LDP_ARCH}.deb"
  build_deb "$deb"
}

# ── B. 第 1 层：示例应用包 ─────────────────────────────────────────────────────
write_sc_override_targets() {
  # 让 SDK 认「自产 WindowsDesktop Runtime pack 有 linux-x64 变体」。
  # 只影响本次 publish 的命令行求值，不改进仓内 props/targets。
  install_text "$ASSETS/sc-override.targets" 0644 <<'XML'
<Project>
  <ItemGroup>
    <KnownFrameworkReference Update="Microsoft.WindowsDesktop.App;Microsoft.WindowsDesktop.App.WPF;Microsoft.WindowsDesktop.App.WindowsForms"
                              RuntimePackRuntimeIdentifiers="win-x64;win-x86;win-arm64;linux-x64"
                              LatestRuntimeFrameworkVersion="10.0.11"
                              IsWindowsOnly="" />
  </ItemGroup>
</Project>
XML
}

attempt_self_contained() { # 返回 0 = 出包；否则把两次尝试的原文写进 60-deliver/dist/self-contained-attempt.log
  local out="$SAMPLE_PUBLISH_SC" raw="$ASSETS/sc-attempt.raw" rc=0
  local log="$DIST/self-contained-attempt.log"
  mkdir -p "$ASSETS" "$CACHE"
  rm -rf "$out" "$raw"
  write_sc_override_targets

  printf '## 尝试 1：dotnet publish -c Release -r linux-x64 --self-contained true（不覆盖 SDK 的 KnownFrameworkReference）\n' > "$raw"
  say "  尝试 1：dotnet publish -c Release -r linux-x64 --self-contained true"
  ( cd "$SAMPLE_DIR" && dotnet publish -c Release -r linux-x64 --self-contained true -o "$out" ) >>"$raw" 2>&1 || rc=$?
  if [ "$rc" -ne 0 ]; then
    printf '\n## 尝试 1 退出码 %d\n' "$rc" >>"$raw"
    printf '\n## 尝试 2：同上 + -p:CustomAfterMicrosoftCommonTargets=<linux-x64 运行时包覆盖>\n' >>"$raw"
    say "  尝试 2：同上 + -p:CustomAfterMicrosoftCommonTargets=<linux-x64 运行时包覆盖>"
    rc=0
    ( cd "$SAMPLE_DIR" && dotnet publish -c Release -r linux-x64 --self-contained true \
        -p:CustomAfterMicrosoftCommonTargets="$ASSETS/sc-override.targets" -o "$out" ) >>"$raw" 2>&1 || rc=$?
    [ "$rc" -eq 0 ] || printf '\n## 尝试 2 退出码 %d\n' "$rc" >>"$raw"
  fi
  # 日志脱敏：不把构建机的绝对路径写进 60-deliver/dist/
  sed "s|$REPO_ROOT|<repo>|g; s|$HOME|<home>|g; s|$out|<publish>|g" "$raw" > "$log"
  rm -f "$raw"
  if [ "$rc" -eq 0 ] && [ -f "$out/WpfFirstWindow.dll" ]; then
    printf 'self-contained\n' > "$CACHE/mode"
    return 0
  fi
  printf 'framework-dependent\n' > "$CACHE/mode"
  say "  self-contained 不可得（原始输出：60-deliver/dist/$(basename "$log")）；回落 framework-dependent"
  return 1
}

publish_framework_dependent() {
  say "  发布 framework-dependent：dotnet publish -c Release -r linux-x64 --self-contained false"
  rm -rf "$SAMPLE_PUBLISH"
  ( cd "$SAMPLE_DIR" && dotnet publish -c Release -r linux-x64 --self-contained false -o "$SAMPLE_PUBLISH" ) 2>&1 \
    | sed 's/^/  /'
  [ -f "$SAMPLE_PUBLISH/WpfFirstWindow.dll" ] || die "发布失败：$SAMPLE_PUBLISH/WpfFirstWindow.dll 不存在"
}

make_icon() { # 自产图标：几何窗口框 + 圆点（无任何第三方 logo）
  local out="$ASSETS/ldp-sample-firstwindow.png"
  mkdir -p "$ASSETS"
  convert -size 256x256 xc:none \
    -fill '#1e3a8a' -draw 'roundrectangle 8,8 248,248 44,44' \
    -stroke '#ffffff' -strokewidth 10 -fill none -draw 'rectangle 64,84 192,176' \
    -stroke '#ffffff' -strokewidth 8 -draw 'line 64,112 192,112' \
    -stroke none -fill '#ffffff' -draw 'circle 188,52 188,68' \
    -strip -depth 8 "$out"
  [ -s "$out" ] || die "图标生成失败：$out"
  say "  图标：$(identify -format '%wx%h' "$out") → $(basename "$out")"
}

write_sample_launcher() {
  install_text "$ROOT/usr/bin/ldp-sample-firstwindow" 0755 <<'SH'
#!/bin/sh
# ldp-sample-firstwindow：env -i 清掉继承的环境（尤其宿主的 DOTNET_*）后只注入必要变量再起窗
# LDP_PREFIX / LDP_SAMPLE_DIR 只用于把解包树指到别处自测，装好后无需设置。
set -eu
PREFIX="${LDP_PREFIX:-/opt/ldp}"
APP="${LDP_SAMPLE_DIR:-/opt/ldp-samples/firstwindow}"
FX="$PREFIX/shared/Microsoft.WindowsDesktop.App/10.0.11"

if [ ! -x "$PREFIX/dotnet" ]; then
    echo "ldp-sample-firstwindow: 找不到 $PREFIX/dotnet（先安装 ldp-windowsdesktop-framework）" >&2
    exit 1
fi
if [ ! -f "$APP/WpfFirstWindow.dll" ]; then
    echo "ldp-sample-firstwindow: 找不到 $APP/WpfFirstWindow.dll（重装 ldp-sample-firstwindow）" >&2
    exit 1
fi

# DOTNET_ReadyToRun=0：自产 pack 的 R2R 镜像在本机宿主上会 BadImageFormat（实测口径）
exec env -i \
    HOME="${HOME:-/tmp}" \
    PATH=/usr/local/bin:/usr/bin:/bin \
    ${DISPLAY:+DISPLAY="$DISPLAY"} \
    ${XAUTHORITY:+XAUTHORITY="$XAUTHORITY"} \
    ${XDG_RUNTIME_DIR:+XDG_RUNTIME_DIR="$XDG_RUNTIME_DIR"} \
    DOTNET_ROOT="$PREFIX" \
    DOTNET_ReadyToRun=0 \
    LD_LIBRARY_PATH="$FX/native" \
    WPF_LINUX_WIN32_SHIM="$FX/libwpfwin32.so" \
    "$PREFIX/dotnet" "$APP/WpfFirstWindow.dll" "$@"
SH
}

write_sample_desktop() {
  install_text "$ROOT/usr/share/applications/$PKG_SAMPLE.desktop" 0644 <<EOF
[Desktop Entry]
Type=Application
Name=WPF First Window (sample)
Comment=Self-built WPF sample running on the Linux WindowsDesktop runtime
Exec=/usr/bin/$PKG_SAMPLE
Icon=$PKG_SAMPLE
Terminal=false
Categories=Development;
StartupNotify=true
EOF
}

write_sample_control() {
  local size deps
  size=$(installed_size)
  if [ "$MODE" = 'self-contained' ]; then
    deps='libc6 (>= 2.35), libx11-6, libfontconfig1'
  else
    deps="$PKG_FW (= $LDP_VERSION), libx11-6, libfontconfig1"
  fi
  install_text "$ROOT/DEBIAN/control" 0644 <<EOF
Package: $PKG_SAMPLE
Version: $LDP_VERSION
Architecture: $LDP_ARCH
Maintainer: LinuxDesktopPerfect packaging team <packaging@ldp.invalid>
Installed-Size: $size
Depends: $deps
Section: misc
Priority: optional
Description: Self-built WPF sample application (First Window) for Linux
 Minimal WPF "First Window" sample published against the self-built WindowsDesktop runtime
 (launched with a clean environment so host DOTNET_* variables do not leak in).
 自建 WPF 示例应用「First Window」，用自产 WindowsDesktop 运行时在 Linux 上开窗；启动器用 env -i 清环境。
EOF
}

write_sample_maintainer_scripts() {
  install_text "$ROOT/DEBIAN/postinst" 0755 <<'SH'
#!/bin/sh
# 只刷新本机桌面/图标缓存（命令不在就跳过）：不联网
set -e
case "${1:-}" in
  configure|abort-upgrade|abort-remove|abort-deconfigure) ;;
  *) exit 0 ;;
esac
if command -v update-desktop-database >/dev/null 2>&1; then
    update-desktop-database -q /usr/share/applications >/dev/null 2>&1 || true
fi
if command -v gtk-update-icon-cache >/dev/null 2>&1; then
    gtk-update-icon-cache -q -t -f /usr/share/icons/hicolor >/dev/null 2>&1 || true
fi
echo "ldp-sample-firstwindow: 已安装；命令 ldp-sample-firstwindow（命令行）或桌面菜单「WPF First Window」"
exit 0
SH

  install_text "$ROOT/DEBIAN/prerm" 0755 <<'SH'
#!/bin/sh
set -e
case "${1:-}" in
  remove|upgrade|deconfigure) ;;
  *) exit 0 ;;
esac
echo "ldp-sample-firstwindow: 正在移除示例应用（桌面入口与图标一并删除）"
exit 0
SH
}

build_sample() {
  step "B 第 1 层：示例应用包 $PKG_SAMPLE"
  preflight_sample
  if [ "$SKIP_BUILD" -eq 0 ]; then
    if attempt_self_contained; then
      MODE='self-contained'
      PUBDIR="$SAMPLE_PUBLISH_SC"
      say "  self-contained 成功：框架件随包带走（不依赖框架包）"
    else
      publish_framework_dependent
      MODE='framework-dependent'
      PUBDIR="$SAMPLE_PUBLISH"
    fi
  else
    MODE=$(cat "$CACHE/mode" 2>/dev/null || printf 'framework-dependent\n')
    if [ "$MODE" = 'self-contained' ] && [ -f "$SAMPLE_PUBLISH_SC/WpfFirstWindow.dll" ]; then
      PUBDIR="$SAMPLE_PUBLISH_SC"
    else
      MODE='framework-dependent'
      PUBDIR="$SAMPLE_PUBLISH"
    fi
    say "  --skip-build：复用已有发布产物（$MODE）"
  fi

  new_root "$PKG_SAMPLE"
  local root="$ROOT"
  mkdir -p "$root/opt/ldp-samples/firstwindow" "$root/usr/bin" \
           "$root/usr/share/applications" "$root/usr/share/icons/hicolor/256x256/apps"

  cp -a "$PUBDIR"/. "$root/opt/ldp-samples/firstwindow"/
  find "$root/opt/ldp-samples/firstwindow" -name '*.pdb' -delete
  say "  应用件 → opt/ldp-samples/firstwindow（$(find "$root/opt/ldp-samples/firstwindow" -type f | wc -l) 个文件，$(du -sh "$root/opt/ldp-samples/firstwindow" | cut -f1)）"

  make_icon
  cp -f "$ASSETS/ldp-sample-firstwindow.png" "$root/usr/share/icons/hicolor/256x256/apps/$PKG_SAMPLE.png"

  write_sample_launcher
  write_sample_desktop
  write_sample_control
  write_sample_maintainer_scripts
  sanitize_tree_paths /opt/ldp-samples

  local deb="$DIST/${PKG_SAMPLE}_${LDP_VERSION}_${LDP_ARCH}.deb"
  build_deb "$deb"
}

# ── D.（可选）AppImage 组树 ───────────────────────────────────────────────────
build_appimage_tree() {
  step "D 可选：AppImage 组树"
  local appdir="$DIST/appimage/LdpSampleFirstWindow.AppDir"
  rm -rf "$appdir"
  mkdir -p "$appdir/usr/bin" "$appdir/usr/share/applications" "$appdir/usr/share/icons/hicolor/256x256/apps"

  install_text "$appdir/AppRun" 0755 <<'SH'
#!/bin/sh
# AppImage 入口：用 AppDir 内的启动脚本起窗（组树阶段尚未自包含，见 README.md）
HERE=$(dirname "$(readlink -f "$0")")
exec "$HERE/usr/bin/ldp-sample-firstwindow" "$@"
SH
  install_text "$appdir/usr/bin/ldp-sample-firstwindow" 0755 <<'SH'
#!/bin/sh
# AppImage 版启动器：优先用 AppDir 内的自包含应用；没有就退回系统已安装的示例
HERE=$(dirname "$(readlink -f "$0")")
SELF_DIR=$(dirname "$(dirname "$HERE")")
if [ -x "$SELF_DIR/opt/ldp-samples/firstwindow/WpfFirstWindow" ]; then
    exec env -i HOME="${HOME:-/tmp}" PATH=/usr/local/bin:/usr/bin:/bin \
        ${DISPLAY:+DISPLAY="$DISPLAY"} "$SELF_DIR/opt/ldp-samples/firstwindow/WpfFirstWindow" "$@"
fi
if [ -x /usr/bin/ldp-sample-firstwindow ]; then
    exec /usr/bin/ldp-sample-firstwindow "$@"
fi
echo "AppImage 组树未自包含：请先安装 ldp-sample-firstwindow + ldp-windowsdesktop-framework，或用自包含发布重组 AppDir" >&2
exit 1
SH
  install_text "$appdir/ldp-sample-firstwindow.desktop" 0644 <<'EOF'
[Desktop Entry]
Type=Application
Name=WPF First Window (sample, AppImage)
Exec=ldp-sample-firstwindow
Icon=ldp-sample-firstwindow
Terminal=false
Categories=Development;
EOF
  cp -f "$ASSETS/ldp-sample-firstwindow.png" "$appdir/ldp-sample-firstwindow.png" 2>/dev/null || true
  cp -f "$ASSETS/ldp-sample-firstwindow.png" "$appdir/usr/share/icons/hicolor/256x256/apps/" 2>/dev/null || true

  install_text "$DIST/appimage/README.md" 0644 <<'MD'
# AppImage 组树（未出包：本机没有 appimagetool）

本目录的 `LdpSampleFirstWindow.AppDir/` 是 `bash 60-deliver/make-deb.sh` 生成的组树，
只差封装。`appimagetool` 不可得时脚本不安装任何软件，只留组树与说明。

## 出包步骤（在有 appimagetool 的机器上）

1. 组一份**自包含**应用（AppImage 不能依赖 `/opt/ldp`）：
   `dotnet publish -c Release -r linux-x64 --self-contained true -o <AppDir>/opt/ldp-samples/firstwindow`
   —— 自产 Runtime pack 目前缺 `data/RuntimeList.xml`，这一步在仓内会以 NETSDK1109 失败；
      拿到可用的自包含产物后，或把框架树整体放进 `<AppDir>/opt/ldp/`，再走第 3 步。
2. 复核入口：`<AppDir>/AppRun` 可执行、`ldp-sample-firstwindow.desktop` 里 `Exec=ldp-sample-firstwindow`、
   `Icon=ldp-sample-firstwindow` 且图标在 `<AppDir>/ldp-sample-firstwindow.png`。
3. 出包：
   `appimagetool 60-deliver/dist/appimage/LdpSampleFirstWindow.AppDir`
   产物：`60-deliver/dist/appimage/LdpSampleFirstWindow-x86_64.AppImage`。
4. 校验：`./LdpSampleFirstWindow-x86_64.AppImage --appimage-extract-and-run`（需 X11 会话）。

## 口径

- 组树里的启动脚本不写死安装前缀：先找 AppDir 内自包含应用，再退回系统已安装的 `/usr/bin/ldp-sample-firstwindow`。
- 图标是自产几何图（`60-deliver/dist/.assets/ldp-sample-firstwindow.png`，ImageMagick 生成），不含任何第三方 logo。
MD

  if command -v appimagetool >/dev/null 2>&1; then
    say "  发现 appimagetool：尝试出包"
    ( cd "$DIST/appimage" && appimagetool LdpSampleFirstWindow.AppDir "LdpSampleFirstWindow-${LDP_VERSION}-x86_64.AppImage" ) \
      || say "  appimagetool 失败（组树保留在 60-deliver/dist/appimage/）"
  else
    say "  appimagetool 不可得 ⇒ 跳过出包（不安装软件）；组树：60-deliver/dist/appimage/LdpSampleFirstWindow.AppDir"
    say "  出包说明：60-deliver/dist/appimage/README.md"
  fi
}

# ── 汇总 ───────────────────────────────────────────────────────────────────────
write_sha256sums() {
  step "SHA256SUMS"
  (
    cd "$REPO_ROOT"
    sha256sum 60-deliver/dist/*.deb > 60-deliver/dist/SHA256SUMS
  )
  say "  $(wc -l < "$DIST/SHA256SUMS") 行 → 60-deliver/dist/SHA256SUMS"
  cat "$DIST/SHA256SUMS" | sed 's/^/  /'
}

# ── 入口 ───────────────────────────────────────────────────────────────────────
while [ $# -gt 0 ]; do
  case "$1" in
    --skip-build) SKIP_BUILD=1 ;;
    --only) shift; ONLY="${1:-}" ;;
    --only=*) ONLY="${1#*=}" ;;
    -h|--help) usage; exit 0 ;;
    *) die "未知参数：$1（只支持 --skip-build / --only framework|sample / --help）" ;;
  esac
  shift
done
case "$ONLY" in
  '' | framework | sample) ;;
  *) die "--only 只接受 framework 或 sample，收到：$ONLY" ;;
esac

cd "$REPO_ROOT"
step "前置检查"
preflight_common
say "  仓库根：$REPO_ROOT"
say "  产物目录：60-deliver/dist/（已 gitignore）"
say "  版本：$LDP_VERSION（上游 pack $LDP_UPSTREAM_VERSION，架构 $LDP_ARCH）"

[ "$ONLY" = 'sample' ] || build_framework
[ "$ONLY" = 'framework' ] || build_sample
write_sha256sums
[ "$ONLY" = 'sample' ] && say "（--only sample：跳过 AppImage 组树）" || build_appimage_tree

step "完成"
ls -l "$DIST"/*.deb | awk '{printf "  %-70s %s 字节\n", $9, $5}'
say "  复算：sha256sum -c 60-deliver/dist/SHA256SUMS"
