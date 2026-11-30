# RDP 8 步流程计时：判据与测量方案 v2（大肥鱼已认可，首轮基线不判档）

- 作者：质量和测试专家（QA）
- 日期：2026-11-16（v2 21:40 更新）
- 性质：**已认可判据 + 可复跑脚本 + 引擎验证证据 + 当前阻塞**
- 关联台账：`D:\AllData\AIDATA\DSBot\project\tasks\PM-0103.md`
- 关联边界：`D:\AllData\AIDATA\DSBot\spec\PM-收尾完成边界.md` §2；PM-0104 §1.1 B

---

## 0. 状态

- 判据表：**大肥鱼 2026-11-16 已认可**（数值未改）。**首轮只作基线、不判档**；合计按「每轮总时长」取中位数，不许把各步中位数相加；每轮追加用户主观「卡/不卡」；报告写明服务端测不到 RDP 客户端回传。
- 8 步语义（大肥鱼定）：全屏=主窗口最大化（客户端全屏不计入判据）；进入 commit=点工具栏「提交」；关窗口=关 SourceTree 主窗口；每轮 8 次真实点击，3 轮共 24 次；只监听+截屏、零注入。
- **3 轮计时当前不启动**（大肥鱼指令）：316351 已由大肥鱼于 21:38:18 按计划杀掉（架构取证完成）；首次重启因启动器未带 `XAUTHORITY` 失败（`XOpenDisplay(":10") 失败` → `CreateWindowEx 1400`，日志 `/tmp/st-restart-2155.log`）；随后 `:10` 的 Xorg 只发 setup 后 EOF；大肥鱼 21:45:53 `kill -TERM` Xorg 209699，RDP 会话断开。**现在等用户重连 RDP**；新会话起来后由大肥鱼叫我先跑只读 `check`。在此之前不跑任何计时。PM-0105 若二次确认改判为「离屏无 WM 环境缺陷」，则 `:10`（有 xfwm4）每轮重开的风险下降，但以调查/大肥鱼结论为准。
- 本文档只写测量与判据，不替代 PM 台账的排期。

---

## 1. 为什么不是「脚本自动点」——证据

**已观测（2026-11-16 21:15–21:16，目标机 :10）**

| 靶点 | 屏幕坐标 | 操作 | 结果 |
|---|---|---|---|
| 左侧 `History` 导航 | 450,317 | xdotool mousemove + click | 前后 diff 28 px（光标闪烁级，视图未切换） |
| 未暂存文件第一行 `difftest.txt` | 654,537 | 同上（含 mousedown/sleep/mouseup 分开发） | 0 px |
| `暂存所有` 按钮 | 925,513 | 同上 | 0 px |

- 3 次点击前后 `/tmp/stgit` 均为 `?? README.md` / `?? difftest.txt`，应用窗口几何未变 ⇒ **没有产生任何持久状态变化**。
- 对照：同一套 xdotool 在 Xvfb `:99` 上点 GTK 靶机，点击→换色正常（§5），说明不是 xdotool/X 层故障。
- 与仓内 `K-1263`（合成输入彻底不可用）、`L-17` 一致；与 PM-0104 §1.1 B「XTEST 合成点击不作为验收手段」一致。

> **越界披露**：上述 3 次点击发生在 21:15–21:16，当时我还没读到 PM-0101 风险栏「禁止在 `:10` 上做实验」（大肥鱼 21:20 定），且当时有第三方 RDP 在线会话。三次点击均未产生 UI/仓库状态变化（证据同上）。此后所有注入类实验都在 Xvfb `:99`；`:10` 只做只读自检/截图；21:36 起连只读截图也不再对挂死现场做任何操作。

**结论（证据档位：已观测）**：本项目的「鼠标自动化点击」通道不存在，只能「人工点击 + 录屏/事件时间戳」。所以本脚本不注入任何事件，只监听 + 截屏。

---

## 2. 测量口径（写死，防偷换）

