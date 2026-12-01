#!/bin/sh
# ── 把本仓自建的 .so 部署到 Microsoft.WindowsDesktop.App 的框架目录 ─────────────
#
# 【为什么需要这个脚本】
#   本仓有三个**自建**的原生库，运行时都必须能找到：
#     libwpfwin32.so                       Win32 兼容层（shim）
#     libwpfwic.so                         WIC（WindowsCodecs）shim
#     libSystem.IO.Compression.Native.so   zlib 适配层
#   **都放在 `$FX` 根目录**（`$FX` = .../shared/Microsoft.WindowsDesktop.App/<ver>）。
#   之前靠手工 `cp`，结果一次 `git checkout` 回滚 + 清理时把 `libwpfwic.so` 删了，
#   导致 WIC 链路整个不可用（K-231）。**这个脚本就是消除那种手工失误。**
#
# 【用法】
#   sh 40-build/install-shims.sh            # 安装（默认从 DOTNET_ROOT 推断 $FX）
#   FX=/path/to/fx sh 40-build/install-shims.sh
#   sh 40-build/install-shims.sh --check    # 只检查，不写
#
# 【退出码】0 = 三个库 + 53 条别名都到位；1 = 缺库 / 缺链接 / 链接指向错 / 找不到 $FX
set -e

ROOT=$(cd "$(dirname "$0")/.." && pwd)
DOTNET_ROOT=${DOTNET_ROOT:-$HOME/.local/share/ldp/dotnet}

