# PM-0109 阶段 4 验收报告 v6（档 0 / 档 1 / 档 2 结项）
- 版本记录：v6.1（2026-11-19）——在 v6 正文补 §5「枚举器=自有 gdbus，标准 pyatspi/Orca 未验」一句；三档判定与结论未动，补限定属**加重不放宽**（档 2 机器行补挂见 `stage4-acceptance-20261119-v6-addendum1.md`）。

- 日期：2026-11-19（数据窗口 `11:09:08`–`12:25:44`）
- 现场：`:10` 自连 xrdp 会话（显示号 10；功能项算数，延迟/字节数不并入真机口径）
- 验收件：`a83bb224ed8d893ea5a13c367e21ca7bd3adbf12287060a6eff55001528f17b8`（820,944 B；源码 `705078a`；冻件 `deploy-freeze/shim-pm0143-a83bb224ed8d/`）
- 环境变更（必记）：`/home/links-dev/bin/git` 由 `sleep 0.05` 改为 `sleep 0.30` 垫片。这是**垫片，不是修复**；备份 `git.bak-20261119-1130`，回滚 `cp -p /home/links-dev/bin/git.bak-20261119-1130 /home/links-dev/bin/git`。记录见 `deploy-artifacts/DEPLOY-FX-20261118.md:175-191` 与 `deploy-artifacts/LEDGER-whitescreen-shim-20261119.md`。
- 本文件取代 `stage4-acceptance-20261118-v5.1.md`，作为阶段 4 结项报告；v5.1 保留为 11-18 失败轮历史。

## 0. 结论

| 档 | 结论 | 一句话依据 |
|---|---|---|
| 档 0 | **PASS** | B 态三轮一致（排除 V1/V2 两个预登记矩形，其余逐像素 AE=0），三轮功能判据全同 |
| 档 1 | **PASS 7/7** | 8 步所需控件命中 7/7、`missing=[]`，枚举期零注入（`[ATSPI-XTEST]` 3→3） |
| 档 2 | **PASS（三条限定）** | `qa-judge.json`：`target_before=ROW_GREY → after=SELECTED_BLUE`、`content_ae=78210`、`c3=ok`、`action_xy_fallback=0` |
| 阶段 4 | **通过（待大肥鱼签发）** | 三档同一 sha `a83bb224…` |

**口径原文（大肥鱼 2026-11-19 裁定，不得改写）**：

> 档 0 = B 态三轮一致（排除 V1/V2 两个已定位矩形，其余逐像素 AE=0）；A/B 两态与右缘字形抖动均未解决，记 PM-0147，不得对外称「完全一致」。

## 1. 判据与预登记（先登记、后比对）

- 档 0 一致性判据：`deploy-artifacts/pm0109-tier2/criteria-tier0-addendum-20261119.md`（sha256 前 16：`325541f702696931`），写于比对器运行之前。
- 档 2 判据：`deploy-artifacts/pm0109-tier2/criteria-preregistered-20261118.md`（`afedcaa36b83a7c2`）。
- 探针协议（VALID/INVALID、执行层 VALID_EXEC、档 2 四条）：`50-verify/pm0109/pm0143-probe-protocol-20261119.md`（`f2e92f073ad1aa5b`）。
- 档 0「窗口正常 + UI 不卡死」的机器判据（每轮都记）：`map=IsViewable`、几何回读、`alive=1`、`x_rc=0`、四类异常各 0（`unhandled` / `terminating` / `process_died` / `sync_lock`）。

### 1.1 排除区（判定器内写死，禁止事后扩大）

| 编号 | 几何 | 内容 | 本次观测到的差值 | 归属 |
|---|---|---|---|---|
| V1 | `301x16+69+8` | 标题栏菜单行 | 2,447 px（A 态 vs B 态） | PM-0147 第一现场 |
| V2 | `14x12+585+145` | 窗口右缘被裁掉的一个汉字字形 | 108 px（与 A/B **正交**） | PM-0147 第二现场 |

规则：V1/V2 之外 `AE` 必须为 0；出现任何新差异该轮立即作废。判定器 `50-verify/pm0109/qa-d0-consistency.sh`（`13a8ec8f020c8b20`），退出码 0=PASS / 1=排除区外有新差异。

## 2. 件一致性（机器行，来源 `deploy-artifacts/pm0109-table/table.md`）

