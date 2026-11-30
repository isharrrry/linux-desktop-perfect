# 档 2（20261118-232555）C4 坐标更正

## 结论

判定 **不变**：`TIER2=FAIL`。但 `verdict.json` 里 `c4` 三个字段是**用错坐标算出来的，以本文件为准**。

## 错在哪

脚本把 `viewstate.py compare --point` 传成了**屏幕坐标**（268,166）而不是**窗口坐标**（124,166）。
屏幕点 (268,166) 落在内容区的蓝色标题条上，于是 `POINT_SELECTED_*` 被误报成 1。

## 用正确坐标在同一份 before/after 上重算

```
NAV_XMAX=229
BANDS_BEFORE=[(1, 54), (179, 202)]
BANDS_AFTER=[(1, 54), (179, 202)]
POINT_SELECTED_BEFORE=0
POINT_SELECTED_AFTER=0
ORIGIN_DESELECTED=0
TARGET_NOT_ACTIVE=1
```

点击点窗口坐标 (124,166) = 「文件状态」行（控件 bounds `[199,254 138x17]` 屏幕 → 窗口 `55..193, 158..175`）。
`before` 未选中（0），`after` 仍未选中（0）；选中蓝带 `y=179..202`（History）前后完全一致 ⇒ **视图没有切换**。

## 其它判据（不受该 bug 影响）

| 判据 | 结果 | 证据 |
|---|---|---|
| G guard | PASS `target_not_active=1` | 点周边 9×9 蓝色占比 0% |
| C1 DoAction | PASS `(true,)` | 日志与调用返回 |
| C3 计划点=注入点 | PASS `268,262` = `268,262` | `[ATSPI] DoAction：控件 bounds=[199,254 138x17] ⇒ 注入点 268,262` / `[ATSPI-ACTION] injected click hwnd=0x3200008 at 268,262` |
| C2 内容区 AE | FAIL `0 < 5000` | 裁剪区 x270..600, y103..518 AE=0 |
| C4 选中态 0→1 / 1→0 | FAIL | 见上表重算 |

全窗 AE=168，全部落在 `x=12..21, y=252..391` 的 10px 竖条（左栏树控件一个展开箭头的状态变化）。
该变化与「文件状态」行无关，**因果未证实**，不当作应用对点击的响应。

## 复算命令

```
python3 50-verify/pm0109/viewstate.py compare \
  before.png after.png --rect 0,0,300,518 --point 124,166
```

输出已存本目录 `c4-recheck-window-coords.log`。
