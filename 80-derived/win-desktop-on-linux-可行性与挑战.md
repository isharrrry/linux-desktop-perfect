# 本仓对 WindowsDesktop 在 Linux 运行的可行性与后续挑战

> 评估对象：`Microsoft.WindowsDesktop.App`（WPF 全量 + WinForms 兼容层）在 Linux x64 / X11 上的**源码级**运行能力。
> 口径：只写仓内可查的读数与实现文件，每个数字后跟来源（`file:line` 或读数路径）。读数快照时刻 **2026-11-30T14:30Z**，
> 晚于[阶段关闭登记](../50-verify/阶段关闭/S2-S7-关闭登记.md)自述的 14:04:10Z 快照；两者不一致处在 §4 显式列出，以仓内最新读数为准。
> 两个真实应用只称 `app-s`（成熟案例）与 `cl-a`（工业软件案例）：不写产品名、不写私有绝对路径。本文件不改任何读数、不改判据阈值。

## 1. 一句话结论

**源码级可行，二进制不可行**：一份 WPF 应用**源码**在 Linux 上重编后可完整开窗、画字、输入、读无障碍树，两个真实应用分别达到「可日常使用」与「工业软件适配后可用」；
但**不做二进制兼容**——Windows 上编译出来的 dll/exe 不是验收对象，也不加载（ADR-001，`30-design/概要设计.md:189-194`）。
边界在三处：①打印与媒体两条路径仍有 FAIL，Ink 已转 PASS（§4）；②无障碍投影 7 屏里 4 屏有结构差异（§4、§5）；③性能与长跑未达 08 §2.15 阈值（§4 TG-015）。

## 2. 八个子系统各自做到什么

判据编号与「先红后绿」口径见 ADR-014（`30-design/概要设计.md:266-271`）；各子系统职责定义见 `30-design/概要设计.md:285-296`。

| 子系统 | 做到什么（可复算） | 证据 |
|---|---|---|
| native shim | `libwpfwin32.so` 792,728 B 进 Runtime pack；C/H 源码 38,631 行；出口清单 1,319 行（impl 1,094 / stub 194 / gap 31），输入是上游 40 个库、1,534 条 DllImport 声明 | `40-build/native-shim/exports.txt:6`（规模行）、`40-build/native-shim/DLLIMPORT-INVENTORY.json`（`summary.libraries=40`、`declarations=1534`）、`40-build/pack/pack-report.json`（`runtime.natives[0].bytes`） |
| milcore | 118 条 DUCE 命令本体落地、导出表 109 条（62 条 `Real`）；NativeAOT 产物 `wpfgfx_cor3.so` 5,185,200 B / 70 个 `Mil*` 导出；ACC-006 覆盖表 118 行 PASS | `40-build/milcore/DUCE-COMMANDS.txt`（118 行）、`40-build/milcore/Interop/MilNative.Exports.cs:72`、`40-build/milcore-bridge/bridge-report.json` |
| wpf-port | 27 个构建目标 26 成功 + `--map` 落 24 件；自产件 22、身份匹配 19、WPF 21 件覆盖 19；失败件 `LdpA11y`（MSB3245 `WindowsBase` 解析失败，不在 FrameworkList） | `40-build/wpf-port/build-report.json`（`results` 27 条）、ACC-004 读数 `50-verify/读数/ACC-004/2026-11-30T13-58-51-638Z-01.json` 的 `env` |
| text-stack | `libdwlinux.so` 25,272 B；fontconfig 414 字体、三类样本零缺字；shaping / CFF 轮廓 / 行布局逐项 PASS | `40-build/text-stack/src/dwlinux.c`（607 行）、ACC-013 读数 `env.fontconfig_fonts=414`、ACC-014/015/016 |
| WIC | 6 个解码器（bmp/gif/ico/jpeg/png/tiff）+ lcms2 ICC；五格式应用内解码全通、非恒等 ICC 转换每通道最大差 0；`libwpfwic.so` 81,936 B | `40-build/wic-dwrite/src/`（`wic_proxy.c` 1,140 行、`mscms.c` 387 行）、ACC-018/019 读数、`40-build/pack/pack-report.json` |
| media-bridge | GStreamer 桥编进 pack（`libldpmedia.so` 16,600 B），媒体源能真实打开（样本日志 `media=…/red-32x24.mp4`），但播放状态机不联动 ⇒ ACC-022 最新 FAIL | `40-build/media-bridge/src/media_bridge.c`（88 行）、`40-build/pack/pack-report.json`、ACC-022 读数 `50-verify/读数/ACC-022/2026-11-30T14-30-48-156Z-01.json` |
| a11y 桥 | `win32_atspi.c` 2,489 行 + `LdpA11y`（`TreeDumper.cs` 713 行）把 UIA 投到 AT-SPI；ACC-026 PASS（有/无合成器两极不同）、ACC-027 逐屏 3 PASS / 4 FAIL | `40-build/native-shim/src/win32_atspi.c`、`40-build/wpf-port/src/Microsoft.DotNet.Wpf.Linux/src/a11y/TreeDumper.cs`、ACC-026 读数 `env.steps[1].enabled=true` |
| pack 与 SDK targets | 2 个 nupkg（Ref 284 条 / Runtime 290 条 + 4 个 `.so`）、FrameworkList 55 条；`UseWPF=true` 在 Linux 解析到自产 pack（ACC-001/002/003 PASS） | `40-build/pack/pack-report.json`、`40-build/pack/FrameworkList.xml`（55 个 `<File`）、`40-build/sdk/LinuxDesktopPerfect.WindowsDesktop.props`（37 行）+ 同名 `.targets`（41 行） |

