# PM-0256 / PM-0258 合并 ABI 扩展 —— 接口契约 v1.4（冻）
> **v1.4（2026-11-21 14:0x）**：§10 开窗门按大肥鱼 14:0x 签的口径改——`request_name rc` 降 FACT，门 = 判据 2+3+新增判据 4（该 pid 在总线上恰好一条连接且就是 owner）。其余各节**一个字未动**；v1.3 = `8d5984ee…` / 250 行，已留档 `…-v1.3-20261121.v1.3-superseded.md`。

> **v1.3（2026-11-21 14:0x）**：新增 §9（C 侧补 `Accessible.GetState`）与 §10（开窗前置门判据）。**签名 / 返回码 / 现有判据一个字未动**；v1.2 = `0c63ed41…` / 178 行，已留档 `…-v1.2-20261121.v1.2-superseded.md`。


> **版次**：v1.2（2026-11-21 11:3x）—— 只加一句版次说明，签名 / 返回码 / 判据 / 三相对照**一个字未动**。
> **v0（155 行 / `7a319d6c…`）未留档、不得引用**：那是「§8 已加、§3 补充未加」时的中间版，平台 10:04 用**同一文件名覆盖**掉了（`PIT-0103` 同类事故）。`git log -- 30-design/…` 对该路径零提交、旧 blob 取不回；反向还原件 sha = `97213555…` ≠ 原 sha ⇒ **不是逐字恢复**，不冒充留档。任何人**不得引用 `7a319d6c…` 的内容**，该 sha 只能当「曾经存在过中间版」的记号。
> v1.1 = `138eca97…` / 175 行，已留档 `…-v1.1-20261121.v1.1-superseded.md`。
> v1 = `017e17a2…` / 163 行，已留档 `…-v1-20261121.v1-superseded.md`。
> v1.1 相对 v1 只改两处、**签名与返回码一个字未动**：① §4 的 `exports.txt` 两句按 `nm -D` 的事实改掉；② §3 C 侧范围补充里的 Value 措辞按大肥鱼口径改准（区分「仓内/现役从未实现」与「0149r 交付件实现过」）。
> 从 v1.1 起：任何改动**必须升版号并留 `.vN-superseded`**，禁止同名覆盖（`PIT-0103` 那个坑）。
>
> 状态：**已批、已冻结**。大肥鱼 11-21 定「合并批，一件两导出」；产品经理「可，不算边界扩张」。
> 本件**不动任何件**，只定接口。出件顺序不变：11-22 托管侧（平台）+ C 侧（系统与底层）同批、同窗验。
>
> 大肥鱼 11-21 追加的两条窗内硬要求：
> 1. **三相对照缺一即 `UNASSERTABLE`**：① 老 shim → `EXPORT_MISSING` 不绿；② 新 shim + 托管不推 → `SELECTED` 仍 False；③ 新 shim + 托管推 → 读到真值。
> 2. **合并基线用 0149r**：窗记录与交付单必须写死「本件同时带入 0149r 的 Text/Value 实现」，Value 组读数**不能全记到 ABI 扩展头上**，结论只写「该件上首次声明 Value 接口 + 通道读数」，不写「ABI 扩展修好了 Value」。
>
> **产品侧两条边界（并入本契约，窗内不许加）**：
> 1. **只开这两个导出** `wpf_atspi_set_state` / `wpf_atspi_set_value`；**不得顺手扩 Text / Role / Bounds**，契约冻结后窗内不许加字段。
> 2. **判据分开判**：states 一组、Value 一组，各自窗内读数、各自 PASS/FAIL；一组过一组没过就写「一条过」，不许用「ABI 扩展成功」把两条一起写成已修。
>
> 大肥鱼原话口径：「合并出件是为了省一窗，不是为了省一道判据。」

## 0. 为什么合并

同一个注册函数缺同一类东西：

- `win32_atspi.c:1406` `wpf_atspi_register_control(hwnd, id, name, role, role_id, x, y, w, h, has_action)` —— **没有状态参数，也没有 value 参数**；
- `win32_atspi.c:815-819` 每个节点的状态位是**写死常量**：`st0 = (1<<25)|(1<<30)|(1<<8)|(1<<24)|(1<<21)`、`st1 = 0`；
- `exports.txt` 里没有任何 `wpf_atspi_set_*`。

