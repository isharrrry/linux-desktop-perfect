# 第三方组件与许可声明（THIRD-PARTY-NOTICE）

> 用途：本仓开源（主许可 `LICENSE` = MIT）时，逐项声明**入库二进制 / 托管依赖 / 系统库 / 字体 / 构建时取件的上游源码**的许可证与分发义务。
> 范围边界：本文件只管「许可合规」。敏感信息脱敏、截图移出、二进制移出另由 `00-admin/脱敏规则.md` 的批次负责（本文只标「需处置项」）。
> 事实来源：全部版本与许可证标识取自本机实测（PE 资源版本、`*.deps.json`、NuGet `*.nuspec`、`dpkg-query`、仓内 `*.props`/`Makefile`），未实测的项一律标注「未核对」，见 §6。
> 维护规则：新增/替换任何入库二进制或托管依赖，必须同时更新 §1 与 §2，并跑 §4 的复算命令（`check-third-party.mjs` 非 0 退出即视为未完成）。
> 表内路径一律是 `git ls-files` 的**原样路径**，写定于 2026-11-30 21:2x 的树（此前 21:24 的脱敏改名批次已把相关目录改为 `app-s-*`，见 `00-admin/脱敏规则.md` C1）。本文件与 `check-third-party.mjs` 依赖**逐字路径**匹配：后续任何改名/移动必须同步改本文件，否则脚本 rc=1。

生成日期：2026-11-30　基线：`b15s4au-fontbridge`（工作树含未提交改动，见 §4 复算命令的输出）

---

## 0. 本仓自身许可

| 项 | 内容 |
|---|---|
| 主许可 | MIT（`LICENSE`，Copyright (c) 2026 LinuxDesktopPerfect contributors） |
| 覆盖范围 | 本仓自有源码、脚本、文档、自编二进制（applier、probe、样本、boot 工具） |
| 不覆盖 | §1 列出的第三方组件与上游取件（各自许可优先）；114 个入库截图/图标（自有资产，按 `LICENSE`，其移出另见脱敏规则 C6） |

---

## 1. 组件总表

列含义：**是否随仓分发** = 「本体是否作为文件提交进 git」；「否（运行时）」= 只在部署/运行期出现，仓里只有引用它的代码或版本锁。

### 1.1 随仓分发（第三方或含第三方派生）

| ID | 组件 | 版本 | 许可证(SPDX) | 来源 | 是否随仓分发 | 本仓义务 |
|---|---|---|---|---|---|---|
| A1 | Mono.Cecil（含 `.Mdb`/`.Pdb`/`.Rocks` 子程序集） | 0.11.6 | `MIT` | NuGet `mono.cecil` 0.11.6；仓内 `PackageReference` 见 `40-build/appliers/{commit-noconfirm,seticon-ret,dw-fontstrip,gong-dnd,pm0134-abspath,pm0281-prio}/*.csproj`；实测 `ProductVersion 0.11.6.0` | **是**（5 件，见 §2） | 保留版权与 MIT 全文：`00-admin/licenses/mit-mono-cecil.txt`；随发布物附本文件 |
| A2 | 自编 WPF 框架件（`PresentationCore`/`PresentationFramework`/`WindowsBase`/`System.Xaml`） | 10.0.11-wpf-linux（FileVersion 10.0.1126.37416） | `MIT` | 上游 `dotnet/wpf` release/10.0（commit `2565b0112`，构建时取件、不入库，见 §1.5）+ 本仓 MOD 补丁；原入仓 4 件是自编 FX 的旧快照，**已随 M1 移出** | **否**（4 件 / 11,520,000 B **已移出索引**，见 §3 M1） | **已处置（M1）**：移出仓库，改为 `fetch.sh` + sha256 校验；MIT 声明与「修改过的版本」标注见 §3 M1 |
| A3 | `WindowsBase.injected`（注入后的 WindowsBase） | 10.0.11-wpf-linux | `MIT` | 同上，由 `40-build/appliers/wb-registry` 注入产出（`ProductVersion` 即本仓自编标记） | **是**（1 件 / 1,109,504 B） | 保留 MIT 声明 + 标注「修改过的版本、改动点见 applier 源码」 |
| A4 | `DirectWrite.Linux.Provider.injected`（注入后的 DWrite 提供者） | 1.0.0（FileVersion 1.0.0.0） | `MIT` | 本仓 `40-build/wpf-port/src/Microsoft.DotNet.Wpf.Linux/src/DirectWrite` 自编后由 `40-build/appliers/dw-fontstrip` 注入 | **是**（1 件 / 103,424 B） | 同上（自有代码 + 注入，非第三方原件） |
| A5 | `app-s-boot`（托管件 + ELF 启动器） | 1.0.0+cc2b88c7（脱敏批次仅改名，内容未变） | `MIT` | 本仓 `40-build/appliers/app-s-boot/Program.cs`；ELF 是 .NET SDK 生成的 apphost | **是**（2 件） | 自有代码：无第三方声明义务；apphost 属 .NET SDK（MIT），随 A5 一并声明 |
| A6 | win-built 样本 + `WinApp`（外部程序集验收件） | 1.0.0 | `MIT` | 本仓自编样本，Windows 上 `dotnet build -c Release` 产出（`50-verify/external/{win-built,winapp}/README.md`） | **是**（14 件：`win-built/` 13 + `winapp/` 1） | 自有代码；**源码未随仓**（可重建性缺口，非许可缺口），见 §6 |
| A7 | wic-shim 探针（10 个 ELF） | 与同目录 `probe_*.c` 同期 | `MIT` | 本仓 `40-build/wpf-port/.../DirectWrite/wic-shim/probe_*.c` | **是**（10 件） | 自有代码：无第三方声明义务 |
| A8 | `xtype`（1 个 ELF） | 与 `xtype.c` 同期 | `MIT` | 本仓 `50-verify/tools/xtype.c` | **是**（1 件） | 自有代码：无第三方声明义务 |