| 档 | 轮次（tag） | 时间 | PID | `[LAUNCH]` 行 | 几何 | 判定 |
|---|---|---|---|---|---|---|
| d0 | `final-d0-r1-789693` | 11:16:44 | 789693 | 5186109 | 600x518+144,96 | PASS（参考，截图中间态，不计入三轮） |
| d0 | `final-d0-r2-790720` | 11:17:27 | 790720 | 5192896 | 600x518+144,96 | PASS（A 态，存档） |
| d0 | `final-d0-r1b-800282` | 11:29:34 | 800282 | 5225041 | 600x518+144,96 | PASS（**作废**，标题栏未稳定） |
| d0 | `final-d0-r3-801675` | 11:31:20 | 801675 | 5236746 | 600x518+144,96 | PASS（A 态单轮存档，不参与一致性） |
| d0 | `final-d0-r1c-803599` | 11:33:38 | 803599 | 5253414 | 600x518+144,96 | **PASS（B 态 #1）** |
| d0 | `final-d0-r2b-819865` | 12:05:53 | 819865 | 5477039 | 600x518+144,96 | **PASS（B 态 #2）** |
| d0 | `final-d0-r2c-839070` | 12:16:30 | 839070 | 5551219 | 600x518+144,96 | **PASS（B 态 #3）** |
| t1 | `final-a1-778876` | 11:16:19 | 778876 | 5113539 | 600x518+144,96 | PASS 7/7 |

补充两点（件一致性说明，不是问题）：

- 同一 sha 在 11:29 有一次重落盘（`shim_inode` 由 `4757443` 变 `4720540`，`800282` 起）。按 sha 判同一件，字节数 820,944 未变。
- `table.md` 没有档 2 行：生成器取的是**当前活动窗口**的 PID/几何，事后补挂会把 `839070` 误写成档 2 实例。档 2 的件一致性锚在 run 目录 `deploy-artifacts/pm0109-tier2/20261119-111159/qa-judge.json`，与档 1 同为 PID 778876 / `5113539:[LAUNCH] 2026-11-19_11:09:08`。建议下一轮给 `qa-stage4-table.sh` 加 `--pid/--launch` 覆盖参数再补行。

## 3. 档 0：PASS（B 态三轮）

### 3.1 三轮读数

| 轮次 | PID | 菜单行 `%k` | 稳定门（`qa-stable-d0.sh`） | 起点像素 | 功能判据 |
|---|---|---|---|---|---|
| r1c | 803599 | 175（B） | `STABLE=yes`（3 帧两两 AE=0、age≥60s）；运维侧独立复核 4 帧 AE=0、age=201s | `(124,166)=#F5F5F5 ROW_GREY`、`(60,190)=#3399FF SELECTED_BLUE` | 全 0 |
| r2b | 819865 | 175（B） | `STABLE=yes`；对 r1c 基线 `VS_BASELINE_AE=0` | 同上 | 全 0 |
| r2c | 839070 | 175（B） | `STABLE=yes colors=1171 max_frame_ae=0 age_s=308 geom=600x518+144,96 tries=0 frames=3` | 同上 | 全 0 |

三轮的功能判据完全相同（取自机器行 detail）：`map=IsViewable`、`geom=600x518`、`x_rc=0`、`alive=1`、`unhandled=0`、`terminating=0`、`process_died=0`、`sync_lock=0`、`reason=""`。
三点起像素在**每轮现场**复采一次，不是复用旧图。

### 3.2 一致性判定（预登记排除区，判定器实跑）

| 对比 | raw AE | V1 内 | V2 内 | **排除区外** | 判定 |
|---|---|---|---|---|---|
| r1c ↔ r2b | 0 | 0 | 0 | **0** | PASS |
| r1c ↔ r2c | 108 | 0 | 108 | **0** | PASS |
| r2b ↔ r2c | 108 | 0 | 108 | **0** | PASS |
| r3 ↔ r1c（A 存档，不计入） | 2,555 | 2,447 | 108 | 0 | 仅存档 |
| r3 ↔ r2c（A 存档，不计入） | 2,447 | 2,447 | 0 | 0 | 仅存档 |

比对日志：`deploy-artifacts/pm0109-table/consistency-20261119-122537.log`；本节与 §7 的收口动作由一次性驱动脚本完成，脚本归档在 `deploy-artifacts/pm0109/oneoff-tier0-closeout-20261119.sh`。

### 3.3 A 态存档（r3，声明不参与）

A 态与 B 态的差**全部**在 V1（标题栏菜单行 `301x16+69+8`，2,447 px）；r3 与 r2b 总量 2,555 = 2,447（V1）+ 108（V2），不含任何第三处差异。A 态只作为「档 0 功能判据在另一渲染态下同样成立」的存档，**不参与一致性判定**。

### 3.4 作废轮与丢弃轮（如实记录，不参与 PASS 计数）

