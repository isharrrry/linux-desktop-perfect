# PM-0271 空 path 竞态：压测判据与取数契约 v3（质量，2026-11-22；预登记，跑前生效）

v1（`60a32b9e…` 契约 / `c3cbd111…` 判词器 / `8bdbec81…` 客户端）与
v2（`4488f586…` / `19c096eb…` / `0bc744c7…`）留档，本 v3 不覆盖它们。

## 0. 为什么出 v3（运维 stop 报障，600 s 窗没开）
v2 客户端 `0bc744c7…` 的 `find_app` 调 `call_sync` 少传 `Gio.DBusCallFlags.NONE`：
`5000` 落进 flags 槽 → `TypeError: Expected a Gio.DBusCallFlags, but got int` →
被 `except` 吞成 `SERVICE_LOST=1` → cache 线程直接 return →
`CALLS=0 / REFS=0 / NULL_CHILD_REFS=0 / SERVICE_LOST=1`。
后果比不压测更糟：**旧件假红**（`service_lost>0`）、**新件必判 `NEW_STILL_ABORTS/1`**。
这一条是测试自身的缺陷，不能变成被测件的问题。

## 1. v3 四处改动（负载形状、判定串、红绿定义、最低量一字不动）
1. **`call_sync` 参数重核**：全件只有 2 处 `call_sync` + 1 处 `new_for_address_sync`，
   按 9 元签名逐个核；`find_app` 补 flags。客户端自测 `find_app_argc9`/`find_app_flags_slot`/
   `find_app_timeout_slot`/`find_app_cancellable_slot` 四条钉死这件事。
2. **`CLIENT_EXC` 与 `SERVICE_LOST` 分开**（硬约束）：
   - 任何 Python 异常都进 `CLIENT_EXC`，**绝不再进 `SERVICE_LOST`**；
   - `SERVICE_LOST` 只认 `GLib.Error` 且错误名 ∈ `ServiceUnknown`/`NameHasNoOwner`/`NoReply`/`not provided`；
     「非 GLib 异常带 ServiceUnknown 字样也不算服务丢失」有自测钉住；
   - 分项只做取证：`CLIENT_EXC_LOCAL`（本地代码/签名错，v2 的 TypeError 属这类）、
     `CLIENT_EXC_REMOTE`（pyatspi 侧非 GLib 异常）；判据只看 `CLIENT_EXC` 总数；
   - 节点在 1 Hz 树变中被销毁的陈旧引用异常单列 `STALE_NODE`，只记 FACT。
3. **线程顶层兜住**：任一驱动线程整个死掉 ⇒ `THREADS_DIED+1` 且 `CLIENT_EXC+1`。
   v2 的失败形态正是「线程无声 return」，外面只看得到 `CALLS=0`。
4. **掉线不再直接 return**：被测件崩了之后窗脚本会把它拉起来，客户端等它回来接着打
   （`RECONNECTS` 记回接次数）。理由：不重连的话红窗一崩，调用量被截断（<20 万），
   最低量门与公平门会把**红证据**判成 `UNASSERTABLE`。这一条只增负载、不放松任何门槛。
   `SERVICE_LOST` 按**掉线事件**计：一次掉线只加 1，接回来之后才允许再计。

## 2. 新增门（v3，只加测试有效性，不加也不减被测件门槛）
| 门 | 判 | 理由 |
|---|---|---|
| `client-stats.txt` 缺 `CLIENT_EXC` 字段 | `UNASSERTABLE/4` | 是 v2 客户端产物，不可判（v1 窗的旧数据按此判 4，不判红） |
| `CALLS == 0` | `UNASSERTABLE/4` | 客户端没打起来，这一窗什么都没测 |
| `CLIENT_EXC > 0` | `UNASSERTABLE/4` | 客户端自身异常：既不许判失败，也不许判成功 |

优先级：证据齐全 → 形状 → **测试有效性** → 最低量 → 公平 → 红/绿。
测试没跑起来，不该被报成「量不够」。

