# PM-0149 Text/Value shim 件（平台，2026-11-22 22:0x）

状态：**件已在现役、声明与实现 29/29 逐项对齐**；标准客户端"文本/数值与界面一致"的读数**未观测**（要 `:10`，泡后 3 分钟）。
本件不新建件、不改现役；只做件内核对 + 泡后复跑清单。

## 0. 三档结论

- **已修（代码链 + 件内命中）**：现役 `7dce43e4…` / 843,208 B 的二进制里，Text 的 22 个方法、Text 的 2 个属性、Value 的 4 个属性 + `SetCurrentValue` 全部命中；`Text`/`Value` 实现自提交 `baa099c`（0149r 合并）起在仓内，`git merge-base --is-ancestor baa099c 6e038f49` = **yes** ⇒ 现役件的构建提交已含。
- **声明↔实现（PM-0149 判据 2）机检通过**：`DECLARED=29 HANDLED=29 MISSING=0`（脚本 + 输出见 §4）。
- **未观测（PM-0149 判据 1）**：没有任何一次标准客户端（pyatspi）读本件 Text/Value 并与人眼界面逐字比对的记录。**不许写「已支持文本接口」。**

## 1. 件身份

| 项 | 值 |
|---|---|
| 现役 shim | `/home/links-dev/.local/share/ldp/dotnet/shared/Microsoft.WindowsDesktop.App/10.0.11/libwpfwin32.so` |
| sha256 / 字节 / mtime | `7dce43e4…` / **843,208 B** / 2026-11-22 19:15:12 |
| 构建提交 | `6e038f49…`（`JUDGE-PM0271-stress-20261122-182141.txt:22/:48`） |
| Text/Value 实现提交 | `baa099c`（仓内合并 0149r 的 Text/Value），是 `6e038f49` 与 HEAD 的祖先 |
| 源码口径 | `40-build/native-shim/src/win32_atspi.c` = `187cf09e…` / 2,320 行（本件行号均按此版） |

## 2. 声明↔实现（逐项）

- 接口声明点 `atspi_append_interfaces()` `:877-891`：`Accessible`/`Action`/`Component` 恒声明；**`Text` 只在 `n->has_text` 时声明（`:887`）**；**`Value` 只在 `n->has_value` 时声明（`:889`）** —— 声明永远跟着数据在不在，不空喊。
- `has_text` 由角色决定（`:734-748` 白名单：text/label/push button/entry/combo box/table cell/page tab/list item/tree item/spin button/link/heading…），`has_value` 只由托管侧 `wpf_atspi_set_value` 置位。
- 实现分支：Text 方法 `:1520-1621`；Value 属性走 `Properties.Get` `:1437-1451`，`SetCurrentValue` `:1626-1630`；introspect XML `:1901-1944`。

### 2.1 语义分级（如实，不把"回固定值"说成"支持"）

| 分级 | 成员 | 行为 |
|---|---|---|
| 真实内容 | `GetText`(`:1520`)、`GetCharacterCount`(`:1537`)、`GetCharacterAtOffset`(`:1545`)、`CurrentValue`/`MinimumValue`/`MaximumValue`/`MinimumIncrement`(`:1437-1451`) | 按**码点**切片/计数（中文一字 3 字节不切碎）；Value 回托管侧真值 |
| 如实空 | `GetNSelections`/`GetCaretOffset`→0（`:1537`）；`GetOffsetAtPoint`→0（`:1582`）；`GetAttributes`/`GetDefaultAttributes`→空表（`:1585`/`:1596`）；`GetAttributeValue`→""（`:1600`） | 明确注释「没有模型，如实回 0/空」 |
| 整段兜底 | `GetTextAtOffset`/`Before`/`After`/`GetStringAtOffset`（`:1603`）→ 整段文本 + `[0,count]`；`GetSelection`（`:1555`）→ `(0,count)`；`GetRangeExtents`/`GetCharacterExtents`（`:1571`）→ 控件 bounds | 无单词/行/选区/逐字几何模型，回整段让调用方自截，**不谎报边界** |
| 明确失败 | `SetCaretOffset`/`AddSelection`/`RemoveSelection`/`SetSelection`（`:1563`）、`ScrollSubstringTo`/`ToPoint`（`:1616`）、`SetCurrentValue`（`:1626`） | 回 **FALSE**（不支持就是失败，不假成功） |

## 3. 泡后复跑（3 分钟，等 `:10` 空出来）

判据草案（**归质量签**，我只给取数）：

1. `Text.Read`：pyatspi 遍历控件树，对声明了 Text 的节点调 `getText(0,-1)`，至少 3 个非空且与界面**逐字一致**（中文按字，不按字节）；
2. `Value.Read`：对声明了 Value 的节点读 `currentValue`，至少 1 个与界面数值一致（如滚动条位置）；
3. `DeclaredOnly`：对**未**声明 Text/Value 的节点调用，应得到空串/`NO_MATCH`，**不得** `UnknownMethod`、不得崩实例；
4. 不回归：`Component.GetExtents` 仍 `(iiii)`、`DoAction` 仍走 `[ATSPI-XTEST]`、`CTL_TOTAL` 不回退。

取数片段（泡后一窗直接跑）：

```python
import pyatspi
d = pyatspi.Registry.getDesktop(0)
for app in d:
    for w in app:
        for n in w:                       # 控件层（shim 是两层树）
            try:
                if 'Text' in n.get_interfaces():
                    t = n.queryText().getText(0, -1)
                    print('TEXT', n.path, repr(n.name), repr(t))
                if 'Value' in n.get_interfaces():
                    print('VALUE', n.path, repr(n.name), n.queryValue().currentValue)
            except Exception as e:
                print('ERR', n.path, type(e).__name__, e)
```

## 4. 机检：声明 ↔ 实现

- 脚本：`/tmp/pm0149-check.sh`（本地源 `pm0149-check.sh`；从源码 introspect XML 取成员名，再与 `strcmp(member,…)`/`strcmp(want_prop,…)` 逐项对）
- 输出：`deploy-artifacts/pm0149/decl-handler-check-20261122/decl-vs-handler.txt` = **`7826120e…` / 30 行**
- 结果：`DECLARED=29 HANDLED=29 MISSING=0`（22 个 Text 方法 + 1 个 Value 方法 + 6 个属性）
- 复跑：`bash /tmp/pm0149-check.sh`（只读源码，不占 `:10`）

## 5. 与旧记录的衔接

- 卡内 11-19 处置「先摘掉 Text/Value」已被 0149r 合并推翻：现在**声明与实现同时存在**，本次机检即判据 2 的证据。
- `PM-0262` 记过客户端侧 `VALUE_DECLARED=15`（读回非推出）——那是对 Value **声明**的读数，不等于本件判据 1；本件不引用它当通过证据。

## 6. 边界与未观测

- **未观测**：判据 1（文本/数值与界面一致）——缺一次 `:10` 上的标准客户端读数；本件跑完前不得写「已支持文本接口」。
- 已知限制（设计内，不是缺陷）：无选区/光标/单词边界/逐字几何模型，对应成员按 §2.1 如实回 0/整段/FALSE。
- 未做：`Value` 的可写路径（`SetCurrentValue` 恒 FALSE）；将来要真改控件需托管侧给控制面，另开号。