三条贯穿性可行证据（不靠截图）：

- **外部程序集能起**：ACC-031 用 `50-verify/external/winapp/WinApp.dll`（要求框架 `10.0.0`、实发 `10.0.11`）跑「启动 / 内容 / 交互」三断言全过（读数 `env.external_app`、`framework_required_by_app=10.0.0`）。
- **框架能装载**：ACC-028 真实出现窗口 `WinFormsBasics [SCR-07]`、启动 trace 无异常（读数 `env.steps[0].got`）。
- **编译链闭环**：`node 40-build/rebuild-all.sh` 为 7 步串行（`40-build/rebuild-all.sh:1-20`），前置检查不满足直接 `rc=1`；ACC-005 的 `apply.mjs --check` rc=0、`copied_files` 7026（登记 §2 S6 段）。

## 3. 真实应用验证

### 3.1 `app-s`（成熟 WPF 桌面应用）

| 读数 | 值 | 来源 |
|---|---|---|
| 打开到 History 就绪（合计） | **6.8~7.8 s**，100 / 300 / 1000 / 3000 提交**一致** | `70-operate/本轮工作总结.md:36` |
| 提交 / 切分支 / 差异 | **22 / 12 / 4 ms** | `70-operate/本轮工作总结.md:37` |
| 启动固有开销（Tabs 稳定） | **5.5~6.0 s**，程序化不可压缩 | `70-operate/本轮工作总结.md:34` |
| 能力面 | git 客户端 **11 类**实测可用（远程三操作、储藏、合并冲突、revert、reset 三模式、多仓库、子模块、工作树、标签） | `70-operate/本轮工作总结.md:10-26` |
| 缺陷册唯一 K 号 | **1474**（命令：`grep -oE '\bK-[0-9]{3,4}\b' 70-operate/已知坑清单.md \| sort -u \| wc -l`） | `70-operate/本轮工作总结.md:3-4` |
| 主线程 CPU | **仓内无 app-s 的 CPU 读数**：`top -H` 口径只出现在 cl-a 证据（`70-operate/本轮工作总结.md:90`）⇒ 本条不表态，见 §8 未覆盖项 | —— |

### 3.2 `cl-a`（工业软件：多面板 + 图表 + 文档视图）

修前/修后读数，来源为 `50-verify/perf/cl-a-perf-20261130.md` 与 `30-design/cl-a-platform-fixes-20261130.md`：

