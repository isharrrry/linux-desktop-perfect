# PM-0138 修法件交付单（app 层两件；系统与底层，2026-11-21 15:5x）

**一句话**：两件已在盘、本窗不换件；本单补 §4.4 的四样（sha/字节、回滚、`reproducible:false` 理由、小窗机制）＋同窗标定口径。
**性质**：交付/追溯单，不改件、不重开窗、不引入新读数；下文所有 sha 都是本轮在 127 上 `sha256sum` 复算的现盘值。

## 1. 修法件（两件，app 层）

| 件 | 部署路径 | sha256 | 字节 |
|---|---|---|---|
| Split 视图（Cecil 重写） | `/home/links-dev/stpkg/SourceTree/app-3.4.15/SourceTree.Ui.FileListContainer.Split.Wpf.dll` | `52cf60923140e8e639901e74ebeb64be9d8118c558dc75ff4c46593a08de6b89` | 37,888 |
| 布局修法（托管） | `/home/links-dev/stpkg/SourceTree/app-3.4.15/Pm0138Fix.dll` | `4920114d59d5030267c05cafcd35a452f926ae874dea98fb8f006ab09a68ea7e` | 6,656 |

- 层：**app 层**，无 FX 改动、无 BAML 改写、无每帧逻辑（只在 `Loaded` 一次视觉树遍历 + 写 `RowDefinition.MinHeight`）。
- 机制：`pm0138-patcher` 在 `SourceTree.View.Container.WorkingCopySplitFileListContainerView..ctor` 末尾插入 `Pm0138.Hook.Apply(this)`；布局逻辑在 `Pm0138Fix.dll`：变更区行 `MinHeight = 200.64 + header`（header 兜底 28.8）、提交列表行 `67.2`、每面板视口行 `66`。
- 源码/构建：`40-build/appliers/pm0138/Program.cs`（patcher）、`40-build/appliers/pm0138fix/Hook.cs`＋`Pm0138Fix.csproj`（引用 `40-build/appliers/pm0138-fx/` 四件：PC `ca0a2e6e…`、PF `db2dd06b…`、WB `06c470e0…`、SX `41a91420…`）。
- 冻结证据：`/home/links-dev/deploy-freeze/pm0138-rowmin-4920114d/`（`SHA256SUMS`、`PM-0138-fix.md`、11-19 三张 600×518 图）；JIT 记录：`Pm0138Fix 5/5`、patched split `80/80`。

## 2. 回滚件与回滚步骤

- 回滚件：`/home/links-dev/deploy-freeze/pm0138-rowmin-4920114d/ORIGINAL-SourceTree.Ui.FileListContainer.Split.Wpf.dll`
  sha256 `60a389981a73ecc040944eaa528ea644bd95b19d4bcca7ed78621afd511f3f0b` / **41,936 B**（本轮已复算一致）。
  同 sha 另一份在 `/home/links-dev/deploy-backup/appdll-pm0138-20261119-183010/SourceTree.Ui.FileListContainer.Split.Wpf.dll.orig`（运维回滚路径用这份）。
- 步骤：
  1. 用原件覆盖 app 目录的 `SourceTree.Ui.FileListContainer.Split.Wpf.dll`；
  2. 删除 app 目录的 `Pm0138Fix.dll`（留着不被引用也可，但记录必须写清“已删/仍留”）；
  3. 重启 `:10`，核 FRESH（shim/managed/Split/Pm0138Fix 四件）、几何 `600×518@144,96`、实际面；
  4. 回滚后 History 视图回到“未暂存面板只剩表头”的**已知缺陷**，不是新回归。
- `Pm0138Fix.dll` 是新增文件，回滚不涉及原件；`SourceTree.Ui.FileListContainer.Split.Wpf.dll` 是覆盖式替换。

## 3. `reproducible: false` 与理由（与旧记录不符处已标出）

两件都按“**字节可重建**”口径记 `reproducible: false`，但原因不同：

**(a) Split.Wpf.dll — Cecil 重写件，字节与尺寸都不可重建。**
- 用仓库 `pm0138-patcher`（`Program.cs`，Mono.Cecil 0.11.x）＋原件 `60a38998…` 重建：
  `dotnet bin/Release/net10.0/pm0138-patcher.dll ORIGINAL rebuilt-Split.dll` → `PATCH_RC=0`、`BEFORE il=29 insertAt=28 op=ret`、`AFTER il=31 hook_calls=1 asmref=True`；
  产出 `90c7b83c650526a04cac5738c92e03e6a3b6782dce4fc017f597ffed92d498ef` / **36,864 B**，
  ≠ 部署件 `52cf6092…` / 37,888 B（**尺寸差 1,024 B**，不只是几个字节）。
- 原因：这是二进制改写件（非源码可编），输出依赖 Cecil 版本/PE 写出器与 patcher 版本；部署件与仓库 patcher 现产出**不同源**，具体差异来源未观测。
- **复核标记**：`PM-0166-六件重建口径.md` 第 2 条记“实测差 2 字节（136–139）”，与本机复跑（尺寸差 1,024 B）不一致，该行原因未定、需复核（可能是 Cecil/patcher 版本或原件副本不同，未观测）。
- 复跑件留档：`/home/links-dev/deploy-artifacts/pm0138/repro-20261121/rebuilt-Split.dll`。