所以托管侧就算知道「这一行被选中」「这个面板的 Value 是 13」，也**没有通道**告诉 shim。`PM-0256`（states 恒常量）与 `PM-0258`（Value 范围恒 0）是这一处缺口的两个面，分开出件要改两遍同一行、上两次机。

## 1. 位号权威表（已用 typelib 核实，不是记忆）

`Atspi.StateType` 位号取自 `python3 + gi.repository.Ataski`（GI 3.42.1，脚本 `pm0256-atspi-state-enum.py`）：

```
 8 enabled     9 expandable  10 expanded  11 focusable  12 focused
21 resizable  22 selectable 23 selected  24 sensitive  25 showing
30 visible    31 manages-descendants
```

**核对结论**：`:815` 那 5 个位（8/21/24/25/30 = enabled/resizable/sensitive/showing/visible）**注释与位号都正确**，不是 off-by-one，别去「修」它。真正缺的是 **22 selectable / 23 selected / 12 focused** 三个位从来没被设过——这与质量观测到的「11 行全是 `SEL_NA`」一致（22、23 都没有）。

## 2. 导出一：状态

```c
/* 语义位（托管 → shim 用这套，不是 AT-SPI 位号，shim 负责映射） */
#define WPF_ATSPI_ST_SELECTED    0x0001u   /* → AT-SPI 23 selected   */
#define WPF_ATSPI_ST_SELECTABLE  0x0002u   /* → 22 selectable        */
#define WPF_ATSPI_ST_FOCUSED     0x0004u   /* → 12 focused           */
#define WPF_ATSPI_ST_FOCUSABLE   0x0008u   /* → 11 focusable         */
#define WPF_ATSPI_ST_EXPANDED    0x0010u   /* → 10 expanded          */
#define WPF_ATSPI_ST_COLLAPSED   0x0020u   /* →  5 collapsed         */
#define WPF_ATSPI_ST_CHECKED     0x0040u   /* →  4 checked           */
#define WPF_ATSPI_ST_EXPANDABLE  0x0080u   /* →  9 expandable        */

/* 返回：1 成功；0 无此节点；-1 参数非法（含未定义位） */
int wpf_atspi_set_state(uint64_t hwnd, int ctl_id, uint32_t semantic_flags);
```

语义：
- **全量覆盖（set，不是 or/and）**：调用一次即该节点的完整语义状态，mask 里没有的位一律清 0。
- 常量底盘（`ENABLED|SENSITIVE|SHOWING|VISIBLE|RESIZABLE`）继续由 C 侧无条件附加，托管侧不用报这 5 位——**报多了也不报错，但以 C 侧底盘为准**。
- 对未注册的 `(hwnd, ctl_id)` 返回 0，**不建节点**。
- 注册后**未调用** `set_state` 的节点保持今天的常量位域 ⇒ 老托管侧 + 新 shim 不改变现状（可单独上机）。

## 3. 导出二：Value

```c
/* 一一对应 org.a11y.atspi.Value 的四个属性，D-Bus 里是 double('d') */
int wpf_atspi_set_value(uint64_t hwnd, int ctl_id,
                        double current, double minimum, double maximum, double increment);
```

语义：
- 全量覆盖；返回码同上。
- 对应 D-Bus：`CurrentValue=current`、`MinimumValue=minimum`、`MaximumValue=maximum`、`MinimumIncrement=increment`。
- 注册后未调用则保持今天的行为（C 侧现况不变）。
- **不碰** `Component.GetExtents`：那是 `PM-0258` 的第二条结论（`bounds` 写入点），另出结论、不混在这两个导出里；今天 a11y extents 恒 0 的成因与本导出无关。

