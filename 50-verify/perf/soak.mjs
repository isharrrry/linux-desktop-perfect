#!/usr/bin/env node
// TG-015 soak：长跑稳定性（08 §2.15「8 h 无崩溃、句柄计数无单调增长」）
//
// 用法：
//   node 50-verify/perf/soak.mjs [--minutes 5] [--interval 10] [--sample WpfFirstWindow] [--scr SCR-01]
//   node 50-verify/perf/soak.mjs --hours 8        # 覆盖 08 的全量口径
//   node 50-verify/perf/soak.mjs --help
//
// 口径：
//   · 起样本 → 等窗口 → 点一次窗口中心产生首帧基线（之后静置，不再注入交互）；
//   · 每 --interval 秒采样：VmRSS（/proc/<pid>/status）、fd 数（/proc/<pid>/fd）、`[RENDER_T]` 帧累计；
//   · 输出 alive / rss_growth_mb / frames（另有 fd 增量与单调性）；
//   · 时长 < 08 的 8 h ⇒ DEGRADED（短探针，口径未覆盖，不得计为通过）；进程中途退出 ⇒ FAIL。
// 阈值：50-verify/perf/lib/thresholds.mjs（08 §2.15 的 8 h；08 未给 RSS 增长阈值，
//   用该文件 SCRIPT_CONSTANTS.soak.rss_growth_max_mb_per_hour 的登记常量）。
// 退出码：0=达标 / 1=未达标（含 DEGRADED）/ 2=环境不足。
import { parseArgs } from '../lib/run.mjs';
import { startXvfb, waitDisplay, startApp } from '../lib/app-session.mjs';
import { readThresholds, SCRIPT_CONSTANTS } from './lib/thresholds.mjs';
import {
  finishScript, printHelp, maskPath, missingCommands, missingObjects, sampleRel,
  waitNewWindow, xwinIds, readVmRssMb, readFdCount, renderLineCount, firstErrorLine, isAlive, sleep, xdotool, screenPoint,
} from './lib/harness.mjs';

const USAGE = `TG-015 soak：长跑稳定性
用法：
  node 50-verify/perf/soak.mjs [--minutes 5] [--interval 10] [--sample 名] [--scr SCR-0x]
  node 50-verify/perf/soak.mjs --hours 8
选项：
  --minutes N  短探针时长（默认 5；与 --hours 互斥，--hours 优先）
  --hours N    长跑时长（08 §2.15 的全量口径是 8 h；未跑满 8 h 会判 DEGRADED）
  --interval N 采样间隔秒（默认 10）
  --settle N   采样前静置预热秒（默认 15；起窗口后的装配/JIT 一次性增长不计入长跑斜率）
  --sample 名  样本工程（默认 WpfFirstWindow）
  --scr SCR-0x 界面编号（默认 SCR-01）
  --help       打印本用法
读数：50-verify/读数/TG-015-soak/<时间戳>.json
退出码：0=达标 / 1=未达标（含 DEGRADED）/ 2=环境不足`;

const started = Date.now();
const { opts } = parseArgs();
if (opts.help) printHelp(USAGE);

const sample = opts.sample || 'WpfFirstWindow';
const scr = opts.scr || 'SCR-01';
const intervalS = Math.max(1, Number(opts.interval || 10));
const settleS = Math.max(0, Number(opts.settle === undefined ? SCRIPT_CONSTANTS.soak.settle_seconds : opts.settle));
const durationS = opts.hours
  ? Math.max(1, Number(opts.hours) * 3600)
  : Math.max(10, Number(opts.minutes || SCRIPT_CONSTANTS.soak.default_minutes) * 60);
const expectRef = 'TG-015：长跑稳定性（08 §2.15「8 h 无崩溃、句柄计数无单调增长」）';

const th = readThresholds();
if (!th.ok) {
  finishScript({ name: 'soak', started, verdict: 'SKIP', expectRef,
    env: { threshold_source: { doc: th.source, section: th.section, error: th.error } },
    readings: {}, diff: [th.error] });
}