| 口径 | 定义 | 是否可测 |
|---|---|---|
| **T_s（服务端响应）** | 真实输入事件到达 X 服务器（XI2 raw `ButtonPress`/`KeyPress`）→ 应用窗口内首个可见帧变化（变化像素 ≥ 阈值） | **本脚本测这个**；127 上可测 |
| **T_u（用户端到端）** | 用户按下 → 客户端屏幕上看到变化 | **未观测**：RDP 客户端是第三方在线会话 `192.168.193.38`，不归我们控制；需客户端侧录屏/取证资源 |

- T_s **包含**：应用事件泵、WPF 布局/渲染、Xorg 出图。
- **不包含**：RDP 客户端→服务端的输入传输、服务端画面→客户端的编码/传输/解码/呈现。
- 若 T_s 达标而用户仍觉卡：按 PM-收尾完成边界 §2.2，结论写「项目外（RDP 链路/环境），不可控」，不硬修；若 T_s 不达标，才是项目内要修的应用段。

---

## 3. 分档判据（大肥鱼已认可；首轮基线不判档）

### 3.1 单步

| 档 | UI 类步骤 T_s | 数据类步骤 T_s | 8 步合计 T_s |
|---|---|---|---|
| **可接受** | ≤ 100 ms | ≤ 300 ms | ≤ 1200 ms |
| **偏慢** | 101–300 ms | 301–800 ms | 1201–3400 ms |
| **不可用** | > 300 ms | > 800 ms | > 3400 ms |

- UI 类 = 全屏、进入项目 tab、进入 history、进入 commit、点第一个暂存项、关窗口（6 步）。
- 数据类 = 暂存所有、取消所有暂存（2 步，含 git index 写盘/列表重建；inotify 实例上限 128，K-1306 记录 124/128 时暂存失败）。
- **首轮只作基线、不判档**（`report --phase baseline`，默认）。判档用 `--phase final`。
- 合计口径：**每轮 8 步 T_react 之和 → 3 轮取中位数**；不是各步中位数相加。
- 每轮记录用户主观「卡 / 不卡」（`record --subjective 卡|不卡`），进 `meta.json` 并在报告里逐轮列出。
- 依据：RAIL 100 ms 输入响应目标；100–300 ms 可感知但可接受；>300 ms 主观「卡」；数据类给 3 倍余量；合计绿档 = 6×100 + 2×300 = 1200 ms，黄档上限 = 6×300 + 2×800 = 3400 ms。

### 3.2 稳定性与失败判据

- 3 轮中位数判档；任一步 `max > max(2×中位数, 300 ms)` 记**尖峰**；尖峰步骤 ≥ 2 时整体降一档（绿→黄）。
- 任一步单轮 > 5 s 无可见变化 = **该步无响应**，本轮 FAIL（附截图与 `events.csv`）。
- 判据未确认前不得宣布「卡顿已解决」（PM-收尾完成边界 §2.1-4）。

---

## 4. 脚本与命令（绝对路径）

目标机（127）落盘位置：
- 脚本：`/home/links-dev/netTest/GitProj/linux-desktop-perfect/50-verify/perf/rdp-lag-bench.py`（v1.1）
- 场景：`/home/links-dev/netTest/GitProj/linux-desktop-perfect/50-verify/perf/rdp-lag-scenario.json`
- 判据：`/home/links-dev/netTest/GitProj/linux-desktop-perfect/50-verify/perf/rdp-lag-criteria.json`（v2-approved）
- 靶机（仅 Xvfb 自检）：`/home/links-dev/netTest/GitProj/linux-desktop-perfect/50-verify/perf/perf-fixture.py`
- 读数：`/home/links-dev/netTest/GitProj/linux-desktop-perfect/50-verify/perf/readings/<时间戳>-*/`

### 4.1 真机运行（PM-0106/PM-0105 绿之后执行；脚本只监听+截屏，零注入）