### 1.2 托管依赖（不随仓分发；构建期或客户部署件）

| ID | 组件 | 版本 | 许可证(SPDX) | 来源 | 是否随仓分发 | 本仓义务 |
|---|---|---|---|---|---|---|
| B1 | SkiaSharp + SkiaSharp.NativeAssets.Linux（含 `libSkiaSharp.so`） | 2.88.9 | `MIT`；`libSkiaSharp.so` 内**静态含** Skia(`BSD-3-Clause`)、FreeType(`FTL`)、libjpeg-turbo(`IJG`)、libpng、zlib(`Zlib`) 等（见包内 `THIRD-PARTY-NOTICES.txt`） | NuGet；版本锁 `40-build/Directory.Packages.props:10-11`；本机缓存 `~/.nuget/packages/skiasharp/2.88.9` | **否（运行时）**：`libSkiaSharp.so` 随框架根分发（`40-build/milcore-bridge/build-bridge.mjs:42,99-100`），不入仓 | 分发运行时须同时附 `00-admin/licenses/mit-skiasharp.txt` 与 SkiaSharp 包内第三方声明 |
| B2 | Dirkster.AvalonDock（+ `Themes.Aero`/`Themes.VS2010`/`Themes.VS2013`） | 4.72.1 | `Ms-PL` | NuGet；实测 `<HOME>/clients/cl-a/pkg/*.deps.json`（`Dirkster.AvalonDock/4.72.1`）；包内 `LICENSE` 为 Ms-PL 全文 | **否（cl-a 部署件）** | 若打包分发客户件，须随附 Ms-PL 全文（`00-admin/licenses/ms-pl-avalondock.txt`） |
| B3 | ScottPlot + ScottPlot.WPF | 5.0.55 | `MIT` | NuGet；实测 `<HOME>/clients/cl-a/pkg/*.deps.json`（`ScottPlot/5.0.55`）；nuspec `<license type="expression">MIT</license>` | **否（cl-a 部署件）** | 同上（`00-admin/licenses/mit-scottplot.txt`） |
| B4 | GongSolutions.Wpf.DragDrop | 3.1.1-rc.3（FileVersion 3.1.1.3，AssemblyVersion 3.0.0.0） | `BSD-3-Clause` | app-s 部署件（`40-build/deploy-manifest.yaml:216-227`）；上游 `punker76/gong-wpf-dragdrop` | **否（app-s 部署件）** | 同上；BSD-3 要求保留版权/条件/免责声明（`00-admin/licenses/bsd-3-clause-gongsolutions.md`，全文**未核对**） |
| B5 | .NET 运行时 + `Microsoft.WindowsDesktop.App`（+ Ref 包） | 10.0.11（SDK 10.0.401） | `MIT` | Microsoft 官方发布 / NuGet | **否（框架根）** | 分发运行时须随附 MIT 声明（`00-admin/licenses/mit-dotnet-runtime.txt`） |

### 1.3 系统库（不随仓分发，但声明运行期依赖）

