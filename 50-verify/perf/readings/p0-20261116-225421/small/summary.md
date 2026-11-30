# frame-cost 读数 p0-small

- pid=392093 display=:303 window=4194310 时长=10.0s
- 主线程 CPU = 87.45%；全进程线程合计 = 87.57%
- fps = 9.01（来源：wchar/(窗口面积×4)（每帧整窗上传假设）；可见变化率=0.0）
- 主线程每帧 CPU = 97.06 ms；Commit 段每帧估算 = None ms
- 进程 syscr/s = 28.6；syscw/s = 163.8；wchar/s = 12158744.1；ctxt/s = 82.0

| tid | comm | cpu% | syscr/s | wchan |
|---|---|---:|---:|---|
| 392093 | dotnet | 87.45 | 28.4 | 0 |
| 392106 | .NET TP Worker | 0.03 | 0.0 | futex_wait_queue |
| 392109 | .NET TP Worker | 0.03 | 0.0 | futex_wait_queue |
| 392101 | Console logger | 0.02 | 0.0 | futex_wait_queue |
| 392107 | .NET TP Gate | 0.02 | 0.0 | futex_wait_queue |
| 392103 | .NET Timer | 0.01 | 0.0 | futex_wait_queue |
| 392116 | .NET Finalizer | 0.01 | 0.0 | futex_wait_queue |
| 392095 | .NET SynchManag | 0.0 | 0.0 | do_poll.constprop.0 |

> 离屏测量，不是 :10 RDP 验收
> fps 来源见 fps_source：probe=CompositionTarget.Rendering 直测（N1）；syscw=架构口径推断；capture-visible=辅助可见变化率
> main_cpu_ms_per_frame = 主线程 CPU% × 1000 / fps；含事件循环+渲染，不是 Commit 单独耗时（N2 基数）
> commit_ms_per_frame_est = 上式 × CommitChannel 栈命中率（采样近似 inclusive 占比，非 instrumentation）
