判据留档清单（第八批备料，2026-11-22 11:5x）— v5
范围：/home/links-dev/deploy-artifacts 下所有文件名含 judge 的 .py（可执行判据）；判词文档（JUDGE-*.txt/.md）另计，不参与唯一性校验。
生成：`python3 /home/links-dev/deploy-artifacts/pm0190/qa-judges-inventory.py --root /home/links-dev/deploy-artifacts --md`
脚本：`/home/links-dev/deploy-artifacts/pm0190/qa-judges-inventory.py` = 2ac453f46d23131214bf253def96193d9d331fbf56b8eeb57f52e3ae165b2441 / 136 行
校验：`JUDGE_FAMILIES=13 AMBIGUOUS=0 UNIQUE=YES`，脚本退出码 0；自检 2 例 PASS（unique_ok / ambiguous_detected）。

## 当前判据（每族一份现行）

| 判据族 | 现行文件 | sha256 | 行数 | 作废留档 |
|---|---|---|---|---|
| pm0109-startup-judge | pm0109/pm0109-startup-judge.py | 1c91a8745f38bdd4397135618ed6f794c1d7ca74321438502ad1fbb0cf6653f7 | 483 | 0 |
| pm0115-judge | pm0115/pm0115-judge.py | 267ff21d291f07dfb5357c9a20cd8c494dce7a0cbbc9ec929067e0563d3059f1 | 413 | 0 |
| pm0115-x10-fallback-judge | pm0115/pm0115-x10-fallback-judge.py | d7646a6d8993aa069fae06cb9943f514bf30484384f8514d9597ee7a2b6d8fcf | 372 | 1 |
| pm0138-judge | pm0138/pm0138-judge.py | 6d968f51e213a3b065807643ea2f8f099f5473875a20682d555705cc7e2f7709 | 273 | 0 |
| judge_priv | pm0143-probe/pm0143-b/judge_priv.py | 776608589bed0766bf51e77c774cf680ea3faf692fa7a266435507c4563bc50b | 118 | 0 |
| judge_state | pm0143-probe/pm0143-b/judge_state.py | 2bcffede1755a41d2c192b8d17c872727438259dacd615c0d959ab848f3a96fe | 104 | 0 |
| pm0143-ab-judge | pm0143/pm0143-ab-judge.py | 97564b9e7a5f03a27f6f23ea7797252202485c3185e0424e106769c8949292a2 | 354 | 1 |
| pm0147-twowin-judge | pm0147/pm0147-twowin-judge.py | 89bf5c3601aea357394e3090b7531869eb983a3537c9a738907f80d419ad967d | 290 | 0 |
| qa-judges-inventory | pm0190/qa-judges-inventory.py | 2ac453f46d23131214bf253def96193d9d331fbf56b8eeb57f52e3ae165b2441 | 136 | 0 |
| judge-priv-fix | pm0252/judge-priv-fix.py | 943555196970a6b368d18b33f4b19916feefb75b70439633cd023764e0f99082 | 148 | 0 |
| pm0260-getstate-judge | pm0260/pm0260-getstate-judge.py | 98918d64f33f8fd6e79ffbfc69d742dac676ac6212199504b76d3ca880722d90 | 374 | 2 |
| pm0263-judge | pm0263/pm0263-judge.py | 13f4cae58990d56ea4d263f0633acbe9dc9e65bfd10b793ee812780433156a11 | 272 | 1 |
| pm0266-resident-judge | pm0266/pm0266-resident-judge.py | 70ba8227be1ab36e35de2e13979e1bf4ef78d1eb9b11d61d76d6eb11840a8470 | 357 | 1 |

## 本批变更（v5 相对 v4 `4c6c0f45…`）

- `pm0260-getstate-judge`：v3 `98918d64…` 转正（第七批 stage 1 大肥鱼签）；v1 `9b704cc6…`、v2 `ebf9020e…` 均留 `.vN-superseded.py`（作废留档 2 份）。
- 新增 `pm0266-resident-judge`：v2 `70ba8227…`（357 行，补条件③ cache/GetState 同节点一致性门）；v1 `4b31b9b6…` 留 `.v1-superseded.py`。
- 新增 `pm0147-twowin-judge`：`89bf5c36…` / 290 行（两窗同带/不同带判据），未修订过。
- 判据族 11 → 13，`AMBIGUOUS=0` 仍成立。

## 命名与归档约定

- 现行：`<件>-judge.py`（不带版本号）。
- 作废：`<件>-judge.vN-superseded.py`（N 从 1 起递增）。
- 判词文档：`JUDGE-<件>-<日期>.txt` 为现行，旧版 `<...>.vN-superseded.txt`。
- 只有判据实现缺陷才升版；口径变化另写判词说明，不改判据名。

## 边界

- 只覆盖文件名含 `judge` 的 .py；采集/验收脚本（`qa-pm0256-states.py`、`pm0266-pyatspi-states.py` 等）不入表。
- 唯一性只保证「一份现行」，不保证「现行是对的」——正确性看各自 `--selftest` 与判词。
