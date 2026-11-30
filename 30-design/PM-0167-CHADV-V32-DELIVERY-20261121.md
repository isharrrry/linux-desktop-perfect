# PM-0167 / PM-0252 CHADV trace v3.2 交付单（系统与底层，2026-11-21 15:5x）

**本件取代 v3.1 作为 stage-4 窗口的打点件**；v3.1 本体不删不改（仍是 `51cb157b…`），v3.2 是叠加在它后面的增量补丁。
所有读数落 `/home/links-dev/deploy-artifacts/pm0252/`，固定路径，不用 `build/` 里的浮动件。

## 1. 件身份（固定路径 / sha256 / 字节）

| 件 | 路径 | sha256 | 字节 | 行 |
|---|---|---|---|---|
| v3.2 增量补丁 | `pm0252/PM-0167-chadv-trace-v3.2.delta.patch` | `3acda995cb53290de22704c62a0bd818e86593f25caacea431833836e4b0d4ea` | 8,507 | 169 |
| v3.2 打点后源 | `pm0252/PM-0167-chadv-trace-v3.2-traced.cs` | `d310d18739cce68f042894372f8d1a2940831e491cc37b0941411e48233a0769` | 324,499 | 5,386 |
| 窗口件（修法＋v3.2） | `pm0252/WINDOW-v32-pm0252-PresentationCore-ec4f15c1….dll` | `ec4f15c103af9360ba96ca1cae718fff38615522808f978586c44a51b6cfc82d` | 3,613,696 | — |
| 纯打点件（不含修法） | `pm0252/DIAG-chadv-v32-PresentationCore-161ebea0….dll` | `161ebea0c24d5d943bd46bb281f63179ee7c2a495b8f3e9147a5807f9efa0664` | 3,613,696 | — |
| 自检日志 | `pm0252/PM-0167-chadv-v3.2-selftest.log` | `984395676d02e77df060d2991b0cc50a97da322b6dbaf8f1e6f19a2ab69cd688` | 3,187 | 58 |

**基线链**：`09f05c73…`（基线源 5,079 行）→ 打 v3.1 = `0fe766cf…` / 5,291 行 → 打 v3.2 delta = `d310d187…` / 5,386 行。
v3.2 delta 用 `patch -p1` 直接叠在 v3.1 打点后的仓库文件上（头/尾文件名与仓库相对路径一致）；delta 内 10 处编辑，全部按唯一字符串＋结构锚点定位，无模糊匹配。

## 2. 行格式：只在原行尾追加三栏，旧栏一个不删

原 v3.1 行（逐字保留）：
```
[CHADV] id=… text.len=… glyphs=… cl.min=… cl.max=… sumAdv=… W=… planSeg=… chunks=… drop=… s=… key=… adv=… off=… gly=… modIdx=… kl=… kh=… zeroed=…
```
v3.2 行尾追加（顺序固定）：
```
 face=<16 位十六进制> run=<十进制 int> pass=<十进制 int>
```
例（自检绿例）：
```
[CHADV] id=1 … zeroed=0 face=1234567890abcdef run=7 pass=1
[CHADV] id=2 … zeroed=0 face=1234567890abcdef run=7 pass=2
[CHADV] id=3 … zeroed=0 face=0011223344556677 run=8 pass=1
[CHADV] id=4 … zeroed=0 face=0000000000000000 run=-1 pass=0
```

**字段口径（严格按实现，不含“应该”）**
- `face=`：面签名 = FNV-1a64( emSize 的 IEEE-754 位型 ⊕ 面身份 )。单面路径的面身份 = `字体路径 + 面下标`（`HbShaper.Shape` 入口能拿到路径，所以不是“路径没存就哈希 face 名+size+style”的退路；同一字重/斜体是不同文件，路径已区分，单面路径不再另传 style）。多面路径 = 按段顺序把 `路径 + 面下标 + 字重 + 拉伸 + 斜体` 折进同一 FNV 链。空行（`HbShapedRun.Empty`）没有面 ⇒ `face=0000000000000000`。
- `run=`：整形实例身份。单面路径（`Shape`，8,192 项缓存）在实例构造时分配自增 id，命中缓存不换号 ⇒ 同一实例跨拍同号。多面合并路径（`ShapeParagraph`）没有缓存实例，身份 = 各段实例 id 的顺序 FNV 合成，并把高位钉在 `0x40000000`（与单面自增号分段，避免撞号）⇒ 段命中缓存时同一行的两次布局给出同一 `run=`。空行 `run=-1`。
- `pass=`：该 run 的第几次进布局（以 `run=` 为键计数，1 起；空行 0）。不是全局布局 pass 号——本文件拿不到全局 pass 边界，所以没有冒充：同一 `run=` 的 `pass=1/2/…` 就是它被 `NoteLine` 记到的第 1/2/… 次。
- 判定用法：同 `key` 的两行先看 `face=`；`face` 相同且 `run` 相同 ⇒ 同一整形实例的两次布局（三数组不一致就是真不一致，可立案）；`run` 不同 ⇒ 两次整形结果，不能当同一 run 的不确定性。不同 face 的 adv 差不能记成非确定性，先由 `face=` 分掉。

## 3. 自检（必须能变红，三段都跑）

脚本 `pm0252/selftest-v32/run-selftest.sh`：把 `HbChadv` 类单独抠出来编译，喂 4 个合成 run（含空 run），断言旧栏齐全 + 行尾三栏顺序/取值 + 同 run 的 pass 1→2 + 不同 run 各自从 1 起 + face 哈希稳定性/敏感性 + 多面合成 id 高位段。