> **C 侧范围补充（11-21 实测 + 原文核对，非新增字段）**：Value 在**生产基线**上是**协议层缺失**，不是「有接口但值是 0」。三句分开写，不许合成一句：
>
> 1. **仓内源码与现役件从未实现 Value**：
>    - `win32_atspi.c:733-743` `atspi_append_interfaces()` 只声明 **Accessible / Action / Component**，`(void)n` 连节点参数都没用；
>    - 活实例实测（`pm0256-iface-truth.py`，108 个节点）：`IFACE Accessible=108 Action=108 Component=108`、**`VALUE_DECLARED=0`**；
>    - 处理器 `:916`–`:1306` 的 member 分支里没有任何 Value 成员；`:853` 白名单只是放行、没人应答；
>    - 源码 0 命中 `CurrentValue`、现役 `.so` 里 `CurrentValue` 字符串也 0 命中 ⇒ 仓内与现役件**没有漂移**。
> 2. **0149r 交付件实现过 Value**：`src-pm0149r/win32_atspi.c:1235-1245`（Properties.Get 取 `CurrentValue/MaximumValue/MinimumValue`）、`:1419` `SetCurrentValue`、`:1708-1712` Introspect 声明；E2 窗（`window-20261121-011424-pm0149e2`，装的是 `0b844148…`/838,512 + `60231372…`/17,920）的 `value-trace-e2/getinterfaces-raw.txt` **22 行中有 13 行含 `Value`**（原文，已核）。但该件**从未合回仓、从未上现役**。
> 3. **`declared=13` 这个数字已撤回、原文不撤回**：该数字曾写死在采集器自测样例（`pm0149-value-trace-hook.sh:72-77`），质量据此撤回「把摘要数当原件」是对的；同时 `pm0149def` 窗的 `atspi-iface.log` 里 Value 命中 0、`atspi-value.log` 0 字节，是**采集器不同**所致，**不能反证「Value 没实现」**。
>
> 所以 C 侧要做的不是「在 `:815` 处取值」，而是：① 在 `atspi_append_interfaces()` 里**按节点条件声明** `org.a11y.atspi.Value`；② 在 `atspi_msg_handler()` 里**新增四个 getter 应答**（签名 `d`，从节点字段取）；③ 节点表加 value 四字段并由本导出写入。契约的导出签名不变，本节只写清范围。

## 4. 时序 / 线程 / 兼容

- 两个导出**只写节点表，不发 D-Bus 信号**；libatspi 下一次 `Cache.GetItems` 就取到新值。要「即时通知」得另开 `wpf_atspi_emit_state_changed`，**本契约不含**（避免范围扩张）。
- 调用顺序：**先 `wpf_atspi_register_control`，再 set**。同一拍内先 register 后 set。
- 线程：与 `register_control` 同线程（现状为托管 UI 线程）；C 侧必须在写节点表处加锁——`register_control` 里的槽位复用（`:1420` 起）已经在改节点表，两处必须同一把锁。
- **老签名一个字节不动**：`wpf_atspi_register_control` 不扩参数（架构/质量/PM 都核过 ABI）。
- 托管侧必须**能力探测**：`NativeLibrary.TryGetExport(handle, "wpf_atspi_set_state")` / `"wpf_atspi_set_value"` 成功才调用，取不到就跳过。这样「新托管件 + 老 shim」不会崩，反之亦然。
- **不要改 `exports.txt`**：它是生成器产出（`50-verify/contract/gen-exports.mjs`，文件头 `:8` 明写「排除：`wpf_*`（shim 内部件）」），列的是 Win32 契约入口，不含 `wpf_*`。实际导出由默认可见性决定，**以 `nm -D` 为准**（C 侧已实测两条 `T`）。要让它进清单得改生成器，另开一条，不在本件范围。

## 5. 窗内读数口径（交质量出判据件）

**读数来源（质量已定，写死）**：states 与 Value 都**只认标准 pyatspi 客户端从总线读回**的结果——states 取 `SELECTED` / `SELECTABLE` / `FOCUSED`，Value 取 `currentValue` / `minimumValue` / `maximumValue` / `increment`。**不认**托管侧自报 «push 成功» 的日志，也不认界面观感。可复用盘上现成的 `/home/links-dev/deploy-artifacts/atspi-methods-check.py`。两组各缺读数 ⇒ 该组记 `UNASSERTABLE`，**不许另一组顶账**。

