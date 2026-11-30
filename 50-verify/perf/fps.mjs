#!/usr/bin/env node
// TG-015 fps：交互帧率（08 §2.15「1280×1024 静态场景 60 fps（300 帧统计）」）
//
// 用法：
//   node 50-verify/perf/fps.mjs [--seconds 10] [--sample WpfControlGallery] [--scr SCR-04]
//   node 50-verify/perf/fps.mjs --help
//
// 口径：
//   · 起样本（WPF_LINUX_RENDER_T=1 ⇒ milcore 每次 present 打一行 `[RENDER_T]`）；
//   · 等窗口 + LdpA11y 树落盘，从树里取「滑杆」bounds；连续拖动滑杆 --seconds 秒（驱动方式写进读数）；
//   · 数交互段内新增的 `[RENDER_T]` 行 = frames，fps = frames / 交互秒数；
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
  node 50-verify/perf/fps.mjs [--seconds 10] [--sample 名] [--scr SCR-0x]
选项：
  --seconds N  交互驱动时长（默认 10；短于默认值会判 DEGRADED）
  --sample 名  样本工程（默认 WpfControlGallery，含「滑杆」可连续拖动）
  --scr SCR-0x 界面编号（默认 SCR-04）
  --help       打印本用法
读数：50-verify/读数/TG-015-fps/<时间戳>.json
退出码：0=达标 / 1=未达标（含 DEGRADED）/ 2=环境不足`;

const started = Date.now();
const { opts } = parseArgs();
if (opts.help) printHelp(USAGE);

const sample = opts.sample || 'WpfControlGallery';
const scr = opts.scr || 'SCR-04';
const seconds = Math.max(2, Number(opts.seconds || SCRIPT_CONSTANTS.fps.default_seconds));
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
      const winPoint = win ? screenPoint(xvfb.display, win.id, [0, 0, win.width || 640, win.height || 480]) : null;
      let driver = 'idle';
      let target = null;
      if (slider && Array.isArray(slider.bounds) && slider.bounds[2] > 0 && win) {
        const p = screenPoint(xvfb.display, win.id, slider.bounds);
        if (p) { target = { ...p, bounds: slider.bounds }; driver = 'slider-drag'; }
      }
      if (!target && winPoint) { target = { ...winPoint, bounds: [0, 0, win.width || 640, win.height || 480] }; driver = 'click-wheel'; }

      await sleep(1200); // 让首次布局/首帧稳定，交互段只统计此后的帧
      const baseFrames = renderLineCount(app.logFile);
      const t0 = Date.now();
      let interactions = 0;
      let moves = 0;
      let cur = 0.5;
      let died = false;
      while (Date.now() - t0 < seconds * 1000) {
        if (!isAlive(app.proc)) { died = true; break; }
        if (driver === 'slider-drag' && target) {
          const [, , bw] = target.bounds;
          const y = target.y;
          const startX = Math.round(target.x - bw / 2 + bw * cur);
          const to = cur === 0.5 || cur < 0.5 ? 0.8 : 0.2;
          const steps = 16;
          let cmd = `mousemove --sync ${startX} ${y} mousedown 1`;
          for (let k = 1; k <= steps; k += 1) {
            const f = cur + ((to - cur) * k) / steps;
            const px = Math.round(target.x - bw / 2 + bw * f);
            cmd += ` mousemove --sync ${px} ${y}`;
          }
          cmd += ' mouseup 1';
          xdotool(xvfb.display, cmd, 20000);
          moves += steps;
          cur = to;
        } else if (driver === 'click-wheel' && target) {
          // 交替位置点击 + 滚轮：保证每次交互都产生新的绘制请求
          const [, , bw] = target.bounds;
          const x = Math.round(target.x - bw / 2 + bw * (cur < 0.5 ? 0.3 : 0.7));
          const y = Math.round(target.y);
          xdotool(xvfb.display, `mousemove --sync ${x} ${y} click 1`, 15000);
          if (interactions % 5 === 4) xdotool(xvfb.display, 'click 4 click 5', 15000);
          cur = cur < 0.5 ? 0.7 : 0.3;
        } else {
          break;
        }
        interactions += 1;
        await sleep(20);
      }
      const elapsedMs = Date.now() - t0;
      const frames = Math.max(0, renderLineCount(app.logFile) - baseFrames);
      const elapsedS = Number((elapsedMs / 1000).toFixed(2));
      const fps = elapsedS > 0 ? Number((frames / elapsedS).toFixed(2)) : 0;
      const err = died ? firstErrorLine(app.logFile) : null;
      app.kill();
      for (let w = 0; w < 120 && isAlive(app.proc); w += 1) await sleep(50);
      if (isAlive(app.proc)) app.proc.kill('SIGKILL');

      const diff = [];
      let verdict = 'PASS';
      if (died) {
        verdict = 'FAIL';
        diff.push('交互期间进程退出');
        if (err) diff.push(`首条异常：${err.slice(0, 200)}`);
      } else if (fps < th.fps.min_fps) {
        verdict = 'FAIL';
        diff.push(`fps ${fps} < 阈值 ${th.fps.min_fps}（${th.fps.quote}）`);
      } else if (frames < th.fps.frames) {
        verdict = 'DEGRADED';
        diff.push(`口径未覆盖：frames ${frames} < 08 要求的 ${th.fps.frames} 帧（${th.fps.quote}；用 --seconds 加大交互时长）`);
      }
      if (driver === 'idle') diff.push('没找到可交互目标（树里无「滑杆」）且无窗口，未产生交互');
      out = {
        verdict,
        readings: {
          fps,
          frames,
          seconds: elapsedS,
          required_frames: th.fps.frames,
          min_fps: th.fps.min_fps,
          threshold_quote: th.fps.quote,
          interactions,
          drag_moves: moves,
          driver,
          slider: slider ? { name: slider.name, role: slider.role, bounds: slider.bounds } : null,
          render_t_lines_at_start: baseFrames,
          window_found: !!win,
          tree_nodes: nodes.length,
        },
        env: {
          sample, scr, screen, display: xvfb.display,
          pinned_display: process.env.LDP_XVFB_DISPLAY || null,
          dotnet_root: '$LDP_DOTNET_ROOT', sample_dir: sampleRel(sample),
          render_t_probe: 'WPF_LINUX_RENDER_T=1',
          tree_dump: maskPath(treePath),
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
