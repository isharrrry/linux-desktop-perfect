# PM-0271 空 path 竞态：压测判据与取数契约 v2（质量，2026-11-22；预登记，跑前生效）

v1（`60a32b9e…` 契约 / `c3cbd111…` 判词器 / `8bdbec81…` 客户端）留档。
本 v2 只做两件事：**换负载形状**（v1 形状压不红，已判 `TEST_NOT_RED/4`）＋**提高最低量**。
判定串、优先级、红绿定义**一字不动**，不放宽任何一条。

## 1. 新负载形状（预登记，跑完不许改）
- 形状名：`LOAD_SHAPE=pyatspi-fulltree-v2`（`run.txt` 必须写，判据不符即判 4）
- 两条线程并行、共 600 s：
  - T1 标准 pyatspi 全树遍历：每轮重取 desktop → 找 app → DFS 到深度 12，
    逐节点 `getRoleName()` / `name` / `getState().getStates()`（14:58 事故就是这个形状）
  - T2 `Cache.GetItems` 全表重建：不睡眠连打（一次遍历整张节点表、逐节点拼 object path，
    是撞「清空窗口」的高暴露点；v1 每 20 s 才一次，这是没压红的原因）
- 同时 1 Hz 树变驱动：沿用运维已验证的「滚动＋每 3 s F5＋每 10 s 尺寸弹跳」（稳态 clear ≈1 条/s）。
- 客户端：`pm0271-race-stress-client-v2.py`（`--secs 600 --depth 12`）。

## 2. 计数口径（写死，防事后解释）
- `TRAVERSE_CALLS` = `Cache.GetItems` 次数 + 每节点 3 次（role/name/states）+ 子节点枚举次数。
- `NULL_CHILD_REFS` = `Cache.GetItems` 返回项里「非 root 项」的 path 或 parent 等于
  `/org/a11y/atspi/null` 的次数（root 的 parent 天生为 null，排除）。
- `SERVICE_LOST` = 客户端收到 `ServiceUnknown`/`NameHasNoOwner`/`NoReply`（= 服务已死）。
- `UNKNOWN_METHOD` 只记 FACT、不入判定。

## 3. 门槛（v2 严格上升，不是改小）
| 项 | v1 | v2 |
|---|---|---|
| 每件时长 | ≥180 s | **≥600 s** |
| 调用量 | ≥20000 | **≥200000** |
| 线程 | ≥8 | ≥2（新形状单线程串行是固有形状；总负载由 600 s×20 万次兜住） |
| 树变拍数 | ≥150 | ≥150（600 s 下 1 Hz 应 ≈600） |
| 同负载 | 时长差 ≤10%、调用差 ≤20% | 同 |
| 形状 | 无 | **必须是 pyatspi-fulltree-v2** |

## 4. 判定（不改）
`PASS_RACE_FIXED/0` / `NEW_STILL_ABORTS/1` / `TEST_NOT_RED/4` / `DEFENSE_TRIGGERED/4` / `UNASSERTABLE/4`；
末行单一个 `EXIT=`。旧件不红 ⇒ 整轮判 4，不许拿新件绿顶结论。

## 5. 停手规则（大肥鱼定，只给两次机会）
- 本轮先只跑旧件：红（`abort>0` 或空 path>0 或 `SERVICE_LOST>0`）就接着跑新件；不红就停。
- 第二次仍不红 ⇒ 记「压测无法复现」，改走 8 小时浸泡＋代码层证据，不再追。
- 压测窗结束必须恢复目标终态（managed `cd9b633b…`、shim `ac1ac2ec…`）并核 sha／`FRESH`／几何。

## 6. 输入三件（放同一目录，场脚本产出）
`run.txt`（含 `LOAD_SHAPE`/`PIECE_SHA`/`RUN_SECONDS`/`TRAVERSE_THREADS`/`TRAVERSE_CALLS`/`TREE_CHANGES`）、
`client-stats.txt`（客户端产出）、`app-abort.txt`（本段 delta 里 grep `_dbus_check_is_valid_path`，空文件=0）。
