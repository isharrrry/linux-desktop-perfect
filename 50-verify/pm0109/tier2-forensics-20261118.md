# 档 2 像素取证与判据修正（2026-11-18）

结论先行：**231148 那轮的 AE=1486 不是视图切换证据；但点击确实到了应用。**
C3（注入点 = 控件 bounds 中心）**成立**，我此前在群里判「C3 实为 FAIL」是错的，已更正。

## 1. 源数据（已观测）

- 截图：`/home/links-dev/deploy-artifacts/pm0109-tier2/20261118-231148/before.png`
  sha256 `f4161ecfa1299ef96e6332e9aa3d83ccfb8dbdc316f13d2cf33b96daf20a0240`，1600×1000，78,952 B
- 截图：`/home/links-dev/deploy-artifacts/pm0109-tier2/20261118-231148/after.png`
  sha256 `158f9a0af30454b136f4b62d1867417bb68db98c43caef3140944031a2bce96a`，1600×1000，79,732 B
- 应用日志：`/home/links-dev/deploy-artifacts/pm0109-tier2/app2-231122.log`

## 2. 分区像素差分（pixdiff.py）

```
SIZE=1600x1000 TOTAL_AE=1486 BBOX=(16, 7, 1431, 219)
CONTENT y>=220 AE=0 | TOP y<220 AE=1486
PER-BAND band=40px
  y=0-40 AE=1008
  y=160-200 AE=222
  y=200-240 AE=256
```

1486 像素的构成（裁剪求 bbox 得到）：

| 区域 | 像素 | 内容 |
|---|---|---|
| x1395–1431, y7–35 | 1008 | 应用右上角自弹角标（after 才出现，与点击无关） |
| x16–208, y192–219 | 478 | History 行点中后出现的聚焦虚线框 |

**内容区 y≥220 差异恰好 0。**

## 3. 为什么这轮结构上不可能切页

`before.png` 里左侧 History 已经是选中态（高亮 `rgb(51,153,255)`，中间已是提交列表）。
点击点是 History 控件 bounds 中心 `77,197`，在 before.png 上取该点像素：

```
JUDGE label=History rect=77,197,1,1 blue_px=1/1 share=100.0% verdict=ACTIVE
JUDGE label=FileStatus rect=100,170,1,1 blue_px=0/1 share=0.0% verdict=INACTIVE
```

点一个已经选中的项，只能拿到键盘焦点（478px 的聚焦框 + 日志 `[KEY_DIAG] SETFOCUS`），
不会换视图。**所以 C2/C4 失败的原因是目标选错，不是「WPF 不把合成点击当用户点击」。**

## 4. shot_* 与 before/after 不矛盾

```
compare after.png shot_n1.png            -> AE=0
compare after.png shot_drive_before.png  -> AE=0
```

五张 `shot_*` 全部与 after.png 像素级相同：它们都是点击**之后**的状态，彼此 AE=0 属正常。
口径混乱是真的，已改：v2 只产出 before/after 两套 root 截图，sha256/尺寸/字节写进 `verdict.json`。

## 5. C3 更正（我曾判 FAIL，错）

`app2-231122.log` 原文：

```
1623: [ATSPI] member=DoAction ... path=.../win_400006/ctl_46
1624: [ATSPI] DoAction：控件 bounds=[57,191 41x13] ⇒ 注入点 77,197
1876: [ATSPI-ACTION] injected click hwnd=0x400006 at 77,197
2877: [ATSPI] DoAction：控件 bounds=[63,199 41x13] ⇒ 注入点 83,205
2879: [ATSPI-ACTION] injected click hwnd=0x400006 at 83,205
```

计划注入点与实际注入点一致 ⇒ **C3 PASS**。`at 20,20` 那几条 hwnd 是 0x400001–0x400004（无 bounds 的窗口节点走回退），不是 History。

## 6. v2 判据与工具（已落 127）

- `50-verify/pm0109/pixdiff.py` — 分区差分：TOTAL_AE / CONTENT_AE / PER-BAND / BBOX / 自定义矩形
- `50-verify/pm0109/viewstate.py` — 按截图判定点击点是否已是选中态（选中蓝 rgb(51,153,255)）
- `50-verify/pm0109/tier2-drive-view.sh` — v2 驱动脚本：先拦截「目标已选中」，再用**内容区 AE**判 C2

预登记判据（v2）：

| 项 | 判据 |
|---|---|
| G 拦截 | 注入点在 before 里已是选中蓝 ⇒ `BLOCKED reason=target_already_active` |
| C1 | DoAction 返回 `(true,)` |
| C3 | 日志有 `bounds=` 行，且后文出现同坐标 `injected click`，无回退行 |
| C2 | 内容区 AE ≥ 5000（整窗 AE 只记录，不判定） |
| C4 | 节点集变化，仅辅助，不单独构成通过 |

## 7. 回放验证（同一份旧数据，不驱动）

```
bash …/tier2-drive-view.sh --rejudge <copy> --app-log …/app2-231122.log --content-y 220
== TIER2=BLOCKED reason=target_already_active      (exit 3)
```

去掉 app 日志（只走 C2 分支）：

```
== TIER2=FAIL reason=c2_content_ae_0_lt_5000,c1_doaction_not_true   (exit 1)
```

回放产物：`/home/links-dev/deploy-artifacts/pm0109-tier2/20261118-231148-rejudge/verdict.json`
（含两张截图 sha256、尺寸、字节数、AE 明细、拦截判定）。

## 8. 下一轮要改的两处（不在本轮判据内）

1. 驱动目标必须选**当前未选中**的视图（本机默认进 History，应驱动「文件状态」）。
2. C2 用内容区 AE；`--content-y` 需按几何标定（1600×1000 用 220；600×518 未标定）。
