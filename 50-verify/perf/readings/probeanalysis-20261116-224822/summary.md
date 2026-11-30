# N1/N2/N3 复算（probe-log）

- 探针：`/home/links-dev/netTest/GitProj/linux-desktop-perfect/50-verify/pm0105/probe-fps-animoff-v5.log`
- schedstat：`/home/links-dev/netTest/GitProj/linux-desktop-perfect/50-verify/pm0105/probe-fps-animoff-v5-schedstat.txt`

| 段 | frames | fps | p50 ms | p95 ms | 窗口 s | 主线程 CPU% | 每帧 ms |
|---|---:|---:|---:|---:|---:|---:|---:|
| A | 34 | 3.3 | 301.55 | 342.78 | 9.647 | 93.02 | 281.89 |
| B | 33 | 3.25 | 307.94 | 356.74 | 9.634 | 92.45 | 284.45 |

**N3**：fps Δ=-0.05，CPU Δ=-0.57 pp，每帧 Δ=2.56 ms ⇒ **无变化（停动画不是帧率瓶颈）**

> 注意：`A_frames=/B_frames=` 的 fps 是探针直测；Commit 段成本 = 每帧 ms × 栈命中率（需另跑 dotnet-stack）。
