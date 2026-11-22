# PM-0115 真卡死取证方案（X 全线程栈 + 卡点判定）

- 卡号：PM-0115（真卡死兜底）；关联 PM-0168 拉回、PM-0117 空闲写速率
- 状态：**方案 + 只读探测 + 私有根判据自测已交**；正式抓栈执行器是 11-21 冻结件，未跑（阻塞在 sudo 卡）。
- 档位（大肥鱼 11-22 口径）：**已出方案＋私有根正负实测、真机未观测**。前半句＝本方案＋冻结执行器 `14fcbef8…`＋私有 `:5x` 自测 4/4（含红例）；后半句＝真机 `:10` 抓栈从未发生（阻塞在 sudo 卡）。
- 新脚本 `cd9cfb16…` 只作只读探测/私有根自测，**不得当判据**；正式判据仍是 `267ff21d…`，正式抓栈仍是 `14fcbef8…`。
- 本次新增件：`pm0115-x-hang-capture.sh` = `cd9cfb16…` / 612 行 / `bash -n` rc=0（**只做只读 `detect` 与私有根 `selftest`，不是正式抓栈执行器**）
- 自测：`PM-0115-SELFTEST-RESULT-20261122-r2.txt` = `806c3d26…`、`PM-0115-SELFTEST-SUMMARY-20261122-r2.txt` = `951ea246…`
- 现场只读核对：`detect-10-now/summary.txt`：`XDPYINFO_RC=0`、`X10_RC=0`、`STATE=S`、`WCHAN=ep_poll`、单线程

## 0. 与既有冻结件的对齐（先读，别另造一套）

| 角色 | 件 | sha | 规矩 |
|---|---|---|---|
| 正式抓栈执行器 | `pm0115-capture.sh` / 225 行 | `14fcbef8…` | 大肥鱼 11-21 冻结，`META` 字段不再改；它自己置 `ptrace_scope=0` → `gdb -p` → 恢复 1 |
| 正式判据 | `pm0115-judge.py` | `267ff21d…` | 只对 `HANG_OBSERVED=1` 的同窗一对判定 |
| 判读规程 | `PM-0115-ANALYSIS-RUBRIC-20261121.md` v1.3 | `b364900b…` | 先服务器后客户端、三条件、`ANALYSIS.txt` 模板 |
| 无 root 旁证（不进判据） | `wchan-sample3-155404/` | — | `Xvfb 1 线程 S ep_poll`；只能到 syscall/等待态，不能到调用链 |
| 兜底 | `deploy-scripts/x10-recover.sh` / 88 行 | `26c0d661…` | 只杀 `Xorg`；现役 `:10` 是 `Xvfb` ⇒ 原样不适用（PM-0168 另出） |

冻结件接口（照用，不改）：

```bash
read -rs PW                      # 人在终端输入，密码不进 argv/日志/历史
printf '%s\n' "$PW" | bash /home/links-dev/deploy-artifacts/pm0115/pm0115-capture.sh \
  --evidence /home/links-dev/deploy-artifacts/pm0115/<ts>-native \
  --xvfb-pid "$(pgrep -f 'Xvfb :10 ' | head -1)" \
  --app-pid  "$(pgrep -f SourceTree | head -1)"
```

它写 `META.txt`（`HANG_OBSERVED=1`、`TOOL=gdb`、`CAPTURE_RC`、`THREADS`、`PTRACE_SCOPE_BEFORE/AFTER`、`HANG_TS`、失败原因）＋ `stack.txt`（`thread apply all bt full`）＋ `app/`；恢复后 `PTRACE_SCOPE_AFTER≠1` 直接 `VERDICT=FAIL exit=1`。

## 1. 环境（实测 2026-11-22 21:53 +0800）

- 127 `linksdev-VirtualBox`，VirtualBox 虚拟机；Ubuntu 22.04.5 LTS，内核 `6.8.0-138-generic`，7 核。
- `:10` 是 **`Xvfb`**：pid 3386190，`Xvfb :10 -screen 0 1600x1000x24 -dpi 96 -ac`，单线程。
- 另有 `Xorg vt1`（gdm，pid 1371413）**与 `:10` 无关，不许当目标抓/杀**。
- `gdb` `/usr/bin/gdb`、`gcc` 在位；`/usr/lib/debug` 不存在（无 dbg 符号）。
- `ptrace_scope=1`；`sudo -n true` → `需要密码`；无 secret 卡。⇒ 抓栈仍阻塞在「sudo 卡」，见 `PM-0115-SUDO-BLOCKED-20261122.txt`。
- 健康长这样：`xdpyinfo rc=0`、`STATE=S`、`WCHAN=ep_poll`、1 线程。**健康态不得写进 `BLOCKING_POINT`**（规程 §1、大肥鱼 11-21 口径）。

