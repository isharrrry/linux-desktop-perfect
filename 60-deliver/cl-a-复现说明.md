# cl-a 复现说明

> 状态：新建（2026-11-30）。本文只写 `cl-a` 这一代号；**真实产品名、程序名、可执行文件名一律不出现**。
> 配套：启动器《70-operate/启动器/cl-a》、配置《70-operate/启动器/profiles/cl-a-default.conf》《cl-a-rdp.conf》、
> 证据索引：[cl-a 证据索引](../50-verify/evidence/cl-a/README.md)。

## 1. 适用范围与代号声明

本文适用于在 Linux 上启动并复核 `cl-a`（一套 Windows/.NET WPF 客户软件在本仓平台件上的运行实例）。
全仓文档统一用代号 **`cl-a`** 指代该客户软件；本文不写：

- 真实产品名 / 厂商名；
- 真实可执行文件名与主程序集文件名（统一用 `<主程序集>.dll` 占位，由 `CL_A_MAIN` 变量指入）；
- 内网地址（示例一律用 `192.0.2.10` 这类文档保留地址）。

复现的边界：本文覆盖“拿到本仓 + 客户安装目录后，把 `cl-a` 跑起来并读到判据”的最小链路；
不覆盖客户业务功能本身，也不改变客户安装目录里的任何文件（只读启动，工作空间数据写在应用数据目录）。

## 2. 依赖表

“本机实测版本”来自部署位 `~/.local/share/ldp/dotnet`、客户安装目录的 `*.deps.json` 与系统包（`dpkg -l`）。
取不到的写 `待实测` 并给出取法。

| 依赖 | 版本要求 | 缺了会怎样 | 本机实测版本 |
|---|---|---|---|
| .NET SDK | `10.0.401`（`40-build/global.json` 锁定，`rollForward=latestFeature`） | 构建平台件/派生件失败；只运行客户件时不是必需 | **未安装 SDK**（部署位只有运行时布局，`dotnet --list-sdks` 为空）；运行时 host `10.0.12` |
| Microsoft.WindowsDesktop.App pack | `10.0.11` | WPF 框架件（PresentationCore/PresentationFramework/wpfgfx 等）缺失，`dotnet` 直接报框架不匹配，起不来 | `10.0.11`（`shared/Microsoft.WindowsDesktop.App/10.0.11/`） |
| .NET 运行时（Microsoft.NETCore.App） | 与客户件 `runtimeconfig.json` 匹配的 10.x | 运行时缺失或版本不符，`dotnet <主程序集>.dll` 起不来 | `10.0.12`（另装 6.0.36 / 9.0.4 备用） |
| SkiaSharp | `2.88.9` | `ScottPlot` 的曲线/绘图控件初始化失败或渲染异常 | `2.88.9`（`SkiaSharp.dll` 字符串 `2.88.9.0`；`*.deps.json` 同名） |
| AvalonDock | `Dirkster.AvalonDock 4.72.1`（`*.deps.json`）；客户目录另带 `Xceed.Wpf.AvalonDock.NET5 16.0.0.0` | 停靠布局/文档页签/工具窗格建不出来，主窗只剩空壳 | `4.72.1`（`AvalonDock.dll` 字符串）；`Xceed...NET5.dll` 实测 `16.0.0.0`（未被 deps 引用） |
| ScottPlot | `5.0.55`（`ScottPlot` / `ScottPlot.WPF`） | 信号预览/曲线控件缺失，相关文档页打不开或空白 | `5.0.55`（`*.deps.json`） |
| X11 / Xlib | X 协议 11；`libX11 1.7.5` | 无 `DISPLAY` 或连不上 X server：进程起来但没有窗口 | `libx11-6 2:1.7.5-1ubuntu0.3`；`xdpyinfo` 报协议 `11.0`（`3072x1920`） |
| AT-SPI2 + dbus | `at-spi2-core ≥ 2.44` + dbus 用户会话 | 控件树为空：结构判据（控件数、名称、角色）读不到；不影响像素渲染 | `at-spi2-core 2.44.0-3`、`libatspi2.0-0 2.44.0-3`、`dbus 1.12.20-2ubuntu4.1` |
| HarfBuzz / FreeType / ICU / fontconfig | `libharfbuzz 2.7.4`、`libfreetype 2.11.1`、ICU 70.1、fontconfig 2.13.1 | 文字测量/回退异常：方块字、缺字、排版错位 | `libharfbuzz0b 2.7.4`、`libfreetype6 2.11.1`、`libicu70 70.1`、`fontconfig 2.13.1` |
| 字体 `Noto Sans CJK SC` | 任意可用版本（`.ttc` 或 `.otf` 均可） | 中文回退失败：界面中文显示为方块或缺字 | 已安装（`fc-list` 命中 7 条，`NotoSansCJK-Regular.ttc` 等） |

