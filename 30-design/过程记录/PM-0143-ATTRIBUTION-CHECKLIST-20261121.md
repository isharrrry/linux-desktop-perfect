# PM-0143 A/B 注入复核与差异归因清单（跑之前锁定）

日期：2026-11-21 22:4x　执行：系统与底层开发程序员　用途：两臂数据回来后按此机械归因

## 0. 先说结论性判法（三条）

1. 两臂**事件序列同类同序**（motion→press→up 各一次）且**坐标一致**（±1 px）而结果不同 ⇒ 归因到
   **时序或焦点**，不是「注入路径不一样」；必须再做一次「同 hold 时间 + 同焦点」的对照才能分离这两项。
2. 两臂**事件序列缺类或次序不同**（例如一臂没有 motion、或 up 先于 press）⇒ 归因到**事件序列**。
3. 两臂**注入点不同**（>1 px）⇒ 先归因到**坐标基准**（A 臂 bounds 快照 vs B 臂实测几何），
   坐标不一致时的结果差异不得写成「路径差异」。

## 1. A 臂（app 内 shim 发 XTest）真实实现（代码链）

- `40-build/native-shim/src/win32_atspi.c:1528-1549`：**语义路径优先**——托管侧注册了
  `g_action_invoker2` 时只排 `(hwnd, ctl_id)`，日志 `[ATSPI-INVOKE] queue … semantic=1 xtest=0`，
  **完全不走 XTest**。
- `win32_atspi.c:1576-1590`：控件 bounds（**屏幕坐标**）取中心得注入点；无 bounds 直接
  `拒绝注入`（`[ATSPI] DoAction 失败：控件无 bounds`）。
- `win32_atspi.c:1592-1658`：XTest 旁路——
  `wpf_x11_set_input_focus` → `usleep(80ms)` → `XWarpPointer(warp_screen)` → `usleep(20ms)`
  → `XTestFakeButtonEvent(press)` → `usleep(150ms)` → `XTestFakeButtonEvent(release)`；
  日志 `[ATSPI-XTEST] conn=same|own bounds_screen=… origin=… client=… warp_screen=… hwnd=…`。
- `WPF_ATSPI_ACTION_XTEST_CONN=own` 才新开连接（源码注释称「C 臂」），默认复用 app 连接。
- 回退路径（仅当 XTest 失败）：`win32_msg.c:1038-1105` 走合成 `WM_LBUTTONDOWN/UP`，
  日志 `[ATSPI-ACTION] coord screen=… origin=… client=…` / `injected click … at x,y`。

**A 臂有效性的硬门**：窗内必须能看到 `[ATSPI-XTEST]` 行，且**没有** `[ATSPI-INVOKE] … semantic=1`。
只出现 INVOKE ⇒ 该次 A 臂根本没发 XTest，AB 对比无效，记 `UNASSERTABLE`，不是「A 臂失败」。

## 2. B 臂（外部 xdotool）

- 外部进程、自己的 X 连接，底层同样是 XTEST（motion + button press/release），
  **不设输入焦点**（除非脚本显式 `xdotool windowactivate`）。
- 与 A 臂的已知结构差异只有四项：连接来源、焦点设置、warp 方式（XWarpPointer vs XTest motion）、
  press→release 间隔（A 固定 150 ms，B 由脚本决定）。

## 3. 归因四轴（逐轴取数，缺一轴不得下结论）

| 轴 | A 臂取数 | B 臂取数 | 判定 |
|---|---|---|---|
| 坐标 | `[ATSPI-XTEST] bounds_screen/client/warp_screen`、`origin` | `xdotool getmouselocation` 点击前 + `xwininfo -id` 原点 | client 与 B 实际点差 ≤1 px 才算同点 |
| 事件序列 | app 侧 `E3-REPLAY` / 输入 trace：每臂的事件种类与次数 | 同左 | 同类同序才算「序列一致」 |
| 时序 | `[ATSPI-XTEST]` 日志时刻 → 效果出现时刻；hold=150 ms | 脚本注入时刻 → 效果时刻；hold 记录 | 先对齐 hold 再比，否则差异不可归因 |
| 焦点/连接 | `wpf_x11_set_input_focus` 必然执行；`conn=same` | 默认不聚焦；可加 `windowactivate` 对照 | B 臂要各跑一次「不聚焦/聚焦」才能排除焦点因子 |

## 4. 结果判读规则（直接照抄进复核结论）

- 若 A、B 两臂**都产生**「选中/切页」：写「两种注入路径在控件 X 上等价」——但必须同时给
  坐标差、hold 差、焦点状态三项读数，否则只写「本次两臂读数一致，未分离时序/焦点」。
- 若只有一臂生效：先按 §3 四轴排除坐标/时序/焦点；四轴都排除后，才允许写「差异在注入路径」
  并给出具体差异点（连接来源 / warp 方式 / 事件序列）。
- 若 A 臂走成语义路径（INVOKE）：该臂作废，`UNASSERTABLE`，不重跑也算一次有效记录。

## 5. 一键取数命令（窗内只读）

```
grep -n "ATSPI-XTEST\|ATSPI-INVOKE\|ATSPI-ACTION" <app stderr 日志>
xdotool getmouselocation; xwininfo -id <WID> | sed -n '/Absolute/p;/Width/p;/Height/p'
grep -c "E3-REPLAY" <app stderr 日志>
```

## 6. 边界

- 本文只定复核口径，不替代判据；等价/不等价的最终判法由质量判据与大肥鱼签。
- 两臂必须同控件、同动作、同起始态；任一项不同即不可比，记 `UNASSERTABLE`。
