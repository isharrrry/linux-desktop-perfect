# PM-0272 8 小时浸泡：门槛预登记与判据 v1（质量，2026-11-22；跑前生效）

对应件：运维脚本 `pm0271-soak-8h.sh`=`16ef163d…`/236 行、契约草稿 `cc3e4477…`；
本文件是**门槛预登记**，判据实现 `pm0272-soak-judge-v1.py`（自带能红的负测，9/9）。

## 0. 一处必须先纠正的数（不改就会白跑 8 小时）

项目经理骨架写「最低调用量 ≥2,000 万」，那是按**常开客户端**算的（8 h 连续 ≈6,000 万）。
但运维这支脚本的负载形状是「每 300 s 打一段 30 s」＝**10% 占空比**：
96 段 × 30 s × ~1,900 次/s ≈ **5,470,000**。用 2,000 万去判这个形状，跑完必判 `UNASSERTABLE/4`。
所以本判据按实际形状预登记 **`TOTAL_CALLS ≥ 4,500,000`**（96 × 30 × 1,500 次/s ≈ 4,320,000，留余量）。
若要把浸泡改成常开客户端形状，**必须重登记**（改形状不是改门槛，需要重签）。

## 1. 量门（不达标 ⇒ UNASSERTABLE/4）

| 项 | 门槛 | 依据 |
|---|---|---|
| 时长 | `SOAK_SECONDS ≥ 28800` | 8 h |
| 段数 | `BURSTS ≥ 96` | 300 s 间隔、8 h ⇒ 96 段；每 30 min 约 6 段，覆盖要求自动满足 |
| 总调用 | `TOTAL_CALLS ≥ 4,500,000` | 见 §0 的占空比换算 |

## 2. 红（任一条 ⇒ `SOAK_RED/1`，冻结证据、按 PM-0271 处理）

- `ABORTS > 0`
- `ABORT_LOG_LINES > 0` —— **任何** `_dbus_check_is_valid_*` 都算（path / utf8 / 以后新增的变体）
- 任一 burst 的 `NULL_CHILD_REFS > 0`（防御回退命中 = 竞态仍在，只是被兜住）
- 任一 burst 的 `SERVICE_LOST > 0`（服务丢过 ⇒ 有崩溃或不应答）

`STALE_NODE`/`ERRORS`/`UNKNOWN_METHOD` 只记 FACT，不入判定（树变时节点被摘掉是正常伴随现象）。

## 3. 绿（全条满足 ⇒ `PASS_SOAK_8H/0`）

`ABORTS==0` 且 `ABORT_LOG_LINES==0` 且 所有 burst `NULL_CHILD_REFS==0` 且 `SERVICE_LOST==0`
且 `CLIENT_EXC==0` 且 量门过 且 恢复核过：

- `SHIM_SHA` = 本批常驻件（默认 `7dce43e4…`）
- `MANAGED_SHA` = `cd9b633b…`
- `FINAL_GEOM` 含 `600x518`
- `FRESH ≥ 1`

## 4. 无效（`UNASSERTABLE/4`，不猜）

`CLIENT_EXC > 0`（测试自身缺陷）／没有 burst 段／缺关键字段／量门不过／恢复核不过。

## 5. 负测（判据必须具备变红能力，已跑 9/9）

`SELFTEST_CASES=9 FAILURES=0`：`green_8h` → `PASS_SOAK_8H/0`；`red_abort`、`red_assert_utf8`、
`red_null_refs`、`red_service_lost` → 全 `SOAK_RED/1`；`unassert_client_exc`、`unassert_short`、
`unassert_low_calls`、`unassert_recovery` → 全 `UNASSERTABLE/4`。
即：人为注入一次 abort 或一条 utf8 断言，判据必须判红——这是「能判红的判据」的验收点。

## 6. 纪律

- 门槛跑前写死，跑完不许改；改门槛 = 重登记 + 重签，并在判词里写明改了哪一条、为什么。
- 浸泡窗单独开，不并入 600 s 压测窗；浸泡期间 :10 归它独占。
- 浸泡跑完必须恢复基线并核 sha／`FRESH`／几何（恢复核不过就是 4，不是绿）。