**(b) Pm0138Fix.dll — 源码可编，但字节随构建目录变。**
- 当前源码（HEAD `11e7c22` 收编的 `Hook.cs`，工作区干净）在 127 上重建：
  `dotnet build -c Release` → `15a3591f9b29dd0fee9449cc02f44b650eab8851e0ba5b2fe241258dd4f0e086` / **6,656 B**（与部署件同尺寸），
  `cmp -l` 共 **233 字节不同**；差异集中在 PE 头（MVID/校验和/表偏移）与 **CodeView PDB 路径**：
  - 部署件内嵌 `C:\Users\PC\.dsh\bot\workspace\dotnet\Pm0138Fix\obj\Release\net10.0\Pm0138Fix.pdb`（Windows 构建目录）；
  - 本机重建内嵌 `/home/links-dev/deploy-artifacts/pm0138/repro-20261121/pm0138fix/obj/Release/net10.0/Pm0138Fix.pdb`。
- 结论：**字节不可重建（构建目录相关）**；源码/IL 等价性未单独比对（**未观测**）。
- **复核标记**：`PM-0166-六件重建口径.md` 第 3 条记“sha 必须逐字节相同；实测完全一致”——该结论只在“与原构建目录相同”时可能成立；在 127 的 artifacts 目录重建为同尺寸、233 字节不同。该行应补“构建目录前提”，否则会被误读成跨目录可复现。
- 复跑件留档：`/home/links-dev/deploy-artifacts/pm0138/repro-20261121/pm0138fix/bin/Release/net10.0/Pm0138Fix.dll`。

> 影响：既然两件都不能从源码逐字节重建，本轮**不重建、不改件**（包括不改 `67.2` 注释错串）；任何改动都会产生一个与部署件不同源的新件，必须先上机验加载。`67.2` 常量不动，注释错串（`Hook.cs:18` 的 `header 22 + 2 rows * 20 + 4 padding`，实为从 `PaneMinHeight = 66.0` 抄串）留在方案 §9 待改清单，下一批连同重建口径一起处理。

## 4. 小窗保护机制（WPF 只裁切、不重排）

- **机制前提（已实测）**：WPF 对小窗**只裁切、不重排**——子元素 `MinHeight` 超标只会溢出自己的槽位，父 Grid 不会重新分配（方案 §4：view 200.64 / 父 158.4 / overflow 41.6）。所以不能指望布局引擎兜底，要么显式跳过，要么靠窗口最小尺寸把“小窗”挡在布局之外。
- **现件的实际保护来自“应用最小几何 + 裁切”，不是 Hook 里的高度判断**：
  - 应用自报最小尺寸 `600×518`（`WM_NORMAL_HINTS`：`program specified minimum size: 600 by 518`），而判据几何正好就是这个最小值；
  - 无 WM 强制压到 `520×420` 时：应用不重排版、只被裁切，变更区在布局里仍是 230 DIP（不变负、不只剩表头）；同窗记录 `MEASURE-SMALL.md`。
- **代码链（当前源码）**：`Hook.Adjust`（`40-build/appliers/pm0138fix/Hook.cs:39-106`）里**没有**“可用高度 < 门槛就不设 MinHeight”的分支；header 只在 `Loaded` 算一次（`:79`），`SizeChanged` 重算未实现；提交列表行按类型名含 `ListView` 识别（`:98`）。这三条正是方案 §4.1/§4.2/§4.3 的 v2 必带项，**现件未实现**。
- **边界**：部署件与当前源码不同源（见 §3），所以“部署件里到底有没有跳过”只能靠反编译逐条确认——**未做、未观测**；可断言的是同窗实测行为（裁切、不变负、不只剩表头）。
- **判据读法**：`520×420` 那一格的正当读法是“不 变负/不只剩表头（裁切）”，**不是**“重新排版后每面板仍 2 行”。

## 5. 同窗标定口径（本件不是 diag 版）

- 本件是**干净版**（无日志、无写文件），自己不打标定行；像素基线只取**同窗**测量，不拿跨窗像素当基线：
  - 主测：`/home/links-dev/deploy-artifacts/window-20261121-140901-pm0138-measure/MEASURE.md` 当前 `017a52e6…` / 5,259 B（含运维补的部署/回滚节；原版 `ebb9537f…` 留档为 `MEASURE.md.ebb9537f-pre-deploy-section`）；
  - 小窗：同目录 `MEASURE-SMALL.md` = `37047e24…` / 2,231 B。
- 11-19 的 `203 px` 是 **100 DPI 私有根**读数，折 96 DPI 后 194.88 DIP，低于 200.64 ⇒ **作废，不得当基线**（方案 §2 已写）。
- 指令里提到的 `209`：**本单和两份同窗测量件里都查无此数**（两份件全文只有窗口 id `2097158`）⇒ 按**未观测**记，不得当基线。本单前一版把 `209` 写成“100 DPI 私有根读数”是无依据推断，已删（不是改成另一个数）。
- DPI：本窗 `Xvfb … -dpi 96`、`xdpyinfo` = `96x96`，按 1 DIP = 1 px 折算；**WPF 自身 DPI 缩放无单独探针（未观测）**。
- 同窗实测：变更区 230 DIP（门槛 229.44，余量 **+0.56 DIP**）、提交列表 115 DIP（门槛 67.2）、面板内 3 行文件可见。余量很薄，只能写“刚过”，不许写“稳过”。

## 6. 未观测 / 不许外推

- 非 `600×518` 几何、sash 拖动后的重排、其他视图均未观测。
- 部署件与当前源码/patcher 不同源：行为结论只来自 11-19 上机与本次同窗测量，**不能从当前源码推部署件行为**。
- Pm0138Fix 重建件与部署件的 IL 等价性未比对（只确认同尺寸、233 字节差异含 PDB 路径/头部）。
- `67.2` 的推导本身未观测（方案 §2 原文），常量按大肥鱼 15:5x 签不动。
