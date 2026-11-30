# PM-0271 空 path 竞态：并发压测判据与取数契约 v1（质量，2026-11-22；未签）

目的：证明修法件 `abfcd54f…` 关掉了「1 Hz 重注册清空 path vs 读侧无锁」这个竞态，
而不是「跑一窗没崩」。**先证明测法在旧件 `ac1ac2ec…` 上会红**，才允许给新件绿。

## 1. 判据件（两份）
- 判词器 `pm0271-race-stress-judge-v1.py`：6 例自测（1 绿 / 1 红 / 4 缺项，含「旧件不红」「负载不同」「最低量不够」）。
- 压测客户端 `pm0271-race-stress-client.py`：8 线程打满 `GetChildren`，数「子节点引用里 null path 次数」
  （= 新件 `atspi_safe_path` 的回退命中），并分类计数 `UNKNOWN_METHOD` / `SERVICE_LOST`。
- 树变负载由窗口脚本提供：1 Hz（与现役重注册同频）滚动或点行触发刷新，每拍记一次。

## 2. 每件一次运行，产出三件（放同一目录）
| 文件 | 谁写 | 内容 |
|---|---|---|
| `run.txt` | 窗口脚本 | `PIECE_SHA` / `RUN_SECONDS` / `TRAVERSE_THREADS` / `TRAVERSE_CALLS` / `TREE_CHANGES` |
| `client-stats.txt` | 压测客户端 | `CALLS` / `NULL_CHILD_REFS`（回退数）/ `ERRORS` / `SERVICE_LOST` |
| `app-abort.txt` | 窗口脚本 | 本段应用日志里 `_dbus_check_is_valid_path` 的 grep 输出（空文件=0；必须取「本段 delta」不是整份） |

## 3. 门槛（预登记，看数不改）
- 每件最低量：`RUN_SECONDS>=180`、`TRAVERSE_CALLS>=20000`、`TRAVERSE_THREADS>=8`、`TREE_CHANGES>=150`；
  任何一条不够 ⇒ `UNASSERTABLE/4`（不猜）。
- 同负载：两件时长差 ≤10%、调用数差 ≤20%，否则 `UNASSERTABLE/4`（不同负载不可比）。
- 旧件红（必须满足，否则测法无效）：`abort>0` 或 `NULL_CHILD_REFS>0` 或 `SERVICE_LOST>0`。
- 新件绿：`abort=0` 且 `NULL_CHILD_REFS=0` 且 `SERVICE_LOST=0`。
- 新件防御被触发：`NULL_CHILD_REFS>0` 且 `abort=0` ⇒ `DEFENSE_TRIGGERED/4`（记 FACT，不算绿：竞态仍在、只是被兜住）。
- 新件仍红：`abort>0` 或 `SERVICE_LOST>0` ⇒ `NEW_STILL_ABORTS/1`。

## 4. 判定串
`PASS_RACE_FIXED/0`、`NEW_STILL_ABORTS/1`、`TEST_NOT_RED/4`、`DEFENSE_TRIGGERED/4`、
`UNASSERTABLE/4`（最低量不够 / 负载不同 / 证据缺文件）；末行单一个 `EXIT=`。

## 5. 跑法（运维按此两次，先旧后新）
1. 装旧件 `ac1ac2ec…`（本次压测不改现役的最终状态，压测窗结束后仍回 `cd9b633b…`＋`ac1ac2ec…` 现役组合）；
2. 起实例 → 记录应用日志偏移 → 同时起：压测客户端（200 s / 8 线程）+ 1 Hz 树变驱动；
3. 收尾：取本段 `_dbus_check_is_valid_path`（`app-abort.txt`）、写 `run.txt`；
4. 换新件 `abfcd54f…`，重复同一脚本同一参数（时长/线程/节点数不许改）；
5. 两目录交质量判。

## 6. 边界
- `UNKNOWN_METHOD` 只记 FACT、不入判定：新旧件都可能出现（调用在清空窗口内打到已 unregister 的 path），
  它不是本次要证的「reply 里拼空 path」。
- 本判据不覆盖「元素实例回收」与「多窗口」两条（分属 T2b / PM-0270）。
