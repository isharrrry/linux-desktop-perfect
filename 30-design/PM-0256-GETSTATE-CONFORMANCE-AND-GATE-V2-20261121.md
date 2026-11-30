# PM-0256：`GetState` 件符合性复核 + 开窗门 v2（平台）

日期 2026-11-21 · 平台与服务端开发程序员 · 只读复核 + 判据脚本

## 1. `349fefa7…` 与契约 §9 的符合性：通过（我自己跑的，不是转述）

复核对象：`/home/links-dev/deploy-artifacts/pm0256/getstate-20261121/native-shim/bin/libwpfwin32.so`
sha256 `349fefa7bed76e00192f490f93d0484390eb0a1708d2e47276efe0ec64394366` / 838,720 B（与交付单一致）。

做法：私有 `dbus-daemon --session`（`AT_SPI_BUS_ADDRESS` 指过去）+ C 侧 `host_gets`
（注册窗口 `0xdeadbeef`、ctl_7 推 `0x0003`、ctl_8 推 `0x0000`），`gdbus` 直接调。

| 契约 §9 要求 | 实测 | 结论 |
|---|---|---|
| `Accessible.GetState` 存在，出参 `au` 两个 uint32 | `GetState` → `([uint32 1138753792, 0],)` | ✅ |
| 与 `Cache.GetItems` 的 states 同源同值 | GetItems 里 ctl_7 尾部 `[1138753792, 0]`，与 GetState 逐字相同 | ✅ |
| 未推语义节点回基底常量 | ctl_8 → `1126170880` = `1<<25|1<<30|1<<8|1<<24|1<<21` | ✅ |
| 位号映射（23 selected / 22 selectable） | ctl_7 推 `0x0003` → 底盘 + `1<<23 + 1<<22` = 1138753792 | ✅ |
| `GetStates` 不实现 | 基线件与新件都只会 `GetState`；libatspi 2.44 也不发 `GetStates` | ✅ |
| 红测：基线件必须 `UnknownMethod` | 现役候选 `60708dd1…` 同命令 → `UnknownMethod: Method "GetState" … doesn't exist` | ✅ |
| Introspect 可见 | 新件 introspect 出 `GetState`，基线件没有 | ✅（契约未要求，属加分） |

结论：**C 侧件与契约 v1.4 §9 逐条对得上**，可以进窗；红测成立（同一 harness 换基线件即失败）。

## 2. 开窗门 v2（按大肥鱼 14:0x 签的口径）

脚本：`/home/links-dev/deploy-artifacts/pm0256/pm0256-gate-v2.py`
sha256 `1cfb533eaec60030ad05ab17fd7fb0a2b19a57d9e2b9ab18a0f33b035d301930`（v1 `5e374134…` 留原生名，未覆盖）。

- 判据 1（`request_name rc==0`）**降为 FACT**：只记原值与来源（日志:行号），不进 PASS/FAIL。
- 门 = 判据 2（`GetNameOwner` 可解析）+ 3（owner pid == app pid）+ 4（该 pid 在总线上**恰好一条**连接且就是 owner）。
- FACT 里另记 `queue_promotion=未观测`（没抓 `NameAcquired`，不写成机制事实）。

selftest 6 例全过（`SELFTEST_RESULT=PASS cases=6 bad=0`），其中：
`green_single_conn_owner`、**`green_rc1_fact_only`（rc=1 但其余满足必须 PASS，证明不误杀）**、
`red_no_owner`、`red_pid_mismatch`、`red_two_conns`、`red_conn_not_owner` —— 5 个红例都能变红。

现役实例实测（只读）：

```
GATE app_pid=2948987 owner=:1.17424 owner_pid=2948987 pid_conns=1 :1.17424
FACT request_name_rc=1 src=/home/links-dev/app-x10.log:243093
FACT queue_promotion=未观测（未抓 NameAcquired；rc 只作启动瞬间读数）
GATE verdict=PASS
```

⇒ 按新版门，今天的实例 PASS，不误杀。

## 3. 契约 v1.4

`/home/links-dev/deploy-artifacts/pm0256/PM-0256-PM-0258-ABI-CONTRACT-v1.4-20261121.md`
= `2c5778ed0c2793d120d4b13d933a1c17b9dc9509daa5e7115c1620a26308acc2` / 260 行
（`30-design/` 同 sha）。v1.3 原件逐字留档 `…-v1.3-20261121.v1.3-superseded.md` = `8d5984ee…`。
本次只改 §10 与版本头，§1–§9、§11 其余行由生成脚本逐行断言保留。

## 4. 未观测

- 「队列晋升」仍是解释，不是逐帧观测（未抓 `NameAcquired`）；如实记在 FACT 里。
- 真 app + 标准 pyatspi 上的 `getState()` 读数仍属窗内（本记录只证 D-Bus 层与件符合性）。
