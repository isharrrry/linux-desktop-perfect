# PM-0109 档 2（驱动）首轮实测 — 2026-11-17 09:10

状态：**BLOCKED（无控件可驱动）**，且发现一处「假成功」：DoAction 恒返回 true、零可观测效果。

## 复跑命令（在 127 上）

```bash
cd /tmp/pm0109-drive
python3 a11y_drive.py --display :405 --out /tmp/pm0109-drive/report.json --atspi-xy 300,200
# 对已在跑的实例复测（不重启）：追加 --attach
```

退出码：0=PASS 1=FAIL 2=BLOCKED 3=环境不可用

## 实测输出（原样摘录）

```
[A] registry=35 app_entries=1 nodes=3 roles={'23': 3}
      |SourceTree nActions=1 actions=[('激活窗口', 'Activate this window')]
      |SystemResourceNotifyWindow nActions=1 actions=[('激活窗口', 'Activate this window')]
      |SourceTree nActions=1 actions=[('激活窗口', 'Activate this window')]
[A] 有 action 的节点：3
[B] apps=35 SourceTree可见=19 空名childCount=-1=0
[B] SourceTree kids=[{"role": "frame", "name": "SourceTree", "nActions": null}, ...]
[C] 噪声最大变化像素 = 0
[C] 判定门限 = 200 像素（max(200, 10×噪声)）
[E] node=/org/a11y/atspi/accessible/wpf/win_400001 role=23 kinds=['window_activate'] ret=(true,) changed_px=0 bbox=None
[E] node=/org/a11y/atspi/accessible/wpf/win_400002 role=23 kinds=['window_activate'] ret=(true,) changed_px=0 bbox=None
[E] node=/org/a11y/atspi/accessible/wpf/win_400003 role=23 kinds=['window_activate'] ret=(true,) changed_px=0 bbox=None
RESULT BLOCKED
```

补充实验（先 `xdotool windowactivate` 把 Sourcetree 设为 active window，再 DoAction ×3）：
active window 确认为 `Sourcetree`，DoAction 仍返回 `(true,)`，`app.err` 中 `[ATSPI-ACTION]` 注入日志 **0 条**。
→ 说明注入分支没有执行（`g_atspi_pending_action_hwnd` 为 0，或 GetMessageW 未进该分支），DoAction 的 true 不携带「已注入」语义。

## 代码链（为什么档 2 现在还做不到）

- `40-build/native-shim/src/win32_atspi.c:1032` `wpf_atspi_register_window()`：只按**窗口**注册节点，没有遍历 WPF 视觉树注册控件 ⇒ 树上只有 frame。
- `40-build/native-shim/src/win32_atspi.c:950-960` `DoAction`：把 `n->hwnd ? n->hwnd : g_focus_window` 塞进 `g_atspi_pending_action_hwnd`，无条件返回 `TRUE`（只要 has_action）。
- `40-build/native-shim/src/win32_msg.c:874-916`：只有 pending 非 0 才在 `GetMessageW` 里投 `WM_LBUTTONDOWN/UP`；坐标取自 `$WPF_LINUX_ATSPI_ACTION_XY`（默认 `20,20`），**与控件身份无关**。
  ⇒ 即使注入成功，也只是「对窗口某固定像素点一次盲点击」，不是「点某个控件」。

## 环境坑（复跑必看）

1. `:405` 必须有 WM（本机用 `openbox`），否则 app 起来约 25s 后以
   `Win32Exception (1400) HRESULT_FROM_WIN32(ERROR_INVALID_WINDOW_HANDLE)`
   （`GetWindowRect` ← `WindowChromeWorker._GetWindowRect`）退出。
2. `WPF_LINUX_WIN32_SHIM` 必须指向 **FX 目录内的副本**（`/home/links-dev/.local/share/ldp/dotnet/shared/Microsoft.WindowsDesktop.App/10.0.11/libwpfwin32.so`）。
   指到 `40-build/native-shim/bin/libwpfwin32.so` 原文件同样以 1400 退出；脚本会自动比对 sha 后拷贝/备份。
3. `DOTNET_ReadyToRun=0` 必须带，否则初始化期 `BadImageFormatException`。
4. registry 里同一实例可能被 Embed 多份（实测本轮 `app_entries=1`，早前 16 份）；脚本按 path 去重、按 `NameHasOwner` 过滤僵尸。

## 脚本判据（为什么这个结论可失败）

- 阴性 N1：对 GetActions 为空的节点 DoAction，必须返回 false 且像素低于门限（本轮 SKIP：树上所有节点都有 action）。
- 噪声门限：3 帧空等取最大差分，判定门限 = max(200, 10×噪声)；本轮噪声 0。
- 阳性判定：控件级 action + DoAction 后像素变化 > 门限，缺一不算 PASS。

---

## 补测 A：NodeJS `fb31505`（shim `7893b50a`）端测 — 2026-11-17 09:24

实例：`:405`，测试 shim 以**独立文件名**放在 FX 目录内（`libwpfwin32-test7893.so`），
FX 根 `libwpfwin32.so` 全程未动（`e412afb7…`），跑完即删。

### 结论一：修复有效（已观测）

- ATSPI=1 实例 **1s 就绪、未崩**（此前 :303 上 30s 内崩 33%~67%，本轮 :405 三连测均未崩）。
- 三次 DoAction 均触发真实注入，stderr 实录：
  `[ATSPI-ACTION] injected click hwnd=0x400004 at 310,200`
  ⇒ `pending → PostMessageW(WM_NULL) → GetMessageW 消费 → wpf_queue_push` 这条链通了，
  「返回 true 但无人消费」已修掉。

### 结论二：像素仍为 0（已观测）

指定客户区坐标 `WPF_ATSPI_ACTION_XY=310,200`（**正确变量名，无 LINUX_ 前缀**）后，
DoAction 前后全屏差分 `changed_px(>8) = 0`、`bbox = None`。
⇒ 注入的 WM_LBUTTONDOWN/UP 没有引起任何可观测渲染变化。原因**未判别**，候选：
①坐标落在无响应区域；②WPF 命中测试不认这条合成消息（`Mouse.DirectlyOver`）；
③DOWN/UP 同刻连投被合并。下次需先拿窗口几何再定点。

### 结论三：档 2 仍 BLOCKED（已观测）

树中 5 个节点全部 `role=23`（frame），唯一 action 是「激活窗口/Activate this window」；
控件级 action 为 0。控件注册进树依赖 `UiaGetUpdatedCache` 桥（`win32_atspi.c:509` 仍 `E_NOTIMPL`）。

### 我自己的一处错误（更正）

前两轮我把坐标 env 写成 `WPF_LINUX_ATSPI_ACTION_XY`，**镜像里没有这个名字**，
所以日志一直是默认 `at 20,20`。正确名是 `WPF_ATSPI_ACTION_XY`（`win32_msg.c:887`）。
