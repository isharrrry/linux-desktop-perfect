# frame-cost-bench.py — 帧成本测量 + present 修复验收工具（PM-0102/0103）

- 作者：质量和测试专家（QA）；日期：2026-11-16
- 依据：`D:\AllData\AIDATA\DSBot\design\PM-0102-帧成本-测量规格.md`、`PM-0102-present-路径修复设计.md`
- 性质：**根因测量与修复验收工具，不是 :10 验收**；8 步真实输入验收仍等 `:10`。

## 0. 命令

```bash
PERF=/home/links-dev/netTest/GitProj/linux-desktop-perfect/50-verify/perf

# ① 附着采样（fps 只认 N1 探针或 wchar/表面积；:10 直接拒绝）
python3 $PERF/frame-cost-bench.py sample --pid <PID> --display :303 \
  --app-dir /tmp/stpkg/SourceTree/app-dn105 --seconds 10 --stack-samples 8 \
  --rendering-log /tmp/probe-frames.log          # 有探针就喂，优先
#  - 无探针时自动用 wchar/(窗口面积×4) 估 fps；--set-window-size 600x518 做面积对照

# ② 用探针日志+schedstat 离线复算 N1/N2/N3（无需活实例）
python3 $PERF/frame-cost-bench.py probe-log --probe-log <probe.log> --schedstat <sched.txt> --out <dir>

# ③ present 修复视觉回归：同窗截图逐像素对比
python3 $PERF/frame-cost-bench.py shot --pid <PID> --display :303 --out before.png
python3 $PERF/frame-cost-bench.py shot --pid <PID> --display :303 --out after.png
python3 $PERF/frame-cost-bench.py diff-shots --a before.png --b after.png   # 0=一致，1=有差异

# ④ A/B 汇总
python3 $PERF/frame-cost-bench.py compare --a <DIR_BEFORE> --b <DIR_AFTER>
```

## 1. 输出

`summary.md/meta.json`（CPU%、fps、fps 来源、每帧 ms、Commit 估算、栈命中、窗口几何）、`threads.csv`、`process.csv`（syscr/syscw/wchar/ctxt 每秒）、`frames.csv`、`stacks/`；`shot/diff-shots` 产出 PNG 与 changed_px/bbox。

## 2. 口径（2026-11-16 定稿）

| 项 | 规则 |
|---|---|
| **N1 fps** | **只认**：① N1 探针 `CompositionTarget.Rendering` 直测（`--rendering-log`，支持 `A_frames=34 fps=3.30 gap_p50=…` 或 `FRAMES=…FPS=…`）；② `wchar / (窗口面积×4)`（每帧整窗上传假设）。**`syscw/2.45` 推断已删除**——探针 3.30fps 与推断 60fps 矛盾（写/帧无出处），51.47 作废。 |
| **N2 每帧** | `main_cpu_ms_per_frame = 主线程 CPU% × 1000 / fps`；`commit_ms_per_frame_est = 上式 × CommitChannel 栈命中率`（采样近似，非 instrumentation）。 |
| **N3** | 已由 DotNET 全树清理（1375 次，4 个对象的超集）覆盖：A 3.30fps/93.02%、B 3.25fps/92.45% ⇒ **无变化**，不用再跑。 |
| `visible_fps` | 只是「窗口画面有变化」的辅助读数（0 = 窗口没变），**不是帧率**。 |

## 3. 已验证（127，2026-11-16）

- `selftest` **9 项 PASS**，rc=0（含 A/B 探针日志解析、93%@3.30fps=281.82ms、12.9MB/s÷3.75MB=3.44fps）。
- `shot/diff-shots`：同窗无操作两次 → `changed_px=0 / RESULT PASS`；点击一次后 → `changed_px=537513 / RESULT FAIL`。工具可用。
- `:10` 防护：`sample --display :10` → 拒绝、rc=2（已观测）。
- DAMAGE 计帧：受控靶机 5 次点击 0 事件，不可用（实验模式保留）。

