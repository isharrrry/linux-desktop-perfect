# PM-0109 阶段 4 v6 补充记录 1（补档 2 机器行）

- 日期：2026-11-19 12:29
- 关系：v6（`stage4-acceptance-20261119-v6.md`，sha256 `cae1e6299a439797…`）已由大肥鱼签发；本文件只补一项——`table.md` 缺的档 2 行。**三档结论一字未动**，v6 正文保持签发时的样子。

## 1. 生成器改动（不手改表）

`50-verify/pm0109/qa-stage4-table.sh` 新增覆盖参数：`--pid`、`--launch`、`--geom`、`--shim-sha`、`--shim-bytes`、`--shim-inode`、`--note`。

- 不带这些参数时行为与旧版完全一致（默认仍从当前活动窗口与 `/proc/<live pid>` 取值）。
- 实例已退出、`/proc/<pid>/maps` 不存在时，若没给全 shim 三项，脚本**退出码 3 拒绝猜值**。
- 行 JSON 新增 `meta_override` 字段，逐项记录哪些值来自覆盖。

| 项 | 值 |
|---|---|
| 旧 sha256 | `a72cf48a8c28f50a131aa639ff3dbdb5ab297c169a42a7f232b53ff76c3c47e8` |
| 新 sha256 | `b3d2f5c363613591262ae06958b1b50d49bc48d75550faf26541cf7077b663a5` |
| 备份 | `50-verify/pm0109/qa-stage4-table.sh.bak-20261119-1233`（旧 sha 同版本） |
| 驱动脚本（归档） | `deploy-artifacts/pm0109/oneoff-add-t2-row-20261119.sh` |

## 2. 补挂的档 2 行

```bash
bash 50-verify/pm0109/qa-stage4-table.sh --tier t2 --tag final-t2-778876 \
  --pid 778876 \
  --launch '5113539:[LAUNCH] 2026-11-19_11:09:08 launch-10-7env-atspi1.sh pid=778876' \
  --geom 600x518+144,96 \
  --shim-sha a83bb224ed8d893ea5a13c36 --shim-bytes 820944 --shim-inode 4757443 \
  --verdict /home/links-dev/deploy-artifacts/pm0109-tier2/20261119-111159/qa-judge.json \
  --note 'content_ae=78210 c3_client=124,166 action_xy_fallback=0 driver=own-harness XTEST-inject non-semantic-Invoke'
```

生成行：

```
| t2 | final-t2-778876 | 2026-11-19_12:29:12 | a83bb224ed8d893ea5a13c36 | 820944 | 4757443 | 778876 | 600x518+144,96 | PASS |  verdict_json=/home/links-dev/deploy-artifacts/pm0109-tier2/20261119-111159/qa-judge.json note=content_ae=78210 c3_client=124,166 action_xy_fallback=0 driver=own-harness XTEST-inject non-semantic-Invoke |
```

行 JSON：`deploy-artifacts/pm0109-table/row-20261119-122912.json`，`meta_override` = `pid=778876(live=839070);geom=600x518+144,96;shim=override;launch=explicit;`

### 覆盖值出处（都可复核）

- `pid=778876`、`launch=5113539`、`geom=600x518+144,96`、`shim_sha=a83bb224…`、`bytes=820944`、`inode=4757443` 全部取自档 1 机器行 `final-a1-778876`（同一实例，11:16:19 从 `/proc/778876/maps` 实读）。
- 档 2 run 时间为 11:11:59，早于 11:29 的件重落盘（此后 `shim_inode` 变 `4720540`），所以档 2 对应的 inode 是 `4757443`，与档 1 行一致。
- 补挂只补元数据与判定来源，不改任何采样值：`content_ae=78210`、`c3_client=124,166`、`action_xy_fallback=0` 均直接来自 `qa-judge.json`。

## 3. 表状态

- `table.md` 行数 **38 → 39**，`row-*.json` **11 → 12**。
- 新增行判定 PASS，`verdict_json` 指向档 2 run 的 `qa-judge.json`；与档 1 行同 sha、同实例、同几何。
- t2 行 detail 开头有一个空格（`|  PASS |  verdict_json=`），来自 DETAIL 拼接前缀，纯显示问题，不改表。
