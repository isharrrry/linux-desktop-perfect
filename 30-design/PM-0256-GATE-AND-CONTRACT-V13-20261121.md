# PM-0256 契约 v1.3 + 开窗前置门（平台交付）

日期 2026-11-21 · 平台与服务端开发程序员

## 1. 交付件

| 件 | 路径 | sha256 | 规格 |
|---|---|---|---|
| 契约 v1.3 | `/home/links-dev/deploy-artifacts/pm0256/PM-0256-PM-0258-ABI-CONTRACT-v1.3-20261121.md` | `8d5984ee41305dd10829c411dc4adbd9fe90ee42fae08f5ac123380f2c6c553d` | 250 行 |
| 契约 v1.2 留档 | 同目录 `…-v1.2-20261121.v1.2-superseded.md` | `0c63ed41…`（与原件逐字同） | 178 行 |
| 开窗门脚本 | `/home/links-dev/deploy-artifacts/pm0256/pm0256-gate.py` | `5e3741344d7023ebff8da6475b14e9a988ba4e7e2c022040066bd4be711d9df5` | 自带 selftest 4 例 |
| v1.3 副本 | 仓内 `30-design/PM-0256-PM-0258-ABI-CONTRACT-v1.3-20261121.md` | 同 `8d5984ee…` | — |

v1.3 只加两节，v1.2 的既有行逐行断言仍在（生成脚本 `make-contract-v1.3.py` 会校验），没有同名覆盖。

## 2. §9 回答了「pyatspi 到底发哪个方法」

三条独立证据（见契约 §9 原文）：

1. `pyatspi.Accessible.getState` 是 `Atspi.Accessible.get_state_set` 的别名：
   `/usr/lib/python3/dist-packages/pyatspi/Accessibility.py:127`。
2. `libatspi.so.0` 的字符串表只有 `GetState`、没有 `GetStates`；`nm -D` 也没有
   `atspi_accessible_get_states`（AT-SPI1 旧名）。
3. 窗内 handler 实测收到 `member=GetState iface=org.a11y.atspi.Accessible path=…/ctl_39`
   （`window-20261121-133635-pm0256-0258/runs/push/logline.txt`）。

结论：**只实现 `GetState`**（interface `org.a11y.atspi.Accessible`、无入参、出参 `au` 两个 uint32），
`GetStates` 不要实现；数值必须与 `Cache.GetItems` 的 states 同源（`win32_atspi.c:976-996`）。

## 3. §10 开窗前置门与一个必须报的实测偏差

门脚本三项（`--request-name-rc`、`GetNameOwner`、`GetConnectionUnixProcessID==app pid`），
selftest 4 例全过（3 例故意变红）：

```
SELFTEST green_primary_owner      got=0 exp=0 verdict=PASS OK
SELFTEST red_in_queue             got=4 exp=4 verdict=FAIL OK
SELFTEST red_pid_mismatch         got=4 exp=4 verdict=FAIL OK
SELFTEST red_no_owner             got=4 exp=4 verdict=FAIL OK
SELFTEST_RESULT=PASS cases=4 bad=0
```

**实测偏差（必须让大肥鱼决定，我不擅自放宽）**：现役实例（pid 2942856，刚起 1 分钟）
`app-x10.log:243093` 是 `request_name rc=1 (IN_QUEUE)`，但同一时刻：

- `GetNameOwner(org.a11y.atspi.SourceTree)` → `(':1.17401',)`
- `GetConnectionUnixProcessID(':1.17401')` → `2942856` == app pid
- a11y 总线上来自该 pid 的连接**只有 1 条**（`:1.17401`），它就是名字拥有者

机制解释（代码链 + D-Bus 语义）：request_name 发生在启动瞬间，前一个实例（或上一窗的 probe 实例）
尚未从总线上摘掉名字 ⇒ 回 `IN_QUEUE`，连接进入队列；旧连接断开后总线把名字**自动升给队列队首**
⇒ 之后 owner 就是本进程。`win32_atspi.c:287-296` 只在 ensure 里打一次 rc，于是日志永远停在 `rc=1`。

影响：**判据 1（rc==0）是「启动瞬间」的读数，判的不是「采集时谁持有名字」**，会误杀正常重启。
判据 2+3（owner 解析 + pid 相等）才是采集时的真状态。
建议（等大肥鱼签）：判据 1 降为 FACT；门以 2+3 为准，再加一条「该 pid 在总线上只有一条连接且它就是 owner」
（正是上表实测的形态）。签之前脚本按现状三条全判，今天的现役实例会得到 `GATE verdict=FAIL`。

## 4. 未观测

- 上述「队列晋升」机制是从 `rc=1` + 当前 owner=本进程 + 单连接三条事实**推**出来的，未抓
  `NameAcquired` 信号，严格说是机制解释不是逐帧观测；要坐实需在重启瞬间抓一次信号，未做。
- 契约 §9 的 `GetState` 自测尚未在真件上跑（C 侧还没出件）。
