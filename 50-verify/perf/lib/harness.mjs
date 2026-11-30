#!/usr/bin/env node
// TG-015 性能入口公共层：读数写出、/proc 采样、xwininfo/xdotool 小工具。
//
// 约定（与 08 §1.2 七字段对齐，另有 readings 段）：
//   { gate, case, rc, verdict, started, duration_ms, env, expect_ref, readings, diff, degrade }
//   verdict：PASS / FAIL / DEGRADED / SKIP
//   rc     ：0 = 达标；1 = 未达标（含 DEGRADED：读数有效但口径未覆盖，不得计为通过）；2 = 环境不足
//   —— 环境不足（缺 Xvfb/xdotool/运行时/样本）一律 SKIP→2，**不与未达标混用**。
//
// 读数落 `50-verify/读数/TG-015-<名字>/<时间戳>.json`（读数不入版本控制，见 08 §3.6）。
// 读数里**只写仓库相对路径或 /tmp 临时件**：不写用户私有绝对路径（AGENTS.md §2）。
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { spawnSync } from 'node:child_process';
import { abs, ROOT } from '../../lib/run.mjs';
import { DOTNET_ROOT, WPFGFX, sampleDll, sampleDir } from '../../lib/app-session.mjs';

export const GATE = 'TG-015';

export const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

// 私有绝对路径遮罩：仓库内 → 仓相对；$HOME 下 → $HOME 前缀。
export function maskPath(p) {
  if (!p) return p;
  const s = String(p);
  const home = os.homedir();
  if (s === ROOT) return '.';
  if (s.startsWith(ROOT + path.sep)) return path.relative(ROOT, s);
  if (home && s.startsWith(home + path.sep)) return '$HOME' + s.slice(home.length);
  return s;
}

export function maskList(list) {
  return (list || []).map(maskPath);
}

export function missingCommands(cmds) {
  return cmds.filter((c) => spawnSync('sh', ['-c', `command -v ${c} >/dev/null 2>&1`]).status !== 0);
}

// 被测对象前置：样本 DLL、运行时 dotnet、MIL 桥 .so（缺任何一项都不是"未达标"）
export function missingObjects(sample) {
  const out = [];
  if (!fs.existsSync(sampleDll(sample))) out.push({ path: maskPath(sampleDll(sample)), why: '样本未构建（node 50-verify/build/build-sample.mjs 不覆盖该样本；用 dotnet build 对应 csproj）' });
  if (!fs.existsSync(path.join(DOTNET_ROOT, 'dotnet'))) out.push({ path: '$LDP_DOTNET_ROOT/dotnet', why: '自产运行时未安装（node 40-build/pack/install-runtime.mjs）' });
  if (!fs.existsSync(WPFGFX)) out.push({ path: '$LDP_DOTNET_ROOT/shared/Microsoft.WindowsDesktop.App/10.0.11/wpfgfx_cor3.so', why: 'MIL 桥未装（node 40-build/milcore-bridge/build-bridge.mjs --install）' });
  return out;
}

export function sampleRel(sample) {
  return maskPath(sampleDir(sample));
}

// ---------------------------------------------------------------- 读数写出

export function finishScript({ name, verdict, started, env = {}, expectRef, readings = {}, diff = [], degrade = 'none' }) {
  const rc = verdict === 'PASS' ? 0 : verdict === 'SKIP' ? 2 : 1;
  const dir = abs(`50-verify/读数/TG-015-${name}`);
  fs.mkdirSync(dir, { recursive: true });
  const stamp = new Date(started || Date.now()).toISOString().replace(/[:.]/g, '-');
  const file = path.join(dir, `${stamp}.json`);
  const obj = {
    gate: GATE,
    case: name,
    rc,
    verdict,
    started: new Date(started || Date.now()).toISOString(),
    duration_ms: Date.now() - (started || Date.now()),
    env,
    expect_ref: expectRef,
    readings,
    diff,
    degrade,
  };
  fs.writeFileSync(file, JSON.stringify(obj, null, 2) + '\n', 'utf8');
  console.log(`[${GATE}/${name}] verdict=${verdict} rc=${rc} diff=${diff.length}`);
  for (const d of diff.slice(0, 8)) console.log(`  - ${d}`);
  const flat = Object.entries(readings)
    .filter(([, v]) => v === null || typeof v !== 'object')
    .map(([k, v]) => `${k}=${v}`);
  if (flat.length) console.log(`  ${flat.join(' ')}`);
  console.log(`  读数：${maskPath(file)}`);
  process.exit(rc);
}