## 4. N1/N2/N3 定稿读数（已观测，probe-log 复算）

原始：`/home/links-dev/netTest/GitProj/linux-desktop-perfect/50-verify/perf/readings/probeanalysis-20261116-224822/summary.md`
探针：`.../50-verify/pm0105/probe-fps-animoff-v5.log`；schedstat：`.../probe-fps-animoff-v5-schedstat.txt`

| 段 | frames | fps | p50 ms | p95 ms | 主线程 CPU% | 每帧 ms |
|---|---:|---:|---:|---:|---:|---:|
| A（动画在） | 34 | 3.30 | 301.55 | 342.78 | 93.02 | **281.89** |
| B（清动画） | 33 | 3.25 | 307.94 | 356.74 | 92.45 | **284.45** |

**N3**：Δfps=−0.05、ΔCPU=−0.57pp、Δ每帧=+2.56ms ⇒ **无变化（停动画不是瓶颈）**。
**判读**：~3.3fps、每帧 ~282–284ms；92% 栈在 `CommitChannel`；任何界面变化 ~300ms 才上屏。

## 5. present 修复验收协议（大肥鱼三条 + P0）

| # | 判据 | 命令/证据 | 判定 |
|---|---|---|---|
| P0 | **面积正比先行**（同 build、同实例参数，1090×733 vs 600×518） | 两次 `sample`，几何进 meta；期望 `fps_小/fps_大 ≈ 面积比`（1090×733 / 600×518 ≈ **2.57×**，1060×750 则为 3.0×；按实测几何算，**不是固定 4×**），容差 ±20% | 落在容差内=面积主导，可动手；<2× = 面积假设不成立，先查 |
| ① | **同窗截图逐像素一致**（idle + 若干操作后） | `shot` before/after + `diff-shots`（tolerance=0），有差异即回退 | `changed_px=0` 才算过 |
| ② | **帧成本**：每帧 commit ≤20ms、fps ≥30（目标 60） | `sample`/`probe-log`，fps 必须来自 N1 探针 | 超阈值不算过 |
| ③ | **8 步真实输入** | 等 `:10` 恢复后按 PM-0103 跑 3 轮（首轮基线不判档） | 未跑不算过 |

约束：阶段 1（快路径打包）与阶段 2（MIT-SHM）**分开提交、分开验**，不一次动两个变量；没验的改动不上 `:10`。

### P0 实测（已观测，2026-11-16 22:54，PID 392093，app-dn105，:303）

| 窗口 | fps（wchar/表面积） | 主线程 CPU | 每帧 |
|---|---:|---:|---:|
| 1250×833（基线） | 2.81 | 96.22% | 342.42 ms |
| 625×540（请求 600×518，WM 实际 625×540） | 9.01 | 87.45% | 97.06 ms |

面积比 3.085×、fps 比 3.206× ⇒ **PASS（±20% 内）**。原始：`readings/p0-20261116-225421/p0-summary.{md,json}`；缩窗后已恢复 1250×833。
注意：该实例没有 N1 探针日志，fps 用 `wchar/表面积`；修复验收优先用 N1 直测。

**稳定态**：提交框光标闪烁会让单拍对比差 30 px（bbox 268,742-270,757），「单拍 changed_px=0」不可执行。present 验收用 `burst`（12 帧×0.12s）+ `diff-burst`（动态掩码 ≤500 px，掩码外 `masked_min=0`）；本案 `mask_px=30`、`masked_min=0`、`raw_min=0`（配对 0/0）。

## 6. 缺口

1. 上述 N1/N2/N3 是 **:405 离屏**数据（唯一活实例），不是 :303 现场、更不是 :10；P0 与修复前后对比需在专门实例上重跑。
2. N2 的 inclusive 份额仍用栈命中率近似（dotnet-trace 未接）。
3. launch 模式未实跑；DAMAGE 不可用。
4. `:303` 当前无专用活实例；需 DotNET 留一个稳定实例，QA 才能跑 P0/回归（我不动别人的测试实例，也不碰 `:10`）。
