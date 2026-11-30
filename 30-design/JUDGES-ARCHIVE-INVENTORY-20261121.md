判据留档清单（第六批 stage 6，2026-11-21 23:5x）— v4
范围：/home/links-dev/deploy-artifacts 下所有文件名含 judge 的 .py（可执行判据）；判词文档（JUDGE-*.txt/.md）另计，不参与唯一性校验。
生成：`python3 /home/links-dev/deploy-artifacts/pm0190/qa-judges-inventory.py --root /home/links-dev/deploy-artifacts --md`
脚本：`/home/links-dev/deploy-artifacts/pm0190/qa-judges-inventory.py` = 2ac453f46d23131214bf253def96193d9d331fbf56b8eeb57f52e3ae165b2441 / 136 行
校验：`JUDGE_FAMILIES=11 AMBIGUOUS=0 UNIQUE=YES`，脚本退出码 0；脚本自检 2 例 PASS（`unique_ok`、`ambiguous_detected`）。

一、本批点名的四对（现版唯一：每族仅一份非 superseded）
| 件 | 现行（sha256 / 行） | 作废留档（sha256 / 行） | 关系 |
|---|---|---|---|
| PM-0260 | `pm0260/pm0260-getstate-judge.py` = ebf9020ed3aac8df4233cb58cca413c0531c31544e5495870a93785d9d8420b4 / 307 | `.v1-superseded.py` = 9b704cc69a815b2fa01719b04c66a8ec4ec878a4ad12dea2ff6632886542510e / 285 | v1→v2：新增「总线 UnknownMethod 回包」形态，判 INTERFACE_MISSING/1 |
| PM-0263 | `pm0263/pm0263-judge.py` = 13f4cae58990d56ea4d263f0633acbe9dc9e65bfd10b793ee812780433156a11 / 272 | `.v1-superseded.py` = 03d8e90eb91bdc8e2e4b61f0ca46b0642063263f6f17335d80eecb78ae4f6260 / 272 | v1 把累计值当相等判据（PIT-0118），v2 修正 |
| PM-0115（兜底） | `pm0115/pm0115-x10-fallback-judge.py` = d7646a6d8993aa069fae06cb9943f514bf30484384f8514d9597ee7a2b6d8fcf / 372 | `.v1-superseded.py` = 6d27ae1f2254b4f4c27fa77bd53a1faade89114d90af7037766af614645a2044 / 334 | v1→v2：取数只扫 .log/.out/.txt 且跳过 shebang；ITEM5 不再吞行尾字段 |
| PM-0143 | `pm0143/pm0143-ab-judge.py` = 97564b9e7a5f03a27f6f23ea7797252202485c3185e0424e106769c8949292a2 / 354 | `.v1-superseded.py` = d04774860e9ea5dcc22432f47a63329899c037ac22b201707b605152e7c7430e | v1→v2：(action,target) 拆键 + pre_state 门槛；大肥鱼已签冻结 |

注：PM-0115 有**两族**判据，不是 v1/v2 关系，别混称——
`pm0115-judge.py` = 267ff21d… / 413 行（native 抓栈/卡死判据，未被修订过）；
`pm0115-x10-fallback-judge.py` = d7646a6d… / 372 行（:10 兜底演练判据，v1 已作废）。

