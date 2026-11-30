# frame-cost 读数 launch407

- pid=387593 display=:407 window=None 时长=4.0s
- 主线程 CPU = 0.0%；全进程线程合计 = 0.0%
- fps(capture) = None；主线程每帧 CPU = None ms
- 进程 syscr/s = 0.0；syscw/s = 0.0；ctxt/s = 0.0

| tid | comm | cpu% | syscr/s | wchan |
|---|---|---:|---:|---|
| 387593 | dotnet | 0.0 | None | 0 |

> 离屏测量，不是 :10 RDP 验收
> fps = 窗口可见变化率（截屏差分），不是 DUCE commit 次数
> main_cpu_ms_per_frame = 主线程 CPU% × 1000 / fps；含事件循环+渲染，不是 Commit 单独耗时
> per-frame Commit 成本 = 上式 × 渲染路径栈命中率（见 stack 字段），属估算