| 对象 | 时间 / PID | 处理 | 原因（已观测） |
|---|---|---|---|
| r1b | 11:29:34 / 800282 | **作废** | 旧 2 帧门放过；与 r2/r3 差 2,447 全在标题栏 V1 ⇒ 标题栏未稳定态。此事件直接导致门改为 3 帧 AE=0 + age≥60s |
| r1 | 11:16:44 / 789693 | 不计入 | 判定 PASS，但截图落在首帧未完成的中间态 |
| A 态 attempt1 | 12:11:48 / 830134 | **丢弃、未取数** | 同态口径：A 态实例不进入本轮，丢弃记录在运维取数日志 |
| 计划外重启 | 12:00:38 / 812226 | 未取数 | 重跑计划内重启，随后被 12:05:53 实验轮替换 |

## 4. 档 0 附带的环境事实（PM-0131 白屏，与垫片一起记，不得抹掉）

- **默认环境（`sleep 0.05`）下同件 `a83bb224` 的启动读数 2/5**：`11:16:44`（789693，`5186109`）与 `11:17:27`（790720，`5192896`）两轮出画并通过档 0；`11:18:29`（791765，`5199294`）、`11:19:19`（792912，`5200142`）、`11:22:52`（795529，`5200990`）三轮全白、**没有机器行**（门因颜色数过低不出数）。
- **垫片环境（`sleep 0.30`）下**：有取数的 6 次启动（800282 / 801675 / 803599 / 819865 / 830134 / 839070）全部出画，其中 800282 该轮作废、830134 按口径丢弃。**样本仍小，不写「白屏已解决」**；真实缺陷是端口侧把「读已退出子进程输出」的 `InvalidOperationException` 当 999（PM-0131），垫片只改时序。
- 因此本报告所有 PASS 的现场口径是：**`a83bb224` + git 包装 `sleep 0.30` 垫片**。换回 0.05 后成功率需重测，不能把本报告当默认环境结论。

## 5. 档 1：PASS 7/7（只读枚举，零注入）

读数：`deploy-artifacts/pm0109-table/t1-final-a1-778876/report.json`（app=`org.a11y.atspi.SourceTree`，nodes=134，depth_max=3）；判定：`qa-enum-format.py` → `HIT=7/7 missing=[] TIER1_VERDICT=PASS`。

| # | 控件 | role | AT-SPI 路径（节选） |
|---|---|---|---|
| 1 | 项目 tab `stgit` | text | `…/win_3200008/ctl_116` |
| 2 | 左侧 History | text | `…/win_3200008/ctl_35` |
| 3 | 工具栏「提交」 | push button | `…/win_3200008/ctl_79` |
| 4 | 「暂存所有」 | push button | `…/win_3200008/ctl_57` |
| 5 | 已暂存首行 `a.txt_a.txt` | list item | `…/win_3200008/ctl_61` |
| 6 | 「取消所有暂存」 | push button | `…/win_3200008/ctl_52` |
| 7 | 关窗口（7a 窗口实体） | frame | `…/win_3200003` |

- 7b（close 后窗口消失）由 `run481.sh` 的 `CLOSE_TEST` 单独判；标题栏按钮不是 WPF 控件，按裁定不补等价节点（judge 内 NOTE）。
- **零注入证据**：枚举器 `qa-enum-only.py` 在 A 阶段后 `return 0`，跑前跑后 `[ATSPI-XTEST]` 行数 **3 → 3**，整轮不发注入。
- **客户端限定（档 1）**：枚举器是**自有 gdbus**（`qa-enum-only.py`），**标准 pyatspi / Orca 客户端未验**；本档结论只覆盖自有枚举器，不能外推成「任何辅助技术都能枚举」。

## 6. 档 2：PASS（三条限定）

run：`deploy-artifacts/pm0109-tier2/20261119-111159/`，实例 PID 778876（`5113539:[LAUNCH] 2026-11-19_11:09:08`，早于白屏期 11:18–11:22，读数未被白屏污染）。

```
target_before=ROW_GREY  target_after=SELECTED_BLUE
history_before=SELECTED_BLUE  history_after=ROW_GREY   (往返 N1 成立)
content_ae=78210  min_ae=5000  alive=yes
c3=ok  c3_client=124,166  action_xy_fallback=0
verdict=PASS  reasons=ok
```

坐标链（C3，日志第 5151198 行）：
`[ATSPI-XTEST] conn=same bounds_screen=268,262 origin=144,96 client=124,166 warp_screen=268,262 hwnd=0x3200008`
⇒ `screen − origin = client`、注入点 = 客户端坐标 = 计划点；`action_xy_fallback=0` 证明没有走窗口级回退。

**三条限定（产品经理/大肥鱼定，对外口径不许省）**：