| ID | 组件 | 版本（本机实测） | 许可证(SPDX) | 来源 | 是否随仓分发 | 本仓义务 |
|---|---|---|---|---|---|---|
| C1 | libX11 / libXext / libXtst | 1.7.5 / 1.3.4 / 1.2.3 | `MIT`（X11 变体） | 系统；`40-build/native-shim/build-shim.sh:34`、`40-build/native-shim/Makefile:27` 动态链接 | 否 | 动态链接系统库：不随仓、不静态分发 ⇒ 无需随附；`00-admin/licenses/mit-x11.txt` |
| C2 | libdbus-1 | 1.12.20 | `AFL-2.1`（Debian 记 `GPL-2+ or AFL-2.1`，本机按 AFL 分支） | 系统；AT-SPI/IBus 通道（`40-build/native-shim/src/win32_atspi.c:48`） | 否 | 同上；`00-admin/licenses/afl-2.1-libdbus.txt` |
| C3 | AT-SPI2（at-spi2-core） | 2.44.0 | `LGPL-2.1-or-later` | 系统 a11y 总线（本仓直接说 D-Bus 协议，不 link libatspi） | 否 | 同上；`00-admin/licenses/lgpl-2.1-or-later-at-spi2.md` |
| C4 | GStreamer（`gst-launch-1.0` / `gst-discoverer-1.0`） | 1.20.3 | `LGPL-2.1-or-later` | 系统；外部 CLI 调用（`40-build/media-bridge/src/media_bridge.c:22,39`） | 否 | 同上；`00-admin/licenses/lgpl-2.1-or-later-gstreamer.txt` |
| C5 | HarfBuzz | 2.7.4 | `MIT` | 系统；运行期 `dlopen`（`40-build/text-stack/README.md:26`） | 否 | 同上；`00-admin/licenses/mit-harfbuzz.txt` |
| C6 | FreeType | 2.11.1 | `FTL OR GPL-2.0-only` | 系统；运行期 `dlopen`（同上） | 否 | 同上；`00-admin/licenses/ftl-freetype.txt` |
| C7 | ICU（`libicui18n`/`libicuuc`） | 70.1 | `Unicode-3.0` | 系统；运行期 `dlopen`（`40-build/text-stack/src/dwlinux.c:130-131`） | 否 | 同上；`00-admin/licenses/unicode-3.0-icu.md`（原文**未核对**） |
| C8 | fontconfig | 2.13.1 | `MIT`（fontconfig 自家 MIT 变体） | 系统；`libSkiaSharp.so` 的 `DT_NEEDED`（实测 `readelf -d`） | 否 | 同上；`00-admin/licenses/mit-fontconfig.txt` |
| C9 | lcms2 | 2.12 | `MIT` | 系统；`dlopen("liblcms2.so.2")`（`40-build/wic-dwrite/src/mscms.c:65`） | 否 | 同上；`00-admin/licenses/mit-lcms2.txt` |
| C10 | libtiff | 4.3.0 | `libtiff` | 系统；`dlopen("libtiff.so.5")`（`40-build/wic-dwrite/src/tiff_decode.c:51-53`） | 否 | 同上；`00-admin/licenses/libtiff-libtiff.txt` |
| C11 | libjpeg-turbo | 2.1.2 | `IJG AND BSD-3-Clause AND Zlib` | **无直接调用**：WIC 的基线 JPEG 解码是自写（`40-build/wic-dwrite/src/jpeg_decode.c:1`）；实际只经 `libSkiaSharp.so` 内含 | 否 | 同上；`00-admin/licenses/ijg-libjpeg-turbo.txt` |
| C12 | zlib | 1.2.11 | `Zlib` | 系统；`libwpfwin32.so` 链接 `-lz`（`40-build/native-shim/Makefile:27`） | 否 | 同上；`00-admin/licenses/zlib-zlib.md` |
| C13 | glibc | 2.35 | `LGPL-2.1-or-later`（含 GCC 运行时例外） | 系统 C 运行时 | 否 | 同上；`00-admin/licenses/lgpl-2.1-or-later-glibc.md` |

### 1.4 字体（不随仓分发，运行期由 fontconfig 解析）

| ID | 组件 | 版本（本机实测） | 许可证(SPDX) | 来源 | 是否随仓分发 | 本仓义务 |
|---|---|---|---|---|---|---|
| D1 | Noto Sans CJK SC | 20220127（`fonts-noto-cjk`） | `OFL-1.1` | 系统字体；`70-operate/启动器/profiles/cl-a-default.conf` 的 `WPF_LINUX_UI_FONT` | 否 | 不打包字体 ⇒ 无随附义务；`00-admin/licenses/ofl-1.1-noto-cjk.txt` |
| D2 | DejaVu Sans | 2.37（`fonts-dejavu-core`） | `Bitstream-Vera` | 系统字体；本仓默认 UI 字体（`40-build/native-shim/src/win32_misc.c` 的 `WPF_DEFAULT_UI_FONT`） | 否 | 同上；`00-admin/licenses/bitstream-vera-dejavu.txt` |
| D3 | Liberation Sans | 2.1.5（`fonts-liberation2`） | `OFL-1.1` | 系统字体；回退链第 3 位（`40-build/wpf-port/.../DirectWrite/Provider/DefaultFontFamily.cs:12,55`）、`ARIAL` 的规范名映射（`40-build/wpf-port/.../PresentationCore/FamilyCollection.Linux.cs:1724`） | 否 | 同上；`00-admin/licenses/ofl-1.1-liberation.txt` |

### 1.5 上游 WPF 源码（构建时取件，**不入库**）

| 组件 | 版本/修订 | 许可证(SPDX) | 来源 | 是否随仓分发 | 本仓义务 |
|---|---|---|---|---|---|
| dotnet/wpf（上游源码快照） | release/10.0，commit `2565b0112868a77d29992c86a0c695c9d4d6d7fb`（2026-09-24） | `MIT` | 取件说明 `40-build/upstream/wpf/SNAPSHOT.json`（`extract_command` / `fallback_source`）；`.gitignore` 排除 `40-build/upstream/wpf/*`、`40-build/upstream/wpf-10.0.11/`、`40-build/upstream/winforms/` | **否（构建时取件）** | 保留上游 MIT 声明与版权行；本仓对其修改（MOD/派生树）按 MIT 允许，但须在发布物中标明「修改过的版本」；`00-admin/licenses/mit-dotnet-wpf.txt` |

---

## 2. 入库二进制逐件清单（38 件）

判定口径：`git ls-files` 中扩展名为 `.dll/.so/.exe` 的件 + 无扩展名但文件头为 ELF 的件（本仓无 `.so`/`.exe` 入库）。
每一行都必须在本表出现，缺一即 `50-verify/contract/check-third-party.mjs` 非 0 退出。

