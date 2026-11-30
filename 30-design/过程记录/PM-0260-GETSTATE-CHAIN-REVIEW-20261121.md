# PM-0260 GetState 消费者链复核（系统与底层，2026-11-21 23:4x）

## 结论
「接口在 + 消费方不走」不成立；实测是 **「接口不在 + 消费方走」**：
- 真实消费方 pyatspi 2.38.2 / libatspi 2.44.0 的 `getState()` 对**每个**节点都发
  `org.a11y.atspi.Accessible.GetState`（探针 2：7 个节点 7 次调用）。
- 应用侧没有 GetState 实现：`grep -rn 'GetState' 40-build/native-shim/src` → **0 条**
  （现役 shim `17538e0d…`，源码 HEAD `baa099c`）。
- 总线逐字回 UnknownMethod：
  `error ... sender=:1.97 ... error_name=org.freedesktop.DBus.Error.UnknownMethod`
  `string "Method \"GetState\" with signature \"\" on interface \"org.a11y.atspi.Accessible\" doesn't exist"`
- 消费侧结果：pyatspi 读到每个节点 `states=[DEFUNCT]`（root + 6 子节点，7/7）。
⇒ 对真实消费方，**状态通道是断的**；状态只能从 `Cache.GetItems` 的 states 字段拿（另一读法，不改变本结论）。

## 证据
- 版本：`libatspi2.0-0 2.44.0-3`、`python3-pyatspi 2.38.2-1`（`dpkg -l`）
- 符号：`atspi_accessible_get_state_set` 存在；`strings libatspi.so.0` 含 `GetState` 与 `GetItems`
- 探针 1（`dbus-probe-234046/`）：GetState=1、GetItems=3、GetChildren=1、GetChildAtIndex=1
- 探针 2（`dbus-probe2-234106/`）：GetState=7（root+6 子）、GetItems=3、GetChildAtIndex=7；pyatspi 输出 7 节点全 `DEFUNCT`
- 探针 3（`dbus-probe3-234123/`）：抓到 UnknownMethod 原文；`GetApplicationBusAddress` 同样 UnknownMethod
- 应用实例：`:10` pid `3386266`，a11y bus `unix:path=/run/user/1000/at-spi/bus`

## 对判法的建议（交质量/大肥鱼定）
- 本条属「接口不在」档，不能按「接口在、消费方未观测」给 PASS。
- 红灯条件建议：真实消费方 pyatspi 取 states 得到 `DEFUNCT` 或收到 `UnknownMethod`。
- 备注：本旁证只读（`dbus-monitor` + pyatspi 查询），未改 `:10` 窗口/FX/配置。

## 复现
1. `ADDR=$(tr '\0' '\n' < /proc/<app_pid>/environ | grep ^AT_SPI_BUS_ADDRESS= | cut -d= -f2-)`
2. `dbus-monitor --address "$ADDR" "type='error'" &`
3. `AT_SPI_BUS_ADDRESS="$ADDR" python3 -c "import pyatspi; d=pyatspi.Registry.getDesktop(0); print(d.getChildAtIndex(0).getState().getStates())"`
4. 期望看到 UnknownMethod（GetState）与 `[ATSPI_STATE_DEFUNCT]`