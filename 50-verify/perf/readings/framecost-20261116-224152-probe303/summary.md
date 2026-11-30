# frame-cost 读数 probe303

- pid=385396 display=:303 window=4194310 时长=5.0s
- 主线程 CPU = 96.25%；全进程线程合计 = 126.06%
- fps(DAMAGE) = 0.0；主线程每帧 CPU = None ms
- 进程 syscr/s = 15.4；syscw/s = 407.3；ctxt/s = 86.7

| tid | comm | cpu% | syscr/s | wchan |
|---|---|---:|---:|---|
| 385396 | dotnet | 96.25 | 9.6 | 0 |
| 385400 | .NET EventPipe | 29.45 | 0.0 | do_poll.constprop.0 |
| 385420 | .NET Finalizer | 0.17 | 0.0 | futex_wait_queue |
| 385417 | .NET TP Worker | 0.05 | 0.0 | futex_wait_queue |
| 385404 | .NET Tiered Com | 0.03 | 0.0 | futex_wait_queue |
| 385419 | dotnet | 0.03 | 2.4 | do_poll.constprop.0 |
| 385478 | .NET System Eve | 0.03 | 1.8 | do_poll.constprop.0 |
| 385405 | Console logger | 0.02 | 0.0 | futex_wait_queue |

> 离屏测量，不是 :10 RDP 验收
> fps = X11 DAMAGE 事件数/秒（窗口重绘帧）；无 DAMAGE 时为 null
> main_cpu_ms_per_frame = 主线程 CPU% × 1000 / fps；含渲染+事件循环，不是 Commit 单独耗时
