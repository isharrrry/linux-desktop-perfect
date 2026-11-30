# PM-0256/0258 窗读回通道核对（平台侧）

日期 2026-11-21 · 窗 `window-20261121-133635-pm0256-0258` · 只读核对，未改任何件

## 1. 结论

1. **推送是真发生的**：push 相 `set_state first=130 / chg=102 / fail=0`、`set_value first=34 / chg=1 / fail=0`；
   nopush 相 `push disabled by env=1`、`set_state first|chg=0`；两相 `exports set_state=` 各 1 条。
   窗内 `清空控件子树=10`、`注册控件=1272`（≈11 拍）⇒ 每拍清空+重注册之后都有推送，r2 的「每拍重推」兑现。
2. **读回通道是坏的**，不是推送失败：`runs/push/readback.txt` / `readback2.txt` 里**所有**节点
   `selectable=0 focused=0`，包括 `ctl=39`——而托管侧对它推的是 `0x000f`（含 SELECTABLE 0x2 / FOCUSABLE 0x8）。
   推过的位一个都没读到，说明读的不是被推的那份数据。
3. 因此 states 格现在是 **UNASSERTABLE（采集器错），不是 FAIL**；Value 的 `VALUE_DECLARED=0` 同理要重测。

## 2. 代码链（C 侧，仓库 head `be93e5c6…` 的源）

- `Accessible.GetState` **没有实现**：`atspi_msg_handler` 分支里没有它（`win32_atspi.c:1044-1686` 全量 member 列表，
  与 `strcmp(member,...)` 逐条对过）。实测：对 `ctl_39` 调 `GetState` →
  `org.freedesktop.DBus.Error.UnknownMethod: Method "GetState" ... doesn't exist`。
- states 只在 **Cache.GetItems** 的批量应答里：`win32_atspi.c:976-996`（`st0` 基底常量 + `has_semantic` 时叠语义位）。
- 该接口只挂在 `/org/a11y/atspi/cache`（`#define WPF_ATSPI_PATH_CACHE`、分支在 `:1044`），
  **不在 app root**：对 `/org/a11y/atspi/accessible/wpf` 调 `Cache.GetItems` → 同样 `UnknownMethod`（实测）。
- 正确调用（现役实例实测 rc=0、应答 44,101 B、含全部节点）：
  ```
  gdbus call --address unix:path=/run/user/1000/at-spi/bus --dest org.a11y.atspi.SourceTree \
    --object-path /org/a11y/atspi/cache --method org.a11y.atspi.Cache.GetItems
  ```
  应答条目顺序：`(accessible_ref, application_ref, parent_ref, index, child_count, interfaces,
  name, role, description, states[2×uint32])`；目标行看 `states[0]` 的 **bit 23 (SELECTED)** / bit 22 (SELECTABLE)。
- **不发状态信号**：契约注释写明「全量覆盖（set）；只写节点表、不发 D-Bus 信号」（`win32_atspi.c:2078-2081`）
  ⇒ libatspi 侧状态集只在枚举时从 GetItems 取一次，之后不会自己刷新。
- 采集器把读不到吞成 0：`qa-0256-collect.py:71-78` `_state()` 的 `except → (False,False,False)`；
  窗内日志能看到客户端**真的发出了** `member=GetState ... path=.../ctl_39`（handler 打到 `:1086` 后被拒），
  于是 43 次采样全 0 是采集器对 UnknownMethod 的默认值，不是读数。
- `GetInterfaces` 是活的（`:1325`），实测对 `ctl_39` 返回 3 个接口（Accessible/Action/Component，旧件无 Value）
  ⇒ Value 格应当用它直接读，不要用 pyatspi 的缓存接口列表。

## 3. 另一个必须先排掉的（不属本件缺陷）

`app-x10.log` 里 **12/12 次启动**都是 `[ATSPI] request_name rc=1 (0=PRIMARY 1=IN_QUEUE ...)`，
即 app 当时不是 `org.a11y.atspi.SourceTree` 的 primary owner（`:287-296` 的日志）。
现查 `GetNameOwner` 解析到当前 pid（`GetConnectionUnixProcessID ' :1.17392'` → 2935075），
说明名字是在**进程内另一条连接**上（或旧实例残留），窗口时刻若有第三个连接占着名字，
客户端会读到另一个对象图——与「所有节点 selectable=0」现象一致，必须先核。

## 4. 给下窗的最少改法（不换件、不改判据门槛）

- 点击后重新拉一次 `Cache.GetItems`（上面的命令），解析目标 `ctl_39` 的 `states[0]`；
  两次采样间隔 ≥3 s 的要求不变，只是采样通道换成 GetItems。
- Value：对收到 `set_value … max>0` 的节点直接调 `Accessible.GetInterfaces`，看是否含 `org.a11y.atspi.Value`。
- 开窗前先确认 `request_name rc=0`，并在窗里记 `GetNameOwner` / `GetConnectionUnixProcessID` 两个读数。

## 5. 未观测 / 不改的东西

- 本记录没有重跑窗口、没有换件、没动 app 与 FX 目录；所有读数来自窗目录文件与现役实例的只读查询。
- 「GetItems 里 ctl_39 的 states 在第 23 位」这一条**尚未在推过的实例上实测**（现役是回滚后的旧件），
  只证明了通道存在且可调；位号来自 `win32_atspi.c:985` 的代码链。
