PM-0268 取证：1 Hz 重注册 vs 读侧无锁 —— 同一竞态的三种症状（2026-11-22，质量）
待编号：请调查和知识专家按库内下一号入库（本文件不占号）。

## 1. 三个症状（时间、实例、证据）
① GetState 失败（两节点）
   - 窗 win-g4-20261122-144956（14:49:56→14:51:10，pid 3955362）
   - 证据 t5c-cache-getstate-pairs.out:84 / :86
   - 节点 ctl_32、ctl_44；错误 `org.freedesktop.DBus.Error.UnknownMethod: Method "GetState" … doesn't exist`
   - 时刻≈14:50:43（t2-consumer.mon.log 末条 epoch 1795330243.5 = CST 14:50:43）
② 进程 abort（dbus 断言）
   - pid 3958385（win-g5-20261122-145146 的常驻实例，14:51:46→14:54:36 活着，FRESH×3）
   - 死在 14:59:06 取证之前；crash-summary.txt / meta.txt 记 CRASH_PID=3958385
   - 断言 `_dbus_check_is_valid_path (*string_p)` failed, dbus-message.c:2765
   - crash-tail.log 崩溃行紧邻 4 条 `[ATSPI] 清空控件子树 hwnd=0x200006`（行 53/167/277/396）
③ 快照半棵树（T1 首针）
   - pid 3963384（崩溃后重启的实例），15:01:44
   - win-268data2 的 window.log：`T1 t2 nodes=100 idset_same=0 try=1` → 15:01:46 重试 `nodes=124 idset_same=1`
   - 判据当时给 TAB 门红，重试后 TAB_SEM_OK/0

## 2. 代码链（同因）
- 写侧：`win32_atspi.c:2038` `wpf_atspi_clear_controls` 在 `g_nodes_lock`（:2043）内对整棵子树的
  `path/alive/registered` 做 `memset` 并 `unregister_object_path`（:2045-2052），1 Hz 每拍一次。
- 读侧不持锁：`atspi_append_ref`（:904 `dbus_message_iter_append_basic(…, DBUS_TYPE_OBJECT_PATH, &path)`）、
  `GetChildAtIndex`（:1293/:1300 直接读 `g_nodes[i].path`）；dbus handler 无 `g_nodes_lock`。
- 结果：清空窗口内读到的 path 可能是空串（→ 拼 reply 时断言 abort）或已被 unregister
  （→ 客户端拿到 UnknownMethod）。

## 3. 判定（写清级别）
- 同因：三症状都能落到「读侧无锁 + 写侧 memset/unregister」这一个竞态上；症状同类、都贴着 1 Hz 重注册边界。
- 未观测：没有任何一次「同一实例、同一时刻、两个症状同时出现」；三次分别在 pid 3955362 / 3958385 / 3963384。
- 因此结论是「同一竞态的三种表现」，不是「同一次事故的连锁反应」。

## 4. 对本批已签结论的影响
- 不推翻 v1/v2/表有界/v3 的 PASS（四份判据都各自带重试与无错落盘）；
- 但取证不稳的根因是竞态，不是取数手抖：`CONTRADICTORY`、T1 首针红、半棵树快照都由此而来；
- 修法按已定方案：防御 6 行（(:904)/(:1293) 加 `path[0] != '/'` 换 WPF_ATSPI_PATH_NULL）+ 根治 12 行
  （取路径短持锁拷到局部缓冲），两版一起改，第十一批开窗验。