补充说明：

- 客户安装目录自带 `libSkiaSharp.so` 的**平台件在部署位** `shared/Microsoft.WindowsDesktop.App/10.0.11/libSkiaSharp.so`；
  客户目录的 `runtimes/` 只有 `win-*` 原生件（Windows 发布产物，Linux 上不用）。
- AT-SPI 总线由桌面会话的 `at-spi-bus-launcher` 提供；无桌面会话时需自行起 dbus 会话总线（见 §4 的 `AT_SPI_BUS_ADDRESS`）。

## 3. 启动

### 3.1 一键方式（推荐）

```bash
CL_A_ROOT=<cl-a 安装目录> \
CL_A_MAIN=<主程序集>.dll \
bash 70-operate/启动器/cl-a --profile default
```

- `CL_A_ROOT` 指向**安装目录**（目录里同时有主程序集和它的依赖件）；刻意不给默认值。
- `CL_A_MAIN` 是**主程序集文件名**，相对 `CL_A_ROOT`。把变量指到你自己的主程序集即可 —— 仓内不写实名。
- `--profile default` 是本机桌面形态；远程会话用 `--profile rdp`（见 §7 的试用对话框说明）。
- 追加 `--log <路径>` 可把 stdout/stderr 收进文件；`--list-profiles` 列出可用配置。

> **安装目录零改动的做法**：应用会往自己的安装目录写运行日志（如 `logs/<日期>.log`）并 touch 配置文件。
> 需要保持安装目录只读/零改动时，先把整个安装目录复制到临时目录（私有副本），再把 `CL_A_ROOT`
> 指向副本启动。性能/验收轮次都是这么做的。

### 3.2 等价的裸命令（启动器内部就是这一条）

先 `cd` 到安装目录，再用 `env -i` 起干净环境：

```bash
FX="$HOME/.local/share/ldp/dotnet/shared/Microsoft.WindowsDesktop.App/10.0.11"
cd "<cl-a 安装目录>" || exit 3
env -i \
  HOME="$HOME" \
  LANG=zh_CN.UTF-8 LANGUAGE=zh_CN:zh \
  DISPLAY=:10 \
  PATH=/usr/local/bin:/usr/bin:/bin \
  DOTNET_ROOT="$HOME/.local/share/ldp/dotnet" \
  DOTNET_ReadyToRun=0 \
  WPF_LINUX_ATSPI=1 \
  WPF_LINUX_WIN32_SHIM="$FX/libwpfwin32.so" \
  LD_LIBRARY_PATH="$FX/native:$FX:" \
  XDG_RUNTIME_DIR="/run/user/$(id -u)" \
  AT_SPI_BUS_ADDRESS="unix:path=/run/user/$(id -u)/at-spi/bus" \
  "$HOME/.local/share/ldp/dotnet/dotnet" "<主程序集>.dll"
```

### 3.3 启动后的固定交互

> **R2R 口径（2026-12-01，D-005）**：上面这条必须是 `DOTNET_ReadyToRun=0`。早期版本这里是 `1`
> （「全链路 R2R」：29 件 Windows R2R 剥成纯 IL + 3 件自建 Linux R2R），但上游 pack 的 R2R 件在本机
> 加载会抛 `BadImageFormatException`（`0x8007000B`），`WpfMediaInk` 样本必现 ⇒ 判据侧
> （`50-verify/lib/app-session.mjs`）与产线 `env.sh` 统一取 `0`，本复现说明随之改正；要做 R2R 实验时
> 用 `LDP_READY_TO_RUN=1` 显式覆盖。

1. **试用对话框**：每次启动先弹一个约 `662x292` 的小对话框（试用期提示 + 6 个按钮）。
   必须点一次 **「继续试用」**（首个按钮）才会进主窗口；未点之前主窗口不出现。
   分辨率/缩放下对话框位置会变，按窗口标题找到它再点，不要记死坐标。
