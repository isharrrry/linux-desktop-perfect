# PM-0260 `GetState` 真实消费方证据链（2026-11-21 23:41–23:43）

## 0. 结论

**接口在，且消费方走这条路。** `pyatspi` 取 states 时，libatspi 2.44.0-3 真实发出 `org.a11y.atspi.Accessible.GetState`：反汇编、绑定层、总线抓包三条互相印证。

## 1. ① libatspi 实现路径与版本

- 包：`libatspi2.0-0 2.44.0-3`；库文件 `/usr/lib/x86_64-linux-gnu/libatspi.so.0.0.1`（231,808 B，sha256 `e1df4852…`）。
- 导出符号只有 `atspi_accessible_get_state_set`（`0x1e7a0`），**没有** `atspi_accessible_get_state`。
- 反汇编 `0x1e7a0`：
  - `0x1e7d4` `mov $0x10,%esi` + `call _atspi_accessible_test_cache` —— 检查缓存位 `0x10`；
  - `0x1e7e3` `jne 0x1e879` —— **命中缓存直接返回，不发 D-Bus**；
  - `0x1e7fc` `lea 0x28b40(%rip),%rdx` —— 该地址的字符串正是 `GetState`（`.rodata` `0x28b40`），随后 `call _atspi_dbus_call_partial`（`0x1cef0`）；
  - 回包后 `call _atspi_dbus_set_state`（`0x1e6c0`）+ `call _atspi_accessible_add_cache`（`0x17d90`，mask `0x10`）。
- ⇒ 未命中缓存时，libatspi 走 `GetState`；命中缓存则完全不发调用。

## 2. ② pyatspi 绑定层

- 文件：`/usr/lib/python3/dist-packages/pyatspi/Accessibility.py:127`：`Atspi.Accessible.getState = Atspi.Accessible.get_state_set`。
- `/usr/lib/python3/dist-packages/pyatspi/state.py:141`：`StateSet_getStates`（把 `au` 转成 `StateSet`）。
- ⇒ `pyatspi.Accessible.getState()` → `Atspi.Accessible.get_state_set()` → libatspi `atspi_accessible_get_state_set`。

## 3. ③ 真实取数（不是直调）

- 环境：`:10` 现役实例（`Xvfb 3386190`），a11y 总线 `unix:path=/run/user/1000/at-spi/bus`。
- 方法：`dbus-monitor --address <bus> "type='method_call'"` 抓包，同时在同一条总线上用 `pyatspi.Registry.getDesktop(0)` 枚举并对 2 个 child 调 `getState()`。
- 抓包统计（`mon-all.log`，25 次 method_call）：
  - `member=GetState` **2 次**：`time=1795275681.849069`/`.849883`，`sender=:1.103 -> destination=org.a11y.atspi.SourceTree`，`path=…/win_200001`、`…/win_200002`，`interface=org.a11y.atspi.Accessible`；
  - `member=GetItems` 3 次（`org.a11y.atspi.Cache`，枚举预热）；
  - `GetChildAtIndex` 3、`GetRole` 2、`GetChildren` 1、`Get` 4。
- pyatspi 侧输出：`APPS=1`（`SourceTree`）、`children=9`、`child0/child1` 取到 `states=[ATSPI_STATE_DEFUNCT]`。
- ⇒ 两次 `GetState` 与两次 `getState()` 调用一一对应；消费方**没有**只读 `Cache.GetItems` 的 states。

## 4. 边界（未观测）

- 只验了 `pyatspi` 一条消费链；其他 AT-SPI 客户端（如 orca）未测。
- 抓到的两个 child 状态为 `ATSPI_STATE_DEFUNCT`（旧窗口帧）：调用成功但目标失效，行为不覆盖有效业务节点。
- 缓存效应存在：若 `Cache.GetItems` 的 states 事先进入 libatspi 缓存（mask `0x10`），后续 `getState` 不发 D-Bus。本窗未发生。
- `:10` 前后一致：`X10_PID=3386190`、`X10_RC_AFTER=0`。

## 5. 件

- `getstate-trace-20261121-234119/mon-all.log` = `49457b6e…`；`pyatspi.log` = `1571c075…`。
- 反汇编脚本 `pm0260-disasm2.sh`；抓包脚本 `pm0260-getstate-trace.sh`；探测脚本 `pm0260-pyatspi-probe.py`。
