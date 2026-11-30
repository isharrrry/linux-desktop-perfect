# PM-0170 双注入：按规格 `05093202…` 交件（平台，2026-11-22 21:5x）

状态：**修法已在仓内且已在现役件里**；本件不是新出件，是规格→现码对照 + 红证据 + 绿测缺口。
规格：`D:\AllData\AIDATA\DSBot\design\PM-0143-双注入修法出件规格-20261120.md` = 79 行 / 6,929 B / `05093202…`
仓库：`/home/links-dev/netTest/GitProj/linux-desktop-perfect`，查时 HEAD `292c1c2`；
审计的源文件 = `40-build/native-shim/src/win32_atspi.c` **`187cf09e…` / 2,320 行**（行号口径即此版）。

## 0. 三档结论

**已修（代码链 + 红测回溯观测）／绿测未观测。**
- 修法提交 `946157f`（`PM-0170: atspi pending 只在 XTest 失败后置`），`git merge-base --is-ancestor 946157f HEAD` = **yes**。
- 现役件 `7dce43e4…` / 843,208 B 由提交 `6e038f49…` 构建（`JUDGE-PM0271-stress-20261122-182141.txt:22/:48`），是 `946157f` 的后代 ⇒ **现役已含本修法，无需新件**。
- 红测：修前件日志里同一次 `DoAction` 确实走了两条注入路径（6 组，行号见 §3）——这是**回溯观测**，不是新窗。
- 绿测：现役件上一次 `DoAction` 的注入路数**未观测**（`:10` 被 8 h 浸泡独占；私验与 `:10` 不许并存）。

## 1. 规格 §2 四点 ↔ 现码（HEAD `292c1c2`，`40-build/native-shim/src/win32_atspi.c`）

| 规格要求 | 现码 | 判定 |
|---|---|---|
| 删 bounds 前早挂 `g_atspi_pending_action_hwnd = target` | 该处**已不存在**；`DoAction` 内挂点只在 `:1849` | 合 |
| 坐标留本地变量供两路共用 | `:1763` 清坐标 → `:1766` 用快照 bounds 中心填（`a_bx + a_bw/2`，PM-0271 补丁四「先快照再放锁」）→ `:1796` XTest 块取本地 `scr_x/scr_y` | 合 |
| 回退分支 `PostMessageW` 前补挂 | `:1845-1848` 注释 + `:1849` 挂 → `:1853` `PostMessageW` | 合 |
| `PostMessageW` 失败分支保持清零 | `:1854` 清 + `:1855` 清坐标 | 合 |
| XTest 成功分支不必清（从未挂过） | `:1777` 仍清一次 | 无行为差异（从未挂过，清的是 0），**保留** |

## 2. 静态判据：规格写「只剩两处」，现结构是「1 挂 + 4 清」

实测 `grep -n 'g_atspi_pending_action_hwnd *=' `（HEAD）：

```
663:定义
1730:  = 0   （语义派发分支：排队后清，避免旧标志残留）
1777:  = 0   （XTest 成功分支）
1839:  = 0   （控件无 bounds ⇒ 拒绝注入分支）
1849:  = target   ← 唯一挂点，位于 PostMessageW(:1853) 之前
1854:  = 0   （PostMessageW 失败）
```

⇒ 规格 §4 静态判据「只有两处」是 11-20 的旧结构口径，**已被 PM-0142 语义派发与「无 bounds 拒绝注入」两个分支改过**。
建议按版本修正写成：**挂点必须唯一，且必须位于 `PostMessageW` 之前；清零点可多，但每个清零必须在其分支内紧邻"放弃/已成功"路径**。
本件按新写法自判：`HANG_SITES=1`、`hang_before_postmessage=1` ⇒ 合。

## 3. 红证据（修前件，回溯观测）

源日志 `probe-105411.log` = `3b7ed960…`（2026-11-19 10:54 的 `pm0143-probe/final` 窗，早于修法提交同日 11:03:36）。
抽件 `red-pairs.txt` = `18ed395a…` / 21 行：6 次 `DoAction`，每次后面紧跟一条 `[ATSPI-ACTION] injected click`、再跟一条 `[ATSPI-XTEST]`，hwnd 与控件 path 一一对应：

```
2191 DoAction ctl_35 → 2198 [ATSPI-ACTION] injected click → 2223 [ATSPI-XTEST]
2479 DoAction ctl_34 → 2486 [ATSPI-ACTION] injected click → 2492 [ATSPI-XTEST]
2748 / 3035 / 3222 / 3509 同型，共 6 组
```

⇒ **同一次动作两套注入 = 双触发机制已观测**。
边界两条：① 该窗两套点击的落点不同（ACTION 客户区 77,198 vs XTEST 客户区 124,166），因为那时坐标换算 bug（PM-0143 B2）还在——机制相同、落点当时本就错；② **控件计数 +2 未直接观测**（规格判据 1 的后半），只有两条注入日志同现。

## 4. 绿测：缺什么、怎么补（不占浸泡窗）

缺：现役件（`7dce43e4…`）上一次 `DoAction` 的注入路数。现役 `app-x10.log`（169,735,390 B）里 `member=DoAction` **0 条** ⇒ 本会话没驱动过，无从判绿。

最小复跑（任一窗口可用时，约 3 分钟）：
1. 选一个**非幂等且可计数**控件（例：会话行的「暂存」按钮），记 `ctl` 号；
2. `gdbus call --session --dest <bus> --object-path <win_xxxx>/ctl_N --method org.a11y.atspi.Action.DoAction 0`；
3. 判据：`[ATSPI-XTEST]` **出现且**同一 DoAction 之后 **没有** `[ATSPI-ACTION] injected click`（同 hwnd、±1 s）；
4. 复跑 `WPF_ATSPI_ACTION_XTEST=0`：`[ATSPI-ACTION] injected click` **恰好 1 条**（回退路仍通）；
5. 连点 20 次 → `[ATSPI-XTEST]` 20 条、`[ATSPI-ACTION]` 0 条。

## 5. 件身份（不重出）

- 修法提交 `946157f`：单文件 `-1/+5`，blob `00ebafa`（本提交说明自记）；冻件 `deploy-freeze/shim-pm0170-3d72befa/` 内 `libwpfwin32.so` = `3d72befa…`、`diff pm0143-b1-win32_atspi.diff` = `401a40e3…`。
- 现役 `7dce43e4…`（843,208 B）← 提交 `6e038f49…`，含 `946157f` ⇒ **本批不需要为 PM-0170 单独出新件**；若要"件内含证据"，上面两行已可追溯。
- 回滚件 `ac1ac2ec…` 与 `undo` 命令 `580e0b1c…` 与 PM-0170 无关（属 PM-0271），不混用。

## 6. 台账建议（交项目经理/质量签）

- `PM-0170.md` 状态 `todo` **已过期**：修法 11-20 19:06 出件、`946157f` 入仓、现役件已含。
- 建议档位：**已修（代码链＋红测回溯）＋绿测未观测**；绿测补完前不得写「双注入已消除」，只能写「修法在位、现役件含之」。
- 规格 `05093202…` 的 §4 静态判据建议升版（见 §2），版本修正件由质量出、旧版留 `-superseded`。

## 7. 未观测（照写）

- 现役件上的绿测（§4）——缺一次 `DoAction` 驱动。
- 某控件计数 +2（红）——只有两条注入日志同现。
- 150 ms 内泵迭代频率——未测，且修法不依赖它。
- 线程归属——仍按 `GetMessageW` 位置推断，未用 gdb 实测。
