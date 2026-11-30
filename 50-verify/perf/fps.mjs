#!/usr/bin/env node
// TG-015 fps：交互帧率（08 §2.15「1280×1024 静态场景 60 fps（300 帧统计）」）
//
// 用法：
//   node 50-verify/perf/fps.mjs [--seconds 10] [--sample WpfFirstWindow] [--scr SCR-01] [--driver auto]
//   node 50-verify/perf/fps.mjs --help
//
// 口径：
//   · 起样本（WPF_LINUX_RENDER_T=1 ⇒ milcore 每次 present 打一行 `[RENDER_T]`）；
//   · 等窗口 + LdpA11y 树落盘。
//   · auto 驱动 = 两段，读数里分开记（都写进 readings.drivers）：
//       ① click 段：连续点击/滚轮（任务口径要求的那一段）；本移植版只在 damage 时 present，
//          点击/滚轮如果没有重绘，这里会读到 0 帧 —— 读数如实写，不跳过；
//       ② resize 段：连续缩放窗口（每次 ConfigureNotify 都强制整体重绘），
//          用来看 present 管线的实际上限。
//     主驱动（fps/frames 的口径）= 两段里帧数多的那段，读数 main_driver 指明。
//   · 帧样本 < 08 要求的 300 帧 ⇒ DEGRADED（口径未覆盖，不得计为通过）。
// 阈值：50-verify/perf/lib/thresholds.mjs（08 §2.15 的 60 fps / 300 帧；不写死在脚本里）。
// 退出码：0=达标 / 1=未达标（含 DEGRADED）/ 2=环境不足。
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { parseArgs } from '../lib/run.mjs';
import { startXvfb, waitDisplay, startApp } from '../lib/app-session.mjs';
import { readThresholds, SCRIPT_CONSTANTS } from './lib/thresholds.mjs';
import {
  finishScript, printHelp, maskPath, missingCommands, missingObjects, sampleRel,
  waitNewWindow, xwinIds, renderLineCount, firstErrorLine, isAlive, sleep, xdotool, screenPoint,
} from './lib/harness.mjs';

const USAGE = `TG-015 fps：交互帧率
用法：
  node 50-verify/perf/fps.mjs [--seconds 10] [--sample 名] [--scr SCR-0x] [--driver auto|click|resize]
选项：
  --seconds N  交互驱动时长（默认 10；小于默认值会判 DEGRADED）
  --sample 名  样本工程（默认 WpfFirstWindow）
  --scr SCR-0x 界面编号（默认 SCR-01）
  --driver D   驱动方式：auto（默认，先 click 再 resize）/ click / resize
  --help       打印本用法
读数：50-verify/读数/TG-015-fps/<时间戳>.json
退出码：0=达标 / 1=未达标（含 DEGRADED）/ 2=环境不足`;

const started = Date.now();
const { opts } = parseArgs();
if (opts.help) printHelp(USAGE);

const sample = opts.sample || 'WpfFirstWindow';
const scr = opts.scr || 'SCR-01';
const seconds = Math.max(2, Number(opts.seconds || SCRIPT_CONSTANTS.fps.default_seconds));
const driverMode = opts.driver || 'auto';
const expectRef = 'TG-015：交互帧率（08 §2.15「60 fps（300 帧统计）」）';

const th = readThresholds();
if (!th.ok) {
  finishScript({ name: 'fps', started, verdict: 'SKIP', expectRef,
    env: { threshold_source: { doc: th.source, section: th.section, error: th.error } },
    readings: {}, diff: [th.error] });
}