| 项 | 修前 | 修后 | 来源 |
|---|---|---|---|
| 主线程 CPU（文档打开静置 30 s，`top -H`，n=33） | **99.0%** | **2.0~3.0%**（A2r 2.9% / B3 3.0% / B4 2.0% / A3r 3.0%） | `50-verify/perf/cl-a-perf-20261130.md:15-18`、`30-design/cl-a-platform-fixes-20261130.md:92` |
| 点击首像素（属性页/页签） | **1341 ms** | **池化中位 105.11 ms**（B4 单点 152.55 ms，超 150 ms 线 2.55 ms，如实披露） | `50-verify/perf/cl-a-perf-20261130.md:15-18,24` |
| WIC `[EXC14]`（打开文档后 31 s） | **375 / 382 次** | **0 次**（DIAGEXC 探针轮 0/31 s） | `50-verify/perf/cl-a-perf-20261130.md:45-48` |
| 第二次 SKElement 渲染 | 整窗冻结：5 击 + liveness 全 `NOCHANGE` | 不冻结：`[0x3c]` **3/3** `set=True` | `50-verify/perf/cl-a-perf-20261130.md:15-17` |
| `AcquireBackBuffer` 单次等待 | —— | **7/7** `got=True`，0.022~0.343 ms，中位 **0.042 ms** | `30-design/cl-a-platform-fixes-20261130.md:94` |
| 文档区像素 | 0 / 395,200 | **393,414 / 395,200** | `70-operate/本轮工作总结.md:94` |
| 异常/错误计数 | 132 次 ICO 失败 + `Cannot marshal 'parameter #4'` | **0/0**、`ERROR` 0 行 | `50-verify/perf/cl-a-perf-20261130.md:39-41` |
| 残留 | —— | **L-22**（41 条 `[HR-DIAG] hr=0x80004001`）、**L-23**（`SelectedText` 无法直读） | `70-operate/已知限制汇总.md:663,670` |

修法本身的边界（决定了「能用」到什么程度）：WIC 只支持**整图锁**、子矩形锁诚实拒绝；CopyForward 只保留**最后一条脏矩形**、且依赖「命令派发在 UI 线程 `Commit()` 内」这条实测前提（`30-design/cl-a-platform-fixes-20261130.md:30,72,74`）。

## 4. 30 条判据的当前状态

规则沿用登记 §0 写死的五条（`50-verify/阶段关闭/S2-S7-关闭登记.md:10-14`），其中**规则 4 要求 ACC-027 逐屏判定**，不能用最后一屏的一份读数代替。

| 判据组 | ACC | 当前 verdict | 关键读数 |
|---|---|---|---|
| 构建 / pack | 001~005 | 5 PASS | Ref 284 条、Runtime 290 条 + 4 native（ACC-003 `env`）；自产件 22 / 身份 19（ACC-004 `env`） |
| 渲染覆盖 / 帧探针 | 006、007 | PASS | 覆盖表 118 行（登记 §3） |
| 像素 AE | **008** | **FAIL** | 14 屏里 **10 屏 AE > 1%**（SCR-04 20.652%、SCR-01 aero 12.152%、SCR-01 9.074%…），另 2 屏抓帧失败（`env.degrade`：「已比对 12/14 屏」） |
| 窗口 / 输入 / DPI / 剪贴板 | 009~012 | 4 PASS | ACC-011 三档 DPI（登记 §3） |
| 文本与输入 | 013~017 | 5 PASS | 414 字体；shaping 逐项一致；中文提交 `CommitText="你好"` |
| 图像 / ICC | 018、019 | 2 PASS | 五格式；ICC 每通道最大差 0 |
| 主题 / Ribbon | 020、021 | 2 PASS | 六主题各有帧、切换不崩 |
| 媒体 / Ink / 打印 | **022**、023、024、025 | 3 PASS + **022 FAIL** | 022：8 次点击 `click_status=0`、`mtime_advanced=true`、`state=READY → READY` |
| DWM / a11y | 026、**027** | 1 PASS + **027 四屏红** | 027：SCR-01/06/07 PASS；SCR-02/03/04/05 FAIL，合计 **54 条差异（missing_node 24 / child_count 9 / action_missing 7 / state_missing 6 / role 4 / name 4）** |
| WinForms | 028 | PASS | 窗口 `WinFormsBasics [SCR-07]` 真实出现、启动无异常 |
| 治理 | 029~031 | 3 PASS | 索引 31 行；缺陷册 1495 条（正文 1469）；外部程序集三断言 |

