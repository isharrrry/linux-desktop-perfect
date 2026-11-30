# cl-a 证据目录（仓内索引）

本目录**不放证据原件**：`cl-a` 的原始证据目前在仓外 `deploy-artifacts/pm0281/cl-a-*/`
（相对本仓父目录的部署产物根，按任务约定不写绝对路径）。本文件只做两件事：

1. 说明证据在哪、怎么找；
2. 列出**最小可判定子集**（要拷进本目录时应拷哪些文件），本次**不真拷**。

> 代号约定：客户软件只称 `cl-a`；真实产品名/程序名/可执行文件名不出现在本目录。

## 1. 证据根

| 批次 | 路径（仓外） | 内容 |
|---|---|---|
| perf-17（A-B-B-A 矩阵 + 不回退三项） | `deploy-artifacts/pm0281/cl-a-perf17-20261130/` | `logs/`、`raw/`、`shots/`、`sets/` |
| 总验收-1（界面 11 项） | `deploy-artifacts/pm0281/cl-a-final1-20261130/` | `logs/`、`raw/`、`shots/`、`tools/` |
| perf-16 四臂原始件 | `deploy-artifacts/pm0281/cl-a-perf16-20261130/redispatch-20261130-1340/raw/` | 四臂 raw |
| 报告正文 | `deploy-artifacts/pm0281/cl-a-perf17-20261130.md`、`cl-a-final1-20261130.md` | 读数与披露 |
| 本次文档-2 证据 | `deploy-artifacts/pm0281/cl-a-docs2-20261130.md` | 启动器实跑、脱敏、④ 逐项 |

查找方法：`find <仓外部署产物根> -maxdepth 2 -name 'cl-a-*2026*'`（部署产物根按本机约定放置）。

## 2. 最小可判定子集（文件清单，不真拷）

### 2.1 判据 1：`[0x3c] set=True`（CopyForward）

| 文件（相对 `cl-a-perf17-20261130/`） | 为什么需要 |
|---|---|
| `logs/run-P17S.log` | 第 4666 行是唯一一条 `[mil 153] NOTE [0x3c] CopyForward n=1 … set=True …` 原文 |
| `raw/copyforward-click5-P17B.txt`、`raw/copyforward-burst-P17B.txt` | 计数与轮次上下文 |
| `raw/shas-P17B.txt`、`sets/new/` 的 4 个文件名（`PresentationCore.dll`、`wpfgfx_cor3.so`、`wpfgfx_cor3.dll`、`libwpfwin32.so`） | 锁死件集（sha256 即可先判，不必拷 11 MB 二进制） |

> 注意：2026-11-30 之后部署位已是 plot-1/OLE-1 件集（`PresentationCore.dll a0529f7c`、`wpfgfx 5a38fbbc`、
> `shim c848b15f`），该件集不再打印这条 NOTE。判定旧读数必须先核对 `raw/shas-P17B.txt` 与部署位 sha。

### 2.2 判据 2：`[EXC14]`=0

| 文件 | 为什么需要 |
|---|---|
| `cl-a-perf17-20261130/raw/counters-DIAGEXC.txt` | 诊断轮 31 s 段 `[EXC14]`=0 的计数原文 |
| `cl-a-perf17-20261130/raw/seg-idle-DIAGEXC.log` | 对应 31 s 日志段 |
| `cl-a-perf14-20261130/raw/exc-A1.txt`、`exc-A2.txt` | 旧 WIC 正对照（375/382 次/31 s），证明探针有效 |

### 2.3 判据 3：主线程 CPU 中位 ≤3%

| 文件 | 为什么需要 |
|---|---|
| `cl-a-perf17-20261130/raw/cpu-{A2r,B3,B4,A3r}.txt` | `top -H -b -d 1 -n 33 -p <pid>` 原始采样，取 `TID==PID` 行 |
| `cl-a-perf17-20261130/raw/cpu-P17B.txt` | 同口径补充 |
| `cl-a-final1-20261130/raw/cpu-idle2-summary.txt`、`cpu-idle2-final1.txt` | 总验收轮同口径 |

### 2.4 判据 4：点击首像素中位 ~105 ms

| 文件 | 为什么需要 |
|---|---|
| `cl-a-perf17-20261130/raw/click5-P17B.txt`、`click-tabs-P17B.txt` | 逐次点击读数 |
| `cl-a-perf16-20261130/redispatch-20261130-1340/raw/click-tabs-gp2.txt` | 池化到的 9 个有效读数 |
| `cl-a-perf17-20261130/raw/selbox-{pre,clear,typed}.png`、`selection-P17B.txt` | 文本选择轮（旁证交互未冻结） |

### 2.5 判据 5：splash 网格 0/19,656

| 文件 | 为什么需要 |
|---|---|
| `cl-a-perf17-20261130/raw/splash-whitegrid.txt` | 126 帧逐帧 `nonwhite` 记录 |
| `cl-a-perf17-20261130/shots/splash/s-046.png` | 与 final1 `s-10` 同 sha8 的确定性帧 |
| `cl-a-final1-20261130/shots/splash-main.png`、`raw/shot-manifest.txt` | 判据矩形 (540,208)-(852,271) 与帧清单 |

### 2.6 判据 6：控件树 172

| 文件 | 为什么需要 |
|---|---|
| `cl-a-final1-20261130/logs/a11y-hook-final1.log` | a11y 钩子注册/枚举原文（172 控件） |
| `cl-a-perf17-20261130/raw/a11y-dump-P17B.txt`、`a11y-summary-P17B.txt` | 另一轮的控件树快照与计数 |
| `cl-a-final1-20261130/logs/vdump-final1.log` | 视觉树（SignalDeptFileView / GroupBox 尺寸旁证） |

### 2.7 启动链路与窗口（本次文档-2）

| 文件 | 为什么需要 |
|---|---|
| `cl-a-docs2-20261130.md` | 启动器实跑、`xwininfo` 行、CPU 原始值、脱敏/路径扫描、④ 逐项映射 |
| `cl-a-final1-20261130/raw/dialog-xwininfo.txt` | 对话框 `xwininfo` 原文 |
| `cl-a-final1-20261130/raw/shot-manifest.txt` | 截图 sha8/尺寸清单 |

## 3. 拷入本目录时的规则

1. **只拷判据用得到的最小集**（上表），不整目录拷 `shots/`（数百 MB）。
2. 二进制件（`sets/new/*.dll|so`）优先只拷 `sha256sum` 清单；确需复跑再拷本体。
3. 文件名保持原样（带 `-P17B`/`-final1` 等轮次后缀），便于与报告正文互查。
4. 拷入后本文件增补一节“已入仓清单”，记录 `sha256sum` 与拷入日期；**不改原件的结论与字段**。
5. 原件继续留在 `deploy-artifacts/pm0281/cl-a-*/`，本目录只做镜像索引。