**状态（PM-0256，独立判据组）**
1. 选中一行 → 该行 `getState().contains(SELECTABLE)=True` 且 `contains(SELECTED)=True`；
2. 同树另一行 `SELECTED=False`（**不许累积高亮**）；
3. `focus` 丢失后 `SELECTED` 是否保留——**记事实，不预设**；
4. 分组头（`CanSelect=false`）`SELECTED=False`、`SELECTABLE=False`（这一条同时给 `PM-0257` 定性）。

**Value（PM-0258，独立判据组）**
5. 找一个有范围的面板，`CurrentValue/MinimumValue/MaximumValue` 与本件设的三个数逐一对上；
6. `get_extents()` **不混判**：仍可能为 0，属 `PM-0258` 第二条结论。

**红测（缺一不算）**
7. 在老 shim（无新导出）上跑判据件，必须报 `EXPORT_MISSING` 且**不是绿**——证明「能力探测 + 判据」真的会红；
8. 反向：新 shim 但托管侧没推值，`SELECTED` 必须仍是 False（证明值不是 C 侧凭空造的）。

## 6. 分工与回滚

| 侧 | 文件 | 归属 | 回滚件 |
|---|---|---|---|
| C | `40-build/native-shim/src/win32_atspi.c`（两个导出 + `:815` 取值）、`exports.txt` | **系统与底层** | `libwpfwin32.so` `17538e0d8cd9e65b38bd7e7f38b669a0dd228b8e90deda30a85c58207b49b854` / 825,200 B |
| 托管 | `40-build/appliers/uiabridge/UiaBridge.cs` | **平台** | `UiaBridge.dll` `a101c6480fdca1fa53908c84a61f19ade701c6166465691452e7a1a621440dd8` / 9,728 B |

换件必须两处同批（`.so` 与 `UiaBridge.dll` 是**不同件**，不是孪生副本）；换完各核一次 `FRESH`。`wpfgfx_cor3.dll`/`.so` 的孪生规矩与本件无关。

## 7. 未观测（别当结论）

- 该扩展上机后 WPF 是否真按预期推状态——未观测（要窗）。
- `SidebarNode.IsSelected` 目前**仍无写入者**（`PM-0257` 那边的观测：视觉有底色、模型态未知）。本契约让「模型态可上报」，但**不代表模型态已经有值**；`PM-0256` 修的是通道，模型写入是另一件事，不许混成「选中态已修」。

## 8. 托管侧观测行与推值时机（观测口径，**不是 ABI 字段**）

> 大肥鱼 10:1x 加的要求：托管侧推值时机、`TryGetExport` 失败路径都要有日志行。本节只定**日志与时机**，§2/§3 的签名与语义一个字不改。

### 8.1 推值时机（三条，少一条就有窗口读不到）

1. **注册成功后立即推一次**：`wpf_atspi_register_control` 返回**非 0** 时，按模型当前值立刻对该 `(hwnd, ctl_id)` 推 `set_state` / `set_value`。
2. **模型变化后就推该节点**：选择态变化（`SelectionChanged` / `IsSelected` 变更）只推变化的那一行，不重推整树。
3. **树重建后重推**：`clear_controls` + 批量重注册之后按第 1 条重推。**这条最关键**——`win32_atspi.c:1420` 起的槽位复用会 `memset` 节点，不重推就是「刚选中又变 False」。

### 8.2 能力探测（进程内只探一次，结果缓存）

```
[ATSPI] exports set_state=%d set_value=%d            # 1=有 0=无
[ATSPI] exports missing set_state=0 → push 跳过（本拍 N 个节点）   # 失败路径必须留痕，不许静默
```

探测用 `NativeLibrary.TryGetExport`；任一个取不到就整体跳过推送，**不降级成别的行为**。

### 8.3 推送日志行（只在下列四种情况打，防刷爆日志）

```
[ATSPI] set_state first hwnd=0x%llx ctl=%d flags=0x%04x rc=%d          # 该节点第一次推
[ATSPI] set_state chg   hwnd=0x%llx ctl=%d from=0x%04x to=0x%04x rc=%d # flags 变了
[ATSPI] set_state fail  hwnd=0x%llx ctl=%d flags=0x%04x rc=%d          # rc≠1（0=无此节点，-1=参数非法）
[ATSPI] set_value first/chg/fail hwnd=0x%llx ctl=%d cur=%.3f min=%.3f max=%.3f inc=%.3f rc=%d
[ATSPI] set_state summary sent=%d ok=%d rc0=%d rcneg1=%d               # 每 10 秒一行
```