if [ -z "$FX" ]; then
    # 取版本号最大的那个（兼容 10.0.x 这种）
    FX=$(ls -d "$DOTNET_ROOT"/shared/Microsoft.WindowsDesktop.App/*/ 2>/dev/null | sort -V | tail -1)
    FX=${FX%/}
fi

if [ ! -d "$FX" ]; then
    echo "找不到框架目录：$FX" >&2
    echo "用法：FX=/path/to/Microsoft.WindowsDesktop.App/<ver> sh $0" >&2
    exit 1
fi

CHECK=0
[ "$1" = "--check" ] && CHECK=1

# 源文件 → 目标名
set -- \
    "native-shim/bin/libwpfwin32.so:libwpfwin32.so" \
    "wic-dwrite/bin/libwpfwic.so:libwpfwic.so" \
    "zlib-native/bin/libSystem.IO.Compression.Native.so:libSystem.IO.Compression.Native.so"

fail=0
for pair in "$@"; do
    src="$ROOT/40-build/${pair%%:*}"
    name="${pair##*:}"
    if [ ! -f "$src" ]; then
        echo "缺构建产物：$src（先 cd $(dirname "$src") && make）" >&2
        fail=1
        continue
    fi
    if [ "$CHECK" = "1" ]; then
        if [ -f "$FX/$name" ]; then
            echo "OK   $name  ($(wc -c < "$FX/$name") 字节)"
        else
            echo "缺   $name  ← 应来自 $src" >&2
            fail=1
        fi
    else
        cp -f "$src" "$FX/$name"
        echo "装入 $name  ($(wc -c < "$FX/$name") 字节)"
    fi
done

# ── 【K-345】Win32 库名 → libwpfwin32.so 的符号链接 ──────────────────────────
#   背景：WinForms 的 `[DllImport("USER32.dll")]` 之类在 Linux 上要能找到库。
#   本仓的做法是**在 $FX 里建同名符号链接**（不是 resolver 转发）——
#   因为 `NativeLibrary.SetDllImportResolver` 只对**装了 resolver 的程序集**生效，
#   而官方 `System.Windows.Forms.dll` 没装（K-014）。
#
#   这张表是「`$FX` 里该有哪些 Win32 别名」的**唯一维护处**：条目取部署位实测口径
#     find "$FX" -maxdepth 1 -lname 'libwpfwin32.so' -printf '%f\n'
#   （2026-11-30 实测 53 条，含大小写/带不带 `.dll` 的多种拼写 —— Linux 区分大小写，
#    而上游各文件 `[DllImport(...)]` 的写法并不统一；K-345/K-1405）。
#   动这张表后跑 `--check` 核对；`40-build/pack/install-runtime.mjs` 会 `rm -rf $FX` 重铺，
#   重装运行时后必须重跑本脚本，别名才会回来。
#
#   ── 【历史「63 条」不可考，当前以部署位实测 53 条为准】────────────────────────
#   K-1405 记的「63 个 libwpfwin32.so 别名副本」是 2026-11-07 12:17 的**字节副本**
#   （同 sha256=262a57e5…），只记了数量、没记名字；当时本脚本只有 18 条（1d9b99a）。
#   可复跑的取证（都没有 63 条名单）：
#     git log --all --oneline -- 40-build/install-shims.sh    # 只有 2 个提交，最长 18 条
#     dpkg-deb -c 60-deliver/dist/ldp-windowsdesktop-framework_*.deb | grep -c -- '-> libwpfwin32.so$'   # 18
#   另查：全部 worktree / unreachable 对象、40-build/deploy-manifest.yaml 各 .bak 快照、
#   60-deliver（含 pkgroot 与安装日志）、90-archive 与 00-admin —— 均无更长的别名表；
#   K-1405 引用的 /tmp/manifest-cmp.json、/tmp/nupkg-x 已不在，原始名单无从还原。
#   ⇒ 「缺的 10 条」不补（名单编不出来就不能写进部署口径）。
#   去证伪（怀疑「还有第 54~63 条」时，在仓库根跑；输出为空 = 部署位与下表逐名一致，共 53 条）：
#     FX=~/.local/share/ldp/dotnet/shared/Microsoft.WindowsDesktop.App/10.0.11
#     diff <(find "$FX" -maxdepth 1 -lname 'libwpfwin32.so' -printf '%f\n' | sort) \
#          <(sed -n '/^WIN32_ALIASES="/,/"[[:space:]]*$/p' 40-build/install-shims.sh \
#            | sed '1s/^WIN32_ALIASES="//; $s/"$//' | tr -s ' \n' '\n' | sed '/^$/d' | sort)
#   计数：find "$FX" -maxdepth 1 -lname 'libwpfwin32.so' -printf '%f\n' | wc -l   # → 53
#   注：`60-deliver/使用手册.md` 的「12 条」与 K-345 段的「18 个」都是旧口径
#   （18 = 2026-11-01 的表长，12 来源不明），一律以部署位实测 53 条为准。
#
#   `SHLWAPI.dll` 是 K-345 补的：`SHAutoComplete` 在这个库里，WinForms 的 TextBox 自动完成会调。
WIN32_ALIASES="USER32.dll USER32 user32.dll user32
GDI32.dll GDI32 gdi32.dll gdi32
KERNEL32.dll KERNEL32 kernel32.dll kernel32
IMM32.dll imm32.dll imm32
COMCTL32.dll COMCTL32 comctl32.dll comctl32
comdlg32.dll
SHELL32.dll SHELL32 shell32.dll shell32
SHLWAPI.dll SHLWAPI shlwapi.dll shlwapi
OLE32.dll OLE32 ole32.dll ole32
OLEAUT32.dll oleaut32.dll oleaut32
Oleacc.dll UIAutomationCore.dll
UxTheme.dll UxTheme UXTHEME.dll UXTHEME uxtheme.dll uxtheme
WINMM.dll WINMM winmm.dll winmm
gdiplus.dll dwmapi.dll msimg32.dll version.dll
advapi32.dll ADVAPI32.dll"
# 表长 = 本该有的别名条数（`set --` 只用来数个数，不动 WIN32_ALIASES 本身）
set -- $WIN32_ALIASES
alias_table_len=$#
alias_ok=0
for alias in $WIN32_ALIASES; do
    if [ "$CHECK" = "1" ]; then
        # 只判 -e 会漏两种坏态：①同名的是普通文件/目录（不是软链）②软链指向别的目标。
        # 两者都会让 `[DllImport("USER32.dll")]` 解析到错库或旧库，所以按「-L + readlink 逐条对」判。
        if [ ! -L "$FX/$alias" ]; then
            if [ -e "$FX/$alias" ]; then
                echo "错   链接 $alias 存在但不是软链（应指向 libwpfwin32.so）" >&2
            else
                echo "缺   链接 $alias → libwpfwin32.so" >&2
            fi
            fail=1
        else
            target=$(readlink "$FX/$alias")
            if [ "$target" != "libwpfwin32.so" ]; then
                echo "错   链接 $alias → $target（应指向 libwpfwin32.so）" >&2
                fail=1
            else
                alias_ok=$((alias_ok + 1))
            fi
        fi
    else
        ln -sf libwpfwin32.so "$FX/$alias"
    fi
done
# 「OK」只在全对时出现：缺链接/指向错时必须能看到逐条报错，不能被一行 OK 盖掉。
# 只报「通过条数（表长）」——53 条名字整表打印会把日志淹掉，坏项上面已逐条列。
if [ "$CHECK" = "1" ] && [ "$fail" = "0" ]; then
    echo "OK   Win32 库名链接 ${alias_ok} 条（表长 ${alias_table_len}）"
fi

exit $fail
