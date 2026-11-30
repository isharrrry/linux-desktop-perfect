# PM-0109 阶段 4 验收报告（UIA 档 0/1/2）v3

- 日期：2026-11-18 23:12–23:19
- 现场：`:10`（自连 xrdp 会话，显示号 10；延迟与字节数不并入真机口径，功能项算数）
- 本报告覆盖 `stage4-acceptance-20261118.md`（v1）与 `-v2.md`。凡 v2 中「不沿用」的轮次，本报告不再引用。
- 判据预登记：`/home/links-dev/deploy-artifacts/pm0109-tier2/criteria-preregistered-20261118.md`（sha256 `afedcaa36b83a7c222e4da3e5f5d5bfde7a2b9189864caf5d500be3a5c1ebb25`），在档 2 数据产生前写定。

## 0. 被测件与工具（每轮核对）

| 项 | 值 |
|---|---|
| shim `libwpfwin32.so` | `d8d9920b6339df6e884fac0c9e2620492df82224745168afc9e7fe1cda4900ea`（`/home/links-dev/.local/share/ldp/dotnet/shared/Microsoft.WindowsDesktop.App/10.0.11/libwpfwin32.so`，maps inode 4757407） |
| `UiaBridge.dll` | `a101c6480fdca1fa53908c84a61f19ade701c6166465691452e7a1a621440dd8` |
| app dll | `87a0fad8` |
| 档 0 判定脚本 | `/home/links-dev/deploy-freeze/qa-pm0109/qa-pm0109-d0.sh` sha256 `9755da5c82617386ea1cb0c6b57c2e0575f4d2df8931c96f6a9ad5247c46f82c` |
| 运行环境 | `WPF_LINUX_ATSPI=1` + `DOTNET_STARTUP_HOOKS` |

**不沿用的旧轮次（明确写死）**：`:10` 上旧 shim `76dbd3c2` 的 429566（`[LAUNCH]` 155,081）、434440（159,851）、436197（161,879）；`d8d9920b` 上的 439285（166,791）——按大肥鱼口径一并标「不沿用」，档 0 以本报告三轮为准。

## 1. 档 0：ATSPI=1 下 `:10` 窗口正常、UI 不卡死、3 次一致 —— **PASS（3/3）**

每轮都重新启动实例，由运维给新 PID，我独立回读窗口与几何后跑判定脚本。

| 轮次 | PID | `[LAUNCH]` 行 | 启动时刻 | 几何（`xdotool getwindowgeometry --shell` 回读） | 判定 |
|---|---|---|---|---|---|
| r1 | 451000 | 196,740 | 23:12:17 | `X=144 Y=96 WIDTH=600 HEIGHT=518` | PASS |
| r2 | 454586 | 224,832 | 23:16:23 | `X=144 Y=96 WIDTH=600 HEIGHT=518` | PASS |
| r3 | 455457 | 229,574 | 23:17:15 | `X=144 Y=96 WIDTH=600 HEIGHT=518` | PASS |

三轮 JSON（其余字段全 0）：

```
{"tag":"d0-final-r1-451000","verdict":"PASS","map":"IsViewable","geom":"600x518","x_rc":0,"alive":1,"unhandled":0,"terminating":0,"process_died":0,"sync_lock":0,"sha":"c0ed00aa338700be"}
{"tag":"d0-final-r2-454586","verdict":"PASS","map":"IsViewable","geom":"600x518","x_rc":0,"alive":1,"unhandled":0,"terminating":0,"process_died":0,"sync_lock":0,"sha":"a48e95bd4ebffcb3"}
{"tag":"d0-final-r3-455457","verdict":"PASS","map":"IsViewable","geom":"600x518","x_rc":0,"alive":1,"unhandled":0,"terminating":0,"process_died":0,"sync_lock":0,"sha":"3a9ba026e57df9e4"}
```

