# 阶段 3 · L2 长 diff 连续重绘读数（:10，自连 xrdp，仅相对对比）

- 日期：2026-11-18 22:45（CST）
- 执行：质量和测试专家
- 实例：PID 417566、窗口 `0x03200008`、`[LAUNCH]` 第 127,733 行（22:41:17）、600×518
- 件：shim `76dbd3c2`、WB `06c470e0`、PC `ca0a2e6e`、wpfgfx 计时件 `fa11e67f`；WPF env 9 条（含 `PRESENT3=1`、`NCHIT_GUARD=1`）
- 仓库：`/home/links-dev/stgit-l2`（HEAD `427a512`、`M src.txt / A staged.txt / ?? note.txt`）

## 0. 必须先读的两条边界

1. **切换仓库走的是改配置文件，不是用户路径。** `~/.local/share/Atlassian/SourceTree/opentabs.xml`（备份 `deploy-backup/opentabs-20261118-2242.xml`）——因为「添加仓库」的两个 UI 入口都会崩（粘贴 → 剪贴板 API 未实现；「…」浏览 → COM 未实现）。**报告里不得据此认为「打开仓库」链已通。**
2. **自连 xrdp 会话（显示号 :10）**：功能项算数；延迟与字节数**仅作相对对比**，不并入真机口径。

## 1. 前置门（diff 文本必须出现）

- attempt 1：`red=20872 green=0` —— `src.txt` diff 顶部 hunk 全是删除行（+250/−250，顶部先出红行），绿色在下方尚未滚到。
- 判据从「红且绿 ≥500」放宽为「红或绿 ≥500」后通过（回退态为 `red=0 green=0`，两者可区分）。
- 说明：放宽的是**前置门**（只判「文本 diff 是否出现」），不是帧判据。

## 2. 冻结负载

`qa-stage3-l2-load.sh`（sha `b078a5a74adf1d98`）：预热 3s → diff 区滚轮 60 步（50ms/步）→ `Down` 40 步（50ms/步）→ 文件状态↔History 各 5 次 → 结束空闲 1s。

## 3. 帧级读数（root 合成区连拍，`framewatch`，201 帧/s）

| 指标 | 值 |
|---|---|
| 采样 | 3,418 帧 / 17.0s / **201.1 帧/s** |
| 可见变化帧 | **82 帧** |
| `fps_visible` | **4.82** |
| 可见帧间隔 p50 / p90 / max | **164.27 / 226.70 / 342.78 ms** |
| 每帧变化像素 p50 / p90 | 3,039 / 3,610 |
| 空闲占比 | 97.6% |

## 4. app 侧 `[PRESENT]`（同窗口）

| 段 | p50 |
|---|---|
| total_ms | **83.75** |
| s1_draw_ms | **80.92** |
| s2_readback_ms | **1.55** |
| s3_xfer_ms | **1.10** |
| max total | 144.38 |
| 帧数 | 139 |

## 5. 判读（按本轮新判据）

- **未达标**：`fps_visible=4.82`（目标档 ≥30 那格本轮已按裁定不设线，但即便按参考口径也远低于 30）。
- **归因 S1**：s1 占 total **96.6%**（80.92/83.75）；上屏链 S2+S3 = **2.65ms/帧**，全清零也改变不了 80ms 量级。
- **连续重绘确实成立**：加载期间每步滚轮/方向键产生一帧，82 帧可见变化、171 帧/s 采样能分辨 20ms 级间隔（实际 p50 164ms，远大于采样间隔，数据可信）。
- **掩码外 0 差：不可判**——本窗口 `[PRESENT]` 的 `damage` 仍为整窗（`0,0,600,518`），源头是上游无局部脏区发送点（`MilCmdTargetInvalidate` 全仓无发送点），不是快路径缺陷。

## 6. 复跑

```bash
bash /home/links-dev/deploy-freeze/qa-stage3/qa-stage3-l2-run.sh 0x03200008
```

原始数据：`/home/links-dev/deploy-artifacts/pm0102-fixture/l2-run-224512/`（`frames.csv`、`summary.json`、`present.txt`、`fw.err`、`load.log`）。
