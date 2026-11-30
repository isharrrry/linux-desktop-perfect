# 轮次 2026-11-30T1415（Gitee 已发布状态基线）

## 结论

**「tag 有了不等于发布就绪」：打完 `v10.0.11-preview1` 后总分只涨 0.1（72.1 → 72.2），因为外壳层能吃到的分只有 `bus_factor` 一项，而 `release_ready` 仍判 0 —— 根目录没有版本声明、CHANGELOG 没有版本串、tag 树内也没有 `Directory.Build.props`。**

同一轮里还出现三处**回落**（构建登记 −20、再改率 −18、闸门覆盖 −1.84），把外壳层涨幅吃掉大半。汇总：

| 项 | 值 |
|---|---|
| 总分 | **72.2**（上轮 72.1，+0.1） |
| 三层 | 完成度 **89.6** / 质量 **50.0** / 外壳 **66.7** |
| 层满分 | 完成度 30、质量 **16**（5 项中 3 项 N/A，分母只有 16）、外壳 30；总分母 76.0 |
| 有效权重 | 76.0（>70，R8 不触发） |
| 触发规则 | R4（版本三处不一致）；R3/R6 未触发；R4 在发布三处一致后清空（见 §提分清单实证） |
| 100 分制关键值 | 完成度 90.0 / 闸门 96.9 / 构建登记 80.0 / 再改 0.0 / 回归 100.0 / 发布 0.0 / 文档 100.0 / 贡献 100.0 / 活跃 100.0 / 总线 100.0 |

### 两轮并列（评估期间 HEAD 被并行提交推进）

| 轮次 | 时刻（UTC） | HEAD | 总分 | 完成度 / 质量 / 外壳 | 说明 |
|---|---|---|---:|---|---|
| 第 1 轮 | 2026-11-30T1415 | `d74708c` | **72.2** | 89.6 / 50.0 / 66.7 | 任务书指定的「Gitee 已发布状态」；本轮汇报与对比表以它为口径 |
| 第 2 轮 | 2026-11-30T1421 | `3b694d2` | **72.2** | 89.6 / 50.0 / 66.7 | 评估期间并行提交 `3b694d2 refactor(layout): 发行与许可目录归入编号规划` 落地（把此前 172 个未跟踪文件入库 + `licenses/` 迁到 `00-admin/licenses/`），重跑后分数完全一致 |

评估收尾时，两个并行改代码的子代理仍未提交（`40-build/deploy-manifest.yaml`、`40-build/wic-dwrite/src/wic_proxy.c`、`50-verify/perf/fps.mjs` 三处 `M`），用当前工作区做快照重跑（产物在仓外 `/tmp/ldp-snap`，不入库）同为 **72.2**（89.6 / 50.0 / 66.7），即它们的改动目前不动读数。

两轮 `scores.json` 逐字段相同；`metrics.json` 差异只有并行提交带来的 1 条提交计数（`commits`/`tracked_commits`/`touch_commits` 各 +1）与 `gated_line_ratio` 0.9691→0.9692 的四舍五入漂移。**结论：这轮分数对「工作区是否入库」不敏感，可直接作为已发布状态基线使用。**

## 与基线对比（2026-11-12T1047 `c7a930c` → 2026-11-30T1415 `d74708c`）

### 加权指标（13 项，合计权重 76；3 个 N/A 项不计入分母）

