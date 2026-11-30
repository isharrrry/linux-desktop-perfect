# PM-0139 正式基线：质量侧独立核验判据（预登记，11-19）

本文件在**正式基线原始行产生之前**写定，判据不得在看到数据后修改；任何修改须大肥鱼签并写进台账。

## 0. 目的与边界

- 目的：对 PM-0139 正式基线做**独立核**（不采信平台/脚本自述，包括大肥鱼转述），只以原始行为准。
- 不在 `:10` 上跑任何东西；只解析已落盘日志与 `header.md`。
- 本核验**不评价**性能数值本身是否达标（S1 基线归 PM-0139 主线），只核数据完整性与分桶口径是否成立。

## 1. 输入契约（缺一项即记 `FORMAT_MISMATCH`，不出 PASS）

1. 原始日志含 `[PRESENT]` 与 `[S1_SPLIT]` 行，二者均带 `ts_us=<微秒>`，且同一帧两条 `ts_us` 必须相等。
2. `header.md` 写激励脉冲起止时间（`STIM` 行，两个 ≥10 位的微秒值），**必须与 `ts_us` 同一时钟**（epoch 或 CLOCK_MONOTONIC 均可，但两边必须一致）；时钟不一致时分桶记 `UNOBSERVED`。
3. `[S1_SPLIT]` 携带 `content_state`，取值只能是 `full` 或 `dirty`（平台 11-19 已声明不存在 `clean`）。
4. 门控关（`WPF_LINUX_S1_SPLIT` 未设）时 `[S1_SPLIT]` 计数必须为 0——需要一份对照原始日志或可复跑的关闸跑段。

## 2. 判据（PASS 条件 = C1 ∧ C2 ∧ C4；C3/C5 只报不判）

| 编号 | 判据 | 定义 | 失败处理 |
|---|---|---|---|
| C1 | 一帧一条 | 每个 `[PRESENT]` 按文件顺序恰好配对一条 `[S1_SPLIT]`；`missing_s1=0` 且 `orphan_s1=0` | FAIL |
| C2 | `ts_us` 逐帧相等 | 所有配对 `ts_us` 相等，`mismatch=0` | FAIL |
| C3 | `duplicate_ts` | 统计 `ts_us` 重复值个数/涉及帧数/占比；**只统计不判失败**（微秒分辨率理论碰撞） | 仅报告 |
| C4 | `content_state` 取值 | 只允许 `full`、`dirty`；出现其他值即 `bad_content_state` 非空 | FAIL |
| C5 | 激励/静止分桶 | 帧按 `header.md` 激励窗口分入 `stim`（窗口内）/`quiet`（窗口外，含激励间隙）/`unbucketed`（无窗口或缺 ts）；分桶后各指标给 n/min/p50/p95/max/mean | 仅报告；窗口或时钟缺失时报 `UNOBSERVED` |

补充规则：
- 配对按**文件行序**做，不按 `ts_us` 值配对（重复 ts 下按值配会错位）。
- 配对允许中间夹其他日志行（同文件多线程输出），但不允许跨过下一条 `[PRESENT]`——即找不到就记 missing，不往后借。
- 激励帧与静止帧**不得混在同一个 p95 里**：报告必须分桶给数；未分桶的帧单列。

## 3. 工具

`/home/links-dev/deploy-artifacts/pm0109/qa-pm0139-independent.py`
- 用法：`python3 qa-pm0139-independent.py --log <raw.log> --header <header.md> --out <dir>`
- 退出码：`0=PASS`、`2=FAIL`、`3=输入缺失`
- 输出：`summary.txt`（人读）、`verdict.json`（机读，含 C1–C5 计数与分桶）

## 4. 工具自身的红绿测（已跑，见 §5）

- 绿：3 对配对、0 重复、`full|dirty`、2 个激励窗口 → `VERDICT=PASS`、`exit=0`。
- 红：注入「孤儿 1 + 缺 2 + ts 不匹配 1 + 重复 ts 1 值 2 帧 + `clean` 2 帧」 → `VERDICT=FAIL`、`exit=2`，五项计数与注入一致。

## 5. 红绿测原始输出（11-19，128 位摘要）

```
== GREEN ==  present=3 s1=3 paired=3 missing=0 orphan=0 mismatch=0 dup_values=0
   content_state={'full':4,'dirty':2} bad={} stim=3 quiet=0 unbucketed=0  VERDICT=PASS exit=0
== RED ==    present=5 s1=4 paired=3 missing_s1=2 orphan_s1=1 mismatch=1
   dup_values=1 dup_frames=2 rate=0.4  content_state={'full':4,'dirty':3,'clean':2} bad={'clean':2}
   stim=2 quiet=3 unbucketed=0  VERDICT=FAIL exit=2
```

## 6. 待办

