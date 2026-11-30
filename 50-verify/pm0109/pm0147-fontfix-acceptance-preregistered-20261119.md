# PM-0147 字体修复验收判据预登记（质量，2026-11-19，修复件上机前）

对象：方案 A（`FontSet.FromDirectory` 对 `.ttc` 枚举全部 face，兜底同样枚举）的验收。
目的：既验「菜单字体修对」，也按大肥鱼口径判断 **PM-0147 能否以「以修代查」闭环**。
本文件写在修复件上 `:10` **之前**，数据出来后不许改判据。

## 0. 修复前基线（已观测）

- 实例 979679（`:10`，`[LAUNCH]` 9447501 / 18:51:01，`600x518+144,96`）菜单行 `301x16+69+8`：`%k=194`、`menu.png` sha `febfaee78a0bc619`。
- 私有根 MIL trace（系统与底层，同一套 FX）：`请求字族=Chilanka（来源：SPI：命中 lfMessageFont.lfFaceName = Noto Sans CJK SC → 集合内兜底面） 实际面=Chilanka 候选文件=299` ⇒ **`:10` 上尚未取 MIL 行**，别把私有根读数写成 `:10` 的。
- **采样口径坑（19:10 实测，必须先定死）**：同一实例前后两次菜单行截图（`reverify-1856/menu.png` 与 `fontfix-pre/menu.png`）**PNG sha 不同**（`febfaee7…` vs `df44b64f…`）但 `compare -metric AE` = **0**、`%k` 都 194 —— 差异来自 PNG 元数据（`convert` 写入时间），不是像素。⇒ **菜单行一致性一律用像素 AE 判，禁止用 PNG sha 当指纹**；要留 sha 必须先 `-strip`。

## 1. 前置（缺一即 INVALID，不记 PASS/FAIL）

- P1 换件走「临时文件 + `mv`」，重启过；磁盘件 sha == 清单值，且 `/proc/<pid>/maps` 里该件 inode **与磁盘一致**（不一致 = 还在跑旧件）。
- P2 现场 `:10`、实例几何回读 `600x518+144,96`。
- P3 冷启动带 `WPF_LINUX_MIL_TRACE=1`（`WPF_LINUX_MIL_LOG=<path>` 落文件），且 MIL 主行确实出现 —— 出现不了就是门没生效，INVALID。
- P4 修复件 sha、helper、app dll 由系统与底层提供并记入本文件附表（取数前补）。

## 2. 判据（A–F，全部要，缺一条不判 PASS）

| 编号 | 判据 | 判法 |
|---|---|---|
| A | **实际面修对** | MIL 主行出现 `实际面=Noto Sans CJK SC`（若实际面名带样式后缀，按面名比对即可）；同时记 `候选文件=` 实测值 |
| B | **菜单行不再两态** | **≥3 次冷启动**，每次取菜单行 `301x16+69+8`；采样条件固定：指针移出窗口（如 `1500,900`）、窗口为活动窗口、同一视图、点完 History 后等 ≥1.5s 再截；两两用 **`compare -metric AE`**（像素）比较，必须为 0。若仍出现两簇（菜单行 `AE>1000`）⇒ B 失败。**禁止用 PNG sha 判一致**（见 §0 采样口径坑） |
| C | **History 不回归** | `qa-pm0138-rows.sh win-history.png 213 440 516 190` → ≥2 个 text band 且最后 band 底边 < 518（实际基线是 3 band / 底 505） |
| D | **标准客户端不回归** | `pyatspi_probe.py --bus unix:path=/run/user/1000/at-spi/bus --find 文件状态 --extents 文件状态 --pid <pid>` → `pass=1`（用带守卫的新版，sha `fdaca6bb…`） |
| E | **进程健康** | 自 `[LAUNCH]` 起 `Unhandled`、`Exception` 计数为 0 |
| F | **启动耗时** | 取「launch → 首帧可用」量级（系统与底层给数，我按日志/截图复核量级），并注明是 TTC 全 face 枚举的代价 |

- 说明：**不预设菜单行 `%k` 应该等于多少**——修复后字体变了，`%k` 必然与修复前的 194/175 不同；拿旧值当基准是错的。B 用的是「多次冷启动之间是否一致」，不是「是否等于某个旧数」。

## 3. PM-0147 关账规则（数据前写死）

- **B 通过（≥3 次冷启动菜单行两两 AE=0）⇒ PM-0147 以「以修代查」闭环**。报告只写「字体根因（TTC 只取 face 0）修复后，启动间菜单行差异消失」，**不写「A/B 机制已定位」**。
- **B 失败（仍两簇）⇒ A/B 现象仍在**，回到 `pm0147-d1-preregistered-20261119.md` 跑 D1/D2，不许用修复结果替代 D1/D2。
- A 失败（实际面仍不是 Noto Sans CJK SC）⇒ 修复无效，B 不用跑，直接记 FAIL 并把 MIL 原文贴出。

## 4. 记录

- 每实例一子目录：`deploy-artifacts/pm0147/fontfix-<时间戳>/`，含 `root.png`、`win.png`、`menu.png`、`mil.log`、`probe.out`、`verdict.json`。
- 采样脚本与命令写 `cmd.txt`，保证可复跑。

## 附表：修复件信息（取数前补）

| 项 | 值 |
|---|---|
| 修复件 sha | 待系统与底层给出 |
| 修复件字节 | 待补 |
| 回滚件 sha | 现役 `3a5a4a72…`（825,120 B） |
| 系统与底层给的启动耗时增量 | 待补 |