**本轮核到的汇总（与登记不同，以仓内为准）**：按规则 4（ACC-027 逐屏）应为 **28 PASS / 0 DEGRADED / 3 FAIL**（ACC-008、ACC-022、ACC-027）。

```bash
# 每条 ACC 取目录内最新一份（会得到「29 PASS / 2 FAIL」——这是被规则 4 禁止的读法，ACC-027 目录最后一份是 SCR-06 的 PASS）
python3 - <<'EOF'
import json,glob,os
for d in sorted(glob.glob('50-verify/读数/ACC-*')):
    f=sorted(glob.glob(d+'/*.json'))[-1]; j=json.load(open(f))
    print(os.path.basename(d), j['verdict'], j.get('started'))
EOF
# ACC-027 逐屏最新（正确读法；输出 4 屏 FAIL 与差异条数）
python3 - <<'EOF'
import json,glob,re
best={}
for f in glob.glob('50-verify/读数/ACC-027/*.json'):
    j=json.load(open(f)); m=re.search(r'scr-0(\d)',str(j.get('expect_ref','')))
    if m: best['SCR-0'+m.group(1)]=(j['started'],j['verdict'],len(j.get('diff') or []))
for k in sorted(best): print(k, best[k])
EOF
```

与登记（14:04:10Z）的差异只有两条，都是**之后**的新读数：ACC-023 在 `14:23:26.669Z` 转 **PASS**；ACC-022 在 `14:30:48.156Z` 由 DEGRADED 转 **FAIL**（`degrade` 仍写「状态机检查有失败项」）。

**TG-015（性能与长跑）**：登记说四个入口「均不存在」（`50-verify/阶段关闭/S2-S7-关闭登记.md:25` 缺口⑤），但仓内现在有 `startup.mjs` / `memory.mjs` / `fps.mjs` / `soak.mjs`（`50-verify/perf/`）与 14:20~14:25Z 的读数，结论是 **1 PASS + 1 DEGRADED + 2 FAIL**：

| 入口 | verdict | 读数 |
|---|---|---|
| startup | **FAIL** | 中位 **2338.5 ms** > 2000 ms 阈（`50-verify/读数/TG-015-startup/2026-11-30T14-24-53-823Z.json`） |
| memory | PASS | 常驻内存 ≤ 300 MB（`50-verify/读数/TG-015-memory/2026-11-30T14-24-08-854Z.json`） |
| fps | **DEGRADED** | 交互段 0 条 `[RENDER_T]`；69.28 fps 来自 resize 段，「交互帧率不可判」（`…/TG-015-fps/2026-11-30T14-23-07-683Z.json`） |
| soak | **FAIL** | RSS 增长 **790.08 MB/h** > 登记阈值 32 MB/h（`…/TG-015-soak/2026-11-30T14-25-25-493Z.json`） |

## 5. 后续挑战（按优先级）

成本一律标「估」，是工序估计、不是读数；缺口/根因/影响面都可追到 `file:line`。

### P0-1 `MILQueryInterface` 的 COM 面白名单（结构性风险）

- **缺口**：设备对象只答 3 个 IID（`IID_IUnknown` / `IID_IWICBitmapSource` / `IID_IMILRenderTargetBitmap`），外部 WIC 句柄只答 2 个；**未知 IID 一律 `E_NOINTERFACE`**（`40-build/milcore/Interop/MilNative.Misc.cs:245-254`、`:1166`）。
- **影响面**：118 条 DUCE 命令里任何「先 QI 再取接口」的路径；ACC-023 就是这条链（`InkCanvas._OnQueryCursor → BitmapVisualManager.Render`，`40-build/milcore/Interop/MilNative.Misc.cs:145-163` 记了该 IID 的由来与修法）。
- **根因**：Linux 上 MIL 句柄是 shim 下发的**不透明整数**，没有 COM vtable 自己应答，QI 只能由白名单表代答（`MilNative.Misc.cs:209-212`）；因此每新增一种「需要被 QI 的对象」都要手改这张表。
- **修法方向**：把「IID 常量 + kind 判断」换成「对象类别 → 所实现 IID 集合」的登记表，QI 查表、AddRef/Release 共用同一账本；新对象只登记一次。
- **成本（估）**：表结构改造 1 轮；此后每条新命令的 QI 面都要配一条判据（持续成本）。

