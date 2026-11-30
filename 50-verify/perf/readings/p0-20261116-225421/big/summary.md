# frame-cost 读数 p0-big

- pid=392093 display=:303 window=4194310 时长=10.0s
- 主线程 CPU = 96.22%；全进程线程合计 = 96.47%
- fps = 2.81（来源：wchar/(窗口面积×4)（每帧整窗上传假设）；可见变化率=0.0）
- 主线程每帧 CPU = 342.42 ms；Commit 段每帧估算 = None ms
- 进程 syscr/s = 21.7；syscw/s = 124.9；wchar/s = 11689475.7；ctxt/s = 72.9

| tid | comm | cpu% | syscr/s | wchan |
|---|---|---:|---:|---|
| 392093 | dotnet | 96.22 | 8.8 | 0 |
| 392116 | .NET Finalizer | 0.08 | 0.0 | futex_wait_queue |
| 392115 | dotnet | 0.04 | 8.9 | do_poll.constprop.0 |
| 392106 | .NET TP Worker | 0.03 | 0.0 | futex_wait_queue |
| 392109 | .NET TP Worker | 0.03 | 0.0 | futex_wait_queue |
| 392170 | .NET System Eve | 0.03 | 3.9 | do_poll.constprop.0 |
| 392101 | Console logger | 0.02 | 0.0 | futex_wait_queue |
| 392103 | .NET Timer | 0.01 | 0.0 | futex_wait_queue |

> 离屏测量，不是 :10 RDP 验收
> fps 来源见 fps_source：probe=CompositionTarget.Rendering 直测（N1）；syscw=架构口径推断；capture-visible=辅助可见变化率
> main_cpu_ms_per_frame = 主线程 CPU% × 1000 / fps；含事件循环+渲染，不是 Commit 单独耗时（N2 基数）
> commit_ms_per_frame_est = 上式 × CommitChannel 栈命中率（采样近似 inclusive 占比，非 instrumentation）
