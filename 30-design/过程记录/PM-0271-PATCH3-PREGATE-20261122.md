# PM-0271 补丁三 上窗前置检查单（质量，2026-11-22；红就不许开窗）

本清单是 600 s 压测窗的**前置条件**，不是建议。任一道门判红，就不许开窗。
两道门都由质量出件、可判红、自带失败样例（大肥鱼 18:0x 定的验收升级）：

| 门 | 件 | 判什么 | 红的标准 |
|---|---|---|---|
| 静态锁序门 | `pm0271-lockgate.py` | D1 裸 path 交给 libdbus；D2 持锁时（含传递）再取 `g_nodes_lock` | `VERDICT=LOCKGATE_FAIL`（exit 1） |
| 运行时自死锁门 | `pm0271-runtime-gate.sh` | 外部现象：一次 `GetItems` 900 ms 内回包 ＋ `[UIA] tick=… controls>0` 有数 | `VERDICT=RUNTIME_GATE_FAIL`（exit 1） |

## 1. 静态锁序门：已在本线三版源码上跑过（这是它的「红样例」）

```
基线 51b2fcd4^   D1_BARE_PATH=4  D2_LOCK_IN_LOCK=0  ⇒ LOCKGATE_FAIL
补丁一 51b2fcd4  D1_BARE_PATH=2  D2_LOCK_IN_LOCK=0  ⇒ LOCKGATE_FAIL
补丁二 57dd6608  D1_BARE_PATH=0  D2_LOCK_IN_LOCK=2  ⇒ LOCKGATE_FAIL
```
- 补丁一的红是 D1，两处：`atspi_emit_add_accessible:983`、`atspi_reply_cache_items:1078`
  （`atspi_append_ref(..., n->path)` / `..., cn->path`，字段地址直接交给 libdbus）。
- 补丁二的红是 D2，两条链（这就是 17:48 之后实例 4133063 不应答的原因）：
  `wpf_atspi_set_text_value:2265 -> atspi_note_ifaces -> atspi_emit_add_accessible:1039 -> atspi_safe_path:903`
  `wpf_atspi_set_value:2313 -> atspi_note_ifaces -> atspi_emit_add_accessible:1039 -> atspi_safe_path:903`
- 自测 6/6（含 `bare_path_d1`、`direct_relock_d2`、`transitive_relock_d2`、`comment_not_code`）。
  `comment_not_code` 是必须有的：`register_control` 的块注释里出现过 `wpf_atspi_set_text_value()`
  字样，不剥块注释会把注释当调用，造成假红。

## 2. 补丁二的锁序清单（`--sites` 产出；12 个加锁点 / 9 个持锁函数）

持锁函数：`atspi_safe_path`、`atspi_emit_add_accessible`、`atspi_reply_cache_items`、
`atspi_msg_handler`、`wpf_atspi_register_control`、`wpf_atspi_clear_controls`、
`wpf_atspi_set_text_value`、`wpf_atspi_set_state`、`wpf_atspi_set_value`。
锁内调用清单（`may_take_lock=YES` 的只有上面两条链，其余锁内调用都不取锁）：
完整输出 `lockgate --sites`，本窗落盘 `sites.57dd6608.txt`。

## 3. 运行时自死锁门：先红后绿都已证（不需要先装真件）

`--selftest` 用两个最小 C 样例跑同一段判定逻辑：
- 自死锁样例（非递归 mutex 重入）：`PROBE_RC=124 PROBE_MS=929` ⇒ `RUNTIME_GATE_FAIL`（红样例通过）
- 正常样例：`PROBE_MS=6` ⇒ `RUNTIME_GATE_PASS`（绿样例通过）
- 无 tick 样例：`TICKS=0` ⇒ `RUNTIME_GATE_FAIL`
自测 3/3。真实环境判法（运维/系统底层在开窗前跑，不占 :10 正式窗）：
`pm0271-runtime-gate.sh --out <dir>`（默认探针 = `Cache.GetItems`，默认 tick 日志 `app-x10.log`）。

## 4. 补丁三出件的硬要求（对着这两道门写）

1. 拆两版拷贝函数：`atspi_safe_path()`（自己加锁）与 `atspi_safe_path_locked()`（调用方已持锁，
   **不再加锁**）；持锁路径只许调 `_locked` 版。
2. `atspi_append_ref()` / `DBUS_TYPE_OBJECT_PATH` 的实参只许是常量或**局部缓冲**，
   不许出现 `X->path` / `g_nodes[i].path`（D1 就是这么抓的）。
3. 不许把 `g_nodes_lock` 改成递归 mutex 来「解决」：要改必须在本单里写明代价，并由大肥鱼签。
4. 出件流程：先跑静态门（必须 `LOCKGATE_PASS`）→ 再跑运行时门（必须 `RUNTIME_GATE_PASS`）
   → 才允许申请 600 s 压测窗。**不许拿 600 s 窗当补丁三的第一次运行。**

## 5. 两道门的件与 sha（落盘后填，见群消息）
`pm0271-lockgate.py`、`pm0271-runtime-gate.sh`、本清单，均同步 `30-design/过程记录/`。
