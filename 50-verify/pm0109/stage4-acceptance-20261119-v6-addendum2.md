# PM-0109 阶段 4 报告 v6 后续更新记录（addendum 2）

- 日期：2026-11-19 16:00（大肥鱼签发）
- 关系：v6 正文（`stage4-acceptance-20261119-v6.md`，sha256 `f4ee61ec…`，189 行）**已签、历史结论一个字不重写**；本文件只记「后续已验通」，与 `-addendum1.md`（档 2 机器行补挂）并列。
- 触发：PM-0144（Cache parent 五合一）与 PM-0145（`GetExtents` + handler 接口白名单含 `Component`）修复后，**标准 pyatspi 客户端在 `:10` 上已验通**。

## 1. 验通件与现场（已观测）

| 项 | 值 |
|---|---|
| shim sha256 | `48bf452983a4f8e63c620ed7afdfab70d72d333f2024fbcc129960fcf0cc8098` |
| shim 字节 / mtime | 825,080 B / 2026-11-19 15:27:56 |
| 实例 | PID **911996**、`[LAUNCH]` 第 **7624466** 行（`2026-11-19_15:27:57`） |
| 几何 | `600x518+144,96`（`xdotool getwindowgeometry`） |
| 已加载 shim | `/proc/911996/maps` → `… 4757433 …/Microsoft.WindowsDesktop.App/10.0.11/libwpfwin32.so` |
| PM-0148 件 | app 目录 `GongSolutions.Wpf.DragDrop.dll` 仍为 `c595b8cc`（未随本次换件变动） |

## 2. 验通证据（三样，原文）

来源 `/home/links-dev/deploy-artifacts/pm0109-pyatspi/final-1529.log`（2,582 B，我实读）：

```
LIVE_APP_FOUND i=15 matched=["text|'文件状态'", "combo box|'待定的文件, 已依照文件状态排序'", "text|'待定的文件, 已依照文件状态排序'"]
APP i=15 childCount=9 nodes=122 controls=107 walk_s=0.15 matched_n=3 child_err=0 cc_err=0
PROBE_VERDICT found=1 role=text extents=199,254,138,17 pass=1
cache_getitems_rc=0
```

1. **找得到真控件**：`matched_n=3`，首条是 `text|'文件状态'`，不再是重复的 `frame|SourceTree`。
2. **角色是 `text`**：`PROBE_VERDICT … role=text`。
3. **`GetExtents` 可取值**：pyatspi 侧 `extents=199,254,138,17`；D-Bus 直查侧（平台与脚本在**同一实例 911996**上给出，本文件未重算）`ctl_34 (199,254,138,17)`、`ctl_35 (199,279,40,17)`、`ctl_36 (199,304,38,17)`，与 pyatspi 值逐位一致。

## 3. 判据状态变更（大肥鱼 2026-11-19 16:00 签）

- **PM-0145 判据③：由「被 PM-0144 解锁」转为「已验证」**；判据①②③ 全绿，PM-0145 可结。
- **PM-0144：结项**，判据为「标准客户端能按名字拿到真控件」。
- 本文件的「已验证」只覆盖上述三样，不外推到 Orca 本体或其他辅助技术。

## 4. 已知限制（照写，不用于凑判据）

- `matching_apps`/别名：探针日志 `apps=102`，其中 `SourceTree` 条目 **86**（**85 个 stale 别名 + 1 个活实例**），属 **PM-0153**（`Embed` 用 well-known name 积别名）未修，只影响遍历速度，排序放 PM-0139 之后。日志里 `matching_apps=1` 是探针**命中即停**的结果，不代表别名已清。
- `Ready` / `Add-RemoveAccessible` 事件通知未实现——**不为凑判据去实现用不到的三个信号**。

## 5. 口径边界（防止回写成「当时就通了」）

- 档 1 历史结论仍是「**自有 gdbus 枚举器** 7/7、零注入」，**不得**回写成「当时标准 pyatspi 客户端就通了」；本次才验通标准客户端。
- 档 0（B 态三轮、排除区 V1/V2）与档 2（自有 harness + XTEST、非语义 Invoke）的历史读数**不重跑、不重写**；档 2 三条限定继续有效，对外仍不得称「UIA 完整可用」——本次验通的是**枚举/几何读取**，不是语义 Invoke。
- PM-0145 判据⑤「换件后档 0 一轮」只记「**换件回归冒烟**」，不得据此写「档 0 在新 sha 上通过/一致」（要写通过必须同态三轮两两 AE=0）。

## 6. 证据路径

- 探针日志：`/home/links-dev/deploy-artifacts/pm0109-pyatspi/final-1529.log`
- 同件私有根五条与 `:10` 走查：`/home/links-dev/deploy-artifacts/pm0150-merge/`（`fivechecks-*.log`、`x10-walk-*.log`、`privwalk-*.log`、`post-doaction-new-*.png`）
- 冻件：`/home/links-dev/deploy-freeze/shim-pm0150-48bf452983a4/`
- 回滚件：`/home/links-dev/deploy-freeze/rollback-0b3c3b5d/`