判据逐条：`Map State=IsViewable`；`timeout 5 xdpyinfo` rc=0（X 未卡死）；进程存活（`xdotool getwindowpid` 与运维报的 PID 一致）；`Unhandled exception`/`application is terminating`/`process-died`/`SynchronizationLockException` 各 0。截图非白屏（r1/r2 1,187 色，r3 1,171 色）。启动后 `[ATSPI] 节点表满` 0。

### 1.1 三次一致性（按像素判，不按文件 sha 判）

窗口区域两两比较（600×518，窗口裁剪）：

```
r1 vs r2 : AE=0
r1 vs r3 : AE=884   bbox 34x26+410+1
r2 vs r3 : AE=884   bbox 34x26+410+1
```

- **内容区（`600x490+0+28`，即 y≥28 的全部内容）三张逐像素 AE=0**（`r2 vs r3` → 0，`r1 vs r3` → 0）。
- 唯一差异是标题栏内 `34x26+410+1`（最小化按钮左侧）一个**橙色方块 + 白色旗帜形指示器**，r1/r2 有、r3 没有。差异像素 884 = 34×26，即该方块整体。
- 同一实例 455457 稍后再拍一张：与 r3 差 884、bbox 完全相同、颜色数回到 1,187 ⇒ 该指示器**是出现/消失的瞬态元素**（背景活动指示一类），不是布局或渲染差异。
- 结论：三轮「窗口正常 + UI 不卡死 + 内容一致」成立；文件 sha 不同仅因 PNG 元数据（日期块），像素为准。该瞬态指示器的归属**未观测**，只记录现象，不据此判缺陷（如需追，另开号）。

## 2. 档 1：枚举到 8 步用到的控件 —— **PASS 7/7**

- 实例 439285、`[LAUNCH]` 166,791（`d8d9920b`），枚举读数 `/home/links-dev/deploy-artifacts/pm0109-tier1/20261118-230819/report.json`（123 节点 / 113 唯一 `ctl` / depth 3）。
- 我用修正版 `qa-enum-format.py` 独立重判：`HIT=7/7`、`TIER1_VERDICT=PASS`。
  命中：`text 'stgit'(ctl_107)`、`text 'History'(ctl_35)`、`text '提交'(ctl_17)`、`text '暂存所有'(ctl_89)`、`list item 'a.txt_a.txt'(ctl_92)`、`push button '取消所有暂存'(ctl_83)`、`frame 'SourceTree'(win_3200003)`。
- 首版匹配器把 `text 'second commit: modify a.txt'(ctl_67)`（提交信息）当文件行，属匹配器缺陷，已按角色优先级修正；旧输出保留为 `enum-fmt.before-matcher-fix.txt`，不作结论。
- 稳定性前置：12 连采全 `ctl=113 err=0`、`BUS_ISOLATED=YES`、`CONTROL_STABILITY=PASS`（`deploy-artifacts/pm0109-stability/20261118-230806/samples.txt`）。

## 3. 档 2：非破坏动作由 AT-SPI 驱动后应用侧真有变化 —— **本轮不通过（且本轮测试结构无效）**

### 3.1 已观测

- **C1** `DoAction(0)` 返回 `(true,)`。
- **C3 已观测**：`/home/links-dev/deploy-artifacts/pm0109-tier2/app2-231122.log:1624`
  `[ATSPI] DoAction：控件 bounds=[57,191 41x13] ⇒ 注入点 77,197`，
  同轮 `:1876` `[ATSPI-ACTION] injected click hwnd=0x400006 at 77,197`（hwnd 对得上）。
  即：**控件 bounds 被正确用于注入坐标**，几何链路成立。
- 候选件：`0f51c879…`（820,848 B，3 文件 +43/−2）；试验件 `2679f210…` 已冻结并标注「未通过」（源码提交 `1196f08`）。
- `:10` 部署面全程未替换，仍 `d8d9920b`。

### 3.2 未成立 / 未观测

