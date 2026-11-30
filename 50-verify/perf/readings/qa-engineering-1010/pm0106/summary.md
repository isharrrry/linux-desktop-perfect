# PM-0106 挂死复验（v3）

- pid=458028 display=:10 mode=manual shim=23e430c02375
- 修复版核对：expect=23e430c0237509b30df713e8a537b6d5c67b4f713322f8d70402c3ade1ec1009 ⇒ True
- shim 副本数：1（必须=1，否则读数作废）segments=5 inodes=['4757240']
- 配置核对：FORCE_REPROBE=False STARTUP_HOOKS=None ⇒ ok
- tooltip 周期：2/10；弹窗尺寸=['65x24']；前 10 个时长 ms=[221.5, 1505.5]
- 卡死/异常：无；结束存活：True
- 周期最长：1505.5ms（>2000ms 记 slow_cycle_warning，需 diag/watchdog 区分冻结与停留）
- tooltip 物证：/home/links-dev/netTest/GitProj/linux-desktop-perfect/50-verify/perf/readings/qa-engineering-1010/pm0106/tooltip-first.png（周期 2、override-redirect 2、距指针≤200px 2、需 ≥8 ⇒ False；截图空白=False）
- watchdog：env=2000ms ok=True lines=0 max=0.0ms（只算基线之后）
- diag：real_probes=0 cache_hits=0 age_max=— max=0.0ms unmatched=0 watchdog=0
- app 关键字：0；告警(不判红)：0；空句柄影子表写入：0
- 截图：`/home/links-dev/netTest/GitProj/linux-desktop-perfect/50-verify/perf/readings/qa-engineering-1010/pm0106/start-full.png`、`/home/links-dev/netTest/GitProj/linux-desktop-perfect/50-verify/perf/readings/qa-engineering-1010/pm0106/end-full.png`

**RESULT FAIL**
