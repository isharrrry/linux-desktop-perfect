# PM-0271 空 path 竞态：压测判词模板 v4（质量，2026-11-22）

用法：窗交回后逐格填；拿不到数就填 `UNASSERTABLE`，**不许猜**。末行只留一个 `EXIT=`。
判据 `pm0271-race-stress-judge-v4.py`=`e228c01e…`/356 行（`--selftest` 11/11）／
契约 `PM-0271-RACE-STRESS-CRITERIA-v4-20261122.md`=`498c6d70…`/62 行／
客户端 `pm0271-race-stress-client-v4.py`=`fe469f7d…`/604 行。
**sha 口径**：以最近一次签字的那一组为准（v1/v2/v3 只在各自的历史窗里有效）。
本模板 v4 顶替 v3 模板（`4e32b259…`），v3 留档不删。

## 0. 前置：烟测的定位（写在这里，就是为了不让它混进红绿）

```
SMOKE_5S_DIR=<dir>
SMOKE_5S_SHA=<client-stats.txt sha>   CALLS=<n>   CLIENT_EXC=<n>
SMOKE_ROLE=只证取数通道通（客户端连得上总线、取得到节点表）
```

**烟测绿不证竞态存在与否**。`NULL_CHILD_REFS=0` / `ERRORS=0` 在 5 s 里出现，只能说明取数管道通了，
不得写成「竞态不存在」，也不得作为绿的证据（见 §7-1）。

## 1. 旧件（shim `ac1ac2ec…`）

```
OLD_WINDOW=<dir>
OLD_INPUTS  run.txt=<sha>  client-stats.txt=<sha>  app-abort.txt=<sha 或 e3b0c442…(空)>
OLD_RUN     LOAD_SHAPE=<x>  RUN_SECONDS=<>  TRAVERSE_THREADS=<>  TRAVERSE_CALLS=<>  TREE_CHANGES=<>
OLD_STATS   CALLS=<>  REFS=<>  NULL_CHILD_REFS=<>  SERVICE_LOST=<>  CLIENT_EXC=<>  STALE_NODE=<>
OLD_ABORT_LINES=<n>
OLD_RED=YES|NO        # 判据定义：abort>0 或 NULL_CHILD_REFS>0 或 SERVICE_LOST>0
RED_BY=<abort|fallback|service_lost|—>
```

## 2. 新件（shim `abfcd54f…`）

```
NEW_WINDOW=<dir>
NEW_INPUTS  run.txt=<sha>  client-stats.txt=<sha>  app-abort.txt=<sha 或 e3b0c442…(空)>
NEW_RUN     LOAD_SHAPE=<x>  RUN_SECONDS=<>  TRAVERSE_THREADS=<>  TRAVERSE_CALLS=<>  TREE_CHANGES=<>
NEW_STATS   CALLS=<>  REFS=<>  NULL_CHILD_REFS=<>  SERVICE_LOST=<>  CLIENT_EXC=<>  STALE_NODE=<>
NEW_ABORT_LINES=<n>
```

## 3. 门（判据 v3 顺序，逐门写一行过没过）

```
GATE_FILES     三件齐=YES|NO
GATE_SHAPE     OLD=<x> NEW=<x>  必须都是 pyatspi-fulltree-v2
GATE_CLIENT    OLD: CALLS<> CLIENT_EXC<>  NEW: CALLS<> CLIENT_EXC<>   （CALLS=0 或 CLIENT_EXC>0 ⇒ 判 4）
GATE_VOLUME    OLD=<达标|缺 x>   NEW=<达标|缺 x>   （600 s / 20 万 / 2 线程 / 150 拍）
GATE_FAIR      Δseconds=<>%（≤10%）  Δcalls=<>%（≤20%）
```

## 4. 判定（唯一一行 VERDICT）

```
VERDICT=<PASS_RACE_FIXED|NEW_STILL_ABORTS|TEST_NOT_RED|DEFENSE_TRIGGERED|UNASSERTABLE>
REASON=<一句话：哪件、哪个数、按哪条>
EXIT=<0|1|4>
```

## 5. 终态（收窗后核，不是被测件读数）

```
FINAL_SHA     shim=ac1ac2ec…  managed=cd9b633b…
FRESH=<n>     GEOMETRY=600x518+144,96
ROLLBACK=未执行（回滚件 e23a659a… 在位）/ 已执行
TRACE_ENV=0   INSTANCE_PID=<pid>
```

## 6. FACT（只记录，不入判定）

```
UNKNOWN_METHOD=<n>   STALE_NODE=<n>   RECONNECTS=<n>   THREADS_DIED=<n>   EXC_SAMPLE=<前 3 条之一>
STALE_NODE_OLD=<n>   STALE_NODE_NEW=<n>   STALE_NODE_SKEW=<无 | OLD/NEW/比值>
```

`STALE_NODE` 是「遍历时节点/状态对象已被摘掉」的次数——树变的正常伴随现象，**不算红、不判绿**。
判据只在 `OLD>0 且 NEW>0 且 max>=1000 且 |差|/max>=0.5` 时多打一行 `FACT STALE_NODE_SKEW`；
没这行只说明两件差不多，不说明没问题。

## 7. 口径禁令（写判词的人逐条自查）

1. **烟测绿只证取数通道**，不得作为红绿证据；不得把 5 s 的 `NULL_CHILD_REFS=0` 写成「竞态不存在」。
2. **v1 窗 `win-stress-20261122-151940` 在 v3 判据下判 `UNASSERTABLE/4`**，原因是老窗脚本没写形状字段
   （`LOAD_SHAPE=?`、`client_exc=nan`），证据件 `PM-0271-v3-on-v1window-20261122.txt`。**这不是判红、也不是判不红**，
   是「没被判」——不得写成「旧件已红」，也不得写成「旧件不红」。
3. `UNKNOWN_METHOD` / `STALE_NODE` / `RECONNECTS` / `THREADS_DIED` 只记 FACT，不进判定。
   **`STALE_NODE>0` 不许写成红**：树变时节点被摘掉返回 None 是该形状的正常伴随现象，拿它判红就是假红。
4. `LOAD_SHAPE` 不符、`client-stats.txt` 缺 `CLIENT_EXC`、`CALLS=0`、`CLIENT_EXC>0` ⇒ 一律 `UNASSERTABLE/4`。
5. 旧件不红 ⇒ `TEST_NOT_RED/4`，**不许拿新件的绿顶结论**。
6. 新件 `NULL_CHILD_REFS>0` 且 `abort=0` ⇒ `DEFENSE_TRIGGERED/4` + FACT，不算绿。
7. 同一个判词里 `VERDICT=` 只许出现一次、`EXIT=` 只许出现在最后一行。
8. 判词里每个数字都必须能指到 §1/§2 的路径与 sha；指不到的写 `UNASSERTABLE`。