为什么限流：`app-x10.log` 已经 126 MB，按帧推一次会把它冲爆，窗口就再也读不出别的行。

### 8.4 三相对照在日志上怎么认（大肥鱼那三条）

| 相 | 期望日志 | 判据件应得 |
|---|---|---|
| ① 老 shim（无新导出） | `exports set_state=0` + `push 跳过` | `EXPORT_MISSING`，**不绿** |
| ② 新 shim + 新托管**不推** | 窗内**没有** `set_state first` 行 | `SELECTED` 仍 `False` |
| ③ 新 shim + 新托管**推** | `set_state first/chg` 且同拍 `rc=1` | 读到真值（`SELECTABLE=True`、`SELECTED=True`） |

② 相怎么做「不推」：窗内用环境变量 `WPF_ATSPI_PUSH=0` 关掉推送（只认这一种做法，不改件、不改判据），日志里应出现 `[ATSPI] push disabled by env`。

### 8.5 三个相对照缺一的记法

少任何一相 ⇒ 该组（states 组 / Value 组）记 `UNASSERTABLE`，**不许另一组顶账**，也不许用相②或相③单独签「已修」。

## 9. C 侧补 `Accessible.GetState`（v1.3 新增，必做）

**为什么**：窗 `window-20261121-133635-pm0256-0258` 的 states 读数全部作废——标准客户端问 `GetState` 时 shim 回 `UnknownMethod`，客户端拿不到状态集，`contains()` 恒 False（43/43 采样全 0，见 `probe/probe-sample.txt`）。

**客户端调用链（实测，不是推测）**：

1. `pyatspi.Accessible.getState` 是 `Atspi.Accessible.get_state_set` 的别名：
   `/usr/lib/python3/dist-packages/pyatspi/Accessibility.py:127`
   （原文 `Atspi.Accessible.getState = Atspi.Accessible.get_state_set`）。
2. `libatspi.so.0` 的字符串表里**只有 `GetState`，没有 `GetStates`**：
   `strings /usr/lib/x86_64-linux-gnu/libatspi.so.0 | grep -x -e GetState -e GetStates`
   只输出 `GetState`；`nm -D` 里也没有 `atspi_accessible_get_states`（那是 AT-SPI1 的旧名）。
3. 窗内 handler 日志实测收到请求：
   `[ATSPI] member=GetState iface=org.a11y.atspi.Accessible path=/org/a11y/atspi/accessible/wpf/win_200006/ctl_39`
   （`window-20261121-133635-pm0256-0258/runs/push/logline.txt`），随后被拒。
4. 现 shim 的 member 分支全集里**没有** `GetState`：`win32_atspi.c:1044-1686` 的
   `strcmp(member, ...)` 逐条核对（Accessible/Action/Component/Text/Value/Cache 全量）。

**签名（AT-SPI2；本机 at-spi2-core `2.44.0-3`，`dpkg -l` 实测）**：

| 项 | 值 |
|---|---|
| interface | `org.a11y.atspi.Accessible` |
| method | `GetState` |
| 入参 | 无 |
| 出参 | `au`（array of uint32，**2 个元素**：`[0]` 位 0–31、`[1]` 位 32–63） |
| 与缓存的关系 | 必须与 `Cache.GetItems` 的 states **同源同值**（同一 `has_semantic` / `semantic_flags` + 同一基底常量），两条通道不许给出两套答案 |
| 未推过语义的节点 | 回基底常量 `ENABLED(8)|RESIZABLE(21)|SENSITIVE(24)|SHOWING(25)|VISIBLE(30)`，与 `win32_atspi.c:976-996` 完全一致 |
| 节点不存在 | 保持现状（`NOT_YET_HANDLED` → `UnknownMethod`），不新增错误类型 |
| `GetStates` | **不要实现**：libatspi 2.44 不发这个名字（见上第 2 条），多一份同义接口只会多一处要维护的偏差 |