### P0-2 ACC-027 的 a11y 投影缺口（SCR-02/03/04/05）

- **缺口**：4 屏合计 54 条差异，**24 条 `missing_node`**（读数：`50-verify/读数/ACC-027/` 下四份 13:58~13:59Z 的逐屏读数）。
- **影响面**：无障碍是全仓第一判据（ADR-015，`30-design/概要设计.md:273-279`）；投影缺节点意味着 AT-SPI 消费者（读屏、自动化）看不到按钮/列表项/段落。
- **根因**：`Walk` 对「没有 peer 的元素」采用**下沉语义**，模板内部件（`ContentPresenter`/`ItemsPresenter`/`ScrollViewer`）把子元素 path 压到父段 ⇒ 同一父下子件撞名 + 属性表按视觉顺序编号的节点找不到 path（`70-operate/已知坑清单.md:309`，R8-⑤；R8-④ 已修 ComboBox 与文档宿主两类，剩 `list item` 类）。
- **修法方向**：①path 生成改成「有 peer 则分层、无 peer 则显式补容器段」；②补齐 `list item` 的 `enabled`/`select` 与 `expand` 映射；③改完 7 屏全量重跑（7 份读数）。
- **成本（估）**：`TreeDumper.cs`（713 行）两处映射 + 一次全量重跑，1~2 轮。

### P0-3 ACC-022 的判据观测 + 媒体状态机

- **缺口**：最新读数 `state=READY → READY`、8 次点击 `click_status=0`、`mtime_advanced=true`、`observation_valid=true`（`50-verify/读数/ACC-022/2026-11-30T14-30-48-156Z-01.json`）。观测已不再被 Ink 崩溃短路（D-027 描述的旧现象，`70-operate/已知坑清单.md:40198`），但状态仍不联动。
- **影响面**：`MediaElement`/`MediaPlayer` 类应用（播放进度、暂停、`MediaOpened`）在 Linux 上不可判；ACC-008 的 SCR-06 抓帧也依赖它。
- **根因（两条候选，均可在仓内定位）**：①`MILMediaSetRate` 只把速率写进 `MediaRate`，不驱动任何 GStreamer 管线；`MILMediaStop/Close` 仍是 `E_NOTIMPL`（`40-build/milcore/Interop/MilNative.Media.cs:126-130`、`:49`、`:56`）；②`state=` 是 TextBlock 的文本值，文本更新是否进入 AT-SPI 名字投影未验证（读数里点击成功、树 mtime 前进而值不变，指向投影面）。
- **修法方向**：先把观测面与实现面解耦（给 `state=` 一个独立的 a11y 属性或加一条「文本/名字一致性」判据），再补 `playbin` 状态 ↔ `MediaPlayerState`。
- **成本（估）**：观测分离 1 轮；管线 2~3 轮（`media_bridge.c` 现 88 行，只有解码探针，没有状态机）。

### P1-4 ACC-008 的 14 屏 AE

- **缺口**：14 屏里 10 屏 AE 超 1% 阈、2 屏抓帧失败（`50-verify/读数/ACC-008/2026-11-01T02-10-25-867Z-01.json` 的 `diff` 与 `env.degrade`）。登记写「12 项 AE 超阈」，我逐屏核到 **10 项 AE 超阈 + 2 项抓帧失败 = 12 条 diff**，口径差异仅此。
- **影响面**：像素是第二判据（ADR-015），红着不影响「结构成立」的结论，但阻断 S3 之后的像素门与主题回归。
- **根因**：基线本身是**本仓自产**——读数 `env.baseline_source` 写「本机无 Windows 可比对；ACC-008 的 Windows 基准待补」，即「自己比自己」也会因主题/控件密度差而红；阈值 1% 对自产基线不成立。
- **修法方向**：补 Windows 基准帧，或明确改成「跨版本自比」并按控件密度分档阈值、登记降级；SCR-06/SCR-07 的抓帧失败随 P0-3/P3-9 一起解。
- **成本（估）**：判据口径 1 轮；Windows 基准采集需要一台 Windows 桌面（环境阻塞，不是代码量）。

