#!/usr/bin/env node
// TG-015 startup：冷启动到首帧（08 §2.15「冷启动 ≤ 2 s（10 次中位数）」）
//
// 用法：
//   node 50-verify/perf/startup.mjs [--runs N] [--sample WpfFirstWindow] [--scr SCR-01] [--timeout 40]
//   node 50-verify/perf/startup.mjs --help
//
// 口径：
//   · 进程起到 `xwininfo -root -tree` 见窗 → window_ms；
//   · 到样本日志里第一条 `[RENDER_T]`（WPF_LINUX_RENDER_T=1 时 milcore 每次 present 打一行）→ startup_ms（首帧）；
//   · startup_ms 取 --runs 次的中位数；未到 08 要求的次数 ⇒ DEGRADED（口径未覆盖，不得计为通过）。
// 阈值：50-verify/perf/lib/thresholds.mjs（唯一事实源 08 §2.15；本脚本不写死数字）。
// 退出码：0=达标 / 1=未达标（含 DEGRADED）/ 2=环境不足（缺 Xvfb/xdotool/运行时/样本/阈值源）。
import { parseArgs } from '../lib/run.mjs';
import { startXvfb, waitDisplay, startApp } from '../lib/app-session.mjs';
import { readThresholds, SCRIPT_CONSTANTS } from './lib/thresholds.mjs';
import {
  finishScript, printHelp, maskPath, missingCommands, missingObjects, sampleRel,
  waitNewWindow, xwinIds, renderLineCount, firstErrorLine, isAlive, sleep, median, percentile,
} from './lib/harness.mjs';

const USAGE = `TG-015 startup：冷启动到首帧
用法：
  node 50-verify/perf/startup.mjs [--runs N] [--sample 名] [--scr SCR-0x] [--timeout 秒]
选项：
  --runs N     启动次数（默认取 08 §2.15 的「10 次中位数」；小样本探针用 --runs 3，会判 DEGRADED）
  --sample 名  样本工程（默认 WpfFirstWindow）
  --scr SCR-0x 界面编号（默认 SCR-01，只影响窗口标题）
  --timeout 秒 单次等首帧的超时（默认 40）
  --help       打印本用法
读数：50-verify/读数/TG-015-startup/<时间戳>.json
退出码：0=达标 / 1=未达标（含 DEGRADED）/ 2=环境不足`;

const started = Date.now();
const { opts } = parseArgs();
if (opts.help) printHelp(USAGE);

const sample = opts.sample || 'WpfFirstWindow';
const scr = opts.scr || 'SCR-01';
const timeoutMs = Number(opts.timeout || 0) * 1000 || SCRIPT_CONSTANTS.startup.window_timeout_ms;
const expectRef = 'TG-015：冷启动到首帧（08 §2.15「冷启动 ≤ 2 s（10 次中位数）」）';

const th = readThresholds();
if (!th.ok) {
  finishScript({ name: 'startup', started, verdict: 'SKIP', expectRef,
    env: { threshold_source: { doc: th.source, section: th.section, error: th.error } },
    readings: {}, diff: [th.error] });
}

