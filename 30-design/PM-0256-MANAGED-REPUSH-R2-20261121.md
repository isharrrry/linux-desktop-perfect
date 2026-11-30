# PM-0256 托管侧返工①：每拍无条件重推（r2）

日期 2026-11-21 · 平台与服务端开发程序员 · 本件替代 stage 1 交付件 `dc003cb4…`

## 1. 结论先行

stage 1 交付的 `UiaBridge.pm0256.dll`（`dc003cb4…`）**有功能缺陷**：状态只在第 1 拍推一次，
第 2 拍起 C 侧语义位被重注册清掉且没有重推 ⇒ AT-SPI 读回的 `SELECTED` 恒为 False，
窗内 `readback.txt` 目标行必然 `selected=0`。**别用它开 stage 3 的窗。**

返工件：`/home/links-dev/deploy-artifacts/pm0256/managed/UiaBridge.pm0256r2.dll`
sha256 `e23a659aa9ac255a1f86b0ba428235b74320aa2cab6fc63d163aeca0b435ea0d` / 22,528 B。

## 2. 根因（代码链，逐条可查）

1. C 侧每次重注册都清语义位（每拍一次）：
   - `40-build/native-shim/src/win32_atspi.c:1899` `n->has_semantic = 0;`
   - 同文件 `:1900` `n->semantic_flags = 0;`，注释原文「重注册后必须由托管侧重推，不许沿用旧位」
   - 同文件 `:1895` `n->has_value = 0;`
2. C 侧读状态只在 `has_semantic=1` 时才叠语义位，否则回落到历史常量底盘：
   `win32_atspi.c:983` `if (cn->has_semantic) { ... }`，`SELECTED` 位在 `:985`。
3. 托管侧每拍都走 ClearControls + 全树 Walk，并对每个注册节点调 PushStateAndValue：
   `managed/src/UiaBridge.cs:286`（ClearControls）、`:301`（Walk）、`:466`（PushStateAndValue）。
4. 但 v1 的 PushStateAndValue 只在 `!had || last != f` 时才调 native：
   v1 源 `:134/:136`；且 `s_stateLast`/`s_valueLast` 在整个文件里**没有 `.Clear()`**（grep 0 处）。
   ⇒ 第 2 拍起状态不变就一次都不推，C 侧 `has_semantic` 恒 0。

## 3. 修法（最小改动，日志格式一字未改）

- `set_state`：把 `SetStateNative` 提到条件外，**每拍无条件调用**；`changed = !had || last != f`
  只决定「打不打 `first|chg` 行 / 走不走 sent|chg 计数」，`s_stateLast` 在 rc==1 后照旧更新。
- `set_value`：同样把 `SetValueNative` 提到条件外；`same` 只决定日志与计数。
- 失败路径仍按 `rc0/rcneg1` 计数、前 5 条打 `fail` 行；不加新日志字段、不改现有字面量。
- 契约依据：ABI 契约 v1.2 §8.1.3「`clear_controls` + 批量重注册之后必须重推」——
  该条在本实现里是**每拍**成立（RegisterNow 每拍都 clear+重注册）。

补丁：`/home/links-dev/deploy-artifacts/pm0256/patch_uia_repush.py`
sha256 `b4a6eee391f313bce4d95042948b3ec97a473d27c014df612a74f6c645a195c2` / 187 行。
重放保护：连跑第二次 `anchor_state=0 anchor_value=0` → `REFUSE`（rc=3），不重复打补丁。

源 sha：v1 `5efd983b…`（835 行，留档 `src/UiaBridge.cs.v1-superseded`）
→ r2 `b21d5cfa…`（843 行）。构建：`build-r2/`（只含 csproj + 该 .cs，`dotnet build -c Release`，
`0 警告 0 错误`）——原 `managed/` 目录已因 `audit/` 与本项目 obj 冲突无法直接构建，故用干净暂存目录。

## 4. 证据

### 4.1 IL 判据（能变红的对照）

`ilcheck-r2/`（Mono.Cecil，`Program.cs` 计算「跳过 `SetStateNative` 的条件分支数」）：

```
=== old ../managed/UiaBridge.pm0256.dll ===   METHOD LdpFix.UiaBridge::PushStateAndValue codesize=1068
CALL_AT IL_0069   COND_BRANCHES_SKIPPING_CALL_BEFORE=2
=== new ../managed/UiaBridge.pm0256r2.dll === METHOD LdpFix.UiaBridge::PushStateAndValue codesize=1074
CALL_AT IL_006d   COND_BRANCHES_SKIPPING_CALL_BEFORE=1
```

新件剩下的 1 个是 `if (s_hasState == 1)` 块入口（`IL_003e bne.un IL_0206`），属正常；
`changed` 的计算（`IL_005a`–`IL_0068`）在 `call`（`IL_006d`）之前，**不再能跳过调用**。

### 4.2 三相自检（新件进 harness 输出目录后跑）

```
=== A green: shim 60708dd1 ===  [ATSPI] exports set_state=1 set_value=1 / end rc=0
=== B old shim: 17538e0d ===   [ATSPI] exports set_state=0 set_value=0
                               [ATSPI] exports missing ... → push 跳过（本拍节点数见 tick）/ rc=0
=== C nopush: green shim + WPF_ATSPI_PUSH=0 ===  [ATSPI] push disabled by env / rc=0
```

### 4.3 双编码字符串（默认 strings 是假阴）

`pm0256-dll-strings.py` 对 r2：`wpf_atspi_set_state` ascii=1/utf16=1、`wpf_atspi_set_value` 同、
`WPF_ATSPI_PUSH` utf16=1、四条日志字面量各 utf16=1、`[ATSPI] set_state|set_value` 各 utf16=3
⇒ `MISSING=0 VERDICT=PASS`。

### 4.4 ABI 面未变

`pm0256audit` 对 r2：`PINVOKE_COUNT=6`，`SetStateNative(IntPtr,Int32,UInt32)`、
`SetValueNative(IntPtr,Int32,Double×4)` 等签名与 C 侧一致，`PreserveSig=True`。

## 5. 窗内要求（给质量/运维）

- 装 r2（`e23a659a…`），**不要装 `dc003cb4…`**；回滚件仍是现役 `a101c648…`。
- `readback.txt` 必须**间隔 ≥3 秒采两次**，两次目标行都 `selected=1`、分组头 `0/0`：
  旧件第二次必为 0，这条是「每拍重推」唯一硬证据（只采一次无法区分）。
- `iface.txt` / `values.txt` 照旧；Value 仍由 `wpf_atspi_set_text_value` 每拍补喂，
  `set_value` 独立导出只为验 ABI，两者读数不许合并记功。

## 6. 未观测 / 风险

- 本件**未在真窗验证**（离线起不了 tick，`Install` 需要真 hwnd）；窗内首次拿到的才是实测。
- 每拍对每个节点调一次 `set_state/set_value`：纯进程内写节点表、不走 D-Bus，
  按 100–150 节点/秒量级计可忽略；**未压测**，若窗内 `[UIA] tick` 耗时明显上升即停手回滚。
- 我这件的错在先：stage 1 与 ABI 审计都只核了「调用顺序」，没核「会不会被跳过」；已把这条
  加进本记录，供后续审计照此复核（判据：能跳过 native 调用的条件分支数，旧 2 新 1）。
