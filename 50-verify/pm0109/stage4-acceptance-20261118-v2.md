# 阶段 4 · UIA 档 0/1/2 验收报告 v2（新 shim `d8d9920b`，:10，自连 xrdp）

- 日期：2026-11-18 23:07–23:12（CST）
- 执行：质量和测试专家
- 会话：**自连 xrdp 会话（显示号 :10）**——功能项算数，**延迟/字节仅相对对比**
- 部署面：shim **`d8d9920b6339df6e884fac0c9e2620492df82224745168afc9e7fe1cda4900ea`**（820,744 B）、app dll `87a0fad8`、`UiaBridge.dll` `a101c648`、helper `753ae5f3`、env 含 `WPF_LINUX_ATSPI=1` + `DOTNET_STARTUP_HOOKS`
- 校验：FX 文件 sha = 上述；实例 439285 `maps` inode 4757407 单份指向该件
- 枚举总线：**`unix:path=/run/user/1000/at-spi/bus`**；`ctl_NN/win_NN` 只对本实例有效

## 旧 shim 读数作废

旧 shim `76dbd3c2` 上的两轮档 0（429566/155,081、434440/159,851）按大肥鱼裁定**不沿用**，仅留档参考（`deploy-artifacts/pm0109/d0/`）。以下为新 shim 读数。

## 档 0 —— ATSPI=1 下窗口正常、不卡死、3 次一致：**第 1 轮 PASS，待 2 轮**

| # | PID | `[LAUNCH]` | 几何 | Map | x_rc | alive | 四类异常 | 截图 sha |
|---|---|---|---|---|---|---|---|---|
| 1（新 shim） | 439285 | 166,791 | 600×518 | IsViewable | 0 | 1 | 0/0/0/0 | 56af04ad… |
| 2 | — | 待运维重启 | — | — | — | — | — | — |
| 3 | — | 待运维重启 | — | — | — | — | — | — |

- **新日志判据**（大肥鱼定）：自 `[LAUNCH]` 166,791 起 `[ATSPI] 节点表满` = **0 条**；`注册控件` 2,005 条、`清空控件` 18 次、唯一 `ctl` id 113 ⇒ **槽位复用生效**（修前：502 条后静默）。
- 稳定性前置（脚本侧）：12 连采全部 `ctl=113 err=0`、`BUS_ISOLATED=YES`、`CONTROL_STABILITY=PASS`。

## 档 1 —— 枚举 8 步用到的控件：**7/7 PASS**

判读来源：`deploy-artifacts/pm0109-tier1/20261118-230819/report.json`（123 节点/113 唯一 ctl/depth 3）。

| 项 | 命中 |
|---|---|
| [1] 项目 tab | `text 'stgit'` ctl_107 |
| [2] 左侧 History | `text 'History'` ctl_35 |
| [3] 工具栏提交 | `text '提交'` ctl_17 |
| [4] 暂存所有 | `text '暂存所有'` ctl_89 |
| [5] 已暂存首行 | **`list item 'a.txt_a.txt'` ctl_92** |
| [6] 取消所有暂存 | `push button '取消所有暂存'` ctl_83 |
| [7] 关窗口（7a） | `frame 'SourceTree'` win_3200003（7b 由 close 测试单判） |

**判定纠正记录**：首版匹配器先命中 `text 'second commit: modify a.txt'`（ctl_67，提交信息）当文件行；改「按角色优先」（`list item` 优先）后，用**同一份 report.json** 重判命中 ctl_92。原 `enum-fmt.txt` 的 [5] 为误判，以本表为准。

## 档 2 —— AT-SPI 驱动非破坏动作后应用侧真有变化：**BLOCKED**

- `TIER2_VERDICT=BLOCKED reason=no_control_action`：113 个 `ctl_*` 有 action 的节点共 226 条 action，**全部是 `[["激活窗口","Activate this window"]]`**，没有控件级点击/切换 action。
- 要过档 2 需要：UiaBridge 给控件注册 `has_action=1`，shim 侧走 `wpf_atspi_set_action_invoker` 派发；属桥/件下一轮改动，不是脚本能补。
- 档 2 判定器（`qa-pm0109-d2.sh`）已就绪：驱动前后 `compare -metric AE` 必须 >0，AT-SPI 自报成功不算。

## 记录口径

1. `RegisterApplication 无应答` 为 registryd 2.44 预期，不判 FAIL；看 `Socket.Embed` 之后的节点。
2. 枚举必须写总线地址 + 实例 PID + `[LAUNCH]`。
3. 第 7 项按 7a/7b，不补标题栏按钮节点（大肥鱼裁定）。
4. `enabled=NA`：`States.GetState` 未实现，档 1 只用 `role+name+path`。

## 证据

- 档 0（新 shim）：`/home/links-dev/deploy-artifacts/pm0109/d0/`（d0new1 JSON+截图）
- 稳定性：`/home/links-dev/deploy-artifacts/pm0109-stability/20261118-230806/`（`samples.txt` 12 行全 `ctl=113`）
- 档 1：`/home/links-dev/deploy-artifacts/pm0109-tier1/20261118-230819/`（`report.json`）＋用 `qa-enum-format.py` 重判输出
- 档 2：`/home/links-dev/deploy-artifacts/pm0109/d2/`（判定器目录）
- 日志：`/home/links-dev/app-x10.log`（166,791 起）


---

## 附：档 2 判据预登记（数据产生前写定）

完整版见 /home/links-dev/deploy-artifacts/pm0109-tier2/criteria-preregistered-20261118.md

C3 阻断：注入点必须等于控件 bounds 中心（日志 [ATSPI] DoAction：控件 bounds=[..] ⇒ 注入点 X,Y，出现「控件无 bounds，回退窗口默认坐标」即 FAIL）。
C4 阻断：动作后二次枚举节点名集合必须有变化，否则 FAIL reason=no_view_change；「视图变化」不许只打印。
N1 往返切换：切到 History 后对另一页签同样 DoAction，节点集应回退到接近动作前。