const missingBins = missingCommands(['Xvfb', 'openbox', 'xdotool', 'wmctrl', 'xwininfo']);
const missingObjs = missingObjects(sample);
if (missingBins.length || missingObjs.length) {
  finishScript({ name: 'fps', started, verdict: 'SKIP', expectRef,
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
    const treePath = path.join(os.tmpdir(), `ldp-perf-fps-${Date.now()}.json`);
    const app = await startApp({
      sample, scr, display: xvfb.display, treeDump: treePath,
      extraEnv: { WPF_LINUX_RENDER_T: '1' },
    });
    if (!app.ok) {
      out = { verdict: 'SKIP', readings: {}, env: { sample, sample_dir: sampleRel(sample) },
        diff: [`被测对象不可用：${app.reason}`, `修复：${app.hint || '—'}`] };
    } else {
      const baseline = xwinIds(xvfb.display);
      const win = await waitNewWindow(xvfb.display, `${sample} [${scr}]`, 40000, baseline, 80);
      let waited = 0;
      while (!fs.existsSync(treePath) && waited < 40000) { await sleep(200); waited += 200; }
      let nodes = [];
      try { nodes = (JSON.parse(fs.readFileSync(treePath, 'utf8')).nodes) || []; } catch { nodes = []; }
      const slider = nodes.find((n) => n.name === '滑杆') || nodes.find((n) => n.role === 'slider');
      const button = nodes.find((n) => n.role === 'push button' && n.name);
      const anchor = slider || button;
      let clickPoint = null;
      if (anchor && Array.isArray(anchor.bounds) && anchor.bounds[2] > 0) {
        // 【与 ACC-022 同一口径】树里的 bounds 来自 UIA GetBoundingRectangle，**已是屏幕坐标**；
        //   再加 xwininfo 的绝对偏移会点在控件外（ACC-022 的 K-1518 就是这么来的）。
        clickPoint = {
          x: Math.round(anchor.bounds[0] + anchor.bounds[2] / 2),
          y: Math.round(anchor.bounds[1] + anchor.bounds[3] / 2),
        };
      }
      if (!clickPoint && win) clickPoint = screenPoint(xvfb.display, win.id, [0, 0, win.width || 640, win.height || 480]);
      await sleep(1200); // 首帧稳定后再进交互段

      const drivers = [];
      async function runDriver(name, sec) {
        const ms = sec * 1000;
        if (ms <= 0) return null;
        const b = renderLineCount(app.logFile);
        const t0 = Date.now();
        let interactions = 0;
        let died = false;
        let cur = 0.5;
        while (Date.now() - t0 < ms) {
          if (!isAlive(app.proc)) { died = true; break; }
          if (name === 'click') {
            if (!clickPoint) break;
            // 不用 --sync：指针已在原位置时 --sync 会一直等不到 MotionNotify（实测卡满超时）
            xdotool(xvfb.display, `mousemove ${clickPoint.x} ${clickPoint.y}`, 12000);
            xdotool(xvfb.display, `click --repeat 25 --delay 4 1`, 12000);
            if (interactions % 3 === 2) xdotool(xvfb.display, 'click --repeat 8 --delay 4 4 click --repeat 8 --delay 4 5', 12000);
          } else if (name === 'resize' && win) {
            const w = cur < 0.5 ? 900 : 960;
            const h = cur < 0.5 ? 600 : 640;
            xdotool(xvfb.display, `windowsize ${win.id} ${w} ${h}`, 12000);
            cur = cur < 0.5 ? 0.7 : 0.3;
          } else break;
          interactions += 1;
          await sleep(2);
        }
        const elapsedS = Number(((Date.now() - t0) / 1000).toFixed(2));
        const frames = Math.max(0, renderLineCount(app.logFile) - b);
        const rec = { driver: name, seconds: elapsedS, frames, fps: elapsedS > 0 ? Number((frames / elapsedS).toFixed(2)) : 0, interactions, died };
        drivers.push(rec);
        return rec;
      }

      if (driverMode === 'click' || driverMode === 'auto') {
        await runDriver('click', driverMode === 'auto' ? Math.min(2.5, Math.max(1, seconds / 4)) : seconds);
      }
      if (driverMode === 'resize' || driverMode === 'auto') {
        const used = drivers.reduce((s, d) => s + d.seconds, 0);
        await runDriver('resize', driverMode === 'auto' ? Math.max(1, seconds - used) : seconds);
      }
      const died = drivers.some((d) => d.died) || !isAlive(app.proc);
      // 判定口径：auto/click 模式用**点击/滚动段**（任务与 08 要的"交互帧率"）；
      //   resize 段只作补充读数（连续 damage 下的 present 管线上限），不参与判定。
      const clickRecTmp = drivers.find((d) => d.driver === 'click');
      const judgeRec = driverMode === 'resize'
        ? drivers.filter((d) => d.frames > 0).sort((a, b) => b.frames - a.frames)[0] || drivers[drivers.length - 1] || null
        : clickRecTmp || drivers[drivers.length - 1] || null;
      const pipelineRec = drivers.filter((d) => d.driver === 'resize')[0] || null;
      const err = died ? firstErrorLine(app.logFile) : null;
      app.kill();
      for (let w = 0; w < 120 && isAlive(app.proc); w += 1) await sleep(50);
      if (isAlive(app.proc)) app.proc.kill('SIGKILL');

      const diff = [];
      let verdict = 'PASS';
      const clickRec = clickRecTmp;
      if (clickRec && clickRec.frames === 0) {
        diff.push(`连续点击/滚轮 ${clickRec.seconds} s 产生 0 条 [RENDER_T]（本移植版只在 damage 时 present；点击未造成重绘，属交互反馈缺口）`);
      }
      if (pipelineRec && judgeRec && pipelineRec.driver !== judgeRec.driver) {
        diff.push(`补充读数：窗口连续缩放段 ${pipelineRec.frames} 帧 / ${pipelineRec.fps} fps（连续 damage 下的 present 管线上限，不参与本判定）`);
      }
      if (died) {
        verdict = 'FAIL';
        diff.push('交互期间进程退出');
        if (err) diff.push(`首条异常：${err.slice(0, 200)}`);
      } else if (!judgeRec) {
        verdict = 'FAIL';
        diff.push('没有可用的交互驱动（窗口/树都没拿到）');
      } else if (judgeRec.fps < th.fps.min_fps) {
        verdict = 'FAIL';
        diff.push(`判定驱动 ${judgeRec.driver} fps ${judgeRec.fps} < 阈值 ${th.fps.min_fps}（${th.fps.quote}）`);
      } else if (judgeRec.frames < th.fps.frames) {
        verdict = 'DEGRADED';
        diff.push(`口径未覆盖：判定驱动 ${judgeRec.driver} frames ${judgeRec.frames} < 08 要求的 ${th.fps.frames} 帧（${th.fps.quote}；用 --seconds 加大交互时长）`);
      }
      out = {
        verdict,
        readings: {
          fps: judgeRec ? judgeRec.fps : 0,
          frames: judgeRec ? judgeRec.frames : 0,
          seconds: judgeRec ? judgeRec.seconds : 0,
          main_driver: judgeRec ? judgeRec.driver : null,
          pipeline_fps: pipelineRec ? pipelineRec.fps : null,
          pipeline_frames: pipelineRec ? pipelineRec.frames : null,
          drivers,
          required_frames: th.fps.frames,
          min_fps: th.fps.min_fps,
          threshold_quote: th.fps.quote,
          anchor_node: anchor ? { name: anchor.name, role: anchor.role, bounds: anchor.bounds } : null,
          click_point: clickPoint ? { x: clickPoint.x, y: clickPoint.y } : null,
          window_found: !!win,
          tree_nodes: nodes.length,
        },
        env: {
          sample, scr, screen, display: xvfb.display,
          pinned_display: process.env.LDP_XVFB_DISPLAY || null,
          dotnet_root: '$LDP_DOTNET_ROOT', sample_dir: sampleRel(sample),
          render_t_probe: 'WPF_LINUX_RENDER_T=1',
          tree_dump: maskPath(treePath),
          driver_mode: driverMode,
          threshold_source: { doc: th.source, section: th.section },
        },
        diff,
      };
    }
  }
} finally {
  if (xvfb) xvfb.kill();
}
finishScript({ name: 'fps', started, expectRef, ...out });
