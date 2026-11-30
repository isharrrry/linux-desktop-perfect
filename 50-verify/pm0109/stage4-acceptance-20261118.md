# 阶段 4 · UIA 档 0/1/2 验收报告（:10，自连 xrdp）

- 日期：2026-11-18 22:58–23:03（CST）
- 执行：质量和测试专家
- 会话：**自连 xrdp 会话（显示号 :10）**——功能项算数，**延迟/字节仅相对对比**
- 部署面：shim `76dbd3c2`、app dll `87a0fad8`、`UiaBridge.dll` `a101c648`、helper `753ae5f3`、9 env（含 `WPF_LINUX_ATSPI=1`、`DOTNET_STARTUP_HOOKS`）
- 判定器：`/home/links-dev/deploy-freeze/qa-pm0109/qa-pm0109-d0.sh`（sha `9755da5c82617386`）、`qa-pm0109-d2.sh`（sha `4261ba9daf061dd3`）
- 枚举总线：**`unix:path=/run/user/1000/at-spi/bus`**（shim 日志原文；不是 `bus_10.0`）。`ctl_NN/win_NN` 只对本实例有效。

## 档 0 —— ATSPI=1 下窗口正常、不卡死、3 次一致：**PASS（3/3）**

| # | PID | `[LAUNCH]` 行 | 几何 | Map | x_rc | alive | unhandled/terminating/process-died/sync_lock | 截图 sha |
|---|---|---|---|---|---|---|---|---|
| 1 | 429566 | 155,081 | 600×518 | IsViewable | 0 | 1 | 0/0/0/0 | da408a93… |
| 2 | 434440 | 159,851 | 600×518 | IsViewable | 0 | 1 | 0/0/0/0 | 11ac9e27… |
| 3 | 436197 | 161,879 | **1200×750**（起窗后又被调回 600×518） | IsViewable | 0 | 1 | 0/0/0/0 | 755791c4… |

- 判据：`Map State=IsViewable`、`xdpyinfo` 5s 内响应（x_rc=0）、进程存活、四类异常日志全 0。
- **UI 不卡死**（交互证据）：实例 429566 上点「History」→ 截图变化 900,000 px；再点「文件状态」→ 变化 900,000 px，均无异常。实例 436197 上点左侧导航 → 变化 275 px（该页已选中，仅焦点/hover 变化），进程存活。
- **一致性口径**：三轮均 PASS；第 3 轮几何为 `1200×750`（重启恢复默认尺寸，随后运维调回 600×518）——**几何不是档 0 判据**，但记录在案，避免混档。

## 档 1 —— 枚举 8 步用到的控件：**1/7（不可枚举，原因已定位）**

- 实测（实例 429566、`[LAUNCH]` 155,081）：AT-SPI 树 9 节点、`depth_max=1`、**全部 frame**；`win_3200008` 的 `GetChildren` 为空。
- 7 项判定：`HIT=1/7`（仅 [7a] 窗口 frame 实体），缺 [1]–[6]。
- **根因（已定位，非“控件不存在”）**：
  - `win32_atspi.c` 的 `wpf_atspi_register_control`：`if (g_node_count >= WPF_ATSPI_MAX_NODES) return 0;` —— **静默失败，不写日志**；
  - `wpf_atspi_clear_controls` 清子节点但不回收槽位 ⇒ 槽位只增不减；
  - 日志计数（`[LAUNCH]` 155,081 起）：`注册控件=1004`、`清空控件子树=99`、`unique ctl=113`、`注册节点=20`、失败日志 **0**；与“约 4–5 轮注册抖动撞满 512 上限”一致；
  - 桥侧 `[UIA] controls=113` 是桥自己的计数，**不代表注册成功**。
- 修复：平台出件（槽位复用 + 上限打日志），只在私有根验；`:10` 保持现值。
- **换件上 `:10` 后，档 0/1/2 需按新 shim 重跑**（版本变了，旧读数不沿用）。

## 档 2 —— AT-SPI 驱动非破坏动作后应用侧真有变化：**BLOCKED**

- `TIER2_VERDICT=BLOCKED reason=no_control_action`：树里没有控件级节点，也没有控件级 action ⇒ 不属于“驱动了没效果”，是上游档 1 未成立。
- 档 2 判定器（`qa-pm0109-d2.sh`）已就绪：驱动前后截图 `compare -metric AE` 必须 >0 才算“应用侧真有变化”，AT-SPI 自报成功不算。

## 记录口径

1. `RegisterApplication 无应答`（registryd 2.44 不再提供）为**预期**，不记 FAIL；判据看 `Socket.Embed` 之后的节点。
2. 枚举必须写明总线地址与实例（PID + `[LAUNCH]`），否则不可复现。
3. 第 7 项按 7a（frame 实体）+ 7b（close 后窗口消失）判定，不补标题栏按钮节点（大肥鱼裁定）。
4. `enabled=NA`：`States.GetState` 未实现，档 1 判据只用 `role+name+path`。

## 证据

- 档 0：`/home/links-dev/deploy-artifacts/pm0109/d0/`（三轮 JSON+截图）、`d0-sameinst/`、`d0-run3-ui/`
- 档 1：`/home/links-dev/deploy-artifacts/pm0109-tier1/20261118-225833/`（`report.json`、`enum-fmt.txt`）
- 档 2：`/home/links-dev/deploy-artifacts/pm0109/d2/`（判定器输出目录）
- 日志：`/home/links-dev/app-x10.log`（155,081 起）
- 源码链：`40-build/native-shim/src/win32_atspi.c:1150-1200`