## 2. 权限（缺哪项就抓不到哪一段）

| 动作 | 需要什么 | 依据 |
|---|---|---|
| 改 `kernel.yama.ptrace_scope` | root | 冻结件 `sudo -n sysctl -w …=0`；授权用途① |
| `gdb -p <Xvfb>` | root（或同 uid + Yama 放行） | X 属 root；root 有 `CAP_SYS_PTRACE`，`scope=1` 理论上也可抓 |
| `/proc/<pid>/task/*/stack`、`syscall` | **root** | 实测本用户连 `/proc/self/stack` 都 EPERM |
| `ss -xnp` / `/proc/<pid>/fd` 看对端 | root 才看全 | fd→pid 映射靠它 |
| 密码 | **只进 sudo，不进脚本/argv/日志** | 冻结件从 stdin 第一行读；手工路径先 `sudo -v` |
| 装抓栈工具（可选） | root | 授权用途③；本方案默认不装 |

**技术更正**：`scope=1` 只拦「无 `CAP_SYS_PTRACE`」的进程，`sudo gdb` 不受拦；冻结件仍按流程置 0 → 抓 → 恢复 1（`META` 记前后值），这是「双保险」不是必需，不改冻结件。

## 3. 触发与顺序

1. 定性：`timeout 5 xdpyinfo -display :10` 返回 124（不应答）且 pid 存活；`STATE=T/t` 一律不是死锁（被暂停）。
2. **先取证、后拉回**：本方案只读/抓栈，不重启 X；拉回交 PM-0168。取证期间桌面冻结属预期。
3. 卡死若落在验收窗内：该窗作废（`WINDOW_ACTIVE=` 记进 summary），窗口文件一律不动，取证输出只进 `pm0115/`。
4. `:10` 一次只跑一条线。

## 4. 真卡死命令序列（用户要求：置 0 → `gdb -p` 全线程 → 恢复 1）

```bash
# 0) 定性 + 记录服务器 pid（不应答；不是 T 态；不是 vt1 的 Xorg）
timeout 5 xdpyinfo -display :10; echo "xdpyinfo_rc=$?"        # 124=超时不应答
pid=$(pgrep -f 'Xvfb :10 ' | head -1); echo "pid=$pid"
kill -0 "$pid" && echo alive
awk '{print "state="$3}' "/proc/$pid/stat"                    # T/t = 暂停，不是死锁
cat "/proc/$pid/wchan"                                        # 空闲期应为 ep_poll
app=$(pgrep -f SourceTree | head -1); echo "app=$app"         # 客户端半边，缺了判 UNASSERTABLE

# 1) 抓前记录现值（写进证据 META，不覆盖）
cat /proc/sys/kernel/yama/ptrace_scope                         # BEFORE

# 2) 给 sudo 凭据：人先输密码（脚本/命令里不出现）
sudo -v

# 3) 置 0（抓栈窗口期；桌面已卡死，短窗口）
sudo sysctl -w kernel.yama.ptrace_scope=0
cat /proc/sys/kernel/yama/ptrace_scope                         # 必须为 0，否则停手

# 4) 抓 X 全线程栈（bt full 才有 write 的 fd 实参；bt 拿不到）
sudo gdb -q -batch -ex 'set pagination off' -ex 'set confirm off' \
     -ex 'info threads' -ex 'thread apply all bt full' \
     -p "$pid" > stack-X.txt 2>&1
sudo sh -c 'for t in /proc/'"$pid"'/task/*; do cat "$t/stack"; done' > kernel-X.txt
sudo ss -xnp > ss-X.txt
sudo ls -l "/proc/$pid/fd" > fd-X.txt
sudo dmesg | tail -n 200 > dmesg-tail.txt

# 5) 客户端半边（同窗，HANG_TS 配对；托管半边另用 dotnet-stack，见规程 §3）
sudo gdb -q -batch -ex 'set pagination off' -ex 'thread apply all bt full' \
     -p "$app" > stack-app.txt 2>&1

# 6) 恢复 1 并回读；防 gdb 异常退出把 X 留在暂停
sudo sysctl -w kernel.yama.ptrace_scope=1
cat /proc/sys/kernel/yama/ptrace_scope                         # AFTER 必须为 1
sudo kill -CONT "$pid" 2>/dev/null || true
```

一次跑完（冻结件，自动记 BEFORE/AFTER、自动恢复）：

```bash
printf '%s\n' "$PW" | bash /home/links-dev/deploy-artifacts/pm0115/pm0115-capture.sh \
  --evidence /home/links-dev/deploy-artifacts/pm0115/<ts>-native \
  --xvfb-pid "$pid" --app-pid "$app"
```

只读探测（随时可跑，不改任何东西）：

```bash
bash /home/links-dev/deploy-artifacts/pm0115/pm0115-x-hang-capture.sh detect --display :10
```

