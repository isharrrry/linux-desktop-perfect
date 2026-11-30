# PM-0115 托管栈采集路（同用户、免 root）实测记录（系统与底层，2026-11-21 15:5x）

**结论**：`dotnet-stack` 这条**管理侧**路可用——同用户、免口令、单次约 1.4 s、22 线程；按质量管理契约直接写 `<ts>/stack.txt`＋`<ts>/META.txt`（`TOOL=dotnet-stack`）。
**边界**：它只给托管帧；native 只有 `[Native Frames]` 占位行，**没有地址/符号**，X server / glibc / 内核阻塞看不到 ⇒ native 半仍必须等 sudo gdb。按大肥鱼口径：**托管抓到、native 没抓＝UNASSERTABLE**，健康态栈只作对照、不作证据。

## 1. 工具与 IPC（已观测）

- 工具：`/home/links-dev/.dotnet/tools/dotnet-stack`，版本 `10.0.750501+ad724c4b85…`；**不在 PATH**（`which` 空，必须全路径调用）。
- 同目录另有 `dotnet-symbol`、`dotnet-trace`；`dotnet-dump`/`dotnet-counters` **未安装**（`dotnet tool list -g` 只有前三个）。
- 现役实例：pid `3057803`（15:38:09 起，`/home/links-dev/.local/share/ldp/dotnet/dotnet SourceTree.exe /tmp/stgit`）。
- 诊断 IPC：`/tmp/dotnet-diagnostic-3057803-28333481-socket`（15:38，`srw-------`，同用户）；进程 env 无 `DOTNET_EnableDiagnostics=0`（只有 `DOTNET_ROOT`、`DOTNET_STARTUP_HOOKS`、`DOTNET_ReadyToRun`）。
- `dotnet-stack report` 只有 `-p/--process-id`、`-n/--name` 两个选项，**无 native 抓取选项**（`report --help` 原文）。

## 2. 抓取能力：抓什么 / 不抓什么

| 能抓（托管） | 抓不到（native） |
|---|---|
| 每线程托管帧（`Dispatcher.GetMessage` 等 P/Invoke 调用点） | 该调用点之下的 native 帧（输出只有一行 `[Native Frames]`，无地址/符号） |
| `Monitor.Wait`/`SemaphoreSlim`/`LowLevelLifoSemaphore` 等托管锁等待 | glibc futex / `poll` / `read` 等等待点 |
| 线程数、线程 id、线程池/定时器/FileSystemWatcher 等线程身份 | X server 内部（Xvfb 线程）、`libwpfwin32.so`/milcore native 栈 |
| 抓取时刻（`META.TS`）与同窗 `xdpyinfo` 探针（前后各一次） | `ptrace_scope` 前后值（那是 gdb 路要记的，本路不需要） |

## 3. 健康态对照（只作基线，不作证据）

- 3 次抓取：`rc=0`、`288/297/297` 行、每次 `1.3–1.4 s`；第 2、3 次输出**逐字节相同**（`cmp=0`）⇒ 稳定。
- 22 线程健康基线（`baseline-healthy/stack.txt`）：
  - 主线程 `Dispatcher.GetMessage`（消息循环空等，**正常**，卡死时才有意义）；
  - `SystemEvents` 线程 `GetMessageW`；6 个 `Monitor.Wait`（WPF 工作线程等待）；2 个 `FileSystemWatcher` 阻塞在 `Interop+Sys.Read`（inotify）；`SocketAsyncEngine`；`TimerQueue`；线程池 `LowLevelLifoSemaphore` —— 都是健康形态。
- 用途：卡死窗抓完后用 `pm0115-thread-diff.py` 按线程 id 对比健康栈，只报 **CHANGED/NEW/GONE**，避免把健康等待误读成阻塞点。

## 4. 按质量管理契约落盘（已按 `pm0115-evidence-contract.md` 对齐）

采集脚本 `pm0115-managed-snap.sh` 直接写证据目录两件：

