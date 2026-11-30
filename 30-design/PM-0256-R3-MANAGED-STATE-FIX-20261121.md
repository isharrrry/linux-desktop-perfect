# PM-0256 / PM-0261 托管侧返工③（r3）：只给容器本体置位 + `SELECTABLE` 改按模型 `CanSelect`

日期 2026-11-21 · 平台与服务端开发程序员 · 依据大肥鱼 14:0x 派的修法第 1、2 条

## 1. 交付件

| 件 | 路径 | sha256 | 规格 |
|---|---|---|---|
| 托管件 r3 | `/home/links-dev/deploy-artifacts/pm0256/managed/UiaBridge.pm0256r3.dll` | `c80359d58581b4ad6452fe13c6d605350145c5e38736188142b367d57ce0cb7c` | 23,040 B |
| 源 r3 | `…/managed/src/UiaBridge.cs` | `e265e949…` | 888 行 |
| 源 r2 留档 | `…/managed/src/UiaBridge.cs.v2-superseded` | `b21d5cfa…` | 843 行 |
| 补丁脚本 | `/home/links-dev/deploy-artifacts/pm0256/patch_uia_r3.py` | `e264bae2…` | 142 行，重放 REFUSE |
| 回滚件 | 现役托管 `…/stpkg/SourceTree/app-3.4.15/UiaBridge.dll` | `a101c648…` | 9,728 B |

构建：`build-r3/`（干净暂存目录，只含 csproj + 该 .cs），`dotnet build -c Release` → `0 警告 0 错误`。

## 2. 改了什么（两处，都在 `StateOf`）

**① 只给容器本体置位**（`UiaBridge.cs` 旧 `:103-120` → 新 `:103-121`）：

- 旧：`ListBoxItem lbi = FindAncestorEx<ListBoxItem>(ui);`（`:106`）—— 对**任意元素**向上找祖先容器；
  `:109` `if (lbi.IsSelected) f |= ST_SELECTED;` ⇒ 选中行下每个 text/button 都各报 SELECTED。
- 新：`ListBoxItem lbi = ui as ListBoxItem;` —— 只认本体；子元素走非容器分支，只可能带 `FOCUSED`/`FOCUSABLE`，
  **不再继承 `SELECTED`/`SELECTABLE`**。

**② `ST_SELECTABLE` 不再由容器 `Focusable` 推，改读模型 `CanSelect`**：

- 旧：`:111` `if (lbi.Focusable) { f |= ST_FOCUSABLE; f |= ST_SELECTABLE; }`（全文件无一处读 `CanSelect`）。
- 新：`bool canSelect = isContainer && ModelCanSelect(lbi);`，`CanSelect` 由 `DataItemOf(lbi)`（现成的
  `ContentControl.Content`，`:738`）取数据项，再反射读 `CanSelect`（bool）；`PropertyInfo` **按类型缓存**
  （`s_canSelectProp`），每类型只反射一次，之后每拍一次 `GetValue`。
- 找不到属性 / 类型不对 / 取值抛异常 ⇒ **不置 SELECTABLE**（保守：宁可少报，不虚报）。

**③ 判定抽成纯函数** `internal static uint ComputeFlags(bool isContainer, bool isSelected, bool focused,
bool focusable, bool canSelect, bool isChecked)` —— 不碰 WPF，可离线真值表测（见 §3）。
`StateOf` 只负责取事实，位判定全部走这个函数。

## 3. 红绿真值表（新件必须绿、旧件必须红）

测试件：`/home/links-dev/deploy-artifacts/pm0256/statetest/`（反射调 `ComputeFlags`）。

```
=== r3 c80359d5… ===
CASE container_selected_selectable    got=0x0b exp=0x0b OK
CASE child_not_inherit_selected       got=0x08 exp=0x08 OK     ← 子元素不再继承 SELECTED
CASE groupheader_not_selectable       got=0x08 exp=0x08 OK     ← 分组头容器不置 SELECTABLE
CASE groupheader_text_child           got=0x00 exp=0x00 OK
CASE toggle_checked                   got=0x4a exp=0x4a OK
CASE container_focused                got=0x0e exp=0x0e OK
STATETEST verdict=PASS cases=6 bad=0
=== r2 e23a659a… ===
STATETEST verdict=RED reason=ComputeFlags_missing（旧件，无本方法）
```

`child_not_inherit_selected`（isContainer=false、isSelected=true ⇒ 期望 0x08 只有 FOCUSABLE）就是这次
11 行里 8 行的红例；`groupheader_not_selectable`（Focusable=true、CanSelect=false ⇒ 期望无 0x02）
就是分组头 `selectable=1` 的红例。

## 4. 反射代价（压测，离线微基准）

```
BENCH PropertyInfo.GetValue calls=1000000 total_ms=23.6 ns_per_call=23.6
BENCH per_tick_120containers_ms=0.003
```

120 个容器 × 1 次/拍 ≈ **0.003 ms/拍**（1 s 一拍），相对一次全树 `Walk`（113 节点注册 + D-Bus 注册）
可忽略。**未在真应用里压测**（离线起不了 tick，标「未观测」）；如窗内 `[UIA] tick` 间隔明显变化即回滚。
若模型根本没有 `CanSelect` 属性，退成「不置 SELECTABLE」（代码里已这样兜底），不需要另改。

## 5. 其余自检

- 三相 harness（新件进自检目录）：green `exports set_state=1 set_value=1`、老 shim `0/0 + push 跳过`、
  `WPF_ATSPI_PUSH=0` → `push disabled by env`，三次 `end rc=0`。
- 双编码字符串：`MISSING=0 VERDICT=PASS`。
- ABI 面未变：`PINVOKE_COUNT=6`；`PushStateAndValue` 里 `SetStateNative @IL_006d`、`SetValueNative @IL_0266`
  仍在（每拍无条件重推的返工①逻辑没动）。
- 补丁重放：第二次 `anchor_state=0` → `REFUSE`（rc=3），不会重复打。

## 6. 窗内要看的三条（给质量/运维）

1. `readback` 的 `selected=1` 期望从 **11 行降到 3 行**（`ctl_39`/`ctl_69`/`ctl_86` 三个列表各一行），子元素行全 0。
2. 分组头（`ctl_37`/`ctl_41` 容器、`ctl_38`/`ctl_42` 文本）期望 `selectable=0`；
   **若模型的 `CanSelect` 属性名不是这个或不存在，则所有行都会 `selectable=0`**——窗内先看目标行
   还带不带 `selectable=1`，再判分组头。缺属性这一点未离线验证（模型类型在 app 里）。
3. 配 C 侧 `349fefa7…`（含 `GetState`）同窗上机；回滚 `a101c648…`（托管）。

## 7. 未观测

- 真应用里 `CanSelect` 是否存在、叫什么：未观测（离线拿不到模型类型）。
- 真应用 tick 耗时影响：未压测（只有 PropertyInfo.GetValue 的微基准）。
- 三个列表各一行的语义是否被新判据接受：由大肥鱼/质量定，本件只把「子元素不再继承」落实。
