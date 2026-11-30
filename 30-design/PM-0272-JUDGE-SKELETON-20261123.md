# PM-0272 收窗判词骨架（质量，2026-11-23 02:05 预置）

- 状态：窗 `soak-20261122-215719` 仍在跑（02:01 旁证见 `PM-0272-SOAK-MIDCHECK-20261123-0201.md`）。本骨架**只在收窗后填数**，现在不给任何结论。
- 判据一字不改：实现 `pm0272-soak-judge-v2.py`=`dee746be…`/274 行，门槛文件 `PM-0272-SOAK8H-CRITERIA-v2-20261122.md`=`5c841573…`/87 行；窗内脚本 `9140f41e…`/384 行、客户端 `fe469f7d…`。
- 阈值变更禁止：收窗后不得改门槛、不得改判据、不得挑段。缺字段只能出 `UNASSERTABLE/4`。

## 0. 冻结常量（判词引用）

| 项 | 值 |
|---|---|
| 量门 | `SOAK_SECONDS ≥ 28800`、`BURSTS ≥ 96`、`TOTAL_CALLS ≥ 4,000,000` |
| 红 | `ABORTS>0` / `ABORT_LOG_LINES>0` / 任一 burst `NULL_CHILD_REFS>0` / `SERVICE_LOST>0` ⇒ `SOAK_RED/1` |
| 恢复核 | `SHIM_SHA=7dce43e4…`、`MANAGED_SHA=cd9b633b…`、`FINAL_GEOM` 含 `600x518`、`FRESH≥1` |
| 无效 | `CLIENT_EXC>0` / 无 burst / 缺关键字段 / 量门不过 / 恢复核不过 ⇒ `UNASSERTABLE/4` |
| 判定串 | `PASS_SOAK_8H/0`、`SOAK_RED/1`、`UNASSERTABLE/4`（`VERDICT=` 只一次，`EXIT=` 末行唯一） |

## 1. 收窗第一屏（先核这 10 个字段，缺一发 4）

`soak-result.txt` 必须含：`SOAK_SECONDS`、`BURSTS`、`ABORTS`、`ABORT_LOG_LINES`、`SHIM_SHA`、`MANAGED_SHA`、`FINAL_GEOM`、`FRESH`；另抄 `RATE_MIN/MEDIAN/MAX` 与 `FACT=`（不设门、缺了不判无效）。

- `FRESH=`、`FINAL_GEOM=`、`FINAL_APP=`、`LOG_ROTATIONS=`
- `X10_RC=`（收窗后只读查询：`DISPLAY=:10 xdpyinfo >/dev/null; echo $?`；窗内不查）
- 与 02:01 旁证对照（**只作趋势，不作实测**）：`N=49`、`ΣCALLS=2,980,645`、`EXT96_USED=5,938,464`、对 400 万余量 `+1,938,464`。
- **外推不等于实测**：判词里的 `TOTAL_CALLS` 只能用 `burst-*/client-stats.txt` 求和 / `soak-result.txt`，不得把 5,938,464 写成实测值。

## 2. 五件与 sha（判词 FACT 段）

| 件 | 收窗期望 | 02:01 现状 |
|---|---|---|
| `soak.log` | 在，含 `SOAK_START`/`SOAK_PRE`/`SOAK_END`/`:10 交回` | 24,602 B / 256 行 / `f7e010cc…`（仍在长） |
| `rotate.log` | 在，`ROTATED` 行数=真轮转数 | 1,188 B / 24 行 / `4fc68eba…` |
| `soak-result.txt` | 在（收窗时写） | ABSENT（正常） |
| `aborts.txt` | **不存在＝ABORTS 0**；出现则先判 `ABORT_CAUSE` | ABSENT |
| `burst-*/client-stats.txt` | 段数与 `BURSTS` 一致 | 49 段 |
| `bursts.log` | **脚本头 `:8` 声明但全脚本无写入点 ⇒ 收窗也不会出现** | ABSENT |

- `bursts.log` 记 `FACT=NO_BURSTS_LOG`：逐段记录用 `soak.log` 的 `BURST_END` 行；judge v2 不读该文件，不影响判词。**收窗时不要等它。**

## 3. 全量重算（0 断言的权威口径）

命令（与 02:01 相同，收到收窗后重跑一次）：