## 5. 怎样判断「栈里确实有卡点」

按判读规程 v1.3 四步（不改口径）：

1. **先服务器、后客户端**：Xvfb 主线程停在 `select/poll/epoll_wait/WaitForSomething` ⇒ 服务器空闲，**不在卡点**，转客户端；停在 `write/writev/send` ⇒ 服务器写某 client 写不动，那个 fd 就是「不读的 client」，转 2。
2. **fd → pid**：用 `bt full` 拿到 `write` 的 fd 实参 + `ss -xnp`/`/proc/<pid>/fd` 的 `socket:[inode]` 对 inode；对不上记「fd 未观测」，不猜。
3. **客户端侧认阻塞**：`_XReply/XSync/XNextEvent` = 等一个服务器发不出的回复；`read/recv` 且服务器正写同一 socket = 双方对传、窗口满；`pthread_mutex_lock/futex` = 客户端内部锁，必须另抓持锁线程链。
4. **定论三条件**（全满足才可写 `CONCLUSION`）：① 服务器侧有阻塞帧而非 idle；② 同窗客户端有对应帧且 fd 对得上，或客户端「持锁↔等锁」闭环；③ 两侧栈同属 `HANG_OBSERVED=1` 的同一 `<ts>`（PAIR_TS 差 >120 s 判 `UNASSERTABLE`）。

产物按规程 §6 写 `ANALYSIS.txt`（`EVIDENCE_STATUS`、`PAIR_TS`、`BLOCKING_POINT`、两侧 `CALL_CHAIN_*`、`FILE_LINE`、`CONCLUSION`、`FALLBACK`）；`EVIDENCE_STATUS=UNOBSERVED` 时只许 `LIMIT_FALLBACK`，不许具名 `BLOCKING_POINT`、不许写 `FIX`。

本脚本 selftest 已验证四种形态能被分辨（私有 `:5x`，不碰 `:10`）：真两锁死锁 → `USERSPACE_LOCK_STUCK`（`LOCK_WAITERS=3`、`TOP_STABLE=1`）；`SIGSTOP` 的 X → `PROCESS_STOPPED_NOT_STUCK`；空闲 `epoll_wait` → `X_IDLE_MAIN_LOOP`；attach 被拒 → `UNASSERTABLE`+`ATTACH_DENIED`。**这是初判自测，不替代 `267ff21d…` 的正式判据。**

## 6. 最坏情况与回退

- `gdb` attach 会暂停 X 全部线程：attach 期间整桌面冻结；`timeout` 硬界 + 收尾 `kill -CONT`。
- `gdb` 异常退出可能把 X 留在 T 态 ⇒ `kill -CONT`；无效则按 PM-0168 重启 Xvfb（桌面会话丢失）。
- X 被 `gdb` 弄崩：已坏状态上附加有风险；崩了就重启 launcher 恢复，取证优先于保会话。
- `scope=0` 窗口 = 同 uid 可互 ptrace（安全降级）：只在中止不了时短暂使用；恢复失败按冻结件 `VERDICT=FAIL exit=1`，手工 `sudo sysctl -w kernel.yama.ptrace_scope=1`。
- 不做：不抓 core（`gcore` 禁，X core 可达数 GB）；不改 X 参数；不重启 X；不动窗口内文件；不碰 vt1 的 `Xorg`。
- 已知缺口：`x10-recover.sh` 只杀 `Xorg`，现役是 `Xvfb` ⇒ 兜底不能照抄，走 PM-0168。

## 7. 未观测（缺什么写什么）

- 真卡死窗口未出现：`STUCK=0`（看门狗 v1 13 次 + v3.1 现役 `PROBES=2896/TIMEOUT=1/STUCK=0`）⇒ 阻塞点、归边、可修性、复发概率全未观测。
- **sudo 卡**：无 secret，`sudo -n` 需密码 ⇒ root 全线程栈至今未抓；这是当前唯一硬阻塞。
- `Xvfb`/`wpfgfx`/`libwpfwin32.so` 有无符号未跑 `file/nm/readelf` ⇒ `FILE_LINE` 现在给不出。
- 托管半边（`<ts>-managed/`）与 native 半边的配对尚未发生过。
- 本脚本 `selftest` 覆盖的是判据形态，不等于真实 X/app 现场。

## 8. 与其它卡的关系

- **PM-0117**：抓到 `X_BLOCKED_ON_WRITE` + `Send-Q>0` 的 socket 才能把「368–480 次/秒是否致卡」从嫌疑推到队列；否则仍记未观测。
- **PM-0168**：本方案产物里的 `state=T` vs `state=S` 决定拉回时是 `kill -CONT` 还是重启 Xvfb。
- **PM-0147/PM-0270 窗口**：真卡死即作废该窗；取证目录独立，不改窗内文件。