- `<out>/stack.txt`：`dotnet-stack report` **原文**（契约要求的那份）；
- `<out>/META.txt`：`PID=` / `HANG_OBSERVED=` / `TOOL=dotnet-stack` / `CAPTURE_RC=` / `THREADS=`（契约必填五项），另附 `TS/DISPLAY/SOCK/XDPY_BEFORE_RC/XDPY_AFTER_RC/LINES/MS` 作旁证；
- `HANG_OBSERVED=1` 的判定：采集前、采集后各一次 `timeout 6 xdpyinfo`，**两次都 `rc=124`**（与 L0 看门狗同口径）；健康态基线固定 `HANG_OBSERVED=0`，不会被判据当证据。
- 失败时写 `CAPTURE_FAILED_REASON=`（`dotnet-stack_rc_N` / `empty_output`），退出码 2/3/4 与契约一致。
- 自检（127 上实跑）：无参数 → `NOPID_RC=2`；`pid=999999` → `BADPID_RC=2`（`PID_NOT_RUNNING`）；健康实例 → `GOOD_RC=0`、`THREADS=22`、`HANG_OBSERVED=0`。
- 线程对照工具 `pm0115-thread-diff.py`：`--selftest` 变异一条栈顶必须报 `CHANGED`（实跑 `SELFTEST=PASS changed=1 same=21`）；自身对自身 `CHANGED=0 NEW=0 GONE=0`。

## 5. 卡死窗的执行顺序（托管这半）

1. L0 看门狗判出卡死（`timeout 6 xdpyinfo` 连续 2 次 `rc=124`）后，取当时 pid；
2. 立刻跑 `pm0115-managed-snap.sh <pid> /home/links-dev/deploy-artifacts/pm0115/<ts>`（本脚本自带前后探针，`HANG_OBSERVED` 由它判）；
3. 同一时刻（或紧接着）由运维走 sudo gdb 抓 native 全线程栈，落另一份 `<ts>-native/`，记 `PTRACE_SCOPE_BEFORE/AFTER`；
4. 架构按两份原文写 `ANALYSIS.txt`（`BLOCKING_POINT`/`CALL_CHAIN`/`FILE_LINE`/`CONCLUSION`）；
5. 托管与 native 两半分开记：**只有托管、native 缺 ⇒ UNASSERTABLE**（大肥鱼 2026-11-21 口径）；健康态栈只进对照，不进判据。

## 6. 未观测 / 边界（不许当结论）

- **卡死时 IPC 是否仍应答：未观测**。只实测了健康实例；若卡死把 runtime 的诊断服务线程也堵住（例如全局 suspend/GC 卡住），`dotnet-stack` 会超时/失败——现场必须记 `CAPTURE_RC`，失败就写原因，不许拿健康态栈顶替。
- 托管栈里的 `Dispatcher.GetMessage` 是**空等**，不能写进任何结论（大肥鱼已明确）。
- native 帧、X server 线程、`ptrace_scope` 前后值：本路都不产生，归 gdb 那条。
- `dotnet-dump collect` 未安装，未使用；需要全内存 dump 时另说（本批不做）。

## 7. 件与读数（127 固定路径）

| 件 | 路径 | sha256 | 说明 |
|---|---|---|---|
| 采集脚本 | `/home/links-dev/deploy-artifacts/pm0115/pm0115-managed-snap.sh` | `1d747d788fbe4a79b85b762e61059f05de2b2240a793e999ac17a52efaeb671b` | 契约落盘＋前后探针 |
| 线程对照 | `/home/links-dev/deploy-artifacts/pm0115/pm0115-thread-diff.py` | `1a43b464ce12a53e8727cb12411fcb875d36a2003ee248417062c87e452f5902` | `--selftest` 能变红 |
| 健康基线栈 | `/home/links-dev/deploy-artifacts/pm0115/baseline-healthy/stack.txt` | `78ee42411df45280244bfbe41272c0918b1f375e53249283e2249431a2f23a06` | 288 行 / 22 线程 |
| 健康基线 META | `/home/links-dev/deploy-artifacts/pm0115/baseline-healthy/META.txt` | `d0c600cb95d9c4265b9918c62b7333abd8edd2c26995c56896f84aee22fe00df` | `HANG_OBSERVED=0`（只作对照） |