| 指标 | 权重 | 基线 | 新值 | 变化 | 满分/权重 | 缺口原因（公式出处） |
|---|---:|---:|---:|---|---|---|
| `weighted_completion` 完成度 | 12 | 90.0 | 90.0 | 0 | 12 | 54 团全部 DoD 0.9，已是结构性上限：`dod_of()` 只有 0.3/0.5/0.7/0.9 四档，无 1.0 分支（`software_assessment_kit.py:903-910`） |
| `gated_line_ratio` 闸门覆盖 | 10 | 98.75 | 96.91 | −1.84 | 10 | 新代码（appliers/50-verify 工具）不在 `coverage.sh` 包前缀下；分子分母按「项目目录全部代码行 / 单元 loc 之和」算（`:663-678`） |
| `build_registry_ratio` 构建登记 | 8 | 100.0 | 80.0 | **−20.0** | 8 | `gates.yml` 登记 64 条，仓内现有 80 个 csproj（新增 16 个未登记）；`ci_ref/len(projs)`（`:656-661`） |
| `defect_density` 缺陷密度 | 10 | N/A | N/A | 0 | 10（N/A，未计入 76） | 分母 `gm["src_lines"]` 为 0（仓根无 `src/lib/app/...` 等 `src_roots` 目录）（`:927`） |
| `fix_closure_rate` 修复闭环 | 10 | N/A | N/A | 0 | 10（N/A，未计入 76） | `fix_closure=0.0` 是假值，落到 `extra` 的 None；历史 100 个产品修复里 0 个同提交带 `tests/` 段文件（`:928`、`:604-608`） |
| `reopen_proxy` 再改率 | 8 | 18.0 (0.36) | 0.0 (0.517) | **−18.0** | 8 | `reopen_l2_cross = cross/147`；`norm_reverse(0.517, 0.20, 0.40)` 在 ≥0.40 直接归零（`:893-900`、`:497-514`） |
| `regression_proxy` 回归率 | 8 | 100.0 (0.0) | 100.0 (0.0) | 0 | 8 | 100 个产品修复的相邻模块 30 天内再修 = 0（`:481-494`） |
| `test_strength` 测试强度 | 4 | N/A | N/A | 0 | 4（N/A，未计入 76） | 需仓根 `tests/` 与 `src_roots` 同时非空（`:988-993`） |
| `release_ready` 发布就绪 | 10 | 0.0 | 0.0 | 0 | 10 | 四条件与 0 个满足：`version=None`（根无 `Directory.Build.props`）、`changelog_aligned=False`（CHANGELOG 无版本串）、`tag_version_aligned=False`（tag 树内无 props）；tags 已有 1 个（`:680-695`） |
| `doc_completeness` 文档完备 | 6 | 100.0 | 100.0 | 0 | 6 | 6/6 命中（README/LICENSE/CONTRIBUTING/ISSUE_TEMPLATE/CHANGELOG/.gitignore） |
| `contribution_path` 贡献路径 | 4 | 100.0 | 100.0 | 0 | 4 | `CONTRIBUTING*` + `.github/ISSUE_TEMPLATE/*` 各 0.5（`:696-697`） |
| `silence_days` 维护活跃 | 5 | 100.0 | 100.0 | 0 | 5 | 静默 0 天（最后提交与今日同日） |
| `bus_factor` 总线因子 | 5 | 33.3 | 100.0 | **+66.7** | 5 | `min(1, len(recent_authors)/3)`，90 天内作者名 1 → 18（`:936`）。**口径短板**：只数作者名不看份额，`author_merged.top_share` 仍为 96.28% |

### 方法论指标（8 项，不直接加权）

| 指标 | 基线 | 新值 | 变化 | 说明 |
|---|---:|---:|---|---|
| 严重度分布 | 3:3 / 2:129 / 1:7 | 3:3 / 2:185 / 1:9 | 高危不变 | 加权关闭 274 → 388 |
| 净质量变化（全历史 / 30 天） | 111.0 / 111.0 | 51.6 / 44.6 | −59.4 / −66.4 | 正值仍为净改善，幅度收窄（新增修复多为 S2） |
| 缺陷双曲线 | 2026-10 gap 0 / 2026-11 gap 0 | 同 | 0 | 修复追平引入 |
| 泊松显著性 | λ=10.172，k=35，p≈0 | λ=17.24，k=35，p=0.0001 | λ 上升 | 样本累积后仍是「单点不构成劣化」 |
| 逃逸率 / DRE | 0.0 / 1.0 | 0.0051 / 0.9949 | 首次出现逃逸 | 无 Issue 跟踪器，仅方向参考 |
| 覆盖率（cobertura） | 0 文件 / None | 0 文件 / None | 0 | 本仓不产 cobertura，`gated_line_ratio` 不是行覆盖率 |
| RTM 三向覆盖 | 1.0 | 1.0 | 0 | 54/54 团「有用例且有文档」 |
| 地震带（热点） | 3 个扇入 0 的散件团 | 同类 8 条（`40-build·system-drawing-common（散件）` 等） | — | `fan_in/churn` 恒为 0，参考价值有限 |

### 仓库级变化（不入分，解释归因用）

