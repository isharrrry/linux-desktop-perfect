#!/usr/bin/env node
// TG-015 memory：稳定态常驻内存（08 §2.15「常驻内存 ≤ 300 MB」）
//
// 用法：
//   node 50-verify/perf/memory.mjs [--seconds 30] [--interval 2] [--sample WpfFirstWindow] [--scr SCR-01]
//   node 50-verify/perf/memory.mjs --help
//
// 口径：
//   · 起样本、等到窗口出现后**静置**，每 --interval 秒采一次 `/proc/<pid>/status` 的 VmRSS；
//   · 输出 median_mb / max_mb / growth_mb（growth_mb = 末次 - 首次，带符号）；
//   · 判定看 max_mb 是否超 08 的阈值；采样时长不足默认探针时长 ⇒ DEGRADED（口径未覆盖）。
// 阈值：50-verify/perf/lib/thresholds.mjs（08 §2.15 的 300 MB；探针时长常量也在那里）。
// 退出码：0=达标 / 1=未达标（含 DEGRADED）/ 2=环境不足。
import { parseArgs } from '../lib/run.mjs';
import { startXvfb, waitDisplay, startApp } from '../lib/app-session.mjs';
import { readThresholds, SCRIPT_CONSTANTS } from './lib/thresholds.mjs';
import {
  finishScript, printHelp, maskPath, missingCommands, missingObjects, sampleRel,
  waitNewWindow, xwinIds, readVmRssMb, readFdCount, firstErrorLine, isAlive, sleep, median,
} from './lib/harness.mjs';

const USAGE = `TG-015 memory：稳定态常驻内存
用法：
  node 50-verify/perf/memory.mjs [--seconds 30] [--interval 2] [--sample 名] [--scr SCR-0x]
选项：
  --seconds N  静置采样时长（默认 30；小于默认值会判 DEGRADED）
  --interval N 采样间隔秒（默认 2）
  --settle N   采样前静置预热秒（默认 10；JIT/装配的一次性增长不计入稳定态）
  --sample 名  样本工程（默认 WpfFirstWindow）
  --scr SCR-0x 界面编号（默认 SCR-01）
  --help       打印本用法
读数：50-verify/读数/TG-015-memory/<时间戳>.json
退出码：0=达标 / 1=未达标（含 DEGRADED）/ 2=环境不足`;

const started = Date.now();
const { opts } = parseArgs();
if (opts.help) printHelp(USAGE);

const sample = opts.sample || 'WpfFirstWindow';
const scr = opts.scr || 'SCR-01';
const seconds = Math.max(1, Number(opts.seconds || SCRIPT_CONSTANTS.memory.probe_seconds));
const intervalS = Math.max(0.2, Number(opts.interval || SCRIPT_CONSTANTS.memory.sample_seconds));
const settleS = Math.max(0, Number(opts.settle === undefined ? SCRIPT_CONSTANTS.memory.settle_seconds : opts.settle));
const requiredSeconds = SCRIPT_CONSTANTS.memory.probe_seconds;
const expectRef = 'TG-015：稳定态 RSS（08 §2.15「常驻内存 ≤ 300 MB」）';

const th = readThresholds();
if (!th.ok) {
  finishScript({ name: 'memory', started, verdict: 'SKIP', expectRef,
    env: { threshold_source: { doc: th.source, section: th.section, error: th.error } },
    readings: {}, diff: [th.error] });
}

const missingBins = missingCommands(['Xvfb', 'openbox', 'xdotool', 'wmctrl', 'xwininfo']);
const missingObjs = missingObjects(sample);
if (missingBins.length || missingObjs.length) {
  finishScript({ name: 'memory', started, verdict: 'SKIP', expectRef,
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
    const app = await startApp({ sample, scr, display: xvfb.display });
    if (!app.ok) {
      out = { verdict: 'SKIP', readings: {}, env: { sample, sample_dir: sampleRel(sample) },
        diff: [`被测对象不可用：${app.reason}`, `修复：${app.hint || '—'}`] };
    } else {
      const baseline = xwinIds(xvfb.display);
      const win = await waitNewWindow(xvfb.display, `${sample} [${scr}]`, 40000, baseline, 100);
      const pid = app.proc.pid;
      const samples = [];
      let died = false;
      // 预热：起窗口后先记一次，再静置 settleS —— 冷启动的装配/JIT 一次性增长不算"稳定态"
      const warmupMb = readVmRssMb(pid);
      await sleep(settleS * 1000);
      const t0 = Date.now();
      const totalMs = seconds * 1000;
      let nextAt = 0;
      while (Date.now() - t0 <= totalMs) {
        if (!isAlive(app.proc)) { died = true; break; }
        const rss = readVmRssMb(pid);
        const fd = readFdCount(pid);
        if (rss === null) { died = true; break; }
        samples.push({ t_s: Number(((Date.now() - t0) / 1000).toFixed(2)), rss_mb: rss, fd });
        nextAt += intervalS * 1000;
        const waitMs = Math.max(50, nextAt - (Date.now() - t0));
        await sleep(waitMs);
      }
      app.kill();
      for (let w = 0; w < 120 && isAlive(app.proc); w += 1) await sleep(50);
      if (isAlive(app.proc)) app.proc.kill('SIGKILL');

      const values = samples.map((s) => s.rss_mb);
      const warmupGrowth = warmupMb !== null && values.length ? Number((values[0] - warmupMb).toFixed(2)) : null;
      const med = median(values);
      const max = values.length ? Math.max(...values) : null;
      const min = values.length ? Math.min(...values) : null;
      const growth = values.length >= 2 ? Number((values[values.length - 1] - values[0]).toFixed(2)) : null;
      const diff = [];
      let verdict = 'PASS';
      if (!win && !samples.length) {
        verdict = 'FAIL';
        diff.push('40 s 内没等到窗口，且未采到任何 RSS 样本');
      }
      if (died) {
        verdict = 'FAIL';
        diff.push('采样期间进程退出（静置期间不应退出）');
        const err = firstErrorLine(app.logFile);
        if (err) diff.push(`首条异常：${err.slice(0, 200)}`);
      } else if (max !== null && max > th.memory.max_mb) {
        verdict = 'FAIL';
        diff.push(`max_mb ${max} > 阈值 ${th.memory.max_mb} MB（${th.memory.quote}）`);
      } else if (seconds < requiredSeconds) {
        verdict = 'DEGRADED';
        diff.push(`口径未覆盖：静置 ${seconds} s < 默认探针 ${requiredSeconds} s（用 --seconds ${requiredSeconds} 覆盖）`);
      }
      out = {
        verdict,
        readings: {
          median_mb: med,
          max_mb: max,
          growth_mb: growth,
          min_mb: min,
          samples: samples.length,
          warmup_mb: warmupMb,
          warmup_growth_mb: warmupGrowth,
          settle_s: settleS,
          probe_seconds: seconds,
          interval_s: intervalS,
          threshold_mb: th.memory.max_mb,
          threshold_quote: th.memory.quote,
          window_found: !!win,
          series: samples,
        },
        env: {
          sample, scr, screen, display: xvfb.display,
          pinned_display: process.env.LDP_XVFB_DISPLAY || null,
          dotnet_root: '$LDP_DOTNET_ROOT', sample_dir: sampleRel(sample),
          rss_source: '/proc/<pid>/status VmRSS',
          settle_s: settleS,
          threshold_source: { doc: th.source, section: th.section },
        },
        diff,
      };
    }
  }
} finally {
  if (xvfb) xvfb.kill();
}
finishScript({ name: 'memory', started, expectRef, ...out });
