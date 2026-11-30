== rdp-lag-bench report ==
phase=final  runs=3  scenario=/home/links-dev/netTest/GitProj/linux-desktop-perfect/50-verify/perf/rdp-lag-scenario.json
测量口径：服务端响应 T_s = 输入到达 X server → 应用窗口首个可见变化；
           不含 RDP 客户端→服务端输入传输与画面回传（客户端环境不可控）。
合计口径：每轮 8 步 T_react 之和 → 3 轮取中位数；不是各步中位数相加。
用户主观（每轮）：run1=未填 / run2=未填 / run3=未填

| 步 | 步骤 | 类 | 3 轮原始 T_react (ms) | 中位数 | 分档 |
|---:|---|---|---|---:|---|
| 1 | 全屏 | ui | 9.0 / 9.9 / 1.5 | 9.0 | 可接受 |
| 2 | 进入项目 tab | ui | 2.0 / 1.2 / 10.3 | 2.0 | 可接受 |
| 3 | 进入 history | ui | 6.1 / 10.3 / 14.5 | 10.3 | 可接受 |
| 4 | 进入 commit | ui | 10.1 / 1.0 / 10.9 | 10.1 | 可接受 |
| 5 | 暂存所有 | data | 9.9 / 9.6 / 25.5 | 9.9 | 可接受 |
| 6 | 点第一个暂存项 | ui | 9.9 / 9.9 / 6.2 | 9.9 | 可接受 |
| 7 | 取消所有暂存 | data | 3.5 / 10.5 / 13.3 | 10.5 | 可接受 |
| 8 | 关窗口 | ui | 10.7 / 20.6 / 10.0 | 10.7 | 可接受 |
| — | **合计（每轮 8 步之和）** | — | 61.2 / 73.0 / 92.2 | 73.0 | 可接受 |

RESULT 可接受（3 轮中位数；合计 73.0 ms）
report json: /home/links-dev/netTest/GitProj/linux-desktop-perfect/50-verify/perf/readings/2026-11-16T2135-xvfb-engine-check/report-final.json
