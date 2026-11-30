# PM-0267 跨拍稳定标识判据 v1（2026-11-22，质量；未签）

送签件。草案 `PM-0267-CROSS-SNAP-CRITERIA-DRAFT-20261122.md`=`c773edc3…`/62 行与判据草案
`pm0267-stable-id-judge-draft.py`=`ab676a11…`/329 行留档，自即日起由本文件与 v1 判据取代。

## 1. 口径（大肥鱼 2026-11-22 三条裁定，架构两级口径）
①「稳定」＝同一个控件跨拍同 id、控件消失后 id 不复用（复用必须可判）、树变后未变节点不动；
② 否决「每拍 walk 序号」；「同快照内唯一」不算稳定；
③ 重建事件由**托管侧**产生（分配新 id 时打 `REBUILD role=… name=…`）；**无事件的 id 变化照旧判红**，
   不许拿「重建」当万能借口。
句柄级 id 只在本实例有效（`SESSION_SCOPED=1`，重启重置），不许当跨会话持久 id。
红线四键（不许当稳定键）：`/ctl_N`、几何/坐标、`name` 单独、对象地址。
`ConditionalWeakTable` 用的是实例身份、不是地址（大肥鱼 11-22 裁定 ②），与红线不冲突。

## 2. 五道门
| 门 | 判什么 | 不过时 |
|---|---|---|
| G1 | 两拍必须不同（同快照不能自证稳定） | `SAME_SNAPSHOT` / 4 |
| G2 | 同一 `(role,name)` 两拍 id 必须相同；例外＝带 `REBUILD` 事件，记 `FACT ID_CHANGE_REBUILT` | `ID_MISMATCH` / 1 |
| G3 | 判别力：同一份数据按 `/ctl_N` 对齐必须出现错配 | `NO_DISCRIMINATION` / 4 |
| G4 | 树变增删后未变节点 id 全保持（显式落 `G4 unchanged= ids_kept= added= removed=`） | 并入 G2 |
| G5 | 语义位跨拍不回落：A 拍某 id 带非基线位、B 拍同一 id 位没了 | `SEM_REGRESSED` / 1 |

判定优先级：红 > 证据不足 > 过。即 `ID_MISMATCH` > `SEM_REGRESSED` > `NO_DISCRIMINATION`/缺语义位 > `PASS_STABLE_ID`。
末行只有一行 `EXIT=`。

## 3. 快照格式
```
NODE id=<句柄级> role=<ROLE> name=<名称> ctl=<walk 序> [sem=<语义位>]
REBUILD role=<ROLE> name=<名称>
```
`name` 不许含空格（含空格先转义 `%20`），否则整行判格式不合规 ⇒ `UNASSERTABLE/4`。
`sem` 基线写法：省略、`-`、`0`、`0x0`、`base`；非基线示例 `FOCUSED`、`FOCUSED|FOCUSABLE`、`0x0000000c`。

## 4. G5 为什么能判「改回条件推」（代码链，不是观测）
托管每拍 `ClearControls(hwnd)`（`UiaBridge.cs:294`）→ `int id=1`（`:301`）重建整棵树；
shim 侧重注册把槽位清零：`win32_atspi.c:2018` `n->has_value=0`、`:2022`
`n->has_semantic=0 /* 重注册后必须由托管侧重推，不许沿用旧位 */`。
所以「只在状态变化时推」会让第 2 拍起语义位回落基线（r2 同结论注释见 `UiaBridge.cs:136-139`、`:173-174`；
r2 注释引的 `win32_atspi.c:1895` 是旧版行号，现件实为 `:2018`/`:2022`）。
判据只判**现象**（回落＝红）；要归因（条件推 / 未推 / 别的路径清位）须配 setstate 日志，本判据不替它归因。

## 5. 自检（14 例，`--selftest`）
绿 5：`green_stable`、`green_sem_unstable_fact`（语义候选并列只出 FACT）、`green_rebuilt_allowed`
（带 `REBUILD` 才放过）、`green_sem_persist`（语义位跨拍保持）。
红 6：`red_id_reused`、`red_id_shifted`、`red_reuse_after_delete`、`red_sem_regressed`、
`red_sem_all_lost`（条件推最坏形态）、`red_bad_format`。
证据不足 3：`red_no_discrimination`、`red_same_snapshot`、`red_missing`、`unassert_sem_not_stimulated`
（两拍都无非基线语义位 ⇒ 缺项不猜；纯标识窗须显式 `--id-only`，并打 `SEM_PERSIST=SKIPPED_ID_ONLY`）。

## 6. 运行
```
python3 pm0267-stable-id-judge-v1.py --snap-a A.txt --snap-b B.txt              # 标识+语义位
python3 pm0267-stable-id-judge-v1.py --snap-a A.txt --snap-b B.txt --id-only    # 纯标识窗
python3 pm0267-stable-id-judge-v1.py --selftest
```

## 7. 未实现 / 未观测（不许当已验）
- 跨窗串号门（同一 id 不得跨窗出现）：**未实现**，待多窗口那一路取数再定。
- 重启前后快照（句柄 id 重启重置）：**未观测**，本批不换现役件、不开窗，取不到。
- `REBUILD` 事件由托管侧产：已裁定，但**实件未出**，事件行格式与落点待系统底层落代码后核。
- setstate 日志与快照的时间对齐：**未实现**，故 G5 只判现象、不判「推了几次」。