| # | 路径 | 字节 | sha256 | 组件 | 处置 |
|---:|---|---:|---|---|---|
| 1 | `40-build/appliers/Mono.Cecil.dll` | 361472 | `831dca77470d85cb6ffbea3072daa7a3df5b7c9fcfd9c3f43674a9be99d4bfcf` | A1 | 保留（附 MIT） |
| 2 | `40-build/appliers/app-s-boot/out/Mono.Cecil.dll` | 361472 | `831dca77470d85cb6ffbea3072daa7a3df5b7c9fcfd9c3f43674a9be99d4bfcf` | A1 | **已移出索引（2026-11-30）**：构建产物不入库（`40-build/appliers/*/out/`）；许可仍按 A1/自有件声明 |
| 3 | `40-build/appliers/app-s-boot/out/Mono.Cecil.Mdb.dll` | 39936 | `28cb367972bdc1cd43e4006306af2fd96d37f4ed4b239ee90e1dc7237a93af7f` | A1 | **已移出索引（2026-11-30）**：构建产物不入库（`40-build/appliers/*/out/`）；许可仍按 A1/自有件声明 |
| 4 | `40-build/appliers/app-s-boot/out/Mono.Cecil.Pdb.dll` | 90112 | `a332332633fbcb20e8d50e49b4db7bd1557721417122cf0c5f4c42f2332391d0` | A1 | **已移出索引（2026-11-30）**：构建产物不入库（`40-build/appliers/*/out/`）；许可仍按 A1/自有件声明 |
| 5 | `40-build/appliers/app-s-boot/out/Mono.Cecil.Rocks.dll` | 27136 | `bf992f3dce364ebcc3200fa7832ef07e20b4e2dbc3a8a6213ce44e3d239db984` | A1 | **已移出索引（2026-11-30）**：构建产物不入库（`40-build/appliers/*/out/`）；许可仍按 A1/自有件声明 |
| 6 | `40-build/appliers/pm0138-fx/PresentationCore.dll` | 3609088 | `ca0a2e6e0b685746acb6763f6dcd09435c3cb4842810b23324d122e01f11c5a2` | A2 | **已移出（M1）**：`fetch.sh` 取件 + sha256 校验 |
| 7 | `40-build/appliers/pm0138-fx/PresentationFramework.dll` | 6188544 | `db2dd06b1a122427fbe570d6646bb3b740d997d4f768687ed149e514d2d7b50f` | A2 | **已移出（M1）**：`fetch.sh` 取件 + sha256 校验 |
| 8 | `40-build/appliers/pm0138-fx/WindowsBase.dll` | 1108480 | `06c470e05dab76efa18c4b0460476a3963a7763440e66f38b79198570b1cdd9e` | A2 | **已移出（M1）**：`fetch.sh` 取件 + sha256 校验 |
| 9 | `40-build/appliers/pm0138-fx/System.Xaml.dll` | 613888 | `41a91420e3098cfd28830feae701ddd36c99fbfdf296c15afe96beb4b8129e2e` | A2 | **已移出（M1）**：`fetch.sh` 取件 + sha256 校验 |
| 10 | `40-build/appliers/wb-registry/WindowsBase.injected.dll` | 1109504 | `0f0db093fd3f39b0100269c6d271932561392006318d8f8ec12be49a073d1592` | A3 | 保留（MIT + 修改标注）；建议移出（M2） |
| 11 | `40-build/appliers/dw-fontstrip/DirectWrite.Linux.Provider.injected.dll` | 103424 | `9841c97d97bb1e38b2343662c6a8d4846f00f096be2c4707500730ec2179999c` | A4 | 保留（自有代码）；建议移出（M2） |
| 12 | `40-build/appliers/app-s-boot/out/app-s-boot.dll` | 35328 | `b8b91bab6641100e9a048daace0f475919175cf8058cd664cfb02f57c5629ea9` | A5 | **已移出索引（2026-11-30）**：构建产物不入库（`40-build/appliers/*/out/`）；许可仍按 A1/自有件声明 |
| 13 | `40-build/appliers/app-s-boot/out/app-s-boot` | 78256 | `2e6a37228b43dcd590f8ffebdfd740bfd28ab9e8c10c768ee89c9a74265c6697` | A5 | **已移出索引（2026-11-30）**：构建产物不入库（`40-build/appliers/*/out/`）；许可仍按 A1/自有件声明 |
| 14 | `40-build/wpf-port/src/Microsoft.DotNet.Wpf.Linux/src/DirectWrite/wic-shim/probe_decode` | 26616 | `8be52bfc4265a6fa771c0d1a136d1a3be10fbdead78a6f704f68405a8875874d` | A7 | **已移出索引（2026-11-30）**：探针二进制不入库（`wic-shim/probe_*`，C 源码仍在库）；自有件，许可不变 |
| 15 | `40-build/wpf-port/src/Microsoft.DotNet.Wpf.Linux/src/DirectWrite/wic-shim/probe_describe` | 16368 | `ec95c5209b3cab973188de2755ae421843a63af358f571c12ba7e0186a42e662` | A7 | **已移出索引（2026-11-30）**：探针二进制不入库（`wic-shim/probe_*`，C 源码仍在库）；自有件，许可不变 |
| 16 | `40-build/wpf-port/src/Microsoft.DotNet.Wpf.Linux/src/DirectWrite/wic-shim/probe_encode` | 16192 | `f246a2e48f78a617451c108407b2c71482cce2004c4abf8c346247a18209e5d2` | A7 | **已移出索引（2026-11-30）**：探针二进制不入库（`wic-shim/probe_*`，C 源码仍在库）；自有件，许可不变 |
| 17 | `40-build/wpf-port/src/Microsoft.DotNet.Wpf.Linux/src/DirectWrite/wic-shim/probe_foreign` | 16352 | `161a6f80a4ff172ba3377ebb10bf3f242cee80742d93d59b4c67891fdb0f7ab2` | A7 | **已移出索引（2026-11-30）**：探针二进制不入库（`wic-shim/probe_*`，C 源码仍在库）；自有件，许可不变 |
| 18 | `40-build/wpf-port/src/Microsoft.DotNet.Wpf.Linux/src/DirectWrite/wic-shim/probe_lock` | 16240 | `3a6fd8d9541d4cf5b08bbe0864fbc4fbca0eb9185ffb6cf99391e19d3e8bd01c` | A7 | **已移出索引（2026-11-30）**：探针二进制不入库（`wic-shim/probe_*`，C 源码仍在库）；自有件，许可不变 |
| 19 | `40-build/wpf-port/src/Microsoft.DotNet.Wpf.Linux/src/DirectWrite/wic-shim/probe_premul` | 16424 | `7c110f81e260a3b465cae418cb89d5317de6cb3b370c1444cf57fdc4e4977da6` | A7 | **已移出索引（2026-11-30）**：探针二进制不入库（`wic-shim/probe_*`，C 源码仍在库）；自有件，许可不变 |
| 20 | `40-build/wpf-port/src/Microsoft.DotNet.Wpf.Linux/src/DirectWrite/wic-shim/probe_refcount` | 16192 | `e603791e9addd9a355836c6428d965c1aea1b8e5d08df1d3beb053a089edf8ac` | A7 | **已移出索引（2026-11-30）**：探针二进制不入库（`wic-shim/probe_*`，C 源码仍在库）；自有件，许可不变 |
| 21 | `40-build/wpf-port/src/Microsoft.DotNet.Wpf.Linux/src/DirectWrite/wic-shim/probe_shim` | 16720 | `0096708201a1569008a9d0825d899343793d210098dcb50013c45dc5f9ec7a7b` | A7 | **已移出索引（2026-11-30）**：探针二进制不入库（`wic-shim/probe_*`，C 源码仍在库）；自有件，许可不变 |
| 22 | `40-build/wpf-port/src/Microsoft.DotNet.Wpf.Linux/src/DirectWrite/wic-shim/probe_subrect` | 16320 | `28e7e349a58692aaefc5f25209183440a3b0d0778a95cf529b9b18d3f36958c8` | A7 | **已移出索引（2026-11-30）**：探针二进制不入库（`wic-shim/probe_*`，C 源码仍在库）；自有件，许可不变 |
| 23 | `40-build/wpf-port/src/Microsoft.DotNet.Wpf.Linux/src/DirectWrite/wic-shim/probe_write_loop` | 16480 | `3d1b7768e8f24a08a7c6166b25bbf337bf4ef581506db9743b3f1b53b2e94c6f` | A7 | **已移出索引（2026-11-30）**：探针二进制不入库（`wic-shim/probe_*`，C 源码仍在库）；自有件，许可不变 |
| 24 | `50-verify/tools/xtype` | 16416 | `59908e58b0c9af9dc78eb76d53c8568e9219d607e76b412fd304b6a1d17bd101` | A8 | **已移出索引（2026-11-30）**：工具二进制不入库；自有件，许可不变 |
| 25 | `50-verify/external/winapp/WinApp.dll` | 7680 | `e8d30069098c761d2b0e8cd5aa0971ac695ea09371527eb8e46844b97736eee4` | A6 | 保留（自有；源码未入库） |
| 26 | `50-verify/external/win-built/ProbeWpf.dll` | 6144 | `39693210ba12e718889a09f9b11ec58dd8899bb76597b312627abfff417add06` | A6 | 保留（自有；同上） |
| 27 | `50-verify/external/win-built/ProbeWpf/ProbeWpf.dll` | 6144 | `39693210ba12e718889a09f9b11ec58dd8899bb76597b312627abfff417add06` | A6 | 保留（自有；同上） |
| 28 | `50-verify/external/win-built/extA/ExtA_Input/ExtA_Input.dll` | 7680 | `e501e32cad0485ab9f89be27551b0798ea0aaea69e2b83bc3d0a5a42141a5fdb` | A6 | 保留（自有；同上） |
| 29 | `50-verify/external/win-built/extA/ExtA_WinForms/ExtA_WinForms.dll` | 7680 | `aaeff0177e79f1091f6234284e6b869127565a23ec40569c5bcc894ee747c1fc` | A6 | 保留（自有；同上） |
| 30 | `50-verify/external/win-built/extB/ExtB_InkMedia/ExtB_InkMedia.dll` | 8192 | `a6676085fd9c1ed1f6cad2a3d723a06a54e3cf36248a1a990cddad6f520203f1` | A6 | 保留（自有；同上） |
| 31 | `50-verify/external/win-built/extB/ExtB_InkMedia_InkOnly/ExtB_InkMedia_InkOnly.dll` | 7168 | `02a0bfd251ef3ebe41f2ab7ebe3120993010e11b3165439e49d924185fa5d91b` | A6 | 保留（自有；同上） |
| 32 | `50-verify/external/win-built/extB/ExtB_Print/ExtB_Print.dll` | 8192 | `74864ac0c803bd5ce62921575a7283e498f4fcc9f348ee0e9de5616ce41d46f5` | A6 | 保留（自有；同上） |
| 33 | `50-verify/external/win-built/extC/ExtC_BindStyle/ExtC_BindStyle.dll` | 9216 | `fe935b57b4bdf047f02bdf6b391e68d53d0fbf882fe95110c45e93eb302d40a5` | A6 | 保留（自有；同上） |
| 34 | `50-verify/external/win-built/extC/ExtC_Dpi/ExtC_Dpi.dll` | 8704 | `57f1a3f3f305104468236a99508c800d9b9758b62998d4afdf7d22cf24481a9c` | A6 | 保留（自有；同上） |
| 35 | `50-verify/external/win-built/extFce/ExtFce.dll` | 9216 | `cf5ce3f6c0394d32ac4e23bb49cfc02192cf643894c88fb78ffffbc72fe7a163` | A6 | 保留（自有；同上） |
| 36 | `50-verify/external/win-built/extInk/IsfTest/IsfTest.dll` | 6144 | `d443462921aa7b4dd2bb96756d23beed2b0d49c19a3ddf2510dc45155edf95f6` | A6 | 保留（自有；同上） |
| 37 | `50-verify/external/win-built/extInk/PureInk/ExtInk_Pure.dll` | 7168 | `f91641bca9509eac35098b13070e6f71d4cdc2bb11f947df48d1d51ac9649a0a` | A6 | 保留（自有；同上） |
| 38 | `50-verify/external/win-built/extInk/PureInk2/ExtInk_Pure2.dll` | 5632 | `fd6462ed377e02450db8cb04888daef9db89f0cb8a004e0d4f5ee498db308247` | A6 | 保留（自有；同上） |