- **C2 未观测**：平台自报 `AE=0`，但对应那次的前后截图没有落盘，无法复核；`pm0109-tier2/20261118-231121` 是 `TIER2=FAIL reason=history_node_not_found`（当时总线上实例数=2），`231133` 是 `no_instance`，两者都不是这次测量。
- **C4 不成立**：唯一留档的 `231148` 一套读数（`AE=1486`、节点 124→133）已被脚本开发作废（被测实例不是候选件、C3 SKIP、节点差异属 bridge 每秒重扫的 tick 噪声）；且该套里五张 `shot_*` 全为 1600×1000/92,256 B、AE 全 0，另有一对 `before/after` AE=1486、bbox `1415x212+16+7`，两套截图口径不一致，差异不可归因。
- **测试结构无效（关键）**：点击前 `before` 里 History 已是选中态（左侧 `History` 蓝底、中间已是提交列表），所以「切到 History」在结构上不可能发生；实测差异全在顶部 220px 条带（聚焦虚框/角标），**内容区（y≥220）AE=0**。

### 3.3 结论与下一轮要求（新开号，不滚雪球）

本轮档 2 **不通过**：既没有「应用侧真变化」的可复核读数，测试目标本身也选错了。要重开需同时满足：

1. 目标视图必须是**当前未选中**的视图（先判选中态：颜色/角色），不得对已是当前视图的页签发「切页」；
2. 判据改为**内容区 AE**（不再用整窗 AE），并要求二次枚举节点集变化作为阻断条件；
3. 注入后补 `WM_MOUSEMOVE`/鼠标状态（现现象：坐标正确、点击已注入，WPF 未当作用户点击执行）；
4. 每个私有根实例**单独一个日志文件**，截图只留 root 一套，sha/尺寸/时间戳写进 `report.json`。

## 4. 限制与未观测

- 本轮在 `:10` 自连 xrdp 会话完成；延迟与字节数不并入真机口径。
- 档 2 只在私有根做过，`:10` 未验（也不该验未通过件）。
- 标题栏瞬态指示器的语义（何时出现/消失）未观测。
- 档 1 的 `ctl_NN/win_NN` 只对当次实例有效，跨实例不许复用编号。

## 5. 复跑方法

```bash
# 档 0（每轮由运维重启实例后执行；WID 用 xdotool search 现查）
export DISPLAY=:10 XAUTHORITY=/home/links-dev/.Xauthority
WID=$(xdotool search --onlyvisible --name SourceTree | head -1)
xdotool getwindowpid $WID; xdotool getwindowgeometry --shell $WID
bash /home/links-dev/deploy-freeze/qa-pm0109/qa-pm0109-d0.sh $WID d0-final-rN-<PID>

# 像素一致性（窗口裁剪后两两比较；crop 结果同样落 deploy-artifacts，不落 /tmp）
cd /home/links-dev/deploy-artifacts/pm0109/d0
compare -metric AE d0-final-r1-451000.win.png d0-final-r2-454586.win.png null:
convert d0-final-r2-454586.win.png -crop 600x490+0+28 +repage c-r2.png
convert d0-final-r3-455457.win.png -crop 600x490+0+28 +repage c-r3.png
compare -metric AE c-r2.png c-r3.png null:
```

## 6. 产物清单

- 档 0：`/home/links-dev/deploy-artifacts/pm0109/d0/` —
  `d0-final-r1-451000.{root,win}.png`、`d0-final-r2-454586.{root,win}.png`、`d0-final-r3-455457.{root,win}.png`、
  对应 `*.log.txt`、`badge-r2.png`、`badge-r3.png`、`badge-wide-r2.png`、`c-r1/c-r2/c-r3.png`、`now2.{root,win}.png`
- 档 1：`/home/links-dev/deploy-artifacts/pm0109-tier1/20261118-230819/`、`/home/links-dev/deploy-artifacts/pm0109-stability/20261118-230806/`
- 档 2：`/home/links-dev/deploy-artifacts/pm0109-tier2/`（含判据预登记、各轮读数与日志）