- 平台 `[S1_SPLIT]` 件出到 `:10` 后，由脚本开发程序员跑三轮基线，把原始日志 + `header.md` 路径给我。
- 我在**同一份原始行**上按 §2 判，不另跑、不改口径；判完公开 `summary.txt` + `verdict.json` 路径与 sha。
- 关闸对照（§1 第 4 条）需要一份 `WPF_LINUX_S1_SPLIT` 未设时的原始日志，由平台私有根或运维起实例时留。

## 7. 追补（11-19 20:2x，仍在正式数据之前）

大肥鱼 11-19 签的「代表性口径」四条与 `env_hash` 单一要求，落到本核验器上：

1. **`env_hash` 必须单一**：一次基线三轮里出现多个 `env_hash`（或同一 `env_hash` 下几何不一致）⇒ 记 `ENV_MIX`，**拒绝跨环境混比**，不判 PASS/FAIL。几何变化（如启动前两帧最大化 1600×973）单列，不混入同一批统计。
2. **warmup 剔除**：每份日志按 `[PRESENT]` 顺序剔除头 2 帧，并在报告里报 `warmup_dropped=N`；被剔帧不参与配对统计与分桶统计。
3. **代表性门（只限适用范围，5% 门不动）**：
   - 批内若**存在帧长 ≥ 5.0 ms** ⇒ `representative=yes`，可判 PASS/FAIL；
   - 若全部 < 5.0 ms ⇒ `representative=no`，记 **`INSUFFICIENT`**，**不判 PASS 也不判 FAIL**；
   - 小帧（< 5.0 ms）不参与 p95/百分比，单独一桶报 `small_n/small_ratio`。
4. **`duplicate_ts` 口径**：统计**全部 `[PRESENT]`**（含未配对帧），与配对结果无关；只报不判失败。

退出码（机读）：

| 码 | 含义 |
|---|---|
| 0 | PASS（C1∧C2∧C4 且 env 单一且代表性 yes） |
| 2 | FAIL（C1/C2/C4 任一破） |
| 3 | 输入缺失 |
| 4 | `ENV_MIX`（跨环境拒判） |
| 5 | `INSUFFICIENT`（不具代表性，不判 PASS/FAIL） |

## 8. 四例红绿测（11-19 20:2x，裁过工具后重跑）

```
GREEN  env=1df68605 n=3 s1=47.0..51.9ms small=0 representative=yes → PASS exit=0
RED    missing_s1=2 orphan_s1=1 mismatch=1 dup_values=1(2帧) bad={'clean':1} → FAIL exit=2
ENVMIX env=1df68605 + 9a1c0b33（几何 600x518 / 391x290）                 → ENV_MIX exit=4
SMALL  env=86575bd8 n=3 s1=1.11..4.13ms small=3/3 representative=no     → INSUFFICIENT exit=5
```

## 9. 下一轮统计口径（大肥鱼 11-19 定，本文件先于下一批数据写定）

**方差按动作拆桶，不按混合池判。** 悬停是局部重绘、滚动是整屏重绘，两种负载不同，混在一起的 p95 没有参照意义。

1. **输入契约**：`stim-pulses.log` 每个脉冲必须带 `start_mono_us` / `end_mono_us`（与帧 `ts_us` 同源 CLOCK_MONOTONIC）与 `action=hover|scroll`；缺 `action` 的脉冲归 `unknown` 桶并单列（该桶不参与判定，报告里注明）。
2. **归桶**：帧按「落在哪个单脉冲窗口」归入该脉冲的 action 桶；脉冲间隙与窗口外帧归 `quiet` 单列；`quiet` 不参与 20% 门（本批实测 quiet=0）。
3. **20% 极差门按桶判**：桶内 `range_pct=(max−min)/p50×100 > 20%` ⇒ 该桶 `RANGE_STOP`（只报区间）；全桶 ≤20% 才判 PASS。
4. **混合池只作参考**：`pooled_ref` 照给但不参与判定。
5. 保留 §2/§7 全部判据（配对、`ts_us` 相等、`content_state`、`env_hash` 单一、warmup 2 帧、代表性、小帧单桶）。
6. `view=unknown` 按 A 方案接受（本批不重跑）；下一轮补 `WPF_LINUX_S1_VIEW` 后 `env_hash` 会变，**新旧两批不混比**。

工具：`/home/links-dev/deploy-artifacts/pm0109/qa-pm0139-bucket-stats.py`（sha `105a54b4…`），用法
`python3 qa-pm0139-bucket-stats.py --log <round.log> --pulses <stim-pulses.log> --out <dir>`
退出码：`0=PASS`、`4=RANGE_STOP`、`5=INSUFFICIENT`、`3=输入缺失`。

红绿测（11-19，合成夹具）：

```
GREEN  hover 45/46（range 2.22%）+ scroll 44/45（2.27%）、quiet=0            → PASS exit=0
RED    hover 45/46（2.22%）+ scroll 30/60（100%）、quiet=1                  → RANGE_STOP exit=4
       pooled_ref range 65.22% 仅参考、不参与判定
```

**本批 `base-20261119-202358/` 不重跑**：旧脉冲无 `action` 标签，按原结论 `range_stop` 只报区间；§9 只对下一批生效。