二、当前判据全表（11 族，每族一份现行）
| 判据族 | 现行文件 | sha256 | 行数 | 作废留档 |
|---|---|---|---|---|
| pm0109-startup-judge | pm0109/pm0109-startup-judge.py | 1c91a8745f38bdd4397135618ed6f794c1d7ca74321438502ad1fbb0cf6653f7 | 483 | 0 |
| pm0115-judge | pm0115/pm0115-judge.py | 267ff21d291f07dfb5357c9a20cd8c494dce7a0cbbc9ec929067e0563d3059f1 | 413 | 0 |
| pm0115-x10-fallback-judge | pm0115/pm0115-x10-fallback-judge.py | d7646a6d8993aa069fae06cb9943f514bf30484384f8514d9597ee7a2b6d8fcf | 372 | 1 |
| pm0138-judge | pm0138/pm0138-judge.py | 6d968f51e213a3b065807643ea2f8f099f5473875a20682d555705cc7e2f7709 | 273 | 0 |
| judge_priv | pm0143-probe/pm0143-b/judge_priv.py | 776608589bed0766bf51e77c774cf680ea3faf692fa7a266435507c4563bc50b | 118 | 0 |
| judge_state | pm0143-probe/pm0143-b/judge_state.py | 2bcffede1755a41d2c192b8d17c872727438259dacd615c0d959ab848f3a96fe | 104 | 0 |
| pm0143-ab-judge | pm0143/pm0143-ab-judge.py | 97564b9e7a5f03a27f6f23ea7797252202485c3185e0424e106769c8949292a2 | 354 | 1 |
| qa-judges-inventory | pm0190/qa-judges-inventory.py | 2ac453f46d23131214bf253def96193d9d331fbf56b8eeb57f52e3ae165b2441 | 136 | 0 |
| judge-priv-fix | pm0252/judge-priv-fix.py | 943555196970a6b368d18b33f4b19916feefb75b70439633cd023764e0f99082 | 148 | 0 |
| pm0260-getstate-judge | pm0260/pm0260-getstate-judge.py | ebf9020ed3aac8df4233cb58cca413c0531c31544e5495870a93785d9d8420b4 | 307 | 1 |
| pm0263-judge | pm0263/pm0263-judge.py | 13f4cae58990d56ea4d263f0633acbe9dc9e65bfd10b793ee812780433156a11 | 272 | 1 |

三、唯一性校验规则（脚本判定，不靠人眼）
1. 判据族 = 目录 + 去掉 `.vN-superseded` / `.superseded` / `-vN` 后的文件名主干。
2. 文件名含 `superseded` 的不计现行，只作留档。
3. 同族现行份数必须 == 1；>1 记 AMBIGUOUS（现版不唯一，必须拍板谁现行），<1 记缺失。
4. 脚本带自检：临时目录造「1 现行 + 1 作废」应判 unique_ok；再塞第二份现行应判 ambiguous_detected；
   两者都要过才 `SELFTEST=PASS`（本版已过）。

四、命名与归档约定
- 现行：`<件>-judge.py`（不带版本号）。
- 作废：`<件>-judge.vN-superseded.py`（N 从 1 起；修正多次依次递增）。
- 判词文档同理：`JUDGE-<件>-<日期>.txt` 为现行，旧版 `<...>.vN-superseded.txt`。
- 判据实现缺陷才升版本；口径变化（大肥鱼签新口径）不重命名，另写判词说明。

五、本批变更（v4 相对 v3 `81edb7f9…`）
- 新增 `pm0260-getstate-judge`（v1 9b704cc6 → v2 ebf9020e），v1 留作废。
- 新增 `pm0115-x10-fallback-judge`（v1 6d27ae1f → v2 d7646a6d），v1 留作废；PM-0115 两族已分开登记。
- 复核 `pm0263-judge`（13f4cae5）、`pm0143-ab-judge`（97564b9e）sha 与 v3 一致，未变。
- 新增校验脚本 `qa-judges-inventory.py`（自身也入表，故 11 族）。作废副本总数：6 份（4 个 v1 + 0263/0143 各 1，见上表）。

六、边界
- 只覆盖文件名含 `judge` 的 .py；`qa-pm0256-states.py`、`qa-pm0258-value.py`、`qa-pm0166-collision*.py` 等采集/验收脚本不在本清单（不叫 judge）。
- 唯一性只保证「一份现行」，不保证「现行是对的」——正确性看各自 selftest 与判词。
- 判词文档（`JUDGE-PM0147-stage1-…`、`JUDGE-PM0260-20261121.txt` 等）不在本表，按第四节约定各自留档。
