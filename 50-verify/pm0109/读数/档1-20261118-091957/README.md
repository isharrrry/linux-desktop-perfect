# PM-0109 档1 正式判定（严格模式）— 2026-11-18 09:19

**件**：私有 FX `~/fx-private`，shim **`ae956c622593…`**（平台合并件：v7 flush + GetRole 修复 + UIA API，
815,904 B，base_commit `1e155a9`）；app 副本 `~/uia-testapp`（app dll `87a0fad8`、helper v3 `a101c648`）。
部署 FX 未动（`72f71231`，等运维换 `ae956c62`）。

## 结果：HIT=6/7（严格模式，不带 --ignore-role）

```
[A] nodes=99 roles={'frame': 12, 'menu item': 7, 'text': 53, 'split pane': 1,
                    'push button': 19, 'list item': 4, 'combo box': 1, 'check box': 2}
[1] 项目 tab      HIT  text         'stgit'            ctl_82
[2] history 页签  HIT  text         'History'          ctl_46
[3] 提交按钮      HIT  text         '提交'              ctl_17
[4] 暂存所有      HIT  push button  '暂存所有'           ctl_66
[5] 第一个暂存项  MISS —— a.txt 不在树里
[6] 取消所有暂存  HIT  push button  '取消所有暂存'        ctl_61
[7] 关窗口(7a)    HIT  frame        'SourceTree'       win_400001
    7b CLOSE_TEST PASS（before=2 after=0）
HIT=6/7   CONCL TIER1_PARTIAL   缺=[5]
```

GetRole 修复已生效：角色不再是恒 23，而是 37/43/56/61 等真实值（见 role 分布）。

## 第 5 项结论（已观测）：自绘行没有 AutomationPeer

- `<窗口>/ctl_1..ctl_88` 全在树里，含 `已暂存文件`(ctl_49)/`未暂存文件`(ctl_54) 分组标题，**没有任何 a.txt 行**。
- `[UIA] tick` 计数：`visited=678 peers=204 empty=124 empty_named=13 role_skip=5 controls=88 maxdepth=45`。
- `[UIA] empty_sample` 里文件区只有 `CommitAndFileStatusView|-`、`WorkingCopyChangeSetView|-`、`CheckBox|-`，
  **没有行级 peer 类型**；同样空名的侧边栏项却有兜底文本（`STTreeItemPresenter|分支`）。
- ⇒ 文件列表行是自绘，`peer.GetName()` 与可视子树兜底都拿不到；这不是名字/角色映射能修的。

## 档1 口径（按大肥鱼 11-18 裁定）

**部分达成，不开绿灯**：88 个控件节点在树、6/7 命中；第 5 项「第一个暂存项」因「FastTree 自绘行不建
AutomationPeer」不可枚举，**单独立项转号**（需移植层为列表行提供 peer），不计入档 1 通过。

## 复跑

```bash
APP=/home/links-dev/uia-testapp REPO=/tmp/stgit DISP=:481 DEPTH=8 WAIT_UIA=1 \
  FX=$HOME/fx-private/dotnet/shared/Microsoft.WindowsDesktop.App/10.0.11 \
  DOTNET=$HOME/fx-private/dotnet/dotnet \
  SHIM=$HOME/fx-private/dotnet/shared/Microsoft.WindowsDesktop.App/10.0.11/libwpfwin32.so \
  bash /home/links-dev/netTest/GitProj/linux-desktop-perfect/50-verify/pm0109/run481.sh
```
`WAIT_UIA=1` 必须带（tick 实测 13s 才出现，早枚举得到假 0）。