| 项 | 基线 | 新值 | 备注 |
|---|---:|---:|---|
| 提交数（`--all`） | 1750 | 1990 | HEAD 可达 1924，另 66 条在 `backup-before-daterewrite` 等 4 条旁支 |
| 分支数 | 2 | 8 | 旁支均非 HEAD 祖先 |
| tag | 0 | 1（`v10.0.11-preview1` @ `6e60e11`） | 距 HEAD 2 个提交（`d74708c`、`3e47599` 在 tag 之后） |
| 功能团 / 源码行 | 54 / 240,997 | 54 / 244,778 | 团配置未变（`calibration/groups.json`，sha256 `fd1bc9c2…`） |
| 产品修复 / 全部修复 | 59 / 139 | 100 / 197 | `fix_by_how`：prefix 196 / subject 1 / issue-ref 0 |
| `guard_ratio`（源码+测试同提交占比） | 0.0064 | 0.0047 | 427 个触碰提交里仅 2 个带测试 |
| 单元 loc / 项目数 | 255,417 / 64 | 268,286 / 80 | 8 个新 appliers + 5 个 50-verify 工具 |

## 归因（四项，按影响排序）

1. **`bus_factor` 33.3 → 100（+1.67 层内分，约 +2.2 总分）**：90 天内出现 18 个作者名（含 `Claude Code`/`sys-bot`/`运维` 等代理身份）。kit 只按作者名计数，不看份额；`author_merged.top_share` 仍是 96.28%，真实维护者集中度没有变化。**这是口径红利，不是协作改善。**
2. **`reopen_proxy` 18.0 → 0（−1.44 层内分，约 −1.9 总分）**：`reopen_l2_cross` 0.36 → 0.517，越过 0.40 归零点。已复核**不是旁支污染**：把 `cross` 的 `git log` 范围从 `--all` 换成 `HEAD`，复算值同为 0.4935（事件集 154/147 与 kit 略有差异），说明旁支提交不参与该计数。
3. **`build_registry_ratio` 100 → 80（−1.6 层内分，约 −2.1 总分）**：新增 16 个 csproj 未写进 `gates.yml` 的登记清单（清单里 64 条 = 旧口径全量）。
4. **`gated_line_ratio` 98.75 → 96.91（约 −0.25 层内分，−0.33 总分）**：新增 appliers / 50-verify 工具代码不在 23 条包前缀下；`40-build/system-drawing-common`（44,723 行）仍通过 `system*` 前缀计入，是该项的主体。

## 提分清单（按「预计提分 / 成本」排序）

**批次合计上限：72.2 → 87.5（+15.3）。** 前两项已用一次性克隆实证（`/tmp/ldp-dryrun`，同样 54 团配置、同样 `run-eval.sh`），不是估算：