- 绿例：v3.2 类 → `BUILD_v32_RC=0`、`RUN_v32_RC=0`、`ALL_OK`、`GREEN_v32=OK`。
- 红例 1（缺字段）：v3.1 类 → `BUILD_v31_RC=1`、`error CS0117: “HbChadv”未包含“FaceHash”的定义`、`RED_v31=OK`。
- 红例 2（断言能变红）：把 v3.2 里的 ` face=` 改成 ` faceX=` 的变异体 → 编译过、`RUN_mut_RC=2`、`FAILS=5`（`emit_tail_regex_1`/`run7_pass1`/`run7_pass2`/`run8_pass1`/`empty_run` 全红）、`RED_mut=OK`。
- 总：`SELFTEST_RESULT=PASS`、`SELFTEST_RC=0`（全日志见第 1 节自检日志）。

## 4. 构建门（§8 三步：apply → build → revert 核基线）

**纯打点件** `pm0252-build-v32.sh`（日志 `build/v32-gate.log`）：
- `apply31_rc=0` → 源 `0fe766cf…`/5,291 行；`apply32_rc=0` → 源 `d310d187…`/5,386 行。
- `build_rc=0`、`error_hits=0`、`build_ms=10,332`（`PresentationCore OK 10,292 ms`）；`DIAG_SHA=161ebea0…`、`DIAG_BYTES=3,613,696`。
- 冻结件 UTF-16 字面量：`CHADV` 5 处、`face=` 1、`run=` 1、`pass=` 1。
- 回退后源 `09f05c73…`、`BASE_RESTORED=1`、`STATUS_LIST_IDENTICAL=1`（构建前后 `git status --porcelain` 排序列表 sha 同为 `e34e977e…`，139 条）。

**窗口件** `pm0252-build-window-v32.sh`（日志 `build/w32-gate.log`）：
- 同上 apply 两补丁 → 修法生成器 `make-pm0252-fix-window-v32.py`：`INPUT_SHA=d310d187…` → `NEW_SHA=3a39034b…` / 5,418 行，`VERDICT=PASS`。
- 生成器 CHECK 全 1：`zeroing_gone/chadv_notes_kept/clone_method_1/clone_single_1/clone_multi_1/tab_write_left_1/chadv_emit_kept/v32_face_kept/v32_run_kept/v32_pass_kept/clone_keeps_runid/clone_keeps_face`。
- `build_rc=0`、`error_hits=0`、`build_ms=10,659`；`WINDOW_SHA=ec4f15c1…`、`WINDOW_BYTES=3,613,696`；字面量 `face=`/`run=`/`pass=` 各 1。
- 回退 `git checkout -- <源文件>` → `09f05c73…`、`BASE_RESTORED=1`、`STATUS_LIST_IDENTICAL=1`。

**与上一窗口件的差异（必须写明）**
窗口件 = PM-0252 修法（A 形态 a′ + B 项三处）＋ 只读打点。修法四块 R1–R4 与上一版生成器逐字相同（同一脚本的 R1/R2/R3/R4 常量），本次只改两处：
1. 生成器输入契约从 v3.1 源（`0fe766cf…`/5,291）换成 v3.2 源（`d310d187…`/5,386）；
2. `CloneForWrite` 里随克隆带上 4 个只读诊断字段（`ChadvPlanSeg/ChadvShifts/ChadvRunId/ChadvFaceHash`），否则 Tab 路径克隆后 `run/face/planSeg` 会丢身份。
上一窗口件 `1ba3ad5a…` 作废（打点只有 v3.1 栏，无法分 run/face）。

## 5. 窗口用法（给运维/质量）

- 窗口件：换 `PresentationCore.dll` 为 `ec4f15c1…` / 3,613,696 B（`pm0252/WINDOW-v32-…dll`）。
- 回滚：`ca0a2e6e…`（现役 A 带，3,609,088 B）——回滚只认这个；上一窗口件 `1ba3ad5a…` 不再使用。
- 采集：`WPF_LINUX_CHADV_TRACE=1`（可选 `WPF_LINUX_CHADV_LEN=9` 过滤），日志落窗目录；本件预算 `Budget=2000` 条、`[CHADV_BUDGET] n=2000` 是上限信号不是错误。
- 0252 判据（`pm0252-window-accept-qa.py`）只取原字段前缀，行尾三栏不影响既有 `REQ.match`；分类只进 FACT 段。
- 0147 探针不引用本件任何字段。

## 6. 未观测 / 边界（不许当结论）

- 未在真机/私有根跑过 v3.2 的实例采集：本件交付的是“类级自检＋构建门”，`face/run/pass` 在真实 SourceTree 行上的取值尚未观测，等 stage-4 窗口。
- 单面路径的 `face=` 不含独立 style 字段（路径本身区分字重/斜体文件）；若将来同一路径多面且靠 faceIndex 区分，`face` 仍能分开。
- `run=` 是进程内身份，不是跨进程稳定 id；`pass=` 是同一 run 的布局次数，不是全局布局轮次。
- `HbChadv` 静态类里新增的计数器/字典只在 `WPF_LINUX_CHADV_TRACE=1` 时被 `NoteLine` 使用；`id`（全局行号）与 v3.1 语义逐字相同。
