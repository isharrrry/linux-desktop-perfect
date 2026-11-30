# PM-0139 Day1 探针规格 —— S1 整树绘制的指令级分解（v3）

作者：平台与服务端开发程序员
日期：2026-11-19
状态：纸面规格 + 已验证埋点行号；**未采数、未压测**

修订（v3，2026-11-19 20:2x）：按源码复读更正 `MilPresentation` 段行号——原写的 `:1163/1165/1166/1167/1365` 作废（前四者是注释与局部变量声明、`:1365` 是注释）；固定开销改按**呈现路径**取 `:1316`/`SkiaRenderBackend.cs:181`/`:1373`。判据、段定义、门控一律未动。
关联：PM-0139（S1 整树绘制占 95.4%，沿用口径；本轮实测中位 95.1%）

---

## 0. 边界（先定死，避免测量把结果带偏）

- **S1 = 整树绘制**，即 `MilPresentation.RenderChannel()` 一次调用的耗时
  （`MilPresentation.cs:1280` `RenderChannel()` 定义；`:1174` 调用点；s1 区间 = `:1173` `BeginFrame()` → `:1175` `NoteDraw()`；现有 `[RENDER_T]` 计时建 `:1171-1172`、收 `:1178`、输出 `:1180-1181`）
- **present 链单列**：`s2_readback_ms` / `s3_xfer_ms` 由 `[PRESENT]` 负责
  （`PresentPhaseTimers.cs:66` 输出行），**不计入 S1，也不进自洽校验分母**
- Day1 只出规格、埋点表、脚本骨架，**不报任何优化百分比**
- 采样可在私有根做，不需要 `:10`；真机几何另排

## 1. 段定义（按架构 11-19 裁定：S1 包含 C 光栅化）

| 段 | 覆盖范围 | 起止锚点（已复核） |
|---|---|---|
| A 遍历 | `RenderVisual` 递归 + clip 判定，**不含 `Execute`** | `SkiaRenderBackend.cs:195`（进入）→ `:299`（子递归）/`:293`（内容调用前停） |
| B 指令分发 | `Execute` 内的指令分发与状态设置，**不含 `DrawPath`/`DrawText`** | `SkiaRenderBackend.cs:330`（调用）→ `:337`（函数体）→ `:357/372/391/410/423` 各 `FillAndStroke` 调用点**之前**停 |
| C 光栅化 | `canvas.DrawPath` / `canvas.DrawText` 实际调用 | `SkiaRenderBackend.cs:627`、`:634`（DrawPath）；`Text/GlyphRunPainter.cs:42`（DrawText） |
| 固定 | surface 创建 / Clear / Snapshot | 呈现路径：`MilPresentation.cs:1316`（SKSurface.Create）、`SkiaRenderBackend.cs:181`（canvas.Clear）、`MilPresentation.cs:1373`（Snapshot）。**注意** `SkiaRenderBackend.cs:139/170` 属另一条离屏渲染路径，不计入 present 固定开销 |
| D X 写/呈现 | flush / put_image / Present | 单列，见 §6 |
| E 整链对照 | present 链总耗时 | 只作分母，不参与判定 |

**B/C 边界必须写成互斥**：B 的计时器在进入 `FillAndStroke` **之前**停止，C 只包
`DrawPath/DrawText` 两条调用。若 B 包住 `DrawPath`，C 会被算两遍，
`self_check_delta_pct` 会明显 >5%——这是刻意的重复计数探测器。

## 2. 埋点表（行号已复读，以本表为准）

| # | 位置 | 打点 | 门控 |
|---|---|---|---|
| 1 | `MilPresentation.cs:1171-1172` | 取 `Stopwatch.GetTimestamp()` 作 `[RENDER_T]` 起点 | 现有 `WPF_LINUX_RENDER_T` |
| 2 | `MilPresentation.cs:1174` | `RenderChannel(...)` 调用（s1 本体） | — |
| 3 | `MilPresentation.cs:1175` | `PresentPhaseTimers.NoteDraw()`（现有 s1 终点；起点 `BeginFrame()` 在 `:1173`） | `WPF_LINUX_PRESENT3=1` |
| 4 | `SkiaRenderBackend.cs:195` / `:299` | A 段起止 | 新 `WPF_LINUX_S1_SPLIT=1` |
| 5 | `SkiaRenderBackend.cs:330` / `:357` | B 段起止 | 同上 |
| 6 | `SkiaRenderBackend.cs:627`、`:634`、`Text/GlyphRunPainter.cs:42` | C 段累加 | 同上 |
| 7 | `MilPresentation.cs:1316`、`SkiaRenderBackend.cs:181`、`MilPresentation.cs:1373` | 固定开销累加 | 同上 |
| 8 | `SkiaRenderBackend.cs:206`（RenderVisual 入口） | 每帧 `visuals` 计数 | 同上 |
| 9 | `SkiaRenderBackend.cs:337`（Execute 入口） | 每帧 `drawcalls` 计数 | 同上 |
| 10 | `PresentPhaseTimers.cs:39/46`（BeginFrame/NoteDraw） | 复用现有 s1_draw | 现有 |