```bash
for g in /home/links-dev/deploy-artifacts/pm0271/soak-logs/*.gz; do
  zcat "$g" | grep -a -c '_dbus_check_is_valid_'        # total
  zcat "$g" | grep -a -c '_dbus_check_is_valid_path'
  zcat "$g" | grep -a -c '_dbus_check_is_valid_utf8'
  zcat "$g" | grep -a -c '_dbus_check_is_valid_value'
done
L=/home/links-dev/app-x10.log
grep -a -c '_dbus_check_is_valid_' "$L"                  # 四种变体分别数
```

- 02:01 结果：4 份归档（本窗 3＋20:06 废窗 1）四变体全 **0**；live `169,481,377 B / 1,529,296 行` 四变体全 **0**；harness `assert_total=0 path=0 utf8=0`。
- 判词写法：`RECOUNT_TOTAL=0 path=0 utf8=0`；与 harness 计数不一致 ⇒ 按判据 §5 限时 10 分钟定位，定位不出 ⇒ `UNASSERTABLE/4`；只有重算发现真 abort ⇒ `SOAK_RED/1`。

## 4. 轮转与 `say` 双写（收窗必写）

- 权威＝`rotate.log` 行数：02:01 为 24 行＝3 `ROTATED`＋21 `SKIP`；三次真轮转：`[22:08:04] n=1`（218,653,141 B → `…220801.gz`）、`[23:28:28] n=2`（211,898,472 B → `…232824.gz`）、`[00:58:24] n=3`（222,539,605 B → `…005820.gz`）。
- `soak.log` 每条 `say` 写两遍（`:111` 的 `| tee -a "$LOG"` 叠加外层 `exec > >(tee -a "$LOG")`）⇒ `ROTATE n=` 计数是真实 2 倍（02:01：48＝24×2）；三条 `rotated=1` 各出现两行（17/18、99/100、189/190）。
- 判词的轮转数用 `rotate.log`；`soak.log` 计数只作对照。`crontab -l` 有效行 0 ⇒ 无第二轮转者。

## 5. 判词生成（收窗后一条命令）

```bash
bash /home/links-dev/deploy-artifacts/qa/qa_soak_closeout.sh
```

- 闸门：`.soak.last-window` 的 `closed=` 非空且 `window=` 等于本窗，否则 `VERDICT=REFUSED_NOT_CLOSED`＋`EXIT=5`（已实测：现在跑两次都是 5，见 02:01 旁证）。
- 产出 `qa/JUDGE-PM0272-soak-20261122-215719.txt`：FACT 段在前，judge v2 **原文**在后，末行唯一 `EXIT=`；脚本退出码＝judge 退出码。
- judge 缺字段/量门不过会自动出 `UNASSERTABLE/4`；**人不补数、不改判据**。

## 6. 若 `ABORTS>0`：停判，不自行裁

- 先看 `aborts.txt` 与 app 日志定 `ABORT_CAUSE`；**harness 侧**（自测/外部 kill，如 20:06 窗）按已定事故口径记「窗作废」，不写 `SOAK_RED`；**产品侧**按 `SOAK_RED/1`。
- v2 没有 `ABORT_CAUSE` 分支，故收窗后**不临时改 v2**：把两类证据交大肥鱼裁，判词按裁定写，原始 judge 输出原样留档。`ABORTS=0`（当前）时本条不触发。

## 7. 收窗后仍须另出的（不在本判词内）

1. `T7` 第三项：`.soak.last-window` 的 `closed=` 值、`token.used` 清理后 sha、窗目录 token 明文整改。
2. 五窗批次判词：`PM-0147` 三轮纯窗 → `PM-0170` 预检＋重跑 → `PM-0149` 取值 → `PM-0117` 双相速率 → `PM-0270` 换件窗；每窗各自 `JUDGE-<ID>-<窗目录>.txt`，字段不全只出 `UNASSERTABLE/4`。
3. stage 3 完成条件复核：浸泡有开始/收窗记录与六项读数、收窗核 `FRESH`/几何/`X10_RC`、四窗各有判词、`PM-0117` 因果建立/未建立与两组速率。

## 8. 验收映射（收窗判词只能落到这三类）

- `PASS_SOAK_8H/0` ⇒ 浸泡项记「已修（带证据）」的前置之一，仍须恢复核与 `X10_RC` 齐。
- `SOAK_RED/1` ⇒ 按 `PM-0271` 处理，不签绿。
- `UNASSERTABLE/4` ⇒ 记「未观测」并写明缺哪个字段/哪条读数；**不许写「应该没问题」**。
