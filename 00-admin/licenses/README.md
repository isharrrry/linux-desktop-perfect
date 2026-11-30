# `00-admin/licenses/` —— 第三方许可全文 / 指针索引

本目录是 `THIRD-PARTY-NOTICE.md` §5 的实现。**除本索引外，每个文件的第一行都是 `SPDX-License-Identifier: <id>`**；本文件是索引，不是许可证，故不带头行。

约定：
- 文件名 = `<spdx-id 小写>-<组件>.<txt|md>`。
- `.txt` = 本机取到的**全文**（逐字复制，来源写在文件头「核对状态」行）。
- `.md` = **指针**（本机未取到全文）：写明 SPDX id + 官方 URL + 是否已核对。分发对应组件前必须替换为全文。
- 正文若与官方原文冲突，以官方原文为准。

| 组件 | 版本 | SPDX | 文件 | 官方 URL | 核对 | 随仓分发 |
|---|---|---|---|---|---|---|
| Mono.Cecil（+ Mdb/Pdb/Rocks） | 0.11.6 | `MIT` | [mit-mono-cecil.txt](mit-mono-cecil.txt) | https://github.com/jbevain/cecil/blob/master/LICENSE | SPDX 已核对（nuspec）；版权行未核对 | 是（5 件） |
| dotnet/wpf 上游源码 | release/10.0 @ 2565b0112 | `MIT` | [mit-dotnet-wpf.txt](mit-dotnet-wpf.txt) | https://github.com/dotnet/wpf/blob/main/LICENSE.TXT | SPDX 已核对；版权行未核对 | 否（构建时取件） |
| .NET 运行时 / WindowsDesktop.App | 10.0.11 | `MIT` | [mit-dotnet-runtime.txt](mit-dotnet-runtime.txt) | https://github.com/dotnet/runtime/blob/main/LICENSE.TXT | 未核对原件全文（用标准 MIT 正文） | 否（框架根） |
| SkiaSharp / NativeAssets.Linux | 2.88.9 | `MIT` | [mit-skiasharp.txt](mit-skiasharp.txt) | https://github.com/mono/SkiaSharp/blob/main/LICENSE.md | 全文已核对（包内 LICENSE.txt） | 否（运行时） |
| ScottPlot / ScottPlot.WPF | 5.0.55 | `MIT` | [mit-scottplot.txt](mit-scottplot.txt) | https://github.com/ScottPlot/ScottPlot/blob/main/LICENSE | SPDX 已核对（nuspec）；版权行未核对 | 否（客户件） |
| Dirkster.AvalonDock（+ Themes） | 4.72.1 | `Ms-PL` | [ms-pl-avalondock.txt](ms-pl-avalondock.txt) | https://github.com/Dirkster99/AvalonDock/blob/master/LICENSE | 全文已核对（包内 LICENSE） | 否（客户件） |
| GongSolutions.Wpf.DragDrop | 3.1.1-rc.3 | `BSD-3-Clause` | [bsd-3-clause-gongsolutions.md](bsd-3-clause-gongsolutions.md) | https://github.com/punker76/gong-wpf-dragdrop/blob/develop/LICENSE | **未核对**（本机无 nupkg） | 否（客户件） |
| libX11 / libXext / libXtst | 1.7.5 / 1.3.4 / 1.2.3 | `MIT` | [mit-x11.txt](mit-x11.txt) | https://www.x.org/ | 全文已核对（Debian 版权文件） | 否（系统库） |
| libdbus-1 | 1.12.20 | `AFL-2.1` | [afl-2.1-libdbus.txt](afl-2.1-libdbus.txt) | https://gitlab.freedesktop.org/dbus/dbus/-/blob/master/COPYING | 全文已核对 | 否（系统库） |
| AT-SPI2（at-spi2-core） | 2.44.0 | `LGPL-2.1-or-later` | [lgpl-2.1-or-later-at-spi2.md](lgpl-2.1-or-later-at-spi2.md) | https://gitlab.gnome.org/GNOME/at-spi2-core/-/blob/master/COPYING | 指针（指向本目录 LGPL-2.1 全文） | 否（系统服务） |
| GStreamer | 1.20.3 | `LGPL-2.1-or-later` | [lgpl-2.1-or-later-gstreamer.txt](lgpl-2.1-or-later-gstreamer.txt) | https://gstreamer.freedesktop.org/documentation/frequently-asked-questions/licensing.html | 全文已核对（common-licenses/LGPL-2.1） | 否（系统库） |
| glibc | 2.35 | `LGPL-2.1-or-later` | [lgpl-2.1-or-later-glibc.md](lgpl-2.1-or-later-glibc.md) | https://www.gnu.org/software/libc/ | 指针；GCC 运行时例外未核对 | 否（系统库） |
| HarfBuzz | 2.7.4 | `MIT` | [mit-harfbuzz.txt](mit-harfbuzz.txt) | https://github.com/harfbuzz/harfbuzz/blob/main/COPYING | 全文已核对 | 否（系统库） |
| FreeType | 2.11.1 | `FTL` | [ftl-freetype.txt](ftl-freetype.txt) | https://gitlab.freedesktop.org/freetype/freetype/-/blob/master/docs/FTL.TXT | 全文已核对（上游另可选 GPL-2.0） | 否（系统库） |
| ICU | 70.1 | `Unicode-3.0` | [unicode-3.0-icu.md](unicode-3.0-icu.md) | https://www.unicode.org/license.txt | **未核对**（Debian 记作 MIT 文本） | 否（系统库） |
| fontconfig | 2.13.1 | `MIT` | [mit-fontconfig.txt](mit-fontconfig.txt) | https://gitlab.freedesktop.org/fontconfig/fontconfig/-/blob/main/COPYING | 全文已核对 | 否（系统库） |
| lcms2 | 2.12 | `MIT` | [mit-lcms2.txt](mit-lcms2.txt) | https://github.com/mm2/Little-CMS/blob/master/LICENSE | 全文已核对 | 否（系统库） |
| libtiff | 4.3.0 | `libtiff` | [libtiff-libtiff.txt](libtiff-libtiff.txt) | https://gitlab.com/libtiff/libtiff/-/blob/master/LICENSE.md | 全文已核对 | 否（系统库） |
| libjpeg-turbo | 2.1.2 | `IJG`（组合另含 `BSD-3-Clause`/`Zlib`） | [ijg-libjpeg-turbo.txt](ijg-libjpeg-turbo.txt) | https://github.com/libjpeg-turbo/libjpeg-turbo/blob/main/LICENSE.md | 全文已核对（IJG 段） | 否（间接） |
| zlib | 1.2.11 | `Zlib` | [zlib-zlib.md](zlib-zlib.md) | https://zlib.net/zlib_license.html | **未核对全文**（Debian 版权文件未内联） | 否（系统库） |
| Noto Sans CJK SC | 20220127 | `OFL-1.1` | [ofl-1.1-noto-cjk.txt](ofl-1.1-noto-cjk.txt) | https://github.com/notofonts/noto-cjk/blob/main/LICENSE | 全文已核对 | 否（系统字体） |
| DejaVu Sans | 2.37 | `Bitstream-Vera` | [bitstream-vera-dejavu.txt](bitstream-vera-dejavu.txt) | https://dejavu-fonts.github.io/License.html | 全文已核对 | 否（系统字体） |
| Liberation Sans | 2.1.5 | `OFL-1.1` | [ofl-1.1-liberation.txt](ofl-1.1-liberation.txt) | https://github.com/liberationfonts/liberation-fonts/blob/main/LICENSE | 全文已核对（回退链第 3 位） | 否（系统字体） |

读数：23 个许可文件（18 个 `.txt` 全文 + 5 个 `.md` 指针）+ 本索引 = 24 个文件。

| 计数 | 值 |
|---|---:|
| `00-admin/licenses/` 文件总数 | 24 |
| 其中 `.txt`（全文已落到文件） | 18 |
| 其中 `.md`（指针） | 5 |
| 第一行为 `SPDX-License-Identifier:` 的文件 | 23（除本索引） |
| 全文来源逐字核对（Debian 版权文件 / 包内 LICENSE） | 14 |
| SPDX 已核对但正文用标准 MIT、版权行未核对 | 4（mono-cecil / scottplot / dotnet-wpf / dotnet-runtime） |
| 未核对（`.md` 指针） | 5 |

复算：`ls 00-admin/licenses/ | wc -l`、`head -1 00-admin/licenses/* | grep -c 'SPDX-License-Identifier'`。