### P1-5 self-contained 发布缺 `RuntimeList.xml`

- **缺口**：`dotnet publish -c Release -r linux-x64 --self-contained true` 在仓内以 **NETSDK1109** 失败（`60-deliver/dist/appimage/README.md:10`）；自产 Runtime pack 只带 `data/FrameworkList.xml`，没有 `RuntimeList.xml`（`unzip -l 40-build/pack/out/Microsoft.WindowsDesktop.App.Runtime.linux-x64.10.0.11.nupkg` 的 `data/` 段只有 FrameworkList）。
- **影响面**：AppImage/deb 的自包含形态不可出；只能依赖「框架已安装」形态。
- **修法方向**：`build-pack.mjs` 增写 RuntimeList（Runtime pack 的托管件清单）并加一条 pack 判据；或在交付文档里把自包含标为不支持、固定框架依赖形态。
- **成本（估）**：生成器一段 + 一条判据，约 1 轮。**注**：任务提到的 `NETSDK1082` 在仓内 `grep -rn NETSDK1082` **零命中**，不作为结论依据。

### P1-6 `DOTNET_ReadyToRun` 三处口径不一致

- **缺口**：用户目录安装写 `DOTNET_ReadyToRun=1`（`40-build/pack/install-runtime.mjs:197`）；打包版 `env.sh` 写 `0` 并注明「自产 pack 的 R2R 镜像在本机宿主上会 BadImageFormat」（`60-deliver/dist/pkgroot/ldp-windowsdesktop-framework/opt/ldp/env.sh:9`）；判据与启动器写 `0`（`50-verify/a11y/snapshot.mjs:317`、`50-verify/lib/app-session.mjs:126`）。
- **影响面**：起窗 `BadImageFormatException` 复现与否取决于 shell 环境（`70-operate/已知坑清单.md:5159-5167`、`50-verify/external/check-external-winapp.mjs:83`）；TG-015 的 startup 读数**没有记录这个开关**（`50-verify/读数/TG-015-startup/2026-11-30T14-24-53-823Z.json` 的 `env` 无该字段）⇒ 性能口径不可比。D-005 正文说「`env.sh` 已内置 0」（`70-operate/已知坑清单.md:6197`），与 `install-runtime.mjs:197` 相反，该登记项已过期。
- **修法方向**：定唯一生产入口；把三处统一到同一常量，并在每条性能读数里落 `DOTNET_ReadyToRun` 字段。
- **成本（估）**：口径统一 0.5 轮（3 处 + 1 个读数字段）；要证明「生产可开 1」需一轮全量起窗矩阵。

### P2-7 `verify-manifest` 的 `<HOME>` 占位导致基线红

- **缺口**：部署清单第 7 行的校验命令是 `bash <HOME>/deploy-scripts/verify-manifest.sh`，而 `deploy-scripts/` 不在仓内（`ls deploy-scripts` → 不存在）；`40-build/lock/README.md:32` 明确「本仓没有 `verify-manifest.sh`（`find …` 零命中）」；清单内 `<HOME>` 占位 **170 处**（`grep -c '<HOME>' 40-build/deploy-manifest.yaml`）。
- **影响面**：干净 clone 下部署漂移校验不可跑，只能手工 `sha256sum -c`；换件记录里的 `VERDICT=OK` 无法在仓内复算（`40-build/deploy-manifest.yaml:886-897`）。
- **修法方向**：校验脚本入库（或改仓内等价入口），占位改由运行期环境变量注入（`LDP_ROOT`/`HOME`），清单只留相对路径。
- **成本（估）**：0.5~1 轮。

