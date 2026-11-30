# PM-0256 r4：`SELECTABLE` 改回 WPF 语义（r3 的模型 `CanSelect` 反射已证否）

日期 2026-11-21 · 平台与服务端开发程序员 · 托管侧件（第 4 版）

## 1. 结论先给

r3 里三个 `selected=1` 的行（含 target `ctl_39`）全报 `selectable=0`，原因是
**反射拿不到 `CanSelect` 属性**，**不是 `ComputeFlags` 把位清了**。

`ComputeFlags` 对容器只有一句 `if (canSelect) f |= ST_SELECTABLE;`（`UiaBridge.cs:131`），
没有任何清除动作；位为 0 只能是入参 `canSelect == false`（`:114` `canSelect = isContainer && ModelCanSelect(lbi)`）。

## 2. 代码链（r3 源 `e265e949…` / 888 行）

| 行 | 内容 | 后果 |
|---|---|---|
| `:108` | `ListBoxItem lbi = ui as ListBoxItem;` | 只认本体（这条是对的，子元素不再继承） |
| `:114` | `bool canSelect = isContainer && ModelCanSelect(lbi);` | 唯一来源 |
| `:147-166` | `ModelCanSelect`：`DataItemOf(ui)` → `t.GetProperty("CanSelect", Public|Instance)`；**属性为 null 就 `return false`**（`:163`） | 属性不存在 ⇒ 恒 false |
| `:157` | `GetProperty("CanSelect")` | 反射字面量（r3 件里 UTF-16 命中 1 次） |
| `:131` | `if (canSelect) f |= ST_SELECTABLE;` | 不清位，只置位 |

`DataItemOf`（`:783-790`）只取 `ContentControl.Content` / `ContentPresenter.Content`。
本窗三行的 `name` 就是**数据项的类型全名**（`readback.txt:47/:73/:88`）：

```
ctl_39 name=Atlassian.FastTree.TreeNode role=list_item selected=1 selectable=0 focused=1 target=1
ctl_69 name=SourceTree.Model.LogRow    role=list_item selected=1 selectable=0 focused=0 target=0
ctl_86 name=a.txt_a.txt                role=list_item selected=1 selectable=0 focused=0 target=0
```

⇒ 数据项不是 null（name 由内容产生），而是 `Atlassian.FastTree.TreeNode` / `SourceTree.Model.LogRow`
这两个类型**没有 `CanSelect` 属性**。

### 离线逆证（不依赖窗内）

扫 app 目录**全部** `*.dll`/`*.exe` 的 UTF-16 与 ASCII 字符串：
`CanSelect` 只在 `/tmp/stpkg/SourceTree/app-3.4.15/SourceTree.Api.Framework.dll` 命中 1 次
（那是 UIA 的 `SelectionItemPattern.CanSelect` 所在程序集，不是行模型）。
`.NET` 属性名必然以字符串存在于定义它的程序集元数据里 ⇒ `TreeNode` / `LogRow` 及其基类都没有该属性。

**r3 的设计假设「模型有 CanSelect」是错的**，这是我这版的错，认。

## 3. r4 改法

`SELECTABLE` = 「该 `ListBoxItem` 的所属 `ItemsControl` 是 `Selector`」：

```csharp
private static bool SelectorCanSelect(ListBoxItem lbi)
{
    try
    {
        ItemsControl owner = ItemsControl.ItemsControlFromItemContainer(lbi);
        return owner is Selector;
    }
    catch (Exception) { return false; }
}
```

- 与 `ListBoxItemAutomationPeer` / `ISelectionItemProvider.CanSelect` 的**创建条件**一致：只有属于
  `Selector` 的 item 才会有该 peer。
- **不用 `SelectionMode`**：WPF 的 `Selector` 基类没有这个属性（在 `ListBox`/`ListView` 上），
  且 `SelectionMode` 枚举只有 `Single/Multiple/Extended`、**没有 `None`**。第一版按 `SelectionMode != None`
  写，编译直接 `CS1061`（`Selector` 未包含 `SelectionMode`）+ `CS0117`（`SelectionMode` 未包含 `None`），
  已改掉——这条写在这里，避免后人再踩。
- 分组头安全：本窗分组头 4 行 role 是 `push_button`/`text`（`readback.txt:33/34/46/50`），不是 `list_item`
  ⇒ 不是 `ListBoxItem`，不进容器分支，`selectable=0` 保持不变（r2 的 `ctl_38/42 selectable=1` 已消失）。
- 子元素仍不继承（`:108` 只认本体，未动）。

## 4. 产物

| 项 | 值 |
|---|---|
| 件 | `/home/links-dev/deploy-artifacts/pm0256/managed/UiaBridge.pm0256r4.dll` = **`ec3f2fad774b7ed6fde9a955b57da691819eb0abda5ef665f8165ed12ce6fffa` / 23,040 B** |
| 源（**正式冻件路径**） | `/home/links-dev/deploy-artifacts/pm0256/managed/src/UiaBridge.cs.r4` = `27f581846cc351c0876a4fe8fc6215821564fe11ce0690e2b9053a31814795af` / 882 行 |
| 源（构建工作副本） | `managed/build-r4/UiaBridge.cs`（同 sha；重建时用它编） |
| r3（回滚） | `c80359d5…` / 23,040 B（源 `e265e949…` / 888 行） |
| 更早回滚 | `a101c648…` / 9,728 B |
| 补丁 | `patch_uia_r4.py` + `patch_uia_r4b.py`（锚点定位 + 括号计数，不靠整块文本匹配） |