2. **选择启动工作空间**：若弹出「选择启动工作空间」，点「加载默认空间」，或双击列表里的最近工作空间条目。
3. **打开文档**：新建工程**不会**自动开文档（文档区保持主题网格）；双击工程树里的文档项才打开。
   信号预览类文档会创建 Skia 绘图控件（SKElement），这是判据 `[0x3c]` 的来源。

## 4. 环境变量逐条表

| 名 | 值（实测） | 作用 | 少了会怎样 |
|---|---|---|---|
| `HOME` | 调用方的 `$HOME` | 应用数据目录（工作空间 `default.simWorkSpace`、日志、最近列表）靠它定位 | `env -i` 下缺失时应用找不到/建不出工作空间；主窗起不来或每次都要选工作空间 |
| `DISPLAY` | `:10`（default）/ 调用方环境（rdp） | 指定 X server | 无窗口（进程在但连不上 X） |
| `DOTNET_ROOT` | `~/.local/share/ldp/dotnet` | `dotnet` host 与共享框架根的定位 | 用错运行时：框架不匹配直接退出 |
| `DOTNET_ReadyToRun` | `0`（D-005） | **关掉** R2R：`=1` 时上游 pack 的 R2R 件在本机会抛 `BadImageFormatException`（`0x8007000B`，`WpfMediaInk` 必现），故与产线 `env.sh` 同口径取 `0` | 维持 `=1` 会在初始化期抛 `TypeInitializationException`；`=0` 代价是启动/首帧变慢（仍可运行） |
| `WPF_LINUX_ATSPI` | **`1`**（cl-a 必需，与 app-s 相反） | 开 AT-SPI 桥，导出 172 控件树 | 控件树为空，结构判据读不到（像素渲染不受影响） |
| `AT_SPI_BUS_ADDRESS` | `unix:path=/run/user/1000/at-spi/bus`（uid=1000 时） | AT-SPI 总线地址 | a11y 注册失败/控件树为空 |
| `XDG_RUNTIME_DIR` | `/run/user/1000`（实测；按 `$(id -u)` 推） | 会话运行目录，AT-SPI 总线 socket 所在 | `AT_SPI_BUS_ADDRESS` 推不出来；a11y 不可用 |
| `LANG` | `zh_CN.UTF-8` | .NET 区域设置、中文界面资源 | 界面英文/乱码；日期与数字格式变化 |
| `LANGUAGE` | `zh_CN:zh` | 消息语言优先级 | 回退到英文消息 |
| `PATH` | `/usr/local/bin:/usr/bin:/bin`（精简） | 子进程（git/探测等）解析 | 继承调用方 `PATH` 时 `~/bin` 等垫片抢先命中，子进程开销与行为不可控 |
| `LD_LIBRARY_PATH` | `$FX/native:$FX:`（**清空旧值**） | 平台原生件（shim/WIC）查找 | 保留系统库会覆盖 shim（中文丢失、渲染异常） |
| `WPF_LINUX_WIN32_SHIM` | `$FX/libwpfwin32.so`（`auto` 时解析到此处） | Win32 兼容 shim 的显式路径 | 走候选路径搜索；找不到时 0x3b/0x3c 绑定失败（有兜底日志） |
| `WPF_LINUX_UI_FONT` | `Noto Sans CJK SC` | UI 默认字族 | 字体回退到系统默认，字形/宽度可能不同 |
| `DOTNET_STARTUP_HOOKS` | 缺省**不设**；需要结构判据时设 `A11yHook.dll[:VisualDumpHook.dll]` | a11y/视觉树诊断钩子（可选） | 不开也能出像素与 AT-SPI 基础框架，但控件级判据需要钩子 |
| `LDP_A11Y_REPEAT` | 缺省不设；`1` 时每 400 ms 全量枚举 | 控件树周期重写，便于随时读取 | 不开则树只在特定时机写；注意 `1` 会抬高 CPU，**不要用它做性能读数** |

## 5. 工作空间准备

`cl-a` 的工作空间由应用数据目录里的 `default.simWorkSpace` 描述。

### 5.1 位置

- 工作空间根目录 = 应用数据目录下的 `Default/`；本机实测在 `~/文档/<产品名>/Default/`（按 §1 代号约定不写实名）。
- 定位方法：`find ~ -name default.simWorkSpace 2>/dev/null`；或看最近工作空间列表文件里的 `RecentWorkspace Path`。
- 工程数据都在工作空间里，**不要写客户安装目录**。

### 5.2 放 `.simProject`

在 `<工作空间>/Projects/` 下建一个与工程同名的目录，把工程文件放成：