const runs = Math.max(1, Math.min(50, Number(opts.runs || th.startup.samples)));
const missingBins = missingCommands(['Xvfb', 'openbox', 'xdotool', 'wmctrl', 'xwininfo']);
const missingObjs = missingObjects(sample);
if (missingBins.length || missingObjs.length) {
  finishScript({ name: 'startup', started, verdict: 'SKIP', expectRef,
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
    out = { verdict: 'SKIP', readings: {}, diff: [`Xvfb ${xvfb.display} 15 s 内未就绪`],
      env: { display: xvfb.display, xvfb: 'not-ready' } };
  } else {
    const perRun = [];
    for (let i = 0; i < runs; i += 1) {
      const baseline = xwinIds(xvfb.display);
      const t0 = Date.now();
      const app = await startApp({ sample, scr, display: xvfb.display, extraEnv: { WPF_LINUX_RENDER_T: '1' } });
      if (!app.ok) {
        out = { verdict: 'SKIP', readings: { runs: runs, per_run: perRun },
          env: { sample, dotnet_root: '$LDP_DOTNET_ROOT', sample_dir: sampleRel(sample) },
          diff: [`被测对象不可用：${app.reason}`, `修复：${app.hint || '—'}`] };
        break;
      }
      let winAt = null;
      let renderAt = null;
      let winId = null;
      let logFile = app.logFile;
      while (Date.now() - t0 < timeoutMs) {
        if (winAt === null) {
          const w = await waitNewWindow(xvfb.display, `${sample} [${scr}]`, 80, baseline, 25);
          if (w) { winId = w.id; winAt = Date.now() - t0; }
        }
        if (renderAt === null && renderLineCount(logFile) > 0) renderAt = Date.now() - t0;
        if (winAt !== null && renderAt !== null) break;
        await sleep(30);
      }
      const errLine = winAt === null || renderAt === null ? firstErrorLine(logFile) : null;
      perRun.push({
        run: i,
        ok: winAt !== null && renderAt !== null,
        window_ms: winAt,
        startup_ms: renderAt,
        win_id: winId,
        error: errLine ? errLine.slice(0, 200) : null,
        log: maskPath(logFile),
      });
      app.kill();
      for (let w = 0; w < 160 && isAlive(app.proc); w += 1) await sleep(50);
      if (isAlive(app.proc)) app.proc.kill('SIGKILL');
      await sleep(250);
    }
    if (!out) {
      const okRuns = perRun.filter((r) => r.ok);
      const failed = perRun.filter((r) => !r.ok);
      const med = median(okRuns.map((r) => r.startup_ms));
      const medWindow = median(okRuns.map((r) => r.window_ms));
      const diff = [];
      if (failed.length) {
        diff.push(`${failed.length}/${perRun.length} 次未等到首帧：${failed.map((f) => `#${f.run} window_ms=${f.window_ms} startup_ms=${f.startup_ms}`).join('；')}`);
        const err = failed.find((f) => f.error);
        if (err) diff.push(`首条异常：${err.error}`);
      }
      let verdict = 'PASS';
      if (failed.length) verdict = 'FAIL';
      else if (med === null || med > th.startup.max_ms) verdict = 'FAIL';
      else if (runs < th.startup.samples) verdict = 'DEGRADED';
      if (verdict === 'FAIL' && med !== null && med > th.startup.max_ms) {
        diff.push(`startup_ms 中位数 ${med} ms > 阈值 ${th.startup.max_ms} ms（${th.startup.quote}）`);
      }
      if (verdict === 'DEGRADED') {
        diff.push(`口径未覆盖：本次只跑 ${runs} 次，08 §2.15 要求 ${th.startup.samples} 次中位数（用 --runs ${th.startup.samples} 覆盖）`);
      }
      out = {
        verdict,
        readings: {
          startup_ms: med,
          window_ms: medWindow,
          p95_ms: percentile(okRuns.map((r) => r.startup_ms), 95),
          runs: perRun.length,
          ok_runs: okRuns.length,
          failed_runs: failed.length,
          samples_required: th.startup.samples,
          threshold_ms: th.startup.max_ms,
          threshold_quote: th.startup.quote,
          per_run: perRun,
        },
        env: {
          sample, scr, runs, screen,
          display: xvfb.display,
          pinned_display: process.env.LDP_XVFB_DISPLAY || null,
          dotnet_root: '$LDP_DOTNET_ROOT',
          sample_dir: sampleRel(sample),
          render_t_probe: 'WPF_LINUX_RENDER_T=1',
          // 口径必录：D-005 的 R2R 开关会直接改变启动耗时（同日 10 次：window 2419.5 ms → 1181 ms），
          //   不记录就无法比较历次读数（80-derived 已就此提过口径不可比）。
          //   默认值跟 `50-verify/lib/app-session.mjs` 的实际下发一致：不设 LDP_READY_TO_RUN 时生效的是 0（D-005）。
          ready_to_run: process.env.LDP_READY_TO_RUN ?? '0',
          threshold_source: { doc: th.source, section: th.section },
        },
        diff,
      };
    }
  }
} finally {
  if (xvfb) xvfb.kill();
}
finishScript({ name: 'startup', started, expectRef, ...out });
