# 阶段 5 三轮读数索引（2026-11-19）

> 本索引由质量生成，指向实际读数目录。**`50-verify/perf/readings/` 下没有 2026-11-19 的三轮基线目录**，数据落在 `deploy-artifacts/pm0102-fixture/`；本文件不复制数据，只做指针，避免建空壳目录。

## 1. 三轮目录

| 轮次 | 时间 | 起点视图 | 有效步 | 不可达步 | 读数目录（绝对路径） |
|---|---|---|---|---|---|
| 第一轮 | 10:06 | 起点未受控（无起点像素核对） | **6/8** | s3、s5 UNREACHABLE | `/home/links-dev/deploy-artifacts/pm0102-fixture/l1v4-a-100609/` |
| 第二轮 | 10:24:44 | History 选中（档 2 前置门口径） | **6/8** | s2、s3 结构性不可达 | `/home/links-dev/deploy-artifacts/pm0102-fixture/l1v4-a-102444/` |
| 第三轮 | 10:26:41 | 文件状态选中（交付基准） | **7/8** | s2 记 N/A | `/home/links-dev/deploy-artifacts/pm0102-fixture/l1v4-a-102641/` |

每个目录 19 个文件：8 步 `before/after` 截图、`steps.log`、`l1.json`、`l1-corrected.json`。**权威数据是 `l1-corrected.json`**（`qa-l1-reanalyze.sh` 按 sed 1-based 区间重算；执行器 v4 自打印的 per-step 表不得使用）。

## 2. 交付基准（第三轮）逐 step p50，单位 ms

| step | verdict | frames | total_p50 | s1_p50 | s2_p50 | s3_p50 |
|---|---|---|---|---|---|---|
| s1_fullscreen | OK | 3 | 628.86 | 610.04 | 11.30 | 5.36 |
| s2_project_tab | UNREACHABLE | 2 | 788.10 | 771.73 | 12.00 | 9.00 |
| s3_history | OK | 3 | 367.55 | 347.20 | 9.43 | 5.34 |
| s4_commit | OK | 2 | 833.81 | 819.25 | 8.60 | 6.98 |
| s5_stage_all | OK | 3 | 790.90 | 774.29 | 10.47 | 6.25 |
| s6_first_staged | OK | 6 | 587.46 | 571.19 | 8.50 | 5.78 |
| s7_unstage_all | OK | 6 | 356.62 | 339.30 | 9.95 | 5.18 |
| s8_close | OK | 2 | 484.64 | 466.28 | 16.24 | 9.02 |

字段齐全性核对（三轮八步）：`total_p50 / s1_p50 / s2_p50 / s3_p50` 每行均存在——
- 第一轮（l1v4-a-100609）：8 步，缺字段 无
- 第二轮（l1v4-a-102444）：8 步，缺字段 无
- 第三轮（l1v4-a-102641）：8 步，缺字段 无

## 3. 口径

- 三轮条件不同（起点视图不同），**不构成同一条件下的重复测量**；方差按报告 §7 区间报，不跨轮平均。
- 全部延迟为**自连 xrdp 会话（显示号 10）的相对对比**，不并入真机口径。
- 结论与逐轮细节见 `/home/links-dev/netTest/GitProj/linux-desktop-perfect/50-verify/pm0102/stage5-8step-20261119.md`（§0 三轮口径对照、§9 第三轮）。