| # | 操作 | 影响的指标 | 当前值→目标值 | 预计提分 | 成本 | 证据 / 验证命令 |
|---:|---|---|---|---:|---|---|
| 1 | **发布三处一致（批内 4 步，缺一不得分）**：① 仓根新建 `Directory.Build.props` 声明 `<Version>10.0.11-preview2</Version>`；② `CHANGELOG.md` 加 `## 10.0.11-preview2` 段（内含该版本串）并删掉「本仓尚未发布版本（tag=0、无版本声明）」这句陈旧断言；③ 提交后**新建** tag `v10.0.11-preview2`（**不要移动已发布的 `v10.0.11-preview1`**）；④ push tag | `release_ready` + 清 R4 | 0.0 → 1.0 | **+13.2** | 0.5d（含 gates 与一次 `dotnet build` 回归） | 实证：`SCORE=85.4 completion=89.6 quality=50.0 shell=100.0`，`triggers: []`。复跑 `bash .sak/run-eval.sh <repo> <out>` 后 `python3 -c "import json;print(json.load(open('<out>/scores.json'))['linux-desktop-perfect']['scores100']['release_ready'])"` 应为 `100.0` |
| 2 | `gates.yml` 末尾按同一 glob 补 **16 条**新 csproj 登记（`40-build/appliers/*` 15 条 + `50-verify/runtime/ops-hook` 1 条） | `build_registry_ratio`（完成度层） | 0.80 → 1.00 | **+2.1**（完成度 89.6→95.0） | 10 min | 实证：叠加第 1 项后 `SCORE=87.5 completion=95.0`。核对命令见下「复核 2」 |
| 3 | `gates.sh` 加一条**登记完整性断言**：`git ls-files '*.csproj'` 去 upstream 后的条数 == `gates.yml` 登记条数，不等则 FAIL | `build_registry_ratio`（保分） | 维持 1.00 | 0（**锁住 +2.1**，防止并行改动再掉） | 30 min | `bash 50-verify/gates.sh` 输出 `PASS registry`；删一条登记应 FAIL（变异验证） |
| 4 | Gitee Release 与 tag 对齐：Release notes 写明版本串、附 `ldp-windowsdesktop-framework_10.0.11-preview2_amd64.deb`，并把 `40-build/dist/make-deb.sh` 的 `LDP_VERSION` 从 `10.0.11-preview1` 同步到 `10.0.11-preview2` | 无直接加权项（kit 不读 Release） | — | 0（满足 SAK §8.1「tag 存在 ≠ 发布正确」的三处一致 + 包可获取口径） | 40 min | `git show v10.0.11-preview2:Directory.Build.props \| grep Version`、`grep -n '^## 10.0.11-preview2' CHANGELOG.md`、`grep -n LDP_VERSION= 40-build/dist/make-deb.sh` 三处同串 |
| 5 | **（建议不做，待裁决）** 扩 `50-verify/coverage.sh` 的 `PKGS` 前缀到 appliers / 50-verify 工具目录 | `gated_line_ratio` | 0.9691 → 1.00 | ≤**+0.4** | 20 min | 收益公式：`10×0.0309/76 = +0.41`。**冲突点**：`coverage.sh` 头部与脚本内 `case ... *upstream*` 明确声明「只登记被 gates.sh/units 校验的包，未校验目录不得塞入」，扩前缀即分数工程 |
| 6 | 两个并行子代理的改动落地前**先补登记**：新增的 csproj 同步进 `gates.yml`、新增团同步进 `50-verify/units`（每团 3 条断言） | `build_registry_ratio` / `weighted_completion` | 维持 1.00 / 0.9 | 0（**防 −1.05/每个 0.1 比例**） | 15 min | 每掉 0.1 比例 = `8×0.1/76` = −1.05 分。核对用「复核 2」同一条命令，两个数字应始终相等 |
| 7 | 发布后**重跑本轮评估**并把 dry-run 结论替换为真实读数（`release_ready=1.0`、`triggers=[]`） | 全部 | 72.2 → 87.5 | 0（读数确认，非新操作） | 5 min | `bash .sak/run-eval.sh <repo> 50-verify/audit/$(date -u +%Y-%m-%dT%H%M)`，对照 `SCORE=` 行 |

### 已排除 / 拒做（带量化理由，避免下一轮重复试错）

| 想法 | 预期效果 | 实测/公式依据 | 结论 |
|---|---|---|---|
| 补齐 `gated_line_ratio` 到 1.0 | +0.4 | 见第 5 行 | **不做**：与 `coverage.sh` 自述口径冲突，属分数工程 |
| 补仓根 `src/` + `tests/` 让 `defect_density`/`test_strength`/`fix_closure_rate` 生效 | **推算 −11 分以上** | 分母 76→100，分子最多 +9.5（`defect_density` 需 19.7 万行才到 n=0.95；`test_strength` 因 `tests=162/19.7 万行` 只能拿 ~0.02；`fix_closure` 历史为 0）；推算 `(66.491+9.5+0.08)/100 = 76.1` < 87.5 | **禁止**：把 N/A 变实值会扩大分母 |
| 清理旁支（`backup-before-daterewrite` 等）压低 `reopen_proxy` | 0 | 同一脚本把 `cross` 的 `git log` 范围从 `--all` 换到 `HEAD`，复算 `reopen_l2_cross` 仍为 0.4935（与 kit 0.517 差异来自事件集 154 vs 147） | **无效**：该指标由主干历史决定，只能靠改历史，属造假 |
| 把 tag/Release 造出来就能拿 `release_ready` | 0 | 本轮就是反例：tag 已有 1 个，`release_ready` 仍 0（`version=None`、`changelog_aligned=False`、`tag_version_aligned=False`） | **已证伪** |
| 用 `verdict`/阈值/读数改写提分 | — | SAK R1/R2/R4/R5/R6 与 `scores.json` 全部由脚本计算，人工写 PASS 不进分母 | **禁止** |

