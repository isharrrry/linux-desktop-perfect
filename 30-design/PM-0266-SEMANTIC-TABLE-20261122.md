# PM-0266 语义位「写了读不到」代码链定性（2026-11-22 10:33–11:05）

## 0. 结论

**不是两张表。** `set_state` 写与 `GetState`/`Cache.GetItems` 读的是**同一张节点表 `g_nodes`、同一个字段**（`semantic_flags` / `has_semantic`），位定义两边也一致。实测却 112/112 全基线，说明**读的时刻该字段已是 0**——断点在「注册清位 + 读取侧无锁」。

## 1. 代码链（file:line，冻树 `8458a1b2…` / 2,252 行）

写入路径：
- `win32_atspi.c:2220` `wpf_atspi_set_state(hwnd, ctl_id, flags)`
- `:2222` 未定义位 ⇒ 返回 -1；`:2225` 持 `g_nodes_lock`
- `:2226` `atspi_ctl_lookup_locked(hwnd, ctl_id)`：`:2213` `parent = atspi_node_find(hwnd)`，`:2216` `snprintf(path,"%s/ctl_%d", parent->path, ctl_id)`，`:2217` `atspi_node_by_path(path)`
- `:2228-2229` `n->semantic_flags = flags; n->has_semantic = 1;`

读取路径：
- `:1190` `n = atspi_node_by_path(path)`（handler 顶部，**未持 `g_nodes_lock`**）
- `:1217-1228` `GetState` 分支 → `:1223` `atspi_states_of(n, &gs0, &gs1)` → `:1227` 回 `au [gs0, gs1]`
- `:917-937` `atspi_states_of`：基线 `0x43200100`（`:919-920`），**只有 `:924 if (n && n->has_semantic)` 才按 `sf` 置语义位**（`:926-933`）
- `Cache.GetItems` 同源：`:987`/`:1099` 同一函数

位定义（两边一致，核对过）：
- 托管 `UiaBridge.cs:42-44`：`ST_SELECTED=0x0001, ST_SELECTABLE=0x0002, ST_FOCUSED=0x0004, ST_FOCUSABLE=0x0008, ST_EXPANDED=0x0010, ST_COLLAPSED=0x0020, ST_CHECKED=0x0040, ST_EXPANDABLE=0x0080`
- C 映射 `:926-933`：对应 bit 23/22/12/11/10/5/4/9

清位点（两个）：
- `:2022-2023` **每次 `register_control` 都清** `has_semantic=0; semantic_flags=0`
- `:2049` `wpf_atspi_clear_controls` 里 `memset(&g_nodes[i], 0, sizeof(...))`（整节点清零）

## 2. 实测与代码的矛盾点

- `setstate-log.txt` 152 条 `set_state` 全部 `rc=1`，且有 `chg`（如 `ctl=37 0x0000→0x000a`、`ctl=41 0x000a→0x000e`）⇒ **写入成功、位值在变**。
- 注册与推送在日志里逐条紧邻（`注册控件 ctl_N` 下一行即 `set_state ctl=N`），说明「清位→置位」在同一拍内完成。
- 但 `t5c` 的 112 个 `ctl_1..ctl_102` 的 `CACHE_STATE` 与 `GETSTATE_STATE` **全部 `0x43200100`**。

⇒ 代码上唯一能让「写成功、读为基线」成立的，是**读发生在该节点被清之后、被重推之前的窗口**。该窗口由两点放大：
1. 存在**每拍全树重建**（`clear_controls` + 104 次 `register_control`，日志 1,328 条注册 ≈ 12 拍）。
2. **handler 读取侧不持 `g_nodes_lock`**（`:1108-1191` 无锁），而写侧 `:2225`、注册、`clear_controls` 都持锁 ⇒ 读取可与 `memset`/清位并发。

## 3. 修法候选与代价

- **修法 A（推荐）**：读侧加锁 + 清位收敛
  1. `atspi_msg_handler` 在 `:1190` 取 `n` 处加 `g_nodes_lock`，所有 return 路径解锁（handler 有多个提前 return，需逐条处理）；
  2. 去掉 `:2022-2023` 的注册清位，改为只在 `clear_controls`（已有 `memset`）清一次。
  代价：C 2 处约 8 行 + 构建 + 同窗 112 对复验 + 回滚，约 1 小时。风险：加锁会短暂阻塞 D-Bus 线程（持锁区间需只覆盖查找+取值）。
- **修法 B（最小）**：只加读侧锁，不动清位。约 20 分钟。若根因是竞争可解，若根因是「推送与注册跨拍」则无效。
- **修法 C（先诊断，20 分钟）**：插桩件在 `GetState` 处打印 `has_semantic` / `semantic_flags` / `g_node_count`，一窗确认后再选 A/B。**建议先跑 C，避免盲改。**

## 4. 未观测

- `set_state` 与 `register_control` 实际是否同一拍（日志顺序可能受 stderr 缓冲影响）——需插桩时间戳确认。
- `atspi_node_by_path` 在并发 memset 下是否可能返回半初始化节点（未插桩）。
- 现役/候选件均未在 `:10` 之外复现该窗口；本轮只读代码与既有读数，未改任何件。

## 5. 件

- 源码：冻树 `pm0266-getstate-tree-20261121/native-shim/src/win32_atspi.c` = `8458a1b2…` / 2,252 行（本地副本 sha 核对一致）。
- 托管源码：`pm0256/managed/src/UiaBridge.cs` = `5efd983b…` / 835 行。
- 读数：`win-combo-20261122-103141/setstate-log.txt`（152 条 set_state/1,328 条注册）、`t5c-cache-getstate-pairs.out`（112 对）。