### P2-8 无 IME 预编辑（D-014 未解除）

- **缺口**：提交路径通（ACC-017 PASS 走 `WM_CHAR`：`CommitText="你好"`），但预编辑/候选窗没接：`40-build/native-shim/src/win32_ibus.c:225` 注「预编辑（PreeditText/PreeditShowTable）可以先不管」；`WM_IME_COMPOSITION` 只投 `GCS_COMPSTR|GCS_CURSORPOS`（`40-build/native-shim/src/win32_imm.c:124-125`）。
- **影响面**：中文/日文组词过程不可见（拼音串、候选窗），只能整词提交；ACC-017 的 PASS 不覆盖预编辑路径（登记 §1 S2 段已点名 D-014）。
- **修法方向**：ibus 的 `UpdatePreeditText` → `WM_IME_STARTCOMPOSITION/COMPOSITION` 的 `GCS_COMPSTR`，再加候选窗（`org.freedesktop.IBus.Panel`）。
- **成本（估）**：2 轮（含一条预编辑判据）。

### P3-9 打印（D-012）与 WinForms 件非自产（D-016）

- **缺口·打印**：ACC-024 的 PASS 走的是**样本自己写 XPS 文件**的路径 —— 样本注释写明 `PrintServer`/`PrintQueue` 两个入口在托管层 NRE、「winspool 根本没被调到」（`50-verify/samples/WpfPrintDoc/PrintWindow.xaml.cs:27-30`，注释原话：「打印到 CUPS」那半仍未实现），随后由样本自己 `SetReadouts("job=1 state=done", "pages=1")`（同文件 `:59`）；读数里 `xps_bytes=2275`、`xps_has_content=true` 说明 XPS 序列化真有内容，但 **CUPS/出纸这一段没被覆盖**。真打印仍缺两块：`ReachFramework` 的 XPS 序列化 codegen 面（上游 67 个 `.cs` 不在源码树，`70-operate/已知坑清单.md:190` D-017）与 shim 的 winspool 面（`已知坑清单.md:188` D-012）。
- **缺口·WinForms**：`40-build/winforms-compat/` 只有 `.gitkeep`（`git ls-files 40-build/winforms-compat` 一行）；ACC-028 PASS 走 K-114 的 UXTHEME 桩集，WinForms 件来自本机已装框架、非本仓自产（`50-verify/阶段关闭/S2-S7-关闭登记.md:161`）；自产工作量约 **307 个 Win32 API + 一条源生成器链**（`70-operate/已知坑清单.md:6083`）。
- **修法方向**：打印先把 codegen 面移植或按生成 API 手写替身，再补 winspool→CUPS 桥；WinForms 按 D-025 的 API 面分批自产。
- **成本（估）**：打印 2~3 轮；WinForms 多轮（按 307 个 API 分批）。

## 6. 可维护性风险

- **上游快照不入库**：`40-build/upstream/wpf` 磁盘上 7,381 个文件，入库只有 `SNAPSHOT.json`（`git ls-files 40-build/upstream/wpf` 一行）；取件靠 `SNAPSHOT.json` 的 `extract_command` / `fallback_source`（本机 GitHub 直连不可用，走镜像）。`40-build/upstream/winforms/src` 同样在盘不入库（`git ls-files 40-build/upstream | grep -ci winforms` = 0）⇒ 干净 clone 必须自己取件才能构建。
- **`wpf-port` 靠 applier 生成**：派生树 `40-build/build/` 被 `.gitignore` 排除，必须先跑 `40-build/appliers/apply.mjs`（ACC-005 口径 `copied_files` 7026）；`build-port.mjs` 再编 27 个目标（`40-build/wpf-port/build-report.json`）。补丁的唯一事实源是 applier，手改派生树会被覆盖（ADR-002，`30-design/概要设计.md:196-200`）。
- **COM 面白名单逐 IID 补**（见 P0-1）：缺口不是「有没有实现」，是「这张表覆盖不覆盖下一条命令」——属于长期维护成本。
- **样本 XAML 即判据契约**：加/删一个元素就会让 ACC-027 掉档（SCR-01 曾因新增 `DropText` 从 PASS 掉到 DEGRADED，`70-operate/已知坑清单.md:187`）。
- **读数只追加不入库**（`.gitignore` 的 `50-verify/读数/*`）⇒ 本文件的数字是 14:30Z 快照，重跑即变；引用时必须带时间戳。