小计：清理后入库二进制 **17 件**（全部 `.dll`）：A1 1 件（`40-build/appliers/Mono.Cecil.dll`）+ A3 1 件 + A4 1 件 + A6 14 件。
清理前的 38 件读数（`.dll` 26 件 + 无扩展名 ELF 12 件）中，**21 件已随发布清理（2026-11-30）移出索引**，下表逐行标注：4 件 M1 框架 DLL + 6 件 `appliers/*/out/` 构建产物 + 10 件 `wic-shim/probe_*` 探针二进制 + 1 件 `50-verify/tools/xtype`。
判定口径不变：`git ls-files` 里的每一件入库二进制都必须在 §2 有逐行声明，缺一即判据非 0 退出。

---

## 3. 需处置项

### M1（**已处置 · 2026-11-30**）：`40-build/appliers/pm0138-fx/` 4 件框架 DLL —— **已移出，改为 fetch.sh + sha256 校验**

**状态**：4 件已 `git rm --cached` 并物理移到仓外 `40-build/appliers/pm0138-fx/out-moved/`（保留供本地验证，不入索引）；
本目录现在只入索引 `SOURCES.txt`（已改正来源记录）+ `fetch.sh`（取件脚本）。下表 4 个 sha256 保留，作为**取件后校验值**。