### 复核 2 条命令（提分后自证，可直接粘贴）

```bash
# 复核 1：发布三处一致
git show v10.0.11-preview2:Directory.Build.props | grep -o '<Version>[^<]*'
grep -n '10.0.11-preview2' CHANGELOG.md | head -3
# 期望：两处同串；且 `git tag -l` 里 preview2 是最新数字序 tag
# 复核 2：构建登记完整
python3 -c "import glob,os;a=[p for p in glob.glob('**/*.csproj',recursive=True) if 'upstream' not in p.split(os.sep) and not set(p.split(os.sep))&{'bin','obj','dist','build','target'}];t=open('.github/workflows/gates.yml',encoding='utf-8').read();print(len(a), sum(1 for p in a if p in t or os.path.basename(p) in t))"
# 期望：两个数字相等（80 80）
```

## 口径说明与披露

1. **本轮是「Gitee 已发布状态」基线**：第 1 轮 HEAD `d74708c`（`b15s4au-fontbridge`，等于 `origin/main`），当时工作区有 **172 个未跟踪文件**（30-design 判读记录等），无已跟踪文件改动；第 2 轮 HEAD `3b694d2` 已把那些文件全部入库，两轮分数一致（见上「两轮并列」）。未跟踪状态不影响任何指标读数：`groups.json` 的文件 glob 不覆盖它们，80 个 csproj 两轮都全部已入库。
2. **评估口径未变**：`run-eval.sh` 固定 `--exclude-dir upstream`、`--single linux-desktop-perfect`、54 团校准配置（`calibration/groups.json`，sha256 `fd1bc9c2c13dc33edbd6bb4a4454eae5652c5e6388ee6976c5b38c0d2dd0a24e`），本轮产物内的 `groups.json` 是该文件的原样副本（便于复现）。
3. **`bus_factor` 100 是计数口径红利**：18 个作者名里包含 `Claude Code`/`sys-bot`/`script-bot`/`运维` 等代理身份，`author_merged.top_share` 96.28% 说明真实集中度没变。不要把它读成「协作健康度改善」。
4. **`gated_line_ratio` 不是行覆盖率**：`coverage.sh` 自述为「被 gates.sh 与 units 校验的包范围」，且主体（44,723 行）来自 `system*` 前缀命中的 `40-build/system-drawing-common` 目录，属目录级登记。
5. **历史轮次 `2026-11-12T1047/SUMMARY.md` 的「R8 有效权重 66<70」与本轮 `scores.json` 口径不一致**：kit 的 `effective_weight` 两轮都是 76.0，R8 从未在 `score()` 里作为触发规则实现（只计算 `effective_weight`）。本轮不沿用该表述。
6. **R4 的清零条件已实证**：四项同批完成后 `triggers` 变空数组；单独补 `CHANGELOG` 或单独打 tag 都不会改变 `release_ready`（`release = 1.0 if (version and tags and changelog_ok and tag_version_ok) else 0.0`）。
7. 工具与版本：SAK v1.2，`software_assessment_kit.py` 与 `run-eval.sh` 均未改动、未传任何额外参数；本轮无工具报错。

## 复跑命令

```bash
bash <工作区根>/.sak/run-eval.sh <repo> 50-verify/audit/$(date -u +%Y-%m-%dT%H%M)
```

本轮 stdout 原文：

```text
[kit] software=1 groups=54 -> 50-verify/audit/2026-11-30T1415/INDEX.md
SCORE=72.2 completion=89.6 quality=50.0 shell=66.7
```

dry-run 克隆（仅验证提分项，不代表仓状态）：

```text
/tmp/ldp-dryrun（+根 props +CHANGELOG 段 +tag v10.0.11-preview2）
[kit] software=1 groups=54 -> /tmp/ldp-dryrun-out/INDEX.md
SCORE=85.4 completion=89.6 quality=50.0 shell=100.0

/tmp/ldp-dryrun（再补 16 条 csproj 登记）
[kit] software=1 groups=54 -> /tmp/ldp-dryrun-out2/INDEX.md
SCORE=87.5 completion=95.0 quality=50.0 shell=100.0
```
