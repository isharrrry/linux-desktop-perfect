# PM-0256 窗内两条缺陷定性（平台侧，只读）

日期 2026-11-21 · 窗 `/home/links-dev/deploy-artifacts/window-20261121-135612-pm0256` · 件 shim `349fefa7…` + managed `e23a659a…`

## 1. `selected=1` 为什么 11 行：子元素继承祖先 `ListBoxItem` 的状态

**代码链**（`managed/src/UiaBridge.cs`，r2 源 `b21d5cfa…`）：

- `:90` `FindAncestorEx<T>(DependencyObject node)` —— 从当前元素向上找第一个 `T`；
- `:103` `StateOf(UIElement ui, AutomationPeer peer)`；
- `:106` `ListBoxItem lbi = FindAncestorEx<ListBoxItem>(ui);` —— **对任意元素**都找祖先容器；
- `:109` `if (lbi.IsSelected) f |= ST_SELECTED;` —— 只要祖先被选中，**该元素自己也报 selected**；
- `:111` `if (lbi.Focusable) { f |= ST_FOCUSABLE; f |= ST_SELECTABLE; }` —— 同理。

**窗内原文**（`runs/push/readback.txt`，11 行）：

```
ctl_39 Atlassian.FastTree.TreeNode list_item selected=1 … target=1   ← 容器本体
ctl_40 master                        text      selected=1 …            ← 它的子元素
ctl_69 SourceTree.Model.LogRow       list_item selected=1 …            ← 容器本体
ctl_70..74 master/描述/时间/作者/哈希  text ×5    selected=1 …            ← 其子元素
ctl_86 a.txt_a.txt                   list_item selected=1 …            ← 容器本体
ctl_87 a.txt (text) / ctl_88 a.txt_a.txt (push_button) selected=1 …     ← 其子元素
```

合计 **3 个容器 + 8 个子元素 = 11 行**，与实测完全对上。

**不是残留、不是多父容器**，两条独立证据：

1. `runs/push/readback.txt` 与 `readback2.txt` 的 11 行**逐字相同**（`diff` → `IDENTICAL`），间隔 `SAMPLING_GAP_S=3.74`；
   若是「上一拍残留没清」，两次采样时间不同、内容不会一致。
2. `runs/nopush/readback.txt` 里 `selected=1` **0 行**（同一采集器、同一树）——只有开了推才有这 11 行。

**为什么 3 个容器都 selected**：`ctl_39`（分支树）、`ctl_69`（提交列表）、`ctl_86`（文件列表）是三个不同 WPF 列表各自的选中项，容器层各自有一个选中项是正常的；判据写「恰好 1 行」默认了「全窗口只有一个选中项」，与三个列表各有一个选中的实际形态冲突。

**最小修法（需新件 + 新窗）**：`StateOf` 里把 `ST_SELECTED`/`ST_SELECTABLE` 只给**容器本体**
（`ui == lbi`，或 `ui is ListBoxItem`/`TreeViewItem`），子元素不再继承；这样目标行仍是 1 行，
另两个列表的选中容器各 1 行——「恰好 1 行」这条要么改成「每个列表 1 行」，要么由判据按 target+容器口径重写。

## 2. 分组头 `selectable=1`：托管侧从容器 `Focusable` 推的，不是命名错

**窗内原文**（`runs/push/readback.txt`）：

```
ctl_37 Atlassian.FastTree.TreeNode list_item selected=0 selectable=1 focused=0   ← 分组头行容器
ctl_38 分支                          text      selected=0 selectable=1          ← 它的文字子元素
ctl_41 Atlassian.FastTree.TreeNode list_item selected=0 selectable=1   ← 「标签」分组头行
ctl_42 标签                          text      selected=0 selectable=1
```

**定性：`ctl_37`/`ctl_41` 才是分组头行容器，`ctl_38`/`ctl_42` 是它们的文字子元素；selectable 是托管侧推的**，
来源是 `UiaBridge.cs:111` 的 `lbi.Focusable`（WPF `ListBoxItem.Focusable` 默认 `true`），
与模型的 `CanSelect` **没有任何关系**——托管源码里 `CanSelect` 一次都没出现（`grep -i CanSelect` 0 命中）。

所以「分组头不该可选中」这条产品语义**从未进入 AT-SPI 层**；`PM-0257` 的「`CanSelect=false` 是设计行为」
只能证明模型层，不能解释 AT-SPI 的 `selectable=1`。

**修法选项（要架构/大肥鱼拍）**：
① 只给容器本体置位（同 §1），分组头仍会 `selectable=1`（因为容器 Focusable 仍是 true）；
② 想按模型判，需读数据项上的 `CanSelect`：`UiaBridge.cs:738` 已有 `DataItemOf(ui)`，加一段反射读
   `CanSelect` 属性，false 时不置 `ST_SELECTABLE`——这条才真正对上 `PM-0257` 的语义，但要新件、新窗，且
   反射读属性有代价（每拍每节点一次，未压测）。

## 3. Value 组 `VALUE_DECLARED=0`：客户端根本没调 `GetInterfaces`

**窗内原文**（`runs/push/logline.txt` 的 handler member 统计）：

```
member=Get 516   member=GetChildAtIndex 255   member=GetRole 96
member=GetExtents 8   member=GetState 2   member=Set 1
member=GetInterfaces 0        ← 一次都没到 shim
```

即采集器写的 `IFACE_SRC=GetInterfaces`（`runs/push/iface.txt:1`）名不副实：libatspi 的 `get_interfaces()`
返回的是枚举时缓存的接口列表，**没有打到 shim**。所以 `VALUE_DECLARED=0` 是缓存快照，
不能证明 shim 没声明 Value。

反证（我自己跑的私有总线，见 `PM-0256-GETSTATE-CONFORMANCE-AND-GATE-V2-20261121.md` §1）：
`349fefa7…` 上 ctl_7 有 `set_value` 后，**live `GetInterfaces` 回 5 个接口含 `org.a11y.atspi.Value`**，
`Cache.GetItems` 同节点也带 Value。⇒ C 侧声明逻辑在 `has_value=1` 时是对的。

**结论**：Value 这一格要判，读法必须是 live `Accessible.GetInterfaces` 直调（gdbus 或 pyatspi 的独立调用），
不能用缓存；`VALUE_DECLARED=0` 只能记 FACT，不能当「没声明」的证据。缓存为何是 0（枚举时正赶上某拍
`ClearControls` 窗口，还是 libatspi 缓存策略）未观测，需 C 侧给 `has_value` 的窗口期结论。

## 4. 未观测

- 判据「恰好 1 行」与「三个列表各有一个选中项」的产品语义冲突，需大肥鱼/产品定口径（本记录只给机制，不定判据）。
- 缓存快照为什么在 Value 上是 0：未观测（需要抓枚举时刻与 tick 的时序）。