```text
<工作空间>/Projects/<名>/<名>.simProject
```

工程引用到的子目录（如 `SignalDeptDir/`、`SysMapDir/`、`仿真配置/`、`监视面板/`）与 `.simProject` 同级。

### 5.3 在 `default.simWorkSpace` 里登记

`default.simWorkSpace` 是 XML，工程条目写在 `<Projects>` 下，`CurrentProject` 指向要默认打开的工程名：

```xml
<?xml version="1.0" encoding="utf-8"?>
<WorkSpace Version="1.2503">
  <Targets>
    <TargetInfo Name="target-1" TargetIP="192.0.2.10" TargetType="Linux.MIC3328.i7-3555LE" />
  </Targets>
  <Projects CurrentProject="<名>">
    <Project Path="<名>/<名>.simProject" />
  </Projects>
  <Reports />
</WorkSpace>
```

要点：

1. `Path` 是**相对 `Projects/` 的路径**，写成 `<名>/<名>.simProject`，不要写绝对路径。
2. 多个工程就多加几行 `<Project Path="..."/>`；`CurrentProject` 只写工程名（不带路径、不带后缀）。
3. 文件用 UTF-8 保存；XML 头可带 BOM（客户件自身就是带 BOM 的 UTF-8）。
4. 启动后若弹出「选择启动工作空间」，选最近工作空间条目或「加载默认空间」即读取这一份。

## 6. 判据入口与期望读数

以下读数的**基准件集**是 `50-verify/perf/cl-a-perf-20261130.md`（perf-17）与总验收记录所用的
**perf-17 件集**：`PresentationCore.dll 511e4afa`、`wpfgfx_cor3.so=dll 9ab70961`、`libwpfwin32.so de7b54e5`、
`libwpfwic.so fbd8b9bd`。
**重要**：2026-11-30 之后部署位已更新为 plot-1 / OLE-1 之后的件集（`PresentationCore.dll a0529f7c`、
`wpfgfx_cor3.so=dll 5a38fbbc`、`libwpfwin32.so c848b15f`）。本次在该新件集上**未观察到** `[0x3c]` NOTE
（实测 0 次，见 §6.2）；复核 #1 时先确认件集，并按 perf-17 的“属性页”点击序列复跑。

| # | 判据 | 期望读数 | 入口 | 来源 |
|---|---|---|---|---|
| 1 | CopyForward 桥接 | 日志出现 `[0x3c] CopyForward n=1 state=OK dirtyCount=3 event=0x7e000000 set=True shim=已接上 …（CloseHandle=有） signals=1` | 打开带 Skia 绘图的文档后看 stdout；需 `WPF_LINUX_MIL_TRACE=1` | `cl-a-perf17-20261130/logs/run-P17S.log:4666`（件集 511e4afa/9ab70961/de7b54e5） |
| 2 | WIC `[EXC14]` | `0` 次/31 s（诊断件才有探针；生产件无探针只能给字面 0） | 文档打开后静置 31 s，`grep -c '\[EXC14\]'` | `cl-a-perf17-20261130` §2.3（诊断 PC `d9ae5a69`，31 s=0；旧 WIC 正对照 375/382） |
| 3 | 主线程 CPU 中位 | `≤3%`（A-B-B-A 四臂：2.9 / 3.0 / 2.0 / 3.0%，n=33） | `top -H -b -d 1 -n 33 -p <pid>`，取 `TID==PID` 行的中位 | `cl-a-perf17-20261130` §1；口径原文见 §1 表下注 |
| 4 | 点击首像素 | 中位 **~105 ms**（B 臂 9 个有效读数池化 105.11 ms；单点 141.12 / 152.55 ms） | 点击文档页签/属性页，首像素出现时刻 | `cl-a-perf17-20261130` §1 披露段与池化值 |
| 5 | splash 网格 | `0/19,656`（312×63 判据矩形 9 帧全为非纯白 0） | splash 相位截图，矩形 (540,208)-(852,271) | `cl-a-perf17-20261130` §2.1；`cl-a-final1-20261130` §2.1（7 帧 0/19,656） |
| 6 | 控件树 | `172` 控件（`LDP_A11Y_REPEAT=1` 诊断轮；无 REPEAT 时按需触发） | a11y 钩子 + `LDP_A11Y_DUMP`，数控件节点 | `cl-a-final1-20261130` §2.10 与 perf-17 诊断轮（172–192） |

