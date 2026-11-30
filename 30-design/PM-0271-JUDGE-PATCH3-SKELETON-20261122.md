# PM-0271 补丁三窗 判词骨架（质量，2026-11-22）

**本件不是判词**：没有 `VERDICT=`、没有 `EXIT=`，一行结论都没有。它只是把已经固定的
事实、已过的前置门和必须写清的坑先钉住，窗交回后逐格填成正式判词。
正式判词落 `win-stress-<ts>/JUDGE-PM0271-stress-<ts>.txt`，末行只留一个 `EXIT=`。

## 0. 演进段（大肥鱼 18:4x 要求，必须原样进正式判词）

| 轮次 | 件 | 窗 | 结论 |
|---|---|---|---|
| 补丁一 | `abfcd54f…` / 843,208 B / commit `51b2fcd4…` | `win-stress-20261122-170714` | `NEW_STILL_ABORTS/1`：abort=10、`SERVICE_LOST=20`（旧件 `SERVICE_LOST=16` 红）→ 判词 `98fdf2ff…` |
| 补丁二 | `92b000b9…` / 843,208 B / commit `57dd6608…` | `win-stress-20261122-174853` | 自死锁：`[UIA] tick=0`、`GetItems` 无应答、进程活着 ⇒ `UNASSERTABLE/4`，**该窗读数作废**（附注 `42980034…`） |
| 补丁三 | `5ed6c1d3…` / 843,208 B / commit `037bd06d…` | 本轮窗（待填） | 待填 |

演进段的写法纪律：不许只写最终 PASS；三行都要在；补丁二那行必须带「读数作废」与自死锁原因。

## 1. 前置门（已过，带件可复查）

```
GATE_STATIC   pm0271-lockgate.py = 7d3f3aa4… / 439 行（--selftest 6/6）
              补丁三源码 037bd06d：D1_BARE_PATH=0  D2_LOCK_IN_LOCK=0  ⇒ LOCKGATE_PASS
              对照：补丁一 D1=2(:983/:1078)、补丁二 D2=2(:2265/:2313) ⇒ 各自红在一个维度
GATE_RUNTIME  系统底层 harness cb647f4f…：补丁二 GETITEMS_RC=124(FAIL)、补丁三 GETITEMS_RC=0(PASS)
              质量侧同形状门 pm0271-runtime-gate.sh = 421e14b6…（--selftest 3/3，先红后绿）
GATE_CHECKLIST PM-0271-PATCH3-PREGATE-20261122.md = 3b884cd1… / 55 行
```

## 2. 四段槽位（窗交回后逐格填，取不到就填 UNASSERTABLE）

```
一、取数有效性
  OLD_ARM=REFERENCE（旧臂取自 win-stress-20261122-170714/old，非同窗配对——必须写明）
  WINDOW_SCRIPT_SHA=（必须 = f10015a7…，写进 run.txt）
  GATE_FILES / GATE_SHAPE / GATE_CLIENT / GATE_VOLUME / GATE_FAIR（逐门写一行过没过）
  JUDGE_SHA=e228c01e…  CLIENT_SHA=fe469f7d…  CRITERIA_SHA=498c6d70…（三件不许变）
二、旧臂（参照）
  run.txt/client-stats.txt sha、603 s、1,084,881 调用、TREE_CHANGES=422、SERVICE_LOST=16、abort 恢复件
三、新臂（补丁三 5ed6c1d3…）
  sha、602 s 级、调用、TREE_CHANGES、abort、NULL_CHILD_REFS、SERVICE_LOST、CLIENT_EXC
四、判定与终态
  VERDICT=… / REASON=… / EXIT=…
  终态：shim/managed sha、FRESH=3、几何 600×518+144,96、回滚件在位未执行
FACT（单列）
  STALE_NODE OLD=… NEW=…（|差|/max 是否 ≥0.5 且 max≥1000 ⇒ 出不出 STALE_NODE_SKEW）
  CLEAR_CONTROLS/REGISTER_LINES 新旧各一；UNKNOWN_METHOD；THREADS_DIED
```

## 3. 这一轮特有的坑（每一条都必须落进判词）

1. **旧臂是参照窗**：`OLD_ARM=REFERENCE`。公平门是「参照臂 vs 本窗新臂」，不是同一窗配对；
   判词里要写这一句，不许让人误读成同窗同批。
2. **`WINDOW_SCRIPT_SHA` 必须是 `f10015a7…`**：字面量字节转义是在这一版修的；
   用旧脚本会出现 `CLEAR_CONTROLS=0` 的假零。
3. **补丁二那窗不许复用**：它读数作废，不能拿来当 `TEST_NOT_RED` 或「新件仍崩」的任何一侧。
4. **`LIBC` 断言行只在** `app-abort.txt` **里数**；轮转截断时按 `1b08f0d2…` 那套恢复件口径办
   （标来源、不改原文件、不写成 `app-abort.txt=N`）。
5. **判 4 就退回两件整轮重跑**（大肥鱼定），不许只补跑新臂；判 `PASS_RACE_FIXED/0` 才上常驻。