| # | 文件 | 字节 | sha256（取件后校验值） |
|---:|---|---:|---|
| 1 | `PresentationCore.dll` | 3,609,088 | `ca0a2e6e0b685746acb6763f6dcd09435c3cb4842810b23324d122e01f11c5a2` |
| 2 | `PresentationFramework.dll` | 6,188,544 | `db2dd06b1a122427fbe570d6646bb3b740d997d4f768687ed149e514d2d7b50f` |
| 3 | `WindowsBase.dll` | 1,108,480 | `06c470e05dab76efa18c4b0460476a3963a7763440e66f38b79198570b1cdd9e` |
| 4 | `System.Xaml.dll` | 613,888 | `41a91420e3098cfd28830feae701ddd36c99fbfdf296c15afe96beb4b8129e2e` |
| — | **合计** | **11,520,000** | — |

**为什么必须移出**（三条独立理由，任一成立即需处置）：

1. **来源不可复现**：`40-build/appliers/pm0138-fx/SOURCES.txt:5` 自述这 4 件是「app-s app-3.4.15 部署件同名文件」的暂存副本（构建期引用、不入部署）。换言之，它们不是 `dotnet build` 的产物，仓里没有一条命令能从源码重建出**逐字节相同**的这 4 个文件。
2. **体积与供应链**：11.5 MB 的框架二进制进开源仓，既撑大 clone，也让「谁构建的、打了什么补丁」不可审计；与 `.gitignore` 里「可复算的产物一律不入库」的既定原则冲突（`.gitignore` 第 1 段原则句）。
3. **与仓内既有裁决一致**：`00-admin/脱敏规则.md` 的 C7 类（4 个微软框架 DLL）已裁定「移出；改取件脚本 + sha256 校验」，本条只是把许可侧的同一处置固定下来。

**实测发现（2026-11-30 复核；与 `SOURCES.txt:5` 旧自述不一致，已在 `SOURCES.txt` 改正）**：

