# C 侧 `78d5f37f…`（AddAccessible 通知件）独立复核

日期 2026-11-21 · 平台与服务端开发程序员 · 只读复核 + 私有 bus 实验
复核对象：`/home/links-dev/deploy-artifacts/pm0256/getstate-20261121/native-shim/bin/libwpfwin32.so`
sha256 `78d5f37f6acd8b4f4d0caf18321ae35f4c07b313e6844d4c63b04a4a0d8e22e5` / 838,936 B / mtime 14:06:43
（系统与底层交付单：`VALUE-NOTIFY-DELIVERY-20261121.md`，源 `9b65d604…` / 2,226 行）

## 0. 先纠一句口径

大肥鱼说「核 `78d5f37f…` 与**契约的** `AddAccessible` 载荷」。实测：**契约 v1.4 里没有 AddAccessible 这一节**。
`PM-0256-PM-0258-ABI-CONTRACT-v1.4-20261121.md` 全文含 `Accessible` 共 10 处，全部属于 §9（`Accessible.GetState`）
与「接口声明只三件」的说明，无一处定义 `Cache.AddAccessible`。所以本次载荷是按**两条外部事实**核的，
不是按契约核的：① libatspi 实际订阅串；② 本件自己 `Cache.GetItems` 的单条结构。建议契约 v1.5 补一节，
否则「和契约一致」这句话对这条信号无可引用。

## 1. 载荷：结构对，三处名字全对

代码链 `win32_atspi.c:949-989`（`atspi_emit_add_accessible`）：

- 信号三件套：`dbus_message_new_signal(WPF_ATSPI_PATH_CACHE, "org.a11y.atspi.Cache", "AddAccessible")`，
  常量 `WPF_ATSPI_PATH_CACHE = "/org/a11y/atspi/cache"`（`win32_atspi.c:610`）。与 libatspi 字符串逐字一致：
  `strings libatspi.so.0` → `AddAccessible`、`org.a11y.atspi.Cache`、`/org/a11y/atspi/cache` 三串都在。
- body：顶层 `DBUS_TYPE_STRUCT`，内含 `(so)(so)(so)` + `ii` + `as` + `s` + `u` + `s` + `au`
  ⇒ 签名 `((so)(so)(so)iiassusau)`，与 `Cache.GetItems` 的数组元素类型（`win32_atspi.c:1026-1027`）逐字相同。
- 接口表用 `atspi_append_interfaces()`（`win32_atspi.c:790-803`），与 GetItems 同一函数 ⇒ 不会两处漂移。
  `Value` 仅在 `n->has_value` 时追加。
- states 用 `atspi_states_of()`，与 `GetState` 同源（§9 的同一份位计算）。
- `(so)` 第一项是 `g_bus_name`，实测为 **well-known** `org.a11y.atspi.SourceTree`（`win32_atspi.c:294` 在
  `request_name` 得 PRIMARY_OWNER 后覆盖 unique name；活实例 `host_gets` 输出 `BUS_NAME=org.a11y.atspi.SourceTree`）。
  这与本件 `Cache.GetItems` 应答第一项一致（`gdbus` 原文 `(('org.a11y.atspi.SourceTree', objectpath '…/root'), …)`）⇒ 自洽。

## 2. 无 sender/path 过滤：成立（硬证据，非引用别人的结论）

`strace -f -e trace=sendmsg` 抓**真的 pyatspi 客户端**发给总线 daemon 的 `AddMatch` 原文，6 条规则里：

```
type='signal',interface='org.a11y.atspi.Cache',member='AddAccessible'
type='signal',interface='org.a11y.atspi.Cache',member='RemoveAccessible'
type='signal',interface='org.a11y.atspi.Event.Object',member='ChildrenChanged'
type='signal',interface='org.a11y.atspi.Event.Object',member='PropertyChange'
type='signal',interface='org.a11y.atspi.Event.Object',member='StateChanged'
type='signal', interface='org.freedesktop.DBus', member='NameOwnerChanged'
```

`AddAccessible` 那条**既无 `sender=` 也无 `path=`** ⇒ 任何连接在总线上广播都会被投递到客户端。
原始抓取：`/home/links-dev/deploy-artifacts/pm0256/amatach.5MNZor/strace.txt`。

**边界**：match 无过滤 ≠ 客户端接受任意载荷。客户端是按载荷 `(so)` 里的 bus+path 去匹配/建缓存条目的；
本件填 well-known 名且与 GetItems 一致，所以这条自洽。但若哪天改回 unique name 或改成空串，
match 照样投递、客户端却匹配不上——这一层**未观测**（第 5 节）。

## 3. 去重：**有缺陷，已用实验坐实**

### 3.1 实验（私有 `dbus-daemon --session`，不占 `:10`）

宿主 `h2`（`/home/links-dev/deploy-artifacts/pm0256/emitcheck2.kGLkgC/h2.c`）：
`register_window(0xbeef9a01)` → `register_control(ctl=5)` → `set_value(3.0)` → `clear_controls(hwnd)` →
**同 ctl=5 重新 register_control** → `set_value(4.0)`。`dbus-monitor` 抓 `type='signal'`。

| 件 | 阶段点 | `AddAccessible` 条数 |
|---|---|---|
| 新 `78d5f37f…` | `A…F:set1=1` `G:cleared` `H:rereg=1` `I:set2=1` `J:done` 全走完 | **1** |
| 老 `60708dd1…`（红测） | 同上全走完 | **0** |

原文：`/home/links-dev/deploy-artifacts/pm0256/emitcheck2.kGLkgC/mon-new.txt` / `mon-old.txt`、`host-new.txt` / `host-old.txt`。
红测干净（老件 0 条）。

