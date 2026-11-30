# PM-0109 档1 — UIA 控件层首轮跑通（2026-11-18 09:16）

**件**：私有 FX `~/fx-private`（shim `72f71231` = v7 统一件）+ app 副本 `~/uia-testapp`
（app dll `87a0fad8`、GitSelfHeal `753ae5f3`、UiaBridge `351da639`）。
部署 FX 未动（`72f71231`）。

## 已观测

```
[UIA] tick=1 hwnd=0x400006 visited=678 peers=204 empty=124 role_skip=5 controls=75 maxdepth=45
[wait-uia] tick 已出现（12s）
[A] registry=28 app_entries=1 nodes=86 roles={'frame': 86}
APP org.a11y.atspi.SourceTree  节点=86  最大深度=2
CLOSE_TEST wid=0x00400006 windows_before=2 → after=0  CLOSE_VERDICT PASS
```

- 控件**已进 D-Bus 树**：`win_400006/ctl_1 .. ctl_75`，depth=2。直查 `win_400006/GetChildren` 返回 75 个 `ctl_*`。
- 名字全部正确：`MainToolbar`、`提交`、`拉取`、`推送`、`History`、`Search`、`已暂存文件`、
  `取消所有暂存`、`未暂存文件`、`暂存所有`、`stgit` …
- **`Accessible.GetRole` 对每个 ctl 节点都返回 `uint32 23`（frame）** —— shim 的 role 返回 bug：
  `Cache.GetItems` 那半按 role_id 返回了，但 `Accessible.GetRole` 这个 D-Bus 方法没有用节点 role_id。

## 判据（两种模式）

- 严格模式（按角色+名字，档1正式判据）：`HIT=1/7`（只有第7项窗口实体），因为 role 全是 frame。
- 参考模式 `--ignore-role`（只看名字，**不作档1判据**，用于 GetRole 修复前量化进度）：**`HIT=6/7`**
  - [1] 项目 tab `stgit` @ ctl_71 ✔
  - [2] history `History` @ ctl_36 ✔
  - [3] 提交 `提交` @ ctl_17 ✔
  - [4] 暂存所有 `暂存所有` @ ctl_55 ✔
  - [5] 第一个暂存项 `a.txt` **MISS** —— 控件树里没有 a.txt 行（`已暂存文件`/`未暂存文件` 分组标题在，
        但列表行未进 peer 树；`empty=124` 里可能包含它）
  - [6] 取消所有暂存 `取消所有暂存` @ ctl_50 ✔
  - [7] 关窗口 7a/7b ✔（7b `CLOSE_VERDICT PASS`）

## 需要谁修

1. **平台**：`Accessible.GetRole` 按 `n->role_id` 返回（现在全 23）。修好后严格模式应直接变 6/7。
2. **系统与底层**：第 5 项 `a.txt` 未进 peer 树 —— 查 FastTree 文件列表行的 AutomationPeer
   （是否虚拟化/空名被跳过/未实现）。

## 复跑

```bash
APP=/home/links-dev/uia-testapp REPO=/tmp/stgit DISP=:481 DEPTH=8 WAIT_UIA=1 \
  FX=$HOME/fx-private/dotnet/shared/Microsoft.WindowsDesktop.App/10.0.11 \
  DOTNET=$HOME/fx-private/dotnet/dotnet \
  SHIM=$HOME/fx-private/dotnet/shared/Microsoft.WindowsDesktop.App/10.0.11/libwpfwin32.so \
  bash /home/links-dev/netTest/GitProj/linux-desktop-perfect/50-verify/pm0109/run481.sh
```
`WAIT_UIA=1` 必须带：UIA bridge 实测 12~15s 才跑第一次 tick，早枚举会得到「控件为 0」的假结论。