### 6.1 本次实测对应（2026-11-30，任务 `tk_01M8P00PKF1K14JXXWG1C47ZCN`）

件集为当前部署位 `a0529f7c / 5a38fbbc / c848b15f / fbd8b9bd`，`DISPLAY=:10`（xrdp Xorg 3072×1920），
启动器 `--profile default` + `WPF_LINUX_MIL_TRACE=1`，窗口 1584×960（`0x3400030`）。

| # | 本次实测 | 对应关系 |
|---|---|---|
| 1 | `[0x3c]` **0 次**（打开信号预览文档、Skia 绘图区已出图，但日志无该 NOTE） | 与 #1 的期望**不匹配**；期望值属于 perf-17 件集，见 §6.2 |
| 2 | `[EXC14]` **0 次**（生产件无探针，字面 0） | 与 #2 字面一致；真实探针读数见来源 |
| 3 | 主窗（ICD 文档页）静置 `top -H` **中位 0.0%**（n=33，max 1.0%）；故障注入信号集（Skia 绘图页）开启时主线程 ~98%（见 §6.2 披露） | 与 #3 的期望在主窗静置态一致；绘图页不一致，单独披露 |
| 4 | 未复测（本任务只做启动链路；点击时延属 perf 矩阵） | 期望值引 perf-17 来源 |
| 5 | 未复测（本任务未截 splash 相位） | 期望值引 perf-17 / final1 来源 |
| 6 | 未复测（本任务 a11y 钩子缺省关） | 期望值引 final1 来源 |

### 6.2 披露：当前件集上的两处差异

1. **`[0x3c]` NOTE 未复现**：本次打开信号预览文档、Skia 绘图区已出图，但 `grep -c '\[0x3c\]'` 为 **0**。
   perf-17 的 NOTE 出现在「属性页」反复点击（`其他→属性→其他`）轮次，而本次没有打通该属性页切换（右栏只有
   「属性/备注」，点「其他」未切换到绘图属性页）。因此无法判定是“新件集不再打 NOTE”还是“本次触发步骤不到位”：
   两种件集的 `PresentationCore.dll` 都带 `CopyForwardBridge`、`wpfgfx_cor3.so` 都带 `MilCopyForwardBridge`，
   仅凭字符串**不能**区分。复核 #1 请用 perf-17 件集（`511e4afa/9ab70961/de7b54e5`）并按 `run-arm.sh`
   的属性页点击序列复跑。
2. **Skia 绘图页 CPU**：打开「故障注入信号集」文档后，当前件集主线程持续 ~95–98%（`top -H` 原文见证据件），
   切换到普通文档页（ICD 配置）后立即回落到 0%。perf-17 件集在同类文档打开态的读数是 2.0–3.0%。
   这条差异指向“当前部署件集 ≠ perf-17 件集”。两条差异都不能归咎于启动器：窗口、文档打开、
   主窗静置 CPU 都正常；但第 1 条（`[0x3c]`）尚未归因，需按 §6.2 第 1 条复跑。

## 7. 与 `app-s` 的差异

| 维度 | `app-s` | `cl-a` |
|---|---|---|
| `WPF_LINUX_ATSPI` | **`0` 必需**（K-1379：缺了 UI 线程卡在 AT-SPI 初始化，窗口不出现=白屏） | **`1` 必需**（a11y 成果 172 控件依赖 AT-SPI；关掉控件树为空） |
| profile 复用 | `profiles/{default,rdp,xvfb,xvfb-b}.conf` | `profiles/cl-a-{default,rdp}.conf`；**不能与 app-s 互相复用**（方向相反） |
| a11y 钩子 | 不需要 | 结构判据需要（`DOTNET_STARTUP_HOOKS` 可选，缺省关） |
| Skia / ScottPlot | 无 | **仅 cl-a 有**：`SkiaSharp 2.88.9` + `ScottPlot 5.0.55`（绘图控件走 SKElement/WIC，是 `[0x3c]` 的来源） |
| 停靠框架 | 无 | `AvalonDock 4.72.1`（文档页签/工具窗格） |
| 入口 | `app-s` 启动器（写死了它自己的程序名与安装路径） | `<主程序集>.dll` 由 `CL_A_MAIN` 变量指入，仓内不写实名 |
| 启动交互 | 无试用对话框 | 每次启动需点一次「继续试用」（rdp profile 已注明） |
| 进程清理 | 启动前按 PID 文件杀旧进程 | 不杀：允许多实例，避免误杀客户正在运行的实例 |
