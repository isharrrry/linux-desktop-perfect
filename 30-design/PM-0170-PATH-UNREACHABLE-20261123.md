# PM-0170 重跑窗开窗前必须知道的一件事：现役组合下 XTest 分支不可达

日期 2026-11-23 08:1x · 平台与服务端开发程序员 · 只读既有窗口读数与源码，**未开窗、未碰 `:10`**

## 0. 结论（一句话）

现役组合（shim `7dce43e4…` + 托管 `cd9b633b…`）里，**控件节点**的 `DoAction` 走的是**语义派发**分支，
`goto atspi_action_done` 直接返回，**永远到不了 XTest 分支**。所以按原判据（看 `[ATSPI-XTEST]` 与
`[ATSPI-ACTION] injected click` 是否双现）重跑 PM-0170，结果必然是 `UNASSERTABLE`——**这次不是选点问题，是路径不可达**。
开窗前需先定：按「结构性不适用」收口，还是另出诊断件把 XTest 回退路径单独验。

## 1. 已观测证据（`win-dblinject-20261122-215615`，只读）

- `counts.txt`：`DISPATCH=20 INJECT=0 XTEST=0 TARGET_HITS=15 PROC_DIED=0 DISPATCH_OK=0`
  —— 20 次派发，**两条注入路径都是 0**。
- `WINDOW-META.txt`：`TARGET_PATH=…/win_200006/ctl_23 TARGET_NAME=获取 TARGET_ROLE=push button`。
- `applog-slice.txt` 逐次成对出现：

```
:593 [ATSPI] member=DoAction … path=…/win_200006/ctl_23
:594 [ATSPI-INVOKE] queue hwnd=0x200006 ctl=23 idx=0 semantic=1 xtest=0
:859 [ATSPI-INVOKE] result ctl=23 ok=0 timeout=1
```

全窗 `[ATSPI-INVOKE]` **29 行**、`[ATSPI-XTEST]` **0 行**、`[ATSPI-ACTION] injected click` **0 行**。
⇒ 走的是语义派发 + 2 s 超时（`:687` `WPF_ATSPI_SEMANTIC_TIMEOUT_MS 2000`），20 × 2 s ≈ 40 s。

## 2. 代码链（`win32_atspi.c` = `187cf09e…` / 2,320 行）

- `:1719 if (g_action_invoker2)`——托管注册了语义回调就进这里；
- `:1721 if (ctl >= 0)`——控件节点才进（窗口/root 落回点击窗口）；
- `:1732` 打 `semantic=1 xtest=0`；`:1734` `PostMessageW` 唤醒 UI 线程；等结果最长 2 s（`:1746`）；
- `:1760 goto atspi_action_done`——**在 XTest 块（`:1779` 起）之前就跳走了**。
⇒ 只要托管侧注册了 invoker2（现役 `cd9b633b…` 有 `wpf_atspi_set_action_invoker2`），ctl 的 DoAction 就与 XTest 无关，
PM-0170 的「XTest 与合成 WM 各一次」在这条路径上**结构上不可能发生**。

## 3. 上次窗真正失败的原因（顺带更正）

不是"控件选得阻塞"这么简单：`获取` 是**打开 Fetch 对话框**的按钮，点击后 UI 线程被模态窗占住，
于是 15 次 `TARGET_HITS` 之后回包全部超时。选点规则应是：**禁点一切会弹窗/破坏状态的按钮**
（`获取`/`提交`/`丢弃`/`贮藏`/`分支`/`标签`/`合并`/`设置`/`命令行模式`/`在文件资源管理器中打开` 等）。

现役控件目录（现役 `app-x10.log` 216 MB 去重，284 条 path/name/role）：
`text 130 / list item 80 / push button 49 / scroll bar 13 / menu item 7 / check box 2 / 其余 5`。
安全且不弹窗的连点目标：**`list item`（选行）** 与 **`check box`（翻转）**；`scroll bar` 慎用（点到即跳，可能拖拽）。

## 4. 三个选项与代价（请大肥鱼/质量裁）

| 选项 | 做法 | 代价 | 结论档 |
|---|---|---|---|
| **A（推荐）** | 按「现役组合下 XTest 分支对 ctl 不可达」记**已知限制/不适用**；PM-0170 的代码修正保留（`946157f` 在现役件内，回退路径仍正确） | 0 窗、0 换件；只是把红绿判据改成"不可达" | 已修（代码链+红）＋当前组合不适用 |
| B | shim 加诊断开关（如 `WPF_ATSPI_SEMANTIC_DISPATCH=0`）强制走 XTest，出新件+换件窗再验 | shim ~6 行 + 重建 + 一次换件窗（约 15 分钟），与别件同批 | 可给绿测 |
| C | 用**不注册 invoker2 的托管件**（如 `a101c648…`）临时组合跑 | 要一次换件窗且同时降级语义派发，污染其他项 | 不推荐 |

## 5. 边界

- 本件只读源码与既有窗口读数，`[ATSPI-XTEST]` 0 行是**这个窗**的观测；更早（修前件，11-19）的 XTest 双路径有红证据（见 `PM-0170-CLOSURE-AUDIT-20261122.md` §3）。
- 「XTest 分支在其他组合可达」属代码链，不是本件观测。
- 未验证：语义派发对 `check box`（翻转）是否能在 2 s 内回包——本件未跑 App 侧动作。