- 4 件的 PE 资源 `ProductVersion` 均为 **`10.0.11-wpf-linux`**、`FileVersion 10.0.1126.37416`——这是**本仓自编 FX 的标记**（对照：部署位 `${LDP_FX}` 下现役同名件也是 `10.0.11-wpf-linux`）。微软官方 `.NET 10` 运行时件的 `ProductVersion` 不带 `-wpf-linux` 后缀。
- 结论：这 4 件**不是微软官方框架原件**，而是「本仓自编 WPF 的一个旧快照」（2026-11-19/20 暂存）。因此它们在许可上属 §1.5 的 `MIT` 上游派生，**不涉**「微软专有二进制再分发」问题。
- 旧记录「来源 = 客户安装目录同名件」**是错误记录**，本文件与 `SOURCES.txt` 一律改按实测事实记：`ProductVersion = 10.0.11-wpf-linux`（本仓自编 FX 派生件）。

**处置（已执行，2026-11-30）**：

1. `git rm --cached` 这 4 件 + 物理移到 `40-build/appliers/pm0138-fx/out-moved/`（保留供本地验证；`out-moved/` 不入库）。
2. **重写 `SOURCES.txt`**：删掉「来源 = 客户安装目录同名件」的错误记录，改记「本仓自编 FX 派生件快照 / `ProductVersion = 10.0.11-wpf-linux` / `FileVersion 10.0.1126.37416`」，并保留 bytes + sha256 行作为**取件后校验值**。
3. **新增 `40-build/appliers/pm0138-fx/fetch.sh`**（可执行）：`bash fetch.sh [<目标目录>]` 从候选源（`--from` 指定目录 → `${LDP_FX}` → 重建产物 `40-build/wpf-port/out` → 仓外 `out-moved/`）取件；`bash fetch.sh --check` 只校验。取件后**逐件比对 bytes + sha256**，不符即打印**期望/实际**并 `exit 1`；脚本内只用 `${HOME}` / `${LDP_FX}`，不写私有绝对路径。
4. `Pm0138Fix.csproj` / `DiffPanelFix.csproj` 的 `HintPath` 不变（仍指向该目录），「目录里必须先有件」的前提写进 `fetch.sh` 的用法段与 `SOURCES.txt` 的取件行。
5. 同步改本文件 §1.1 A2、§2 #6–#9 的「处置」列（见下）。

**已验证的读数**：`bash 40-build/appliers/pm0138-fx/fetch.sh --check` ⇒ `结果：4/4 全部命中期望 sha256（只校验，未写文件）`，rc=0。
注：部署位 `${LDP_FX}` 的现役件是 R2R 重建版，sha256 与这 4 件不同（实测只有 `System.Xaml.dll` 一件相同）——脚本对此如实打印期望/实际，属预期。


### M2（建议，待裁决）：另 2 件「注入后的框架件」

`40-build/appliers/wb-registry/WindowsBase.injected.dll`（1,109,504 B）与 `40-build/appliers/dw-fontstrip/DirectWrite.Linux.Provider.injected.dll`（103,424 B）同样是「已构建产物入库」，许可上无风险（`MIT`，自有代码/自有派生），但可复现性上属同类问题。建议与 M1 同一批次改为「build 现算 + 不入库」，或在文件旁加 `README.md` 写明构建命令与输入 sha256。

### M3（建议）：`50-verify/external/win-built/` 13 件样本

许可上无风险（自有代码、`MIT`），但仓内无 `src/`（`50-verify/external/win-built/README.md:22` 提到的 `src/` 实际一个都没有入库）。不影响本次合规，只影响「从仓重建」。建议后续补源码或移出。

---

## 4. 覆盖度与复算

| 读数 | 值 | 取法 |
|---|---:|---|
| 入库二进制总数 | **38** | 26（`.dll`）+ 0（`.so`/`.exe`）+ 12（无扩展名 ELF） |
| 其中 `.dll` | 26 | `git ls-files \| grep -Ei '\.(dll\|so\|exe)$'` |
| 其中无扩展名 ELF | 12 | `git ls-files \| xargs -I{} sh -c 'file -b "{}" \| grep -q ELF && echo "{}"'` |
| NOTICE 命中 | **38 / 38** | `node 50-verify/contract/check-third-party.mjs` |
| `00-admin/licenses/` 文件数 | 24（含 1 个索引 `README.md`） | `ls 00-admin/licenses/ \| wc -l` |
| 需移出（M1） | 4 件 / 11,520,000 B | §3 |

> ELF 口径说明：任务书给的是「11 个无扩展名 ELF」，实测为 **12**。差额 1 件是 `50-verify/tools/xtype`——任务书的 11 只数了 `40-build/` 子树（`app-s-boot` 1 件 + `wic-shim` 探针 10 件）；`xtype` 与 `xtype.c` 同在 `50-verify/tools/`，本次一并纳入（多算不算漏）。

复算命令（三条，均可直接复制运行）：

```bash
cd <仓根>
node 50-verify/contract/check-third-party.mjs          # 覆盖 + sha256 对拍；rc=0 才算齐
git ls-files | grep -Ei '\.(dll|so|exe)$' | wc -l      # 26
ls 00-admin/licenses/ | wc -l                                    # 24
```

---

## 5. 许可证文件索引

见 `00-admin/licenses/README.md`（组件 ↔ 文件 ↔ SPDX ↔ 官方 URL ↔ 核对状态）。除索引 `00-admin/licenses/README.md` 外，每个许可文件的**第一行**都是 `SPDX-License-Identifier: <id>`（23/23 实测）。