## 7. 结论：什么场景可用、什么场景不可用

**可用**：

- 自研 WPF 应用**源码级**迁 Linux：改 TFM + 用自产 pack 编译并运行（`UseWPF=true` 解析链 ACC-001/002 PASS；外部程序集 ACC-031 三断言 PASS）。
- X11 单屏桌面上的日常 UI：开窗/移动/缩放/关闭、键入、剪贴板同跨进程、DPI 三档、六主题、Ribbon（ACC-009~012、020、021）。
- 中文等 CJK **整词提交**输入（ACC-017 PASS 走 `WM_CHAR`）。
- 以 AT-SPI 树为判据的界面验收：7 屏里 3 屏零差异（SCR-01/06/07），工业软件主窗 172 控件可枚举（`70-operate/本轮工作总结.md:103`）。
- 成熟 WPF 桌面应用日常使用（`app-s`：6.8~7.8 s 打开、毫秒级操作、11 类能力）。

**不可用/不承诺**：

- **Windows 编译产物直接拷到 Linux 跑**：ADR-001 明确不做（`30-design/概要设计.md:189-194`），ACC-031 的对象也是「源码重编后的外部程序集」，不是 Windows 二进制。
- **打印出纸**（D-012）、**IME 组词与候选窗**（D-014）、**WinForms 设计器/ActiveX/DCOM**（ADR-011，`30-design/概要设计.md:248-252`）。
- **媒体播放状态机**（ACC-022 FAIL）、**像素级 AE 门**（ACC-008 FAIL）。
- **严格性能门**：冷启动 ≤ 2 s（实读 2338.5 ms）、交互 60 fps（交互段 0 条 `[RENDER_T]`）、8 h 长跑（5 min 短探针已 790.08 MB/h）——三条都不达 08 §2.15。

## 8. 未覆盖与口径声明

- `app-s` 无 CPU 读数（仓内 `top -H` 口径只用于 cl-a）⇒ §3.1 不写 CPU。
- `NETSDK1082` 仓内零命中 ⇒ 只写 `NETSDK1109`（P1-5）。
- 本文件不重跑任何判据；所有 verdict 转引自 `50-verify/读数/`，其中 ACC-006/007/008/009/010/012 的最新读数仍是 2026-11-01~11-13 的旧件（`50-verify/阶段关闭/S2-S7-关闭登记.md:154` 同口径说明），引用时按旧件对待。
- 阶段关闭登记本身声明「是判据汇总，不是签署」（`50-verify/阶段关闭/S2-S7-关闭登记.md:1-6`）；本文件同样不替代签署。

## 9. 本目录同类报告（评估/结论类）

| 文件 | 内容 | 为什么在这里 |
|---|---|---|
| `80-derived/最终验收汇总.md` | `app-s` 3.4.15 在 Linux 的最终验收结论（达成/未达成表） | 结论类报告，不是过程记录 |
| `80-derived/UIA-成果报告.md` | UIA→AT-SPI 投影的成果与未达成项 | 成果结论报告 |
| `80-derived/缺口影响对照表.md` | 「谁调不到 → 影响什么 → 怎么回退」的影响评估 | 评估类，直接回答可行性边界 |
| `80-derived/需要实现的能力清单.md` | 从 WPF 源码分析得出的 P0/P1 能力差距 | 分析类 |

刻意**未**搬入的：`50-verify/audit/*/REPORT-*.md`（SAK 工具按轮次的审计报告，留在轮次目录内以便与当轮证据同处）；`70-operate/已知坑清单.md`（降级登记册/缺陷册，唯一事实源，不是报告）；`70-operate/已知限制汇总.md`（活文档，限制登记处）；`70-operate/本轮工作总结.md`（过程记录，已登记为首选名）；`30-design/cl-a-platform-fixes-20261130.md`（设计记录，留在设计侧）。
