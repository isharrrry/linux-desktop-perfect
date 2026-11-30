# PM-0271 补丁四窗 判词骨架（质量，2026-11-22）

**本件不是判词**：没有 `VERDICT=`、没有 `EXIT=` 结论行。窗交回后逐格填成正式判词，
正式判词落 `win-stress-<ts>/JUDGE-PM0271-stress-<ts>.txt`，**末行只留一个 `EXIT=`，FACT 段排在它前面**。

## 0. 演进段（四行都要在，不许只写最终结论）

| 轮次 | 件 | 结论 |
|---|---|---|
| 补丁一 | `abfcd54f…` / commit `51b2fcd4…` | `NEW_STILL_ABORTS/1`（abort=10、`SERVICE_LOST=20`）⇒ `98fdf2ff…` |
| 补丁二 | `92b000b9…` / commit `57dd6608…` | 自死锁，`UNASSERTABLE/4`、**读数作废** ⇒ `42980034…` |
| 补丁三 | `5ed6c1d3…` / commit `037bd06d…` | path 断言归零、UTF-8 断言 1 ⇒ `NEW_STILL_ABORTS/1` ⇒ `15da623d…` |
| 补丁四 | `7dce43e4…` / commit `6e038f49…` | 本窗（待填） |

## 1. 前置门（开窗前已放行，判词里复述一句）

```
静态门 pm0271-lockgate.py（--selftest 10/10）
  补丁四源码 6e038f49：D1=0  D2=0  D3 自动报 2 处
  两处均核为「调用方已持锁」的误报（门只在函数内追踪持锁）：
    atspi_reply_cache_items：cache 路径 :1191 lock -> :1192 调用 -> :1193 unlock；
                             handler 路径 :1238 lock -> :1250 调用
    atspi_emit_add_accessible：只从 atspi_note_ifaces 进，后者调用点 :2269/:2317 都在锁区内
  ⇒ 净 D1=0、D2=0、D3=0，放行（放行判词由质量给，窗口才开）
运行时门 系统底层 harness cb647f4f…：补丁四 PASS；同一 harness 在补丁二上 HOST_RC=124 判红
```

## 2. 本轮新增口径（大肥鱼 18:2x 定，原样进判词，不许改写）

1. 新臂 `TRAVERSE_CALLS` 若比旧臂低 **≥20%**：判据按公平门判 4 ⇒ **照判，不改门**。
2. 同时单列 FACT 三行（判断是不是锁持有太久）：
   - 新臂 `TRAVERSE_CALLS/s`（= `TRAVERSE_CALLS / RUN_SECONDS`，两臂各一行）
   - 每拍 `clears`（= `CLEAR_CONTROLS / TREE_CHANGES`）
   - `UNKNOWN_METHOD`
3. 真低于 20% 时，补丁四只许写 **「竞态关掉、代价待评」**——不许写「修好」，
   也不许据此上常驻或进闭环。
4. 收窗时由运维单列两臂 `calls/s`；质量在判词里复算一次并写进 FACT。

## 3. 四段槽位（取不到就填 `UNASSERTABLE`，不猜）

```
一、取数有效性
  OLD_ARM=REFERENCE（旧臂 = win-stress-20261122-170714/old，非同窗配对，必须写明）
  WINDOW_SCRIPT_SHA=（必须 = 548319ed…，写进 run.txt）
  GATE_FILES / GATE_SHAPE / GATE_CLIENT / GATE_VOLUME / GATE_FAIR 逐门一行
  JUDGE_SHA=e228c01e…  CLIENT_SHA=fe469f7d…  CRITERIA_SHA=498c6d70…（三件不许变）
  判据主判用 v4 e228c01e…；v5 尚未签，其断言文件（app-assert-dbuscheck.txt /
  app-abort-utf8.txt、run.txt 的 DBUSCHECK_LINES/UTF8_LINES）本轮**只作旁证**
二、旧臂（参照）   run/client-stats sha、603 s、1,084,881 调用、422 拍、SERVICE_LOST=16、abort 恢复件
三、新臂（7dce43e4…） sha、时长、调用、拍数、ABORT path/utf8 分类、NULL_CHILD_REFS、SERVICE_LOST、CLIENT_EXC
四、判定与终态     VERDICT=… / REASON=… / 终态 shim/managed/FRESH/几何/回滚件未执行
FACT（排在 EXIT 前）STALE_NODE OLD/NEW、两臂 calls/s、每拍 clears、UNKNOWN_METHOD、
                    DBUSCHECK_LINES/UTF8_LINES、CLEAR_CONTROLS/REGISTER_LINES、THREADS_DIED
```

## 4. 格式与红线

- `VERDICT=` 只出现一次；`EXIT=` 只出现在最后一行；FACT 段必须在 `EXIT=` 之前。
- 断言必须按 `_dbus_check_is_valid_*` 分类写（path / utf8 / other），**不许合并成「仍崩」**。
- 旧臂是参照窗：公平门是「参照臂 vs 本窗新臂」，不是同窗配对，判词里要写这一句。
- 判 4 就停手报数；只有 `PASS_RACE_FIXED/0` 才允许上常驻。