⇒ **清空控件树 + 同 path 重注册 + 再次写入值，一件都不补发。** 客户端在节点重建后收不到刷新。

### 3.2 机制（代码链）

- `atspi_note_ifaces()`（`win32_atspi.c:992-1009`）：`flags = has_text?1:0 | has_value?2:0`，按 **path** 在
  `g_emit_seen[512]` 里线性查找；`flags` 与上次相同就 `return`（不发）。
- `g_emit_seen` 是 `static`（`win32_atspi.c:946-947`），**跨拍、跨 ClearControls 存活**；
  `wpf_atspi_clear_controls()`（`win32_atspi.c:2015-2030`）只 `memset` 节点并 `unregister_object_path`，
  **一行都没碰 `g_emit_seen`**。
- path 跨拍稳定：窗内两次 readback 间隔 3.74 s，目标行仍是 `ctl_39`（`PM-0256-WINDOW-DEFECT-CLASSIFICATION-20261121.md`）；
  注册走「空槽复用」但 `ctl_id` 由托管侧传入、稳定（`win32_atspi.c:1947-1952` 注释明说空槽是可复用来源）。
- `ClearControls` 把 `has_value` 清 0（`memset` 整节点），客户端那一侧若在「清空后、推送前」枚举，
  `Cache.GetItems` 应答里就没有 `Value`；之后 `set_value` 把 `has_value` 置 1，但 `atspi_note_ifaces` 认为
  「这 path 我发过 flags=2」⇒ 不补发。

**这条对 PM-0258 的意义**：它给「`VALUE_DECLARED=0` 但推送侧有 4 条 `max>0`」提供了第二条候选机制
（第一条是「枚举时刻恰在 has_value=0 窗口」）——两者叠加时客户端**永远补不上**。
按要求：**这是机制候选，不是判词**；判词归质量，定论要有窗内 `AddAccessible` 计数 + 客户端 `get_interfaces()` 时序。

### 3.3 顺带一个容量问题

`WPF_ATSPI_EMIT_SLOTS = 512`，而本窗 `注册控件=990` > 512（`window-20261121-135612-pm0256` push 相）。
线性表被环形覆盖后：老 path 被挤出 ⇒ 同 path 下次再出现会**多发一条**；同时把另一个 path 挤掉。
不会无限风暴（每次 `set_value` 至多一条），但去重率随节点数下降，且查找是 512 次 `strcmp`/调用、在
`g_nodes_lock` 内。990 节点全带 value 时约 50 万次 `strcmp`/拍——**未压测**，只报量级。

## 4. 能改哪里 + 代价（给大肥鱼/架构做取舍，不替他定）

| 改法 | 收益 | 代价 |
|---|---|---|
| A. `clear_controls` 时对每个被清 path 发 `RemoveAccessible` 并清表项 | 客户端与 shim 生命周期对齐 | 每拍 990 条 Remove + 990 条 Add ⇒ 总线风暴；必须连同「停止每拍重建」一起做 |
| B. 去重表项跟随节点存活（memset 时清对应表项） | 补发正确 | 每拍重注册后首写都会发一次（990/拍），仍是风暴 |
| C. **收口到根因：不要每拍 `ClearControls`+全量重注册**（只在树结构真变时清） | 信号量回到「真变化才发」 | 托管侧 r2 的 repush 得重做；属设计改动 |
| D. 只补「客户端枚举时 has_value 为 0」的窗口（GetItems 应答用上一拍缓存值） | 不依赖信号刷新 | 引入「缓存值 vs 实时值」两套口径，容易撒谎；需契约写清 |

我的判断：**A/B 都是风暴，C 是正解**；C 与 PM-0256 的 repush 改法直接冲突，要架构裁决。
在 C 之前，`78d5f37f…` 进窗**不会**让 `VALUE_DECLARED` 从 0 变正（除非客户端正好在推送后枚举）。

## 5. 未观测（写清，不冒充）

- libatspi 收到 `AddAccessible` 后是否真的把条目建/更新进缓存（本次只证「信号按规范发出且可被投递」）。
- 真 app 里 `AddAccessible` 的实际条数与发生时刻（本件自测 1 条，私有宿主；真 app 每拍有 ClearControls）。
- 客户端 `get_interfaces()` 在「收到 AddAccessible 之后」是否变化 —— **这正是下一窗判据格**。
- `dbus_connection_send` 在 `g_nodes_lock` 内对泵线程的竞争：本实验未复现卡死，未做压力验证。

## 6. 件与命令

- 件：`78d5f37f6acd8b4f4d0caf18321ae35f4c07b313e6844d4c63b04a4a0d8e22e5` / 838,936 B
- 红测件：`60708dd1…`（`window-prep-4batch-20261121/pieces/libwpfwin32.so.60708dd1`）
- 实验目录：`/home/links-dev/deploy-artifacts/pm0256/emitcheck2.kGLkgC/`（`h2.c`、`h2`、`mon-new.txt`、`mon-old.txt`、`host-new.txt`、`host-old.txt`、`d-new.txt`、`d-old.txt`）
- AddMatch 抓取：`/home/links-dev/deploy-artifacts/pm0256/amatach.5MNZor/strace.txt`
- 脚本：`/home/links-dev/deploy-artifacts/pm0256/probe-emit2.sh`、`probe-addmatch.sh`、`probe-cside-src.sh`、`probe-cside-src2.sh`
- 所有实验走私有 `dbus-daemon --session`，`:10` 未占、未换件、仓内未动（仍 `be93e5c6…`）