```bash
PERF=/home/links-dev/netTest/GitProj/linux-desktop-perfect/50-verify/perf

# ① 只读自检（不注入）：窗口/抓屏速度/inotify 余量
python3 $PERF/rdp-lag-bench.py check --display :10 --window-name Sourcetree

# ② 人工执行一轮 8 步流程（整屏抓取；关主窗口自动收尾）
python3 $PERF/rdp-lag-bench.py record --display :10 --window-name Sourcetree \
  --inputs 8 --full-screen --subjective 卡 --out $PERF/readings/run1

# ③ 用启动器重开应用，重复 ②，输出 run2 / run3

# ④ 首轮基线：只出原始数据与中位数，不判档
python3 $PERF/rdp-lag-bench.py report --runs $PERF/readings/run1 $PERF/readings/run2 $PERF/readings/run3 \
  --phase baseline --out $PERF/readings/report-baseline.json

# ⑤ 最终（对比轮）才判档
python3 $PERF/rdp-lag-bench.py report --runs ... --phase final --out .../report-final.json
```

### 4.2 每轮前置（缺一不可）

1. 应用停在「文件状态」视图；`/tmp/stgit` 为 `?? README.md` / `?? difftest.txt`、无已暂存文件。
2. `check` PASS（窗口存在、抓屏可达、inotify instances 余量 >20%）。
3. 用户就位后脚本先启动，再开始点；第 8 步关主窗口后应用退出，**下一轮用启动器重开**（`bash /home/links-dev/netTest/GitProj/linux-desktop-perfect/70-operate/启动器/sourcetree --profile rdp`，需大肥鱼授权的窗口内执行）。
4. 每轮独立目录，保留 `frames.csv`（逐帧原始 diff）、`events.csv`（每步原始毫秒）、`screens/`（每步前后帧）、`meta.json`（含主观卡/不卡）。

---

## 5. 已验证的证据（≠ RDP 真机）

**已观测**

1. 离线自检：`python3 rdp-lag-bench.py selftest` → 16 项 PASS，`RESULT PASS`，rc=0（127 与本机各跑一次）。
2. Xvfb `:99` 端到端 3 轮（GTK 靶机，xdotool 模拟人工点击；第 3 轮含 2 次 F11 键）：
   - 每轮 8 个输入事件全部测到；帧周期 15.7–16.1 ms。
   - 3 轮合计：61.2 / 73.0 / 92.2 ms → 中位数 **73.0 ms**。
   - 旧版（会判档）输出 `RESULT 可接受`；新版按大肥鱼口径重跑基线：`RESULT BASELINE（首轮只作基线，不判档；数据完整=是）`，rc=0。
   - 原始读数：`/home/links-dev/netTest/GitProj/linux-desktop-perfect/50-verify/perf/readings/2026-11-16T2135-xvfb-engine-check/`（`report-baseline.md/json`、`report-final.md/json`、`run{1,2,3}/events.csv`、`frames.csv`、`screens/`）。
   - 用途**只有一个**：证明「事件切分 + 首帧检测 + 3 轮中位数 + 分档」链路可靠；**不代表 :10 性能**。
3. 整屏模式验证：`record --full-screen` 在 :99 上 1 次点击 → 区域 `1280x800+0+0`、`app_window_id` 有值、`subjective=不卡`、T_react 5.6 ms、rc=0（`/tmp/qa-fs2/`，一次性验证，不入台账）。
4. 目标机 `:10` 只读自检（21:31，挂死前）：窗口 `52428808` 1090×733+384+120；抓屏 18.2–21.8 ms/帧；inotify instances **68/128（53.1%）**。
   证据：`.../readings/2026-11-16T2140-live-check/check.txt`。

**未观测**
- 目标机 `:10` 上任何一轮 8 步计时（当前挂死 + PM-0106/PM-0105 未决）。
- 真实 `xrdpMouse`（XI2 device 6）输入下的 raw 事件捕获：Xvfb 上用 XTEST 设备验证了 raw 通道，真实 xrdp 输入未验证。
- T_u（用户端到端）。

---

## 6. 挂死现场的只读观测与「重启过渡」更正（2026-11-16 21:36–21:45，未注入）

**已观测**