const missingBins = missingCommands(['Xvfb', 'openbox', 'xdotool', 'wmctrl', 'xwininfo']);
const missingObjs = missingObjects(sample);
if (missingBins.length || missingObjs.length) {
  finishScript({ name: 'soak', started, verdict: 'SKIP', expectRef,
    env: { missing_commands: missingBins, missing_objects: missingObjs, sample },
    readings: {},
    diff: [
      ...missingBins.map((b) => `环境缺件：${b}`),
      ...missingObjs.map((m) => `缺被测对象：${m.path}（${m.why}）`),
      '（环境不足与未达标分开：本读数不计为产品结论）',
    ] });
}

const screen = opts.screen || '1280x1024x24';
const xvfb = startXvfb(undefined, { screen });
let out = null;
try {
  if (!(await waitDisplay(xvfb.display))) {
    out = { verdict: 'SKIP', readings: {}, env: { display: xvfb.display, xvfb: 'not-ready' },
      diff: [`Xvfb ${xvfb.display} 15 s 内未就绪`] };
  } else {
    const app = await startApp({ sample, scr, display: xvfb.display, extraEnv: { WPF_LINUX_RENDER_T: '1' } });
    if (!app.ok) {
      out = { verdict: 'SKIP', readings: {}, env: { sample, sample_dir: sampleRel(sample) },
        diff: [`被测对象不可用：${app.reason}`, `修复：${app.hint || '—'}`] };
    } else {
      const baseline = xwinIds(xvfb.display);
      const win = await waitNewWindow(xvfb.display, `${sample} [${scr}]`, 40000, baseline, 100);
      const pid = app.proc.pid;
      // 首帧基线：点一次窗口中心（静态场景不会自发产生帧；这一次点击让 frames 可读、
      //   同时验证"起窗口后第一次交互不崩"——不参与任何阈值判断）。
      if (win) {
        const p = screenPoint(xvfb.display, win.id, [0, 0, win.width || 640, win.height || 480]);
        if (p) xdotool(xvfb.display, `mousemove --sync ${p.x} ${p.y} click 1`, 15000);
      }
      await sleep(600);
      // 预热：窗口刚起来时运行时还在装配/JIT（实测 30 s 内可涨 ~158 MB）；
      //   先记一次，静置 settleS，再开始长跑采样 —— 否则一次性增长会被斜率外推成假泄漏。
      const warmupMb = readVmRssMb(pid);
      const settleT0 = Date.now();
      await sleep(Math.min(settleS, durationS * 1000) * 1000);
      const settleUsedS = (Date.now() - settleT0) / 1000;
      const sampleBudgetMs = Math.max(10000, durationS * 1000 - settleUsedS * 1000);
      const steadyStartMb = readVmRssMb(pid);
      const samples = [];
      let died = false;
      const t0 = Date.now();
      let nextAt = 0;
      while (Date.now() - t0 < sampleBudgetMs) {
        if (!isAlive(app.proc)) { died = true; break; }
        const rss = readVmRssMb(pid);
        const fd = readFdCount(pid);
        if (rss === null) { died = true; break; }
        samples.push({
          t_s: Number(((Date.now() - t0) / 1000).toFixed(2)),
          rss_mb: rss,
          fd,
          frames: renderLineCount(app.logFile),
          alive: isAlive(app.proc),
        });
        nextAt += intervalS * 1000;
        const waitMs = Math.max(200, Math.min(nextAt - (Date.now() - t0), 60000));
        await sleep(waitMs);
      }
      const elapsedS = Number(((Date.now() - t0) / 1000).toFixed(1));
      const finalAlive = isAlive(app.proc);
      const frames = renderLineCount(app.logFile);
      app.kill();
      for (let w = 0; w < 120 && isAlive(app.proc); w += 1) await sleep(50);
      if (isAlive(app.proc)) app.proc.kill('SIGKILL');

      const rss = samples.map((s) => s.rss_mb);
      const fds = samples.map((s) => s.fd).filter((x) => typeof x === 'number');
      const rssGrowth = rss.length >= 2 ? Number((rss[rss.length - 1] - rss[0]).toFixed(2)) : null;
      const warmupGrowth = warmupMb !== null && steadyStartMb !== null ? Number((steadyStartMb - warmupMb).toFixed(2)) : null;
      const fdGrowth = fds.length >= 2 ? fds[fds.length - 1] - fds[0] : null;
      const fdMonotonic = fds.length >= 3 && fds.every((v, i) => i === 0 || v >= fds[i - 1]) && fdGrowth > 0;
      const hours = elapsedS / 3600;  // 稳定态采样时长（预热段不在内）
      const rssGrowthPerHour = hours > 0 && rssGrowth !== null ? Number((rssGrowth / hours).toFixed(2)) : null;
      const growthLimit = SCRIPT_CONSTANTS.soak.rss_growth_max_mb_per_hour;

      const diff = [];
      let verdict = 'PASS';
      if (died || !finalAlive) {
        verdict = 'FAIL';
        diff.push(`进程在长跑期间退出（elapsed ${elapsedS} s）`);
        const err = firstErrorLine(app.logFile);
        if (err) diff.push(`首条异常：${err.slice(0, 200)}`);
      } else if (fdMonotonic) {
        verdict = 'FAIL';
        diff.push(`句柄计数单调增长：fd ${fds[0]} → ${fds[fds.length - 1]}（${samples.length} 个采样点）`);
      } else if (rssGrowthPerHour !== null && rssGrowthPerHour > growthLimit) {
        verdict = 'FAIL';
        diff.push(`RSS 增长 ${rssGrowthPerHour} MB/h > 登记阈值 ${growthLimit} MB/h（SCRIPT_CONSTANTS.soak）`);
      } else if (settleUsedS + elapsedS < th.soak.hours * 3600) {
        verdict = 'DEGRADED';
        diff.push(`口径未覆盖：本次 ${Number((settleUsedS + elapsedS).toFixed(1))} s < 08 的 ${th.soak.hours} h 口径（用 --hours ${th.soak.hours} 覆盖）`);
      }
      out = {
        verdict,
        readings: {
          alive: finalAlive && !died,
          rss_growth_mb: rssGrowth,
          warmup_mb: warmupMb,
          steady_start_mb: steadyStartMb,
          warmup_growth_mb: warmupGrowth,
          settle_s: settleS,
          frames,
          duration_s: elapsedS,
          total_coverage_s: Number((settleUsedS + elapsedS).toFixed(1)),
          samples: samples.length,
          interval_s: intervalS,
          rss_start_mb: rss.length ? rss[0] : null,
          rss_end_mb: rss.length ? rss[rss.length - 1] : null,
          rss_max_mb: rss.length ? Math.max(...rss) : null,
          rss_growth_mb_per_hour: rssGrowthPerHour,
          rss_growth_limit_mb_per_hour: growthLimit,
          fd_start: fds.length ? fds[0] : null,
          fd_end: fds.length ? fds[fds.length - 1] : null,
          fd_growth: fdGrowth,
          fd_monotonic_growth: fdMonotonic,
          required_hours: th.soak.hours,
          threshold_quote: th.soak.quote,
          window_found: !!win,
          series: samples,
        },
        env: {
          sample, scr, screen, display: xvfb.display,
          pinned_display: process.env.LDP_XVFB_DISPLAY || null,
          dotnet_root: '$LDP_DOTNET_ROOT', sample_dir: sampleRel(sample),
          render_t_probe: 'WPF_LINUX_RENDER_T=1',
          rss_source: '/proc/<pid>/status VmRSS',
          settle_s: settleS,
          fd_source: '/proc/<pid>/fd 条目数',
          threshold_source: { doc: th.source, section: th.section },
          script_constants: '50-verify/perf/lib/thresholds.mjs → SCRIPT_CONSTANTS.soak',
          log: maskPath(app.logFile),
        },
        diff,
      };
    }
  }
} finally {
  if (xvfb) xvfb.kill();
}
finishScript({ name: 'soak', started, expectRef, ...out });
