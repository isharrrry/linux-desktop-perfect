# 更新记录（CHANGELOG）

格式参考 [Keep a Changelog](https://keepachangelog.com/zh-CN/1.1.0/)。版本声明见仓根 `Directory.Build.props`；每个发行 tag 与本文顶层版本段一一对应。
每条记录必须能追到判据或提交；未验证的不写「已支持」。

## 10.0.11-preview2

**预览发行**：[Gitee Releases](https://gitee.com/the50w/linux-desktop-perfect/releases) / tag `v10.0.11-preview2`。

本版相对 `10.0.11-preview1` 的变化：

### 修复

- **Ink 笔迹不可用**（ACC-023 FAIL → PASS）：`MILQueryInterface` 只放行 `IID_IUnknown`，导致 `InkCanvas._OnQueryCursor → BitmapVisualManager.Render` 的 `QueryInterface(IID_IMILRenderTargetBitmap)` 返 `E_NOINTERFACE` ⇒ `InvalidCastException` 崩进程。改为按 IID + 对象类别定向放行；修完暴露的第二层（WIC 缺 `CreateFormatConverter`）一并补齐。
- **`verify-manifest` 与 `MANIFEST-发布前删除.md` 的链接目标**：后者指向未入库文件，干净 clone 下 `check-links` 报错，已改纯文本引用。

### 变更

- 目录归位：`licenses/ → 00-admin/licenses/`、`make-deb.sh → 60-deliver/`、`dist/ → 60-deliver/dist/`。
- 构建登记补齐：`gates.yml` 增加 16 条 csproj 登记（80/80）。

## 未发布（Unreleased）

### 新增

- `50-verify/gates.sh`：可在任何 Linux + node20 + gcc 环境复跑的门禁集合（4 条文档门禁 + 2 个 C ABI 断言），不依赖本机运行时、显示器与截图工具。
- `.github/workflows/gates.yml`：调用 `gates.sh` 的 workflow，并登记全仓 csproj 清单（供 Software Assessment Kit 的 `build_registry` 统计；远程为 Gitee，Actions 不执行，属登记 + 本地可复跑）。
- `.github/ISSUE_TEMPLATE/{bug,feature}.md` 与根 `ISSUE_TEMPLATE.md`：问题与需求模板。
- `70-operate/关键路径.md`：8 个子系统的入口、最小验证命令、常见坑编号与接管步骤（不改变 `bus_factor` 读数）。
- `50-verify/audit/<YYYY-MM-DDTHHMM>/`：每轮软件评估产物（报告 + `inventory/groups/metrics/scores`），索引见 `50-verify/audit/README.md`。

### 变更

- 目录规整（不改变软件内容）：`本体/` → `30-design/ontology/`；`app-s-shots/` → `50-verify/evidence/app-s/`；`samples/` → `50-verify/samples/`；`audit_out/` → `50-verify/audit/`。
- `AGENTS.md` §3/§5、`README.md`、`CONTRIBUTING.md`、`30-design/model/{model,names}.json`、`.gitignore` 同步新路径。
- `CONTRIBUTING.md` 新增「关键路径与接管」一节。
- cl-a 平台：WIC shim 增外来源登记与 `IWICBitmap::Lock/GetDataPointer/GetStride` 真实现；milcore 增 `0x3b/0x3c` 双缓冲位图命令与 CopyForward 托管桥，shim 增 `CreateEvent/SetEvent/ResetEvent/DuplicateHandle` 真实现（`a1dd68b`、`66f3ebb`）。

### 修复（cl-a 平台，2026-11-26～11-30）

- AT-SPI 应用名去硬编码：well-known 名与根节点名由 `WPF_LINUX_ATSPI_APP_NAME` 或入口程序集 basename 派生，空标题 frame 沿用派生名，第二实例保留唯一名（`cda4942`）。
- AT-SPI 控件层与刷屏：启动钩子改「收集 → 签名比对 → 变化才 clear+重注册」，shim 注册明细默认关、每轮汇总；静置 30 s 日志新增 0 B/0 行（A 侧 +316,274 B/+2,668 行），控件树 172/192（`f1210ec`、`4572408`）。
- 标题栏三枚按钮图标：`FontFamilyIdentifier` 放行 `pack://application:,,,` 字体族，内嵌 iconfont 生效，minus/restore-maximize/close 三枚均出现且中文无回退（`6a0834c`）。
- 「其他」页 7 个 `Image` 图标与树节点方框：`MilDrawImage` 增 `TYPE_DRAWINGIMAGE` 渲染分支，7 槽像素 0→合计 1,667（≥300），树区 chroma>8 5,885→6,906（`c8cf1e6`）。
- AvalonDock 六窗格：`BroadcastEvent` 逐元素异常隔离，六面板 DP 由全 null → 全非 null、`ContentPresenter kids` 0→1（`49970cd`）。
- 页签带/边角接缝：`SkiaBrush` 的 `Stretch=None` 补 Alignment，平铺基格改按 Viewport 现场栅格化；`#8E96A5` 接缝像素 17,447（29.08%）→0（`1cc1fe7`，产物 `2ee63a19`）。
- 「添加目标机」对话框：`DataObject.AddPastingHandler` 等事件挂接按上游语义真实现（原抛 `PlatformNotSupportedException`），对话框 600×400 `IsViewable`、a11y 具名控件 ≥15、下拉 6 项（`6c6ce88`、`1bd0fbc`）。
- 文本框选择：`HbTextLine` 命中/光标四成员与 shim `GetStringTypeEx` 真实现；第 3 行点击 offset 0→221，双击 `SelectionLength=6`，0.13–0.18 s 完成（`dc00662`）。
- 启动画面灰网格：JPEG `jpeg_idct` 去 zigzag 交织 + 基表下标转置，白区非白像素 10,091/19,656（51.34%）→0/19,656（`3ff459a`）。
- ICO 图标与 UIA 封送：WIC shim 增 ICO 解码；`UiaReturnRawElementProvider` 改 `GCHandle` 免 COM 封送；日志两签名 0/0、`[UIA] REGISTER` 恢复（`ec8c981`）。
- 性能全链路（WIC 外来源 + CopyForward）：`[EXC14]` 375/382 次/31 s→0/31 s，主线程 CPU 中位 99.0%→2.0–3.0%，文档区白像素 0→393,414/395,200；第二次 SKElement 渲染不再冻结（A 臂 5/5 `NOCHANGE`、B 臂 `[0x3c]` 3/3 `set=True`，`AcquireBackBuffer` 等待中位 0.042 ms），点击首像素池化中位 1341→105.11 ms，交互段 `RENDER_T` +86/30 s（静置无 damage 时 +0）（`a1dd68b`、`66f3ebb`）。
- 弹窗 Z 序与焦点：隐式 owner + map 后 `XRaiseWindow` 使模态/弹窗不再被主窗遮挡（③2 实测通过）；Popup 加 `WS_EX_NOACTIVATE` 不夺焦（未单独 A/B 量化；点击时延与划动 FPS 仍未达门限，见证据件 `cl-a-perf2-20261127`）（`31361a4`、`4184cf6`）。

### 说明

- 历史缺陷条目与 `50-verify/读数/**` 中保留旧路径字符串（历史记录与冻结证据，不回溯改写）；说明见 `50-verify/audit/README.md`。
- 版本发布（tag + 版本声明 + 本文件顶层条目三处一致）**尚未进行**，当前明确不发布。