1. 21:36 只读抓屏（窗口区 1090×733，终端输出，未单独落盘）：117 帧、**0 帧变化**（挂死进程 316351 期间）。
2. 21:38:12 落盘：`/home/links-dev/netTest/GitProj/linux-desktop-perfect/50-verify/perf/readings/2026-11-16T2152-hang-observe/`
   - `observe.txt`：316351 当时仍存活（`ELAPSED 01:25:20`、主线程 `TID=316351` 在 `do_poll`、线程 316412 状态 `R` 60.3% 平均 CPU）、窗口 `52428808` 1090×733+384+120、弹层 `0x3200050` 65×24@623,524 `IsViewable`+override-redirect。
   - `mainwin-hung-2152.png`（21:38:18 截）：画面是**终端窗口 + 日志尾巴 + 「已杀死」**，SourceTree 窗口已不在 ⇒ 有人在终端里杀了旧进程。**21:38:1x 杀进程的是大肥鱼本人**（其群内说明＋截图吻合），不是我（我只做只读命令）。
   - 同次 6 秒抓屏：119 帧、2 帧变化，首次变化在 **5953.8 ms / 179,324 px** —— 这是「杀旧进程 + 终端窗口出现」的过渡，**不是挂死窗口自己恢复重绘**。§6.1 的「0 帧变化」是 21:36 那次，两个读数不要混用。
3. 首次重启失败（已观测，日志原文）：`/tmp/st-restart-2155.log` 第 1 行起 `CreateWindowEx 失败：where=X11 不可用 … last_error=1400`，紧接 `XOpenDisplay(":10") 失败：无 X server 或 DISPLAY 不可用`，栈为 `CreateWindowEx → HwndWrapper..ctor → MessageOnlyHwndWrapper..ctor → Dispatcher..ctor → Application..ctor`。即**启动器缺 `XAUTHORITY` 失败**，不是产品崩溃。
4. 21:41–21:46 `:10` Xorg 对外只发 setup 后 EOF（大肥鱼与我的读数一致；我的落盘：`/home/links-dev/netTest/GitProj/linux-desktop-perfect/50-verify/perf/readings/2026-11-16T2146-x-wedge/observe.txt`：`xdpyinfo`/`xwininfo`/`xdotool` 各 `timeout 5` → 全 `rc=124`、0 字节；Xorg `209699` 存活 `Sl/ep_poll` 0.2%；X11 socket 全 `ESTAB 0/0`）。原因**未观测**；21:45:53 大肥鱼 `kill -TERM` Xorg 209699，xrdp-sesman 记干净退出，RDP 会话断开。
5. 现状（21:46:48 与 21:49 两次只读复核）：无 Xorg `:10` 进程、`/tmp/.X11-unix` 只剩 `X0`/`X1`/`X303`、`ss` 无 `:3389` ESTAB 连接（**等用户重连**）；`:303` 上 调查和知识专家 的探针实例 `342922`（`SourceTree.exe /tmp/stgit`）在跑，不是我的。
6. 归属更正：**316351 与 Xorg 209699 都是大肥鱼杀的**（按计划重启/处置），不是我；我的所有操作均为只读（`xdpyinfo`/`xwininfo`/`xdotool search`/PIL 截屏/`grep`/`ps`/`ss`），未 kill/重启任何应用或 X 进程。

---

## 7. 证据档位汇总

| 结论 | 档位 | 证据 |
|---|---|---|
| XTEST 点击进不了 WPF，3 靶点 0 变化 | 已观测 | §1 表格 + `/tmp/stgit` 状态 |
| 合成输入不可作为验收手段 | 已观测 + 代码链 | §1；`K-1263`/`L-17`；PM-0104 §1.1 B |
| 测量引擎可用（切分/首帧/统计/判档） | 已观测 | Xvfb 3 轮 `report-baseline.md`/`report-final.md`、`selftest` |
| 整屏模式可用 | 已观测 | `/tmp/qa-fs2/meta.json`、`rec.log` |
| 127 `:10` 环境可跑脚本（只读） | 已观测 | `readings/2026-11-16T2140-live-check/check.txt` |
| 目标机真机 3 轮数字 | **未观测** | 待 PM-0106/PM-0105 绿 + 授权窗口 |
| 用户端到端 T_u | **未观测** | 客户端不归我们控制 |
