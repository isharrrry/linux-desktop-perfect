# frame-cost 读数 n1n2

- pid=388284 display=:405 window=2097158 时长=6.0s
- 主线程 CPU = 96.67%；全进程线程合计 = 96.88%
- fps = 51.47（来源：syscw/2.45写每帧（推断）；可见变化率=0.0）
- 主线程每帧 CPU = 18.78 ms；Commit 段每帧估算 = 18.78 ms
- 进程 syscr/s = 15.7；syscw/s = 126.1；wchar/s = 12498730.9；ctxt/s = 65.6
- 栈采样 2 次，`CommitChannel` 命中 2（rate=1.0），Commit 段每帧估算 = 18.78 ms

| tid | comm | cpu% | syscr/s | wchan |
|---|---|---:|---:|---|
| 388284 | dotnet | 96.67 | 9.7 | 0 |
| 388322 | .NET TP Worker | 0.05 | 0.0 | futex_wait_queue |
| 388344 | .NET Finalizer | 0.05 | 0.0 | futex_wait_queue |
| 388460 | .NET System Eve | 0.03 | 5.7 | do_poll.constprop.0 |
| 388301 | Console logger | 0.02 | 0.0 | futex_wait_queue |
| 388319 | .NET TP Gate | 0.02 | 0.0 | futex_wait_queue |
| 388303 | .NET Timer | 0.01 | 0.0 | futex_wait_queue |
| 388318 | .NET TP Worker | 0.01 | 0.0 | futex_wait_queue |

> 离屏测量，不是 :10 RDP 验收
> fps 来源见 fps_source：probe=CompositionTarget.Rendering 直测（N1）；syscw=架构口径推断；capture-visible=辅助可见变化率
> main_cpu_ms_per_frame = 主线程 CPU% × 1000 / fps；含事件循环+渲染，不是 Commit 单独耗时（N2 基数）
> commit_ms_per_frame_est = 上式 × CommitChannel 栈命中率（采样近似 inclusive 占比，非 instrumentation）