**自测（C 侧出件前必须跑，三条全过才算件可用）**：

- `gdbus call --address <bus> --dest org.a11y.atspi.SourceTree --object-path <ctl path>    --method org.a11y.atspi.Accessible.GetState` → 回 `([...],)`，两个 uint32；
- pyatspi：`acc.getState().contains(pyatspi.STATE_SELECTED)` 与节点推的语义位对得上；
- 负测：对不存在的 path 调用仍回 `UnknownMethod`（不崩、不挂）。

## 10. 开窗前置门（v1.4 修订：`rc` 降 FACT，门 = 2+3+4）

**为什么改**：窗内 `app-x10.log` 12/12 次启动都是 `request_name rc=1 (0=PRIMARY 1=IN_QUEUE 2=EXISTS 3=ALREADY)`，
但实测同一时刻 app 已经是名字拥有者、且 a11y 总线上该 pid 只有一条连接。`rc` 是**启动瞬间**的读数
（`win32_atspi.c:287-296` 只在 ensure 里打一次），旧连接未摘牌时回 `1`，随后总线把名字晋升给队列队首。
大肥鱼 11-21 14:0x 签：**判据 1 降 FACT，门以采集时刻的真状态为准**；「队列晋升」记未观测
（没抓 `NameAcquired` 信号，不许写成机制事实）。

门（三项缺一不开窗）：

| # | 判据 | 判法 |
|---|---|---|
| 2 | `GetNameOwner` 可解析 | `gdbus call --address <bus> --dest org.freedesktop.DBus --object-path /org/freedesktop/DBus --method org.freedesktop.DBus.GetNameOwner org.a11y.atspi.SourceTree` → `(':1.x',)` |
| 3 | 拥有者 pid == app pid | `GetConnectionUnixProcessID(':1.x')` == `pgrep -f SourceTree.exe` 的 pid |
| 4 | 该 pid 在总线上**恰好 1 条**连接且就是 owner | 枚举 `ListNames` 的 `:x.y`，逐个 `GetConnectionUnixProcessID`，筛出 pid 相等的唯一名集合：必须恰好 1 条，且字符串等于判据 2 的 owner |

FACT（只记不判，必须写进 `gate.txt`）：

- `request_name rc=` 原值 + 来源（日志路径与行号，例如 `/home/links-dev/app-x10.log:243093`）；
- `queue_promotion=未观测`。

判据脚本：`/home/links-dev/deploy-artifacts/pm0256/pm0256-gate-v2.py`
（sha256 `1cfb533eaec60030ad05ab17fd7fb0a2b19a57d9e2b9ab18a0f33b035d301930`；selftest 6 例，含「`rc=1` 但其余满足必须 PASS」的不误杀用例）：

```
python3 pm0256-gate-v2.py --bus unix:path=/run/user/1000/at-spi/bus \
  --app-pid "$(pgrep -f SourceTree.exe | head -1)" \
  --request-name-rc <当前实例启动日志里的 rc> --request-name-src <日志:行号> \
  --out <窗目录>/gate.txt
```

退出码：`0`=PASS（可开窗）；`4`=FAIL（门不过，不开）；`9`=无法判定（也不开）。
v1.2 没有开窗门；v1.3 起，`gate.txt` 不是 `GATE verdict=PASS` 之前不许采数据。

## 11. 版次变更（v1.3 / v1.4）

- 新增：§9（`GetState` 签名与客户端调用链，含「不要实现 GetStates」的理由）、§10（开窗前置门 + 判据脚本）。
- v1.4：§10 按大肥鱼 14:0x 签的口径改（`rc` 降 FACT，门 = 2+3+4）；§9 与其余各节未动。
- 未改：§1 位号表、§2/§3 两导出签名与返回码、§4 时序/线程/兼容、§5 窗内读数口径、§6 分工与回滚、§8 日志行与推值时机。
- 作废账（不属本契约，但窗内读数必须先按此处理）：`window-20261121-133635-pm0256-0258` 的 states/Value 读数记 `VOID`，`78e75514…` / `7530fa65…` 标 `[VOID]`，不许引用。