---

## 6. 无法确认清单（未实测/未核对，按影响排序）

| # | 组件 | 缺什么 | 现状处置 | 取法建议 |
|---:|---|---|---|---|
| 1 | GongSolutions.Wpf.DragDrop 3.1.1-rc.3 | **许可证全文未取到**（SPDX `BSD-3-Clause` 依上游仓声明，非包内实测） | 标「未核对」，只放指针 `.md` | `dotnet add package GongSolutions.Wpf.DragDrop --version 3.1.1-rc.3` 取包内 `LICENSE`；或从 upstream 仓 `LICENSE` 取；同时核对「rc 预发布版」是否为客户实际部署版（本机只有二进制，无 nupkg） |
| 2 | ICU 70.1 | **`Unicode-3.0` 原文未核对**：本机 Debian 版权文件把 ICU 记作 MIT 文本，不是 Unicode License v3 原文 | 标「未核对」，放指针 `.md` | 取 `https://www.unicode.org/license.txt` 或 ICU 源码 `LICENSE`（`github.com/unicode-org/icu` tag `release-70-1`）后替换 `.md` 为全文 |
| 3 | ScottPlot 5.0.55 | 版本已实测（`<HOME>/clients/cl-a/pkg/*.deps.json`），但**仓内无版本锁**（`40-build/Directory.Packages.props` 只有 SkiaSharp）⇒ 下次部署可能漂移 | 已按实测写 5.0.55 | 在 `40-build/` 增客户件依赖清单（或 `packages.lock.json`）把 ScottPlot/AvalonDock 版本钉住；部署前用 `deps.json` 复核 |
| 4 | libjpeg-turbo 2.1.2 | 本仓**无直接调用**（WIC 的 JPEG 解码是自写），只经 `libSkiaSharp.so` 内含 | 已声明并注明「间接」 | 保持现状即可；若将来引入 `dlopen("libjpeg.so")`，改成本仓直接依赖并复核 |
| 5 | 全部系统库/字体 | 版本是**本机 Ubuntu 22.04 的**，不是交付基线锁定的版本 | 已按实测写，并注明「本机实测」 | 在交付手册里加一节「运行时系统库下限」，用 `ldd`/`dpkg-query` 在目标机复核；本文件不承诺版本 |
| 6 | 客户应用（`cl-a`）与 `app-s` 自身的第三方组件全集 | 本文件只声明**本仓代码实际引用/入库**的组件；客户件内 200+ 个 DLL（含 AvalonDock 主题、ScottPlot.WPF 等）不在本仓分发范围 | 只列 4 个（B2/B3/B4 + SkiaSharp） | 若将来把客户件打包分发，需另做 `cl-a` 的完整 SBOM（`dotnet list package --include-transitive`）；本文件不覆盖 |

---

## 7. 需人工确认的法律判断点（5 条）

1. **「修改过的 MIT 上游框架件」的分发口径**：A2/A3/A4 都是「上游 `dotnet/wpf`（MIT）+ 本仓补丁」的产物。MIT 允许再分发修改版，但要求保留版权与许可声明、且不得暗示原作者背书。问题：是否接受在发布物中直接分发这 6 件（M1 移出 4 件、M2 建议移出 2 件），还是统一改成「取件 + 补丁脚本」？建议后者。
2. **LGPL-2.1 的边界**：本仓对 GStreamer/AT-SPI2 是「外部 CLI / D-Bus 对端」，对 libdbus/zlib 是「动态链接系统库」，均不随仓分发、不静态链接。按 LGPL §6，这种用法通常不触发「提供源码」义务；但 `40-build/text-stack`、`40-build/wic-dwrite` 用 `dlopen` 调用 FreeType/ICU/lcms2/libtiff——**若将来改为静态链接或打包这些库**，LGPL/FTL/GPL 分支义务立即变化。需确认：交付物是否允许出现这些库的副本。
3. **Ms-PL（AvalonDock）与商标**：Ms-PL 与 MIT/BSD-3 都不含商标许可。NOTICE 中已避免使用任何第三方产品名作为背书；需确认发布物（含截图、界面文案）里出现的第三方名称是否已获授权（尤其 `app-s`/`cl-a` 的界面截图仍在仓内，见脱敏规则 C6）。
4. **字体声明方式**：本仓不打包字体，只在文档/配置里按名请求（`Noto Sans CJK SC`/`DejaVu Sans`）。若将来发布 AppImage/deb 并把字体打进包，OFL-1.1 要求随附许可、且不得单独售卖字体——需确认打包策略。
5. **`00-admin/licenses/` 的适用范围**：本文件为「随仓分发 + 运行时依赖」两类都放了许可文件，比纯开源仓的最小要求更宽。需确认对外发布时是否整体附带 `00-admin/licenses/`（建议附带：零成本、且覆盖「用户自己装运行时」的场景）。

---

## 8. 变更记录

| 日期 | 变更 | 依据 |
|---|---|---|
| 2026-11-30 | 首版：38 件入库二进制逐件、5 类组件、24 个许可文件、4 件 M1 处置项 | 本机实测（sha256/PE 版本/deps.json/nuspec/dpkg）+ `check-third-party.mjs` rc=0 |