## 3. 计数口径（沿用 v2，写死）
- `TRAVERSE_CALLS` = `Cache.GetItems` 次数 + 每节点 3 次（role/name/states）+ 子节点枚举次数。
- `NULL_CHILD_REFS` = `Cache.GetItems` 返回项里「非 root 项」的 own path 或 parent 等于
  `/org/a11y/atspi/null` 的次数（root 的 parent 天生 null，排除）。自测 `countrefs_root_not_counted` 钉住。
- `SERVICE_LOST` = 掉线事件数（见 §1.4）。`UNKNOWN_METHOD` 只记 FACT、不入判定。

## 4. 门槛（与 v2 完全相同，未动）
每件 ≥600 s、`TRAVERSE_CALLS` ≥200000、`TRAVERSE_THREADS` ≥2、`TREE_CHANGES` ≥150；
同负载：时长差 ≤10%、调用差 ≤20%；`LOAD_SHAPE` 必须是 `pyatspi-fulltree-v2`。

## 5. 判定（与 v2 完全相同，未动）
`PASS_RACE_FIXED/0` / `NEW_STILL_ABORTS/1` / `TEST_NOT_RED/4` / `DEFENSE_TRIGGERED/4` /
`UNASSERTABLE/4`；末行单一个 `EXIT=`。旧件不红 ⇒ 整轮判 4，不许拿新件绿顶结论。

## 6. 开窗前置（运维，比 v2 多一条）
- **5 s 烟测门槛**：`CALLS > 0` **且** `CLIENT_EXC == 0`；任一条不满足直接停，不开 600 s 窗。
  （v2 只卡了 `CALLS>0`，但 v2 的坏法恰好是 `CALLS=0`；`CLIENT_EXC=0` 这条能提前发现
  「能打起来但一直在抛异常」这一类。）
- 烟测通过后旧件先跑 600 s；红了再跑新件 600 s；不红就停，把「压测无法复现」写进结论。
- 窗结束必须恢复目标终态（managed `cd9b633b…`、shim `ac1ac2ec…`）并核 sha／`FRESH`／几何。

## 7. 输入三件（与 v2 同字段，客户端多出的键为附加，不影响既有解析）
`run.txt`（`LOAD_SHAPE`/`PIECE_SHA`/`RUN_SECONDS`/`TRAVERSE_THREADS`/`TRAVERSE_CALLS`/`TREE_CHANGES`）、
`client-stats.txt`（`CALLS`/`REFS`/`NULL_CHILD_REFS`/`ERRORS`/`UNKNOWN_METHOD`/`SERVICE_LOST`/`ELAPSED` 顺序不变，
其后追加 `CLIENT_EXC` 等新键）、`app-abort.txt`（本段 delta 里 grep `_dbus_check_is_valid_path`，空文件=0）。

## 8. 自测（判据必须具备变红能力，已跑）
- 判据 v3 `--selftest`：9/9（`green_fixed`/`unassert_not_red`/`red_new_aborts`/`defense_triggered`/
  `unassert_fairness`/`unassert_volume`/`unassert_shape`/`unassert_client_exc`/`unassert_calls_zero`）。
- 变异检验（判据）：去掉 `CLIENT_EXC` 门 → `unassert_client_exc` 转 `PASS_RACE_FIXED`、FAIL；
  去掉 `CALLS==0` 门 → `unassert_calls_zero` 转 `PASS_RACE_FIXED`、FAIL；
  去掉形状门 → `unassert_shape` 转 `PASS_RACE_FIXED`、FAIL。
- 客户端 v3 `--selftest`：20/20；变异检验（客户端）：还原 v2 的缺 flags 写法 → `find_app_argc9` FAIL（`argc=8`）；
  非 GLib 异常算服务丢失 → `classify_non_glib_never_service` FAIL；root 的 null parent 计入 → `countrefs_root_not_counted` FAIL。