重建方法（三步，别回头找平台）：`cp managed/src/UiaBridge.cs.r4 <新目录>/UiaBridge.cs` + `cp managed/UiaBridge.csproj <新目录>/` + `cd <新目录> && dotnet build UiaBridge.csproj -c Release -o out`；产出的 `UiaBridge.dll` 应逐字节等于 `ec3f2fad…`（同源同字节已实测三次往返）。

构建：`cd managed/build-r4 && dotnet build UiaBridge.csproj -c Release -o out`（**系统 SDK 10.0.401**，
不是私有运行时的那个 dotnet——私有 `~/.local/share/ldp/dotnet/dotnet` 只有 runtime、`--list-sdks` 为空，
第一版误用它报 `No .NET SDKs were found`）⇒ **0 警告 0 错误**。

自检（`verify-r4.sh`，由 `verify-r3.sh` 换件名而来）：

```
STATETEST verdict=PASS cases=6 bad=0          （真值表，ComputeFlags 未改）
green : [ATSPI] exports set_state=1 set_value=1
old   : exports set_state=0 set_value=0 → push 跳过
nopush: push disabled by env
STR MISSING=0 VERDICT=PASS
PINVOKE_COUNT=6  SetStateNative @IL_006d  SetValueNative @IL_0266
```

反射字面量红绿对照（`#US` 堆是 UTF-16，必须 `strings -el`）：

| 件 | `CanSelect` | `IsExpanded` | `GetProperty`(ascii) |
|---|---|---|---|
| r3 `c80359d5…` | **1** | 1 | 1 |
| r4 `ec3f2fad…` | **0** | 1 | 1 |

`IsExpanded`/`GetProperty` 仍为 1 ⇒ 只删了 `CanSelect` 这一处反射，其它功能未动。

## 5. 未观测（必须写清）

- **`SelectorCanSelect` 离线不可测**：它要 WPF 运行时（`ItemsControl.ItemsControlFromItemContainer`），
  真值表只覆盖纯函数 `ComputeFlags`。窗内要看的就一格：三个 `selected=1` 的行是否变成 `selectable=1`。
- `ctl_86`（文件列表 `a.txt`）若其容器不在 `Selector` 里（`ItemsControlFromItemContainer` 返回 null），
  仍会是 `selectable=0`——只能窗内观测。
- r4 的 tick 开销未压测（`ItemsControlFromItemContainer` 是 O(1) 上溯一次，无反射，比 r3 便宜；
  但「未压测」就是未压测）。

## 6. 回滚与窗内要求

- 回滚件：r3 `c80359d5…`（`managed/UiaBridge.pm0256r3.dll`）、现役 `a101c648…`。
- 窗内必须两件一起换：C 侧 shim 仍用 `78d5f37f…`（或窗时最新），托管换 `ec3f2fad…`；
  回滚核回 `17538e0d…`（shim）+ `a101c648…`（托管）。
- 判据格不变（质量 v6：push 相 `selected=1` 恰好 3 行且全 `role=list_item`，target `1/1`，
  分组头 `0/0`）。r4 只影响 `selectable` 位，不动 `selected` 来源。


## 7. 两处旧注释与「注释会改件 sha」的实测（14:2x 追加）

大肥鱼点名 r4 源里 `:106`（`SelectionMode != None`）、`:132`（`只认模型 CanSelect`）两处旧说法，要清。
试清了一次：改完重建，dll 从 `ec3f2fad…` 变成 **`5de899fa…`**（字节数仍 23,040）。
原因：dll 的 debug directory 记录 PDB 的 GUID/校验和，注释改动移动行号 ⇒ PDB 变 ⇒ **dll 字节变**。

为不废掉质量已经 PASS 的 `ec3f2fad…`（`PM-0256-PREFLIGHT-R4-20261121.txt` = `3788c023…` / `PREFLIGHT_RESULT=PASS`），
已回滚这两处注释：源码 sha 回到 `27f58184…`，重建后 dll **逐字节**回到 `ec3f2fad…`。

⇒ **台账口径（请项目经理记一条）**：注释不是零成本改动，单独清注释 = 换件 sha = 预检要重跑。
两处注释并入下一次出件（r5）一起改，本批不单独动。**r5 待清清单**：`build-r4/UiaBridge.cs:106`、`:132`。

顺带一个正面证据：同一份源码连续重建，dll 字节完全一致（`ec3f2fad…` → `5de899fa…` → `ec3f2fad…`），
说明本件构建是可重建的——这与大肥鱼「构建目录浮动件不算件」不冲突：浮动是别人在同一个 `out/` 里覆盖，
不是构建不确定性。