export function printHelp(text) {
  process.stdout.write(text.endsWith('\n') ? text : text + '\n');
  process.exit(0);
}

// ---------------------------------------------------------------- /proc 采样

export function readVmRssMb(pid) {
  try {
    const status = fs.readFileSync(`/proc/${pid}/status`, 'utf8');
    const m = status.match(/^VmRSS:\s+(\d+)\s+kB/m);
    if (!m) return null;
    return Number((Number(m[1]) / 1024).toFixed(2));
  } catch {
    return null;
  }
}

export function readFdCount(pid) {
  try {
    return fs.readdirSync(`/proc/${pid}/fd`).length;
  } catch {
    return null;
  }
}

export function isAlive(proc) {
  return !!(proc && proc.exitCode === null && proc.signalCode === null);
}

export function renderLineCount(logFile) {
  try {
    const text = fs.readFileSync(logFile, 'utf8');
    return (text.match(/^\[RENDER_T\]/gm) || []).length;
  } catch {
    return 0;
  }
}

export function firstErrorLine(logFile) {
  try {
    const text = fs.readFileSync(logFile, 'utf8');
    return (
      text.split('\n').find((l) => /Unhandled exception|System\.\w+Exception|DllNotFoundException|EXCEPTION/.test(l)) || null
    );
  } catch {
    return null;
  }
}

export function median(xs) {
  const a = xs.filter((x) => typeof x === 'number' && Number.isFinite(x)).sort((x, y) => x - y);
  if (!a.length) return null;
  const mid = Math.floor(a.length / 2);
  return a.length % 2 ? a[mid] : Number(((a[mid - 1] + a[mid]) / 2).toFixed(1));
}

export function percentile(xs, p) {
  const a = xs.filter((x) => typeof x === 'number' && Number.isFinite(x)).sort((x, y) => x - y);
  if (!a.length) return null;
  const i = Math.min(a.length - 1, Math.max(0, Math.ceil((p / 100) * a.length) - 1));
  return a[i];
}

// ---------------------------------------------------------------- X11 小工具

function sh(cmd) {
  return spawnSync('sh', ['-c', cmd], { encoding: 'utf8', timeout: 15000 });
}

// 当前 root 树里所有窗口 id（用于排除上一轮进程的残留窗口）
export function xwinIds(display) {
  const r = sh(`DISPLAY=${display} xwininfo -root -tree 2>/dev/null`);
  const ids = new Set();
  for (const line of (r.stdout || '').split('\n')) {
    const m = line.match(/(0x[0-9a-f]+)\s+"/);
    if (m) ids.add(m[1]);
  }
  return ids;
}

// 轮询 xwininfo -root -tree，直到出现**新**的、标题匹配的窗口。
// 返回 { id, title, width, height, ms } 或 null。
export async function waitNewWindow(display, titlePrefix, timeoutMs, baseline = new Set(), stepMs = 80) {
  const t0 = Date.now();
  while (Date.now() - t0 < timeoutMs) {
    const r = sh(`DISPLAY=${display} xwininfo -root -tree 2>/dev/null`);
    for (const line of (r.stdout || '').split('\n')) {
      if (!line.includes(titlePrefix)) continue;
      const m = line.match(/(0x[0-9a-f]+)\s+"([^"]*)".*?(\d+)x(\d+)\+/);
      if (!m || baseline.has(m[1])) continue;
      return { id: m[1], title: m[2], width: Number(m[3]), height: Number(m[4]), ms: Date.now() - t0 };
    }
    await sleep(stepMs);
  }
  return null;
}

// 窗口客户区左上角的绝对坐标 + 窗口内点 → 屏幕坐标（xwininfo 的 absolute upper-left）。
export function screenPoint(display, winId, bounds) {
  const r = sh(`DISPLAY=${display} xwininfo -id ${winId} 2>/dev/null`);
  const ax = Number((r.stdout.match(/Absolute upper-left X:\s+(-?\d+)/) || [])[1]);
  const ay = Number((r.stdout.match(/Absolute upper-left Y:\s+(-?\d+)/) || [])[1]);
  if (!Number.isFinite(ax) || !Number.isFinite(ay)) return null;
  const [bx, by, bw, bh] = bounds;
  return {
    x: Math.round(ax + bx + bw / 2),
    y: Math.round(ay + by + bh / 2),
    abs: [ax, ay],
    error: (r.stderr || '').slice(0, 200) || null,
  };
}

export function xdotool(display, args, timeout = 15000) {
  return spawnSync('sh', ['-c', `DISPLAY=${display} xdotool ${args}`], { encoding: 'utf8', timeout });
}
