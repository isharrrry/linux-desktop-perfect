# PM-0271 空 path 竞态：压测判据与取数契约 v4（质量，2026-11-22；预登记，跑前生效）

v1（`60a32b9e…`/`c3cbd111…`/`8bdbec81…`）、v2（`4488f586…`/`19c096eb…`/`0bc744c7…`）、
v3（`e0acb7e6…`/`3810ebc2…`/`0dd2b98d…`）全部留档，本 v4 不覆盖它们。
**生效规则（大肥鱼 16:0x 定死）**：以最近一次签字的那一组为准，旧组只在历史窗里有效。

本版三件：
- 客户端 `pm0271-race-stress-client-v4.py` = `fe469f7d…` / 604 行
- 判据 `pm0271-race-stress-judge-v4.py` = `e228c01e…` / 356 行
- 本契约

## 0. 为什么出 v4（v3 被自己的 5 s 门槛拦下一次）
v3 快速验证在 `win-stress-20261122-160237/fastverify/` 报 `CLIENT_EXC=1`、`CALLS=9271`，
样本 `AttributeError: 'NoneType' object has no attribute 'getRoleName'`（3 次 5 s 触发 1 次）。
根因：树变时 `getChildAtIndex(i)` 会返回 None（节点在两次 IPC 之间被摘掉），v3 把 None 压栈、
随后对 None 调 `getRoleName()`，被记成客户端缺陷。600 s 窗里树变更密，判据必判 `UNASSERTABLE`。
**这是树变的正常伴随现象**，既不是被测件缺陷，也不是客户端缺陷。

## 1. v4 改动（判定串、门槛、红绿定义一字不动）
1. `None` 子节点（以及 `getState()` 返回 None、`getDesktop` 返回 None、枚举里混进 None）
   **跳过并计 `STALE_NODE`，不进 `CLIENT_EXC`**；遍历体抽出 `walk_tree()`，四处 None 兜口。
2. `STALE_NODE` **只记 FACT、不算红**：树变时节点被摘掉本来就会返回 None，拿它判红就是假红。
   判据把旧件、新件的 `STALE_NODE` 各自单列（`OLD … stale_node=N` / `NEW … stale_node=N`）。
3. 其它异常照旧进 `CLIENT_EXC`（`AttributeError` 等语言级/签名错仍是客户端缺陷，门槛不变）。

## 2. 预登记：STALE_NODE 差值只在「离谱」时出一行 FACT
`FACT STALE_NODE_SKEW OLD=<n> NEW=<n> 比值=<r>` 的触发条件（写死，事后不改）：
`OLD>0 且 NEW>0 且 max>=1000 且 |OLD-NEW|/max>=0.5`。
**只记 FACT，不参与任何判定**；不出这行不等于没问题，只是两件差不多。

## 3. 沿用 v3/v2 的门（未动）
- 测试自身有效性：`client-stats.txt` 缺 `CLIENT_EXC`、`CALLS=0`、`CLIENT_EXC>0` ⇒ `UNASSERTABLE/4`。
- 形状门：`LOAD_SHAPE` 必须是 `pyatspi-fulltree-v2`。
- 最低量：每件 ≥600 s、`TRAVERSE_CALLS` ≥200000、`TRAVERSE_THREADS` ≥2、`TREE_CHANGES` ≥150。
- 同负载：时长差 ≤10%、调用差 ≤20%。
- 判定串：`PASS_RACE_FIXED/0` / `NEW_STILL_ABORTS/1` / `TEST_NOT_RED/4` /
  `DEFENSE_TRIGGERED/4` / `UNASSERTABLE/4`；末行单一个 `EXIT=`。
- 旧件不红 ⇒ 整轮 `TEST_NOT_RED/4`，不许拿新件绿顶结论。
- 新件 `NULL_CHILD_REFS>0` 且 `abort=0` ⇒ `DEFENSE_TRIGGERED/4` + FACT，不算绿。

## 4. 计数口径（沿用，写死）
- `TRAVERSE_CALLS` = `Cache.GetItems` 次数 + 每节点 3 次（role/name/states）+ 子节点枚举次数
  （v4 起：`getChildAtIndex` 返回 None 也算一次枚举调用，因为 IPC 确实发生了）。
- `NULL_CHILD_REFS` = `Cache.GetItems` 返回项里「非 root 项」的 own path 或 parent 等于
  `/org/a11y/atspi/null` 的次数。`SERVICE_LOST` = 掉线事件数。
- `STALE_NODE` = 遍历中遇到「节点/状态对象已被摘掉」的次数，**只记 FACT**。
- `UNKNOWN_METHOD` 只记 FACT、不入判定。

## 5. 开窗前置（未变）
5 s 烟测必须 `CALLS>0` 且 `CLIENT_EXC=0` 才开 600 s；烟测绿只证取数通道通，不证竞态存在与否。
旧件 `ac1ac2ec…` 先跑 600 s，红了再跑新件 `abfcd54f…`；不红即停、记「压测无法复现」。
收窗必须恢复目标终态（`ac1ac2ec…` + `cd9b633b…`）并核 sha／`FRESH`／几何。

## 6. 自测（判据/客户端都必须能变红，已跑）
- 客户端 v4 `--selftest`：26/26（新增 `walk_none_child_stale`、`walk_none_child_not_client_exc`、
  `walk_calls_counted`、`walk_state_none_stale`、`walk_attr_error_still_client_exc`、`walk_depth_respected`）。
  变异：去掉 None 兜口 → `stale_node=0/client_exc=1`，两条转 FAIL（正是 16:02 的现场）；
  去掉 `AttributeError` 归类 → `walk_attr_error_still_client_exc` FAIL；
  去掉 `getState()==None` 兜口 → `walk_state_none_stale` FAIL。
- 判据 v4 `--selftest`：11/11（新增 `stale_skew_fact_only`、`stale_small_no_fact`）。
  变异：`STALE_NODE` 计入新件红 → `PASS_RACE_FIXED` 转 `NEW_STILL_ABORTS`（证明「不许拿它判红」）；
  差值永不触发 → `stale_skew_fact_only` FAIL；差值总是触发 → `stale_small_no_fact` FAIL。
