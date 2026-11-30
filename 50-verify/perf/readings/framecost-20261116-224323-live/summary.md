# frame-cost 读数 live

- pid=386103 display=:303 window=4194310 时长=5.0s
- 主线程 CPU = 95.48%；全进程线程合计 = 95.83%
- fps(capture) = 0.0；主线程每帧 CPU = None ms
- 进程 syscr/s = 29.6；syscw/s = 136.6；ctxt/s = 84.2

| tid | comm | cpu% | syscr/s | wchan |
|---|---|---:|---:|---|
| 386103 | dotnet | 95.48 | 8.8 | 0 |
| 386126 | .NET TP Worker | 0.08 | 0.0 | futex_wait_queue |
| 386135 | .NET Finalizer | 0.07 | 0.0 | futex_wait_queue |
| 386133 | dotnet | 0.05 | 13.4 | do_poll.constprop.0 |
| 386111 | .NET Tiered Com | 0.04 | 0.0 | futex_wait_queue |
| 386197 | .NET System Eve | 0.04 | 7.4 | do_poll.constprop.0 |
| 386115 | Console logger | 0.03 | 0.0 | futex_wait_queue |
| 386211 | .NET TP Worker | 0.02 | 0.0 | futex_wait_queue |

> 离屏测量，不是 :10 RDP 验收
> fps = 窗口可见变化率（截屏差分），不是 DUCE commit 次数
> main_cpu_ms_per_frame = 主线程 CPU% × 1000 / fps；含事件循环+渲染，不是 Commit 单独耗时
> per-frame Commit 成本 = 上式 × 渲染路径栈命中率（见 stack 字段），属估算
