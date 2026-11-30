# frame-cost 读数 stack

- pid=386103 display=:303 window=4194310 时长=3.0s
- 主线程 CPU = 96.61%；全进程线程合计 = 121.98%
- fps(capture) = 0.0；主线程每帧 CPU = None ms
- 进程 syscr/s = 26.2；syscw/s = 126.9；ctxt/s = 83.6
- 栈采样 2 次，`CommitChannel|RenderMessageHandler|GetMessage` 命中 2（rate=1.0），Commit 段每帧估算 = None ms

| tid | comm | cpu% | syscr/s | wchan |
|---|---|---:|---:|---|
| 386103 | dotnet | 96.61 | 8.7 | 0 |
| 386107 | .NET EventPipe | 25.05 | 0.0 | do_poll.constprop.0 |
| 386135 | .NET Finalizer | 0.13 | 0.0 | futex_wait_queue |
| 386197 | .NET System Eve | 0.05 | 8.7 | do_poll.constprop.0 |
| 386133 | dotnet | 0.04 | 7.4 | do_poll.constprop.0 |
| 386126 | .NET TP Worker | 0.03 | 0.0 | futex_wait_queue |
| 386111 | .NET Tiered Com | 0.02 | 0.0 | futex_wait_queue |
| 386123 | .NET TP Gate | 0.02 | 0.0 | futex_wait_queue |

> 离屏测量，不是 :10 RDP 验收
> fps = 窗口可见变化率（截屏差分），不是 DUCE commit 次数
> main_cpu_ms_per_frame = 主线程 CPU% × 1000 / fps；含事件循环+渲染，不是 Commit 单独耗时
> per-frame Commit 成本 = 上式 × 渲染路径栈命中率（见 stack 字段），属估算
