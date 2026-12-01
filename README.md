# LinuxDesktopPerfect — 让 WindowsDesktop 在 Linux 上源码级完整运行

[![License: MIT](https://img.shields.io/github/license/isharrrry/linux-desktop-perfect?label=license)](LICENSE)
[![gates](https://img.shields.io/github/actions/workflow/status/isharrrry/linux-desktop-perfect/gates.yml?branch=main&label=gates)](https://github.com/isharrrry/linux-desktop-perfect/actions/workflows/gates.yml)
[![release](https://img.shields.io/github/v/release/isharrrry/linux-desktop-perfect?include_prereleases&label=release)](https://github.com/isharrrry/linux-desktop-perfect/releases)
[![platform](https://img.shields.io/badge/platform-Linux%20x64%20%2F%20X11-4c8fbf)](#)
[![.NET](https://img.shields.io/badge/.NET-10.0-512bd4)](https://dotnet.microsoft.com/)

**中文**（英文版待补）

> 这个仓不是又一个 UI 框架，也不重新发明 XAML。它把 `Microsoft.WindowsDesktop.App` 的托管层原样保留（`dotnet/wpf` 全量 + `dotnet/winforms` 兼容层），
> 把 Windows 专有的原生面（PresentationNative、wpfgfx、Win32/GDI+、DirectWrite/WIC、DWM、UIA、打印、Media、Ink、MSAA）逐个换成 Linux 实现，并用自产的 `Microsoft.WindowsDesktop.App` 框架包把这条栈接回标准 `dotnet build`。

**平台与基线**：Linux x64 / X11 首发；.NET 10 LTS（10.0.x release 分支）；上游 `dotnet/wpf` 只读快照 + 补丁式 applier；MIT。

**验收口径**：**判据先行 + 无障碍优先**。每个模块先写失败判据、跑出红读数，再写实现转绿（ADR-014）；界面成立与否先看 AT-SPI 无障碍树（角色/名称/状态/动作），像素只作第二判据（ADR-015）。
这条口径让「界面是否真的跑起来了」变成可机读、可复算的结构比对，而不是看图说话。

![7 个样本的窗口总览](50-verify/evidence/readme/contact-sheet.png)

*图：`01`–`06` 是本仓 WPF 样本、`07` 是 WinForms 样本，均在 Xvfb + openbox 下逐样本真实运行后截屏；`07` 的标题条为同色系合成，原图另存仓外。WinForms 样本仍有可见绘制缺陷（菜单行被 `确定` 按钮压住裁切、`msaa=off` 首字母缺笔），未做修饰；缺陷登记见[《已知坑与降级清单》](70-operate/已知坑清单.md)（本批 K-1519~K-1530），生成方式与复跑见[#总览图说明](50-verify/evidence/readme/README.md)。*

---

## 它解决什么问题

WPF 的托管代码是 MIT 开源的，但它的运行时有一半不在托管层：

- `PresentationNative_cor3.dll` 没有源码，PTS/LineServices、文本分析、147 个入口只在二进制里；
- `wpfgfx_cor3.dll` 有源码，但绑定 D3D/DirectWrite；
- `gdiplus.dll`、`user32.dll`、`dwrite.dll`、`WindowsCodecs.dll`、`UIAutomationCore.dll` 是 Windows OS 组件；
- `Microsoft.WindowsDesktop.App` 的 Ref/Runtime pack 只发 `win-*` RID，Linux 上 `UseWPF=true` / `UseWindowsForms=true` 直接不可用；
- `dotnet/winforms` 的托管层同样开源，但控件几乎都是 USER32/GDI 包装，`System.Drawing.Common` 在非 Windows 上默认抛 `PlatformNotSupportedException`。

结果就是：WPF 应用源码能在 Linux 上编过一部分，但「开窗、画字、输入、打印、无障碍」每一条都断在某个 Windows 原生件上。

LinuxDesktopPerfect 把这条链拆成**八个子系统**（见[《概要设计》](30-design/概要设计.md) §4），用契约（ABI、DUCE 字节流、pack 清单）把它们接起来；每条契约都能独立版本化与对拍。

### 产品定义

**一句话**：LinuxDesktopPerfect 是 **WindowsDesktop 在 Linux 上的完整替代运行时**——源码级重编即可运行；范围是 WPF 全量、WinForms 到兼容层（ADR-011），WindowsDesktop 的每一条 Windows 专有路径都有一个 Linux 落点或一条明确记录的降级。

**给谁用**：手上有一份 WindowsDesktop 应用源码（以 WPF 为主，WinForms 可用）、想在 Linux 上编译并完整运行的个人开发者与小团队；需要把这类应用迁到国产/信创 Linux 桌面，但不愿意重写 UI 的团队。

**核心闭环**：

```text
WPF 源码 → 自产 Ref pack 编译 → 自产 Runtime pack 加载
              ↑                        ↓
        PresentationBuildTasks     native 面（shim/milcore/text/wic）
              ↑                        ↓
        自产 SDK targets ←──── X11 · Skia · HarfBuzz · Fontconfig · CUPS · AT-SPI · GStreamer
```

**不做什么**：

- **不做二进制兼容**：不加载 Windows 编出来的 dll/exe，不仿真 `Microsoft.WindowsDesktop.App` 的 Windows 宿主身份（ADR-001）。
- **不重写 WinForms 控件树**：WinForms 只做兼容层——能加载、基础控件可用、MSAA 桥接到 AT-SPI；设计器、ActiveX/DCOM 明确不做（ADR-011）。
- **不仿真 Windows IME 协议**：输入法接 ibus/fcitx5（ADR-008）。
- **不做 DRM**：MsDrm/PlayReady 路径明确降级（D-001），返回错误，不静默。
- **不跟随上游 main**：pin 在 10.0.x，不追 12.0-alpha。

### 与 WPFOnLinux 的关系

本仓是 `WPFOnLinux` 的继任者，不是它的分支：

| 资产 | WPFOnLinux 现状 | 本仓处置 |
|---|---|---|
| 上游 WPF 托管源 | `src/Microsoft.DotNet.Wpf/`（4,188 个 `.cs`） | 只读快照，补丁走 applier，不在树上手改 |
| C 的 Win32/PresentationNative shim | `src/WpfGfx.Linux.Native/`（25,734 行，56 个文件） | 迁入 `40-build/native-shim/`，ABI 契约独立版本化 |
| MIL 渲染后端 | `src/WpfGfx.Linux/`（**当前 git 0 tracked，只有 bin**） | 迁入前必须先找回源码（DQ-002） |
| 构建编排与验收 | `src/Linux/build/`（2,522 个 tracked 文件） | 迁入 `40-build/`，保留可复算判据 |
| 托管侧替代 | `PtsCache.Linux.cs`、FontLayoutStripping、PBT.Linux | 留 `40-build/wpf-port/`，不进原生仓 |

---

## 仓库结构

```text
00-admin/        项目章程、决策记录、命名与编号纪律；licenses/ 第三方许可全文与 NOTICE
10-input/        原始需求输入（聊天记录、参考资料、上游快照清单）
20-spec/         需求与验收判据（REQ/ACC/NF/XIF/DQ 的唯一事实源）
30-design/       概要设计（ADR/MOD/SYS/R）与设计文档包（SM/IF/TBL/SAFE/SCR/GAP/TG）+ checks + model
40-build/        实现：wpf-port / native-shim / milcore / text / wic / pack / winforms
50-verify/       测试用例、执行记录、对照基准
60-deliver/      打包、安装、部署、回滚；make-deb.sh 出包脚本，dist/ 为不入库的产物
70-operate/      已知坑、故障模板、诊断开关
80-derived/      SBOM、派生制品；可行性/评估/挑战类报告
30-design/ontology/            运行时本体（24 类/26 关系/40 规则/11 动作/18 术语）+ 校验器 + 交互模型页
90-archive/      旧版本与归档
```

**纪律**：`20-spec` 管「要什么」，`30-design` 管「怎么建」，`40-build` 管「建出来」，`50-verify` 管「凭什么说建成了」。四边冲突时按 `30-design/设计文档包/01` §2 的权威顺序裁决。

---

## 当前状态

| 项 | 状态 |
|---|---|
| 需求文档 | V0.1 草案（[《需求与验收判据文档》](20-spec/需求与验收判据文档.md)） |
| 概要设计 | V0.1 草案（[《概要设计》](30-design/概要设计.md)），**待签署** |
| 设计文档包 | V0.1 草案（[《00-文档包总览与评审检查单》](30-design/设计文档包/00-文档包总览与评审检查单.md)：00–08 + 界面 + 界面图 + checks + model），**待签署** |
| 文档门禁 | 5 条检查器（链接/文档包/编号/覆盖/自检）全 `rc=0` |
| 本体 | V0.1：[《本体说明》](30-design/ontology/本体说明.md)，24 类/26 关系/40 规则/11 动作/18 术语；校验器与模型页就绪 |
| 开工前置 | **5/6 满足**（[《09-开工前置与切片计划》](30-design/设计文档包/09-开工前置与切片计划.md) §2.4：B1~B5、B7~B10 已关闭，B6 六件桩件完成三件） |
| 实现骨架 | 上游快照 + 自产 shim/pack/targets 已起；逐项清点见 [S0 阶段记录](30-design/阶段记录/S0-阶段记录.md) |
| S1 进度 | 编译·派生·首帧·无障碍·WIC 五链打通；49 项逐条读数与 9 组主题见 [S1 阶段记录](30-design/阶段记录/S1-阶段记录.md) |
| 代码 | 已起：本仓实现见 `40-build/`（native-shim / milcore / wpf-port / wic-dwrite / text-stack / media-bridge），构建与安装见 [怎么跑](#怎么跑) |

---

## 阶段与当前进度

阶段体系是 **S0–S7**，与里程碑 M0–M7 一一对应（定义见[《09-开工前置与切片计划》](30-design/设计文档包/09-开工前置与切片计划.md) §6）。每片规则相同：**先写红读数 → 再做实现 → 转绿 → 回归**（ADR-014）。
下表状态按「仓内有没有该片的出口读数 + 有没有登记未清缺口」粗判；**阶段正式关闭仍要按该节流程签署，本表不代替签署**。

| 阶段 | 目标（09 §6 摘） | 状态 | 证据入口 |
|---|---|---|---|
| S0 冻结与骨架 | 快照冻结、applier 能空跑、契约文件初版 | 已完成 | [S0 阶段记录](30-design/阶段记录/S0-阶段记录.md) |
| S1 首帧最小路径 | 能编、能开窗、首帧非空、树快照可导出 | 已完成 | [S1 阶段记录](30-design/阶段记录/S1-阶段记录.md) |
| S2 文本与输入 | 字体回退、shaping、行布局、CFF、IME 四路径 | **已完成** | [#text 判据](50-verify/text/)、ACC-013~017 全 PASS（2026-11-30 重跑） |
| S3 图像/主题/控件 | WIC 五格式、ICC、六主题、Ribbon、DPI 三档 | **已完成** | [#image 判据](50-verify/image/)、ACC-018~021 与 ACC-011 全 PASS（2026-11-30 重跑） |
| S4 打印/媒体/Ink | XPS→CUPS、GStreamer 播放、笔迹采集 | **可关闭（留 1 项观察）** | ACC-022 **PASS**、ACC-023 **PASS**（2026-12-01 重跑）、ACC-024/025 PASS；**ACC-024 仅覆盖样本自写 XPS，CUPS 出纸未覆盖**（D-012） |
| S5 无障碍全量与合成 | 8 类控件角色/名称/动作/事件全通；DWM 降级路径 | **可关闭** | [#a11y 判据](50-verify/a11y/)、ACC-026 PASS（含 DWM 合成两级对照）；**ACC-027 七屏 7/7 PASS**（2026-12-01 重跑，结构差异 0、几何已检 85 节点、frame 锚点 7/7）；AT-SPI 独立客户端 6 控件 PASS |
| S6 pack 与兼容层 | pack 安装即用；WinForms 六控件与缺失控件不崩 | **已完成** | [#winforms 判据](50-verify/winforms/)、ACC-028 与 ACC-001~005 回归全 PASS（2026-11-30 重跑） |
| S7 全量验收 | 30 条 ACC 全绿或降级登记；性能与长跑 | **进行中（仅卡 TG-015 性能）** | 31 条最新读数 **31/31 PASS**（其中 11 条按现役件于 2026-12-01 重跑，20 条为 11-30 读数）；TG-015：memory **PASS 241.11 MB**、fps **FAIL**（点击 2.3 fps，pipeline 65.99）、startup **FAIL**（中位 2268.5 ms，p95 2369）、soak **DEGRADED**（5 min < 8 h，RSS 增长 0） |

**注（2026-11-30 重跑后的判定口径）**：

- 判据来源：`50-verify/读数/ACC-*/` 各目录**最新落盘读数**；2026-12-01 按现役件（shim `4dd1ad14`、SDC `3e116af0`、LdpA11y `81a4e1bf`、AT-SPI 钩子 `bd4d7b83`）重跑了 ACC-001/002/008/009/010/021/022/023/027/028/030 与 TG-015 四项，其余条目为 2026-11-30 读数（未重跑，不假称已复核）。汇总见 [阶段关闭登记](50-verify/阶段关闭/S2-S7-关闭登记.md)。
- **S2/S3/S6 判「已完成」**：其出口 ACC 全部 PASS（S2: 013~017；S3: 018~021+011；S6: 028+001~005）。
- **S4 判「进行中」**：`ACC-023` FAIL（根因已定位 —— `InkCanvas._OnQueryCursor → BitmapVisualManager.Render → QueryInterface(IID_IMILRenderTargetBitmap)`，本仓 `MILQueryInterface` 只放行 `IID_IUnknown`）；`ACC-022` DEGRADED（实现可用，判据观测被 Ink 崩溃短路）。
- **S5 判「可关闭」**：`ACC-027` 七屏 2026-12-01 重跑全 PASS（结构差异 0；SCR-02/04/05/07 的期望表按真树订正，见 K-1519），另有真树几何自洽三条 + `frame↔xwininfo` 外部锚点、AT-SPI 独立客户端过检（6 控件、角色与 TBL-012 一致）。
- **S7 判「进行中」，但原因只剩性能**：31 条 ACC 最新读数已 **31/31 PASS**（ACC-008 于 2026-12-01 按现役件重跑：14 屏全量、WinFormsBasics 0%、其余 0.023%~0.52%）；`TG-015` 四入口按现役件重跑：memory **PASS**（241.11 MB ≤ 300）、fps **FAIL**（判定驱动 click 2.3 fps < 60；pipeline 65.99 只作补充）、startup **FAIL**（中位 2268.5 ms > 2000，p95 2369；`DOTNET_ReadyToRun=1` 可降到 ~1292 ms，但会让部分样本抛 `BadImageFormatException`，受 D-005 限制不可用）、soak **DEGRADED**（5 min < 8 h，RSS 增长 0）。**即：功能判据全绿，卡的是帧率与冷启动两项性能指标**。
- 本表是**判据汇总，不是签署**；阶段正式关闭仍需按 [《09-开工前置与切片计划》](30-design/设计文档包/09-开工前置与切片计划.md) §6 的流程签署。

---

## 用两个真实桌面应用验证

框架之外，本仓用**两个真实桌面应用**做验收：一个成熟案例（app-s），一个工业软件案例（cl-a）。结论都取**进程外读数**，不靠看截图
（界面截图与含第三方 UI 的截屏已移出本仓，见 [#证据说明](50-verify/evidence/README.md)）。
**两个应用都不随仓分发**：仓里只有适配层与判据，安装目录由使用者自备。

### app-s（成熟案例）

Windows 上编译好的 WPF 桌面应用（整包安装形态），在本运行时下达到**可日常使用**：git 客户端能力面 11 类（四类操作、远程三操作、储藏、合并冲突、revert、reset 三模式、多仓库、子模块、工作树、标签）全部实测可用。

| 读数 | 值 |
|---|---|
| 打开到 History 就绪（合计） | **6.8~7.8 s**，100 / 300 / 1000 / 3000 提交**一致** |
| 提交 / 切分支 / 差异 | **22 / 12 / 4 ms** |
| 缺陷册累计条数（唯一 K 号） | **1474**（本次实测；以命令为准） |

```bash
# 缺陷册累计条数：唯一 K 号
grep -oE '\bK-[0-9]{3,4}\b' 70-operate/已知坑清单.md | sort -u | wc -l
```

证据入口：[《本轮工作总结》](70-operate/本轮工作总结.md) §二能力面 / §三性能基线、[#app-s 证据目录](50-verify/evidence/app-s/)。

### cl-a（工业软件案例）

另一类应用：**多面板 / 图表 / 文档视图**的工业软件（AvalonDock 六窗格 + SkiaSharp/ScottPlot 绘图控件 + 流文档）。本轮做的是**平台适配与缺陷修复**，每项都有修前 / 修后读数：

| 项 | 修前 | 修后 |
|---|---|---|
| 主线程 CPU（文档打开静置 30 s，`top -H`，n=33） | 99.0% | 2.0–3.0% |
| 点击首像素（属性页/页签） | 1341 ms | 池化中位 105.11 ms |
| WIC `[EXC14]`（打开文档后 31 s） | 375 / 382 次 | 0 次 |
| 第二次 SKElement 渲染 | 整窗冻结（5 击 + liveness 全 `NOCHANGE`） | 不冻结（`[0x3c]` 3/3 `set=True`） |
| 文档区像素（SKElement 绘图区） | 0 / 395,200 | 393,414 / 395,200 |
| 图标（「其他」页 7 槽） | 0/0/0/0/0/0/0 | 182/147/201/284/302/243/308（合计 1,667） |
| 页签带 / 边角格纹 `#8E96A5` | 17,447（29.08%） | 0 |
| 「添加目标机」对话框 | `IpAddressControl..ctor()` 抛 `PlatformNotSupportedException`，建不出 | 600×400 `IsViewable`、a11y 具名控件 ≥15、下拉 6 项 |
| 文本框选择 | 点击 `offset=0`、`caret=1990`；双击抛 `Win32Exception(50)` | `offset=221`、`SelectionLength=6`、单击 0.13–0.18 s |

证据入口：[cl-a 平台修复设计记录](30-design/cl-a-platform-fixes-20261130.md)、[cl-a 性能读数（perf-17）](50-verify/perf/cl-a-perf-20261130.md)、[《已知坑与降级清单》](70-operate/已知坑清单.md) §4「cl-a 平台修复新增（2026-11-26～2026-11-30）」。
残留两条（如实）：**L-22**（41 条非致命 `[HR-DIAG] hr=0x80004001`）与 **L-23**（`SelectedText` 无法直读），见[已知限制汇总](70-operate/已知限制汇总.md)。

### 复现入口：一条命令 + 自备变量

两个启动器都**只给形态、不给默认路径**：安装目录与可执行文件名必须由使用者提供，仓内不写实名。

```bash
# app-s：APP_S_ROOT 指安装目录，APP_EXE 指可执行文件名
APP_S_ROOT=<你的 app-s 安装目录> APP_EXE=<主程序文件名> \
  bash 70-operate/启动器/app-s --profile default

# cl-a：CL_A_ROOT 指安装目录，CL_A_MAIN 指主程序集文件名
CL_A_ROOT=<你的 cl-a 安装目录> CL_A_MAIN=<主程序集>.dll \
  bash 70-operate/启动器/cl-a --profile default
```

- `APP_S_TITLE_RE` 供 `stop-app-s` / `resize-app-s` 定位窗口；`--geometry WxH` 改窗、`--no-kill` 保留上次进程、`--list-profiles` 列配置。
- 两个 profile 的 AT-SPI 方向**相反**，不能互相复用：app-s 必须 `WPF_LINUX_ATSPI=0`（否则 UI 线程卡在 AT-SPI 初始化、窗口不出现，K-1379）；cl-a 必须 `=1`（否则控件树为空，结构判据读不到东西）。
- 逐步说明：app-s 见[使用手册](60-deliver/使用手册.md) §4.4；cl-a 见[cl-a 复现说明](60-deliver/cl-a-复现说明.md)（含 `--profile rdp` 远程形态与试用对话框的固定交互）。

---

## 怎么跑

**依赖**（版本唯一事实源见[版本登记](00-admin/版本登记.md)）：Ubuntu 22.04.5 / glibc 2.35 / gcc 11.4.0；
.NET SDK **10.0.401** + `Microsoft.WindowsDesktop.App(.Ref)` **10.0.11**；
X11（libx11 1.7.5）、AT-SPI 2.44、dbus 1.12、GStreamer 1.20、ICU 70、HarfBuzz 2.7.4、FreeType 2.11.1、
fontconfig 2.13、lcms2 2.12、libtiff 4.3、libjpeg-turbo 2.1.2、CUPS 2.4；node 24 / python3 3.10 / Xvfb / xdotool / ImageMagick。
逐条实测比对：`node 50-verify/versions/check-versions.mjs`（任一 FAIL ⇒ `rc=1`）。

**取件**：上游 `dotnet/wpf` 快照**不入版本控制**，按 [#SNAPSHOT.json](40-build/upstream/wpf/SNAPSHOT.json) 里的 `extract_command` 或 `fallback_source` 取（本机 GitHub 直连不可用，走镜像）；托管依赖走 NuGet，钉在 `40-build/Directory.Packages.props`。
**没有**统一的 `40-build/appliers/*/fetch.sh`：目前只有[#pm0138-fx 的 fetch.sh](40-build/appliers/pm0138-fx/fetch.sh) 一件，其余靠上面的快照命令与 NuGet 还原。

**构建**：`bash 40-build/rebuild-all.sh` —— 它是**7 步串行**（派生树 → 原生件 → 移植链 → 打包 → 安装 → 渲染桥 → shim 部署），
顺序不可换，前置检查不满足直接 `rc=1`，**不是「一键即可」**；每步日志落 `LDP_LOGDIR`，`--check` 只做前置检查、`--dry-run` 只打印命令。
如果你的 checkout 里没有这个脚本，或想逐步做：手工 7 步见[使用手册](60-deliver/使用手册.md) §3。

**启动**：一条命令，变量自备（见上一章）：
`APP_S_ROOT=<目录> APP_EXE=<可执行文件名> bash 70-operate/启动器/app-s --profile default`

**已知限制**（[已知限制汇总](70-operate/已知限制汇总.md)），点名三条：

- **L-22**：cl-a 每次启动 / 打开文档有 41 条 `[HR-DIAG] hr=0x80004001`（`BitmapSource.get_DUCECompatiblePtr` 链），非致命残留；功能读数正常，不作「已修复」。
- **L-23**：cl-a 的 `SelectedText` 无法直读（AT-SPI `queryText` 的 caret=0/nsel=0、剪贴板无桥），验收以高亮像素 + 键入替换替代。
- **严格 CPU 判据未过**：cl-a 终态 11 项复核里唯一不过的是「交互与 CPU」严格判据
  （5 击 134.68/119.97/207.01/83.00 ms + 第 5 击 `NOCHANGE`；静置中位 4.0%/51.5%）。
  该读数被 `LDP_A11Y_REPEAT=1` 的 1 Hz 全量枚举污染；同栈洁净运行（perf-17）为 2.0–3.0% / 105.11 ms。如实披露，不当作通过。

---

## 维护约束（人 + Agent）

改任何文档前先读 [AGENTS.md](AGENTS.md)（Agent 硬约束）与 [CONTRIBUTING.md](CONTRIBUTING.md)（简版）；名称以 [《术语表》](00-admin/术语表.md) 为准，引用规则以 [《引用与名称规范》](00-admin/引用与名称规范.md) 为准。改完必须跑：

```bash
# 文档门禁
node 30-design/checks/check-links.mjs
node 30-design/checks/check-package.mjs
node 30-design/checks/check-design-ids.mjs
node 30-design/checks/check-coverage.mjs
node 30-design/checks/selftest.mjs        # 改规则/改检查器后必跑

# 生成物与本体
node 30-design/设计文档包/界面图/build-wireframe.mjs --check
python3 30-design/ontology/本体校验.py
node 30-design/ontology/渲染校验.mjs
```

五条文档门禁 + 三条生成物/本体校验全 `rc=0` 才算完成；先修文档，不许放宽脚本。

## 许可

- 本仓新增内容：MIT（见 `LICENSE`）。
- 上游 `dotnet/wpf` / `dotnet/windowsdesktop` / `dotnet/sdk` / `dotnet/runtime`：MIT，保留原始版权头。
- 字体：SIL OFL 1.1；GStreamer：LGPL-2.1；HarfBuzz：MIT；FreeType：FTL/GPLv2 双许可。