1. 驱动客户端 = 自有 harness（gdbus / AT-SPI `DoAction`），不是系统 UIA 客户端；
2. 机制 = XTEST 坐标注入，不是语义 `Invoke`；
3. **非语义 Invoke** ⇒ 对外不得称「UIA 完整可用」。

## 7. 未解决与限制（全部如实）

- **PM-0147 未解决**：V1（标题栏菜单行 2,447 px，A/B 两态）与 V2（右缘字形 108 px）两个抖动现场，**机制均未观测**。可观测事实：V2 在 6 轮中 3 轮有（r2、r3、r2c）、3 轮无（r1b、r1c、r2b），与 A/B 正交；r2c 上 60 秒后复采与采样帧仍 `AE=0`（不是闪烁），采样时指针在窗口内 `(60,190)`、离 V2 很远（不是 hover）。
- 档 0 的结论**只覆盖 B 态**；A 态是单轮存档。不得对外称「完全一致」。
- 白屏成功率样本：0.05 下 2/5、0.30 下 6/6（有取数者）。样本小，不写「白屏已解决」。
- 档 2 为单次、单目标、单会话；`N1` 往返成立，`N2` 噪声底在 run 目录。
- 档 1 第 7 项是窗口实体，7b 依赖 `CLOSE_TEST`。
- 工具瑕疵已修（记录在案）：`qa-stable-d0.sh:40` 原把 `MAXAE` 初始化为 1，导致 PASS 时也打印 `max_frame_ae=1`；旧 sha `c8cbfb37cea61b34`，备份 `qa-stable-d0.sh.bak-20261119-122539`，现 sha `03acbf5ea4251eb9`，修复后在同一实例验证 → `STABLE=yes colors=1171 max_frame_ae=0 age_s=550`。自测行与截图已清理（`table.md` 行数 39→38，`row-20261119-122546.json` 已删）。

## 8. 数据边界

- `:10` 为自连 xrdp 会话（显示号 10）；功能项算数，延迟/字节数不并入真机口径。
- 每轮读数只归属当轮实例。已终止/替换：789693、790720、791765、792912、795529、798416、800282、801675、803599、812226、819865、830134；当前 `:10` = 839070。私有根 777016（`/tmp/stgit-pm0143`）全程未碰 `:10`。
- 截图一律 `import -window root` 后按客户区 `600x518+X+Y` 裁剪；几何每轮当场回读。
- 读数产物全部落 `/home/links-dev/deploy-artifacts/`，无 `/tmp` 交付物。

## 9. 工具、sha 与复跑

| 工具 | 路径 | sha256（前 16） |
|---|---|---|
| `qa-stable-d0.sh`（修复后） | `50-verify/pm0109/` | `03acbf5ea4251eb9` |
| `qa-d0-consistency.sh` | `50-verify/pm0109/` | `13a8ec8f020c8b20` |
| `qa-enum-only.py` | `50-verify/pm0109/` | `eaef4bbe6f811a84` |
| `qa-tier2-final-judge.sh` | `50-verify/pm0109/` | `e746c43e42b9c4be` |
| `qa-stage4-table.sh` | `50-verify/pm0109/` | `a72cf48a8c28f50a` |
| `qa-pointstate.py` | `deploy-artifacts/pm0109/` | `f802b1b3bbab1f74` |
| `qa-tier2-verify.py` | `deploy-artifacts/pm0109/` | `7a0a87552a199dbd` |
| 档 0 判据附件 | `deploy-artifacts/pm0109-tier2/` | `325541f702696931` |
| 档 2 判据预登记 | `deploy-artifacts/pm0109-tier2/` | `afedcaa36b83a7c2` |
| 探针协议 | `50-verify/pm0109/` | `f2e92f073ad1aa5b` |

复跑：

```bash
export DISPLAY=:10 XAUTHORITY=/home/links-dev/.Xauthority
# 档 0 一轮（B 态基准）
bash 50-verify/pm0109/qa-stable-d0.sh --tag final-d0-<tag> \
  --baseline /home/links-dev/deploy-artifacts/pm0109-table/final-d0-r1c-803599.win.png
# 一致性（预登记排除区）
bash 50-verify/pm0109/qa-d0-consistency.sh <a.png> <b.png>
# 档 1
python3 50-verify/pm0109/qa-enum-format.py /home/links-dev/deploy-artifacts/pm0109-table/t1-final-a1-778876/report.json
```

## 10. 签发

- 档 0 / 档 1 / 档 2 数据与判定：质量（本文件）。
- 边界与对外口径：产品经理。
- 阶段 4 结论：**待大肥鱼签发**。
