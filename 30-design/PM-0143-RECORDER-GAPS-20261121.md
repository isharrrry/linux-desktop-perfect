# PM-0143 A/B 取数缺口核对（跑之前固定，系统与底层 2026-11-21 23:1x）

用途：冻结判据 `pm0143-ab-judge.py` `d0477486…` 已定，本件不改判据、不立新判据，
只列「按现盘脚本落读数会缺哪些字段、两臂怎么取数才可判」。窗内照本件落数。

## 1. 现盘 `pm0143-ctrl.py`（22:40）输出 vs schema 必填字段

现盘输出形如 `ARM=A ROUND=1 how=DoAction rc=0 writes=0 ACTION+=0 XTEST+=0 tail=…`（落 result.txt，非 JSONL）。

| 必填字段 | 现盘 | 落法 |
|---|---|---|
| arm | 有 | JSONL 值 A/B |
| action | 无 | 固定动作名，如 `click_file_status` |
| run | 有 | 1..N |
| valid | 无 | 按 schema §2 四项前置判，缺一即 0 并写 valid_reason |
| injector | 无 | A=`shim-xtest-same-conn`、B=`xdotool-external` |
| recorder | 无 | 两臂同值，建议 `e3-replay`（见 §2） |
| target | 无 | AT-SPI 目标控件（现盘 CHOSEN 有 path/name，转固定 id） |
| hit | 无 | 见 §6 |
| events | 无 | 必须新增 recorder（见 §2） |
| effect | 部分（writes=） | `selected`/`none` 词表，见 §6 |
| latency_ms | 无 | 见 §5 |

⇒ 按现盘直接跑，判据会 `INPUT_ERROR … missing=…` → `EXIT=4`。是取数缺字段，不是判据问题。

## 2. 事件序列 recorder：用 app 侧 `[E3-REPLAY]`，两臂天然同一台

现役 shim 已在 `:10` 打 `[E3-REPLAY]`（样例 `/home/links-dev/app-x10.log` 头 5 条）：
`ev=press|release btn=1 win=0x200006 x_time=<ms> click=N press=N deliver=N … e3=DELIVER(...)`。
- 两臂都由同一进程同一段 shim 代码记录 ⇒ 满足「两臂同一台 recorder」，记 `recorder="e3-replay"`。
- `events` 落 `["ButtonPress:win0x200006","ButtonRelease:win0x200006"]`；目标用 X 窗口 id，
  **控件级目标由 `hit` 承担**：`[E3-REPLAY]` 不带控件 id，不许硬编。
- 私有根先核 `grep -c 'E3-REPLAY' <窗目录>/app.log`，0 就说明私有跑没开，补开后再跑。
- 两臂各 3 次都要有 press+release 各一条；只出 press 出不了 release 的记 valid=0（这正是 E2 能抓的缺陷形态）。

## 3. A 臂真伪门（缺一即该次 valid=0）

- 必须出现 `[ATSPI-XTEST] conn=… bounds_screen=… origin=… client=… warp_screen=… hwnd=…`。
- 只出现 `[ATSPI-ACTION] coord …` + `injected click`（`win32_msg.c:1038-1105` 回退路径）⇒ 该次不是 XTest，
  记 `valid=0, valid_reason="fallback-msg-path"`，不许当 A 臂算。
- 现役托管件 `a101c648…` 的 `invoker2=0` ⇒ 语义路径进不去（平台已核）；但注册 bounds 为 0 时
  `g_atspi_pending_action_x<0` 同样进不去 XTest，症状一样是回退 msg 路径，只能靠这一行区分。

## 4. 命名坑：源码旁注用的是旧臂字母

`win32_atspi.c` 旁注仍写「默认复用既有连接（B 臂）/ `own`（C 臂）」＝ 11-19 四臂协议旧字母，与本轮相反。
落读数只按本轮：A=`shim-xtest-same-conn`，B=`xdotool-external`。

## 5. 坐标 / 时序 / 焦点：判据不比，必须另存原数（我的归因依据）

判据 E2 写明「时间戳、坐标不进比较」，所以这三样判据看不见，必须落旁证：
- 坐标：A 臂取 `[ATSPI-XTEST]` 四组数；B 臂点击前 `xdotool getmouselocation --shell` + `xwininfo -id <WID>` 原点。
  比对口径：两臂 client 点差 ≤1 px 才算同点。bounds 快照不稳时可加跑一组
  `WPF_LINUX_ATSPI_ACTION_XY=x,y`（客户区钉点，`win32_atspi.c:1601` 注释②）做坐标受控臂。
- 时序（hold）：A 固有 = focus→80ms→warp→20ms→press→150ms→release（`win32_atspi.c:1631-1641`）；
  `xdotool click` 的 press→release 间隔 ≈0。**必须补一组对齐 hold 的 B 臂**：
  `xdotool mousedown 1; sleep 0.150; xdotool mouseup 1`。两臂 hold 都从 `[E3-REPLAY]` 的
  `x_time(release)−x_time(press)` 直接读出（X 时间戳单位 ms），写进 meta。
- 焦点：A 臂注入前必先 `wpf_x11_set_input_focus`；B 臂默认不动焦点。B 臂跑两次：
  不聚焦一次、`xdotool windowfocus <WID>` 一次。
  **别用 `windowactivate`**：本私有根没起 WM（`pm0143-ctrl-ab.sh` 只起 Xvfb），它依赖 _NET_ACTIVE_WINDOW，会失败。
- `latency_ms`：两臂同一方法（5ms 轮询 PM0257 新写入行取首条时间差）；现盘 `sleep 2.2` 后计数是「有无写」，不是时延。

## 6. hit / effect 取数：两臂同一来源

两臂都从 AT-SPI 状态回读（目标节点 States 的 SELECTED 位，点击前/后各一次）落
`effect=selected|none`、`hit=<变化节点 path/name>`；PM0257 写入行只作旁证。
不许 A 臂用日志、B 臂用回读——两臂测量方式不同，判据比不了。

## 7. 每轮必须重置起始态（否则判据直接 EXIT=1）

判据 `consistent()` 要求同臂同动作多条有效记录 (hit, events, effect) 逐字相同。
现盘一轮内 A 点完 B 点同一行：第二次点击时目标通常已选中，PM0257 不写、effect 不变或翻转
⇒ 同臂记录互相冲突 → `UNASSERTABLE/EXIT=1`。
每次注入前回到 schema §2 起始态 `(124,166)=ROW_GREY`、`(60,190)=SELECTED_BLUE`（点空白或重启实例），
并把回读值写进 `initial`。

## 8. 我复核时的归因轴

数据到后按 E1/E2/E3 分层；若 E3 不同而 E1/E2 同，差异只归到四轴之一并给原数：
坐标基准（client 点差）、事件序列（events 差异项）、时序 hold（x_time 差）、焦点/连接来源（focus 与 conn=same|own）。
判定档位仍由质量判据出，我只出归因。