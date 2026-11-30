# PM-0109 阶段 4 验收报告 v4（新件 2679f210 上的档 2 第二次测试）

- 日期：2026-11-18 23:25–23:30
- 现场：`:10` 自连 xrdp 会话（功能项算数；延迟/字节不并入真机口径）
- 本文件取代 `-v3.md` 中「档 2」一节；档 0（`d8d9920b` 三轮）按口径**不沿用**，待新件三轮。档 1 一节以本文件为准（新件复跑）。
- 判据预登记：`<HOME>/deploy-artifacts/pm0109-tier2/criteria-preregistered-20261118.md`（sha256 `afedcaa3…`）

## 0. 被测件与实例（本轮）

| 项 | 值 |
|---|---|
| shim | `2679f21018444bca7dbfe577327b6c3d1b568142ba15317d56437120d8fc3f1d`，820,848 B，commit `1196f08`（父 `c7e68cf` 槽位复用） |
| 部署 | `<HOME>/.local/share/ldp/dotnet/shared/Microsoft.WindowsDesktop.App/10.0.11/libwpfwin32.so`，maps inode 4757418；备份 `deploy-backup/shim-20261118-232506`，`expected-shim.sha` 已同步；60 s 出窗门通过 |
| `UiaBridge.dll` | `a101c648…`；app dll `87a0fad8` |
| 实例 A | PID **468467**、`[LAUNCH]` 第 **287,865** 行（23:25:06）、`X=144 Y=96 WIDTH=600 HEIGHT=518`（`xdotool getwindowgeometry --shell` 回读） |

## 1. 档 1：新件复跑 —— PASS 7/7（质量独立重判）

- 读数：`<HOME>/deploy-artifacts/pm0109-tier1/20261118-232538/report.json`（123 节点 / 114 ctl）。
- 动作覆盖：`点击` 333 处、窗口级 `激活窗口` 18 处（窗口节点保留默认动作，符合设计）。
- 我用 `qa-enum-format.py` 独立重判：`HIT=7/7 missing=[] TIER1_VERDICT=PASS`；[5] 命中 `list item 'a.txt_a.txt'`（ctl_92），不再被提交信息 `ctl_67` 抢走（角色优先级已修）。

## 2. 档 2：第二次测试 —— **FAIL（有效测试，但点击没有命中目标）**

读数：`<HOME>/deploy-artifacts/pm0109-tier2/20261118-232555/`。

### 2.1 判据逐条

| 判据 | 结果 | 证据 |
|---|---|---|
| G 目标未选中 | 通过 | before 在目标客户区点 `(124,166)` = `#F5F5F5`（灰白、未选中）；`verdict.json` `guard.before_click=INACTIVE`、`target_not_active=1` |
| C1 DoAction | 通过 | `(true,)` |
| C3 计划点=注入点 | **形式通过、实质不成立** | `[ATSPI] DoAction：控件 bounds=[199,254 138x17] ⇒ 注入点 268,262`（`app-x10.log` 的 `[ATSPI] DoAction` 段）、`injected click hwnd=0x3200008 at 268,262`；但见 2.2 |
| C2 内容区 AE | **不通过** | 内容区（x≥230, y≥103）AE=**0**；全窗 AE=168，bbox `10x139+12+252`（左栏展开箭头），与本目标无因果 |
| C4 选中态搬家 | **不通过** | 选中蓝带 before/after 均为 `[162,202]`（History 行，10,742 蓝像素），「文件状态」行 0→0 |

### 2.2 根因（已观测）：**坐标系错位，点击落空**

- 控件注册的 bounds 是**屏幕坐标**：`[199,254 138x17]`；窗口在 `(144,96)`。
- 换算到客户区是 `[55,158 138x17]`，中心 `(124,166)` —— 我裁 `client (54,157,140×20)` 得到的正是「文件状态」文字行，像素 `#F5F5F5`。
- 注入把同一组数字当**客户区坐标**用 ⇒ 实际点在客户区 `(268,262)`，该像素是 `#FFFFFF`（空白内容区）⇒ 点空了，视图当然不切。
- 这也解释了私有根为什么「看起来对」：私有根窗口在 `(0,0)`，屏幕坐标=客户区坐标，偏移为 0。

**推翻**「合成点击被 WPF 拒绝执行」这条归因：点击从未命中控件，该归因记**未证实**。真正要修的是注入前的坐标换算（或改用 XTest 按屏幕坐标真实注入），比「语义 Invoke」（PM-0142）小得多。

### 2.3 判据漏洞（我方认账）

C3 的「计划点=实际注入点」是自证式判据（两者同源），这次它也「通过」了。必须加**像素校验**：计划点在 before 必须是目标行的灰白、在 after 必须是选中蓝。本轮该校验一票否决（`268,262`=白，`124,166`=灰白）。下一轮判据按此收紧。

## 3. 档 0：新件上未跑

`d8d9920b` 上的三轮（451000 / 454586 / 455457）按大肥鱼口径不沿用；新件 `2679f210` 上需 B/C/D 三个实例各跑一轮 `qa-pm0109-d0.sh`，每轮记 PID / `[LAUNCH]` / 几何回读。

## 4. 结论与下一步

- 档 1 PASS（新件）；档 2 本轮**不通过**，原因写清为「屏幕坐标 vs 客户区坐标错位，点击落空」，不是「WPF 不认合成点击」。
- 档 2 要过，下一步只需：①「注入前把 bounds 从屏幕坐标换算成目标窗口客户区坐标」或「XTest 按屏幕坐标注入」；②复跑同一判据 + 像素校验；③档 0 在新件上补三轮。
- 本轮不写「UIA 可用」；按产品经理边界，档 2 未通 ⇒ 仍不算可用。

## 5. 产物清单

- 档 1：`<HOME>/deploy-artifacts/pm0109-tier1/20261118-232538/`
- 档 2：`<HOME>/deploy-artifacts/pm0109-tier2/20261118-232555/`（before/after/noise 600×518、verdict.json、steps.log、CORRECTION.md、c4-recheck-window-coords.log）
- 质量独立工具：`qa-tier2-verify.py`（AE/bbox/选中蓝带）、`qa-nodefind.py`（节点按名查）、`qa-binsearch2.py`（二进制多编码查串）、`qa-actions-probe.py`（活实例 GetActions）
- 质量基线：`<HOME>/deploy-artifacts/pm0109-tier2/qa-baseline-A.png`（600×518，蓝带 `[162,202]`）
- 证据截图：`E1-row.png`（客户区 `54,157,140×20` = 文件状态行文字）、`E2-raw.png`（原始 bounds 数字在客户区落在空白）