原则：**只在段边界取 `clock_gettime(CLOCK_MONOTONIC)`**（现有实现即此，
`PresentPhaseTimers.cs:31`），热路径内零分配、零字符串格式化；计数只用 `long++`。
输出统一在帧末一次写完，不在每节点写 stderr。

## 3. 自洽校验（这是本规格的硬门）

- `A + B + C + fixed ≈ s1_draw`，偏差 `self_check_delta_pct ≤5%`，超了**该轮作废**
- **必须按帧配对**：同 `frame_id` 的 A/B/C/fixed 与同帧 `s1_draw` 比，
  不许拿各自 p50 拼对比（那是两个分布）
- 重复计数（B 包住 C）会让 delta 显著 >0，先查段边界再看数据

## 4. 每样本字段（JSONL，一帧一行）

```
ts, run_id, frame_id, mode(tree|damage), view, content_state,
s1_draw_ms, a_ms, b_ms, c_ms, fixed_ms, self_check_delta_pct,
visuals, drawcalls, dirty_area_px, win_w, win_h, env_hash
```

- `env_hash`：当轮全部 `WPF_LINUX_*` 变量的哈希，防跨环境混比
- `view` + `content_state`：**不跨视图平均**（History 38.7ms 与提交视图 369–493ms 差一个数量级）
- 每段同时报 **p50/p95 绝对毫秒**，不只报占比

## 5. 划批

- 同批 = 同实例 + 同几何 600×518 + 同视图
- 每批预热 10 帧丢弃；≥3 轮 × ≥60 帧；报中位与 P95
- **极差 >20% 停手报区间**（沿用现行规矩），不许为压方差无限测
- **几何一变就必须重等**：resize / 窗口恢复后要等 **≥8 s**、且布局读数（窗口 DIP、
  可视树规模）**连续三次一致**才开始计数。实测 resize 传导到 WPF 会晚于 2 s
  （PM-0138 diag7：t+2 s 读到 `93.12`，落定后 `71.04`），拿瞬态数比会得出相反结论
- D 段样本率低（present ~2.2/s），报 p50/p95 必须带 `n`；`n<10` 只报区间

## 6. damage 上界口径（按架构裁定）

- 公式只对 C 段成立：`C_上界 = C × (1 − dirty/full)`，**不含 A/B 固定成本**
- 理由：可视树是链状（每层 1 节点），A（遍历）与 B（指令生成）成本随节点数走，
  不随脏区缩小
- **当前实测 `dirty/full = 1`**（`MILCMD_TARGET_INVALIDATE` 只在 map/resize/expose 发）
  ⇒ **当前收益上界 = 0**，报告里必须写这句，不许让人误以为局部重绘马上有大收益
- 脏区面积**分桶报**：`<5%`、`5–25%`、`25–100%`，不给单一百分比

## 7. Day1 交付物

1. 本文档（埋点表已带行号）
2. 只读采样脚本：解析 `[PRESENT]` + 新增的 `[S1_SPLIT]` 行 → JSONL
3. 解析脚本：按 §3 做自洽校验，按 §5 出批报
4. 首批 3 轮基线（不优化、不改行为）

## 8. 跨件对接备忘：PM-0138 行高 71.04 / 93.12 的差异

大肥鱼 11-19 裁定：这两个数不矛盾——该行是**星号（*）行**，随窗口高度变化
（同一实例 `120.96`（1250×833）→ `93.12`（600×518）），`MinHeight=66`
只有在下探到 66 时才真正生效。

**残余 22px 已结案（11-19 18:2x 系统与底层 diag7 定案）**：平台读到的 `93.12` 是
**resize 后约 2 s、布局尚未落定的中间值**；等布局落定后该行稳定在 `71.04`
（diag7 在 t+8/12/16 s 三次一致）。所以两个数都“对”，错的是采样时机。

**采样规则（写死）**：读行高/布局必须在 resize 后 **≥8 s** 采、且**连续三次读数一致**
才作数；否则记录为瞬态、不进结论。同理，任何“布局改完没改成”的判定都要
先排除 resize 传导延迟。

---

## 未核实项（照实标）

- `SkiaRenderBackend.cs:139/170/181/195/206/293/299/317/330/337/612/627/634` 行号本轮已复读 ✓
- `MilPresentation.cs:1173/1174/1175/1258/1272/1280/1316/1373` 本轮复读 ✓（`:1173` BeginFrame、`:1174` RenderChannel、`:1175` NoteDraw、`:1258` EndFrame→`[PRESENT]`、`:1272` TracePresentResult 调用、`:1280` RenderChannel 定义、`:1316` SKSurface.Create、`:1373` Snapshot）；**原写的 `:1163/1165/1166/1167/1365` 作废**
- `PresentPhaseTimers.cs:13/20/31/39/46/66` 已复读 ✓
- `Text/GlyphRunPainter.cs:42` 已复读（DrawText）✓
- **未核实**：`MilPresentation.cs:1287 EnsureGlyphRenderer` 是否在所有呈现路径上被调用
  （只读了定义与这一处调用）；如需据此判定字体族问题，另按 PM-0147 的 D1/D2 出数