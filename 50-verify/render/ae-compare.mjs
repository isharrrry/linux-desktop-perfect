#!/usr/bin/env node
// ACC-008：AE 帧对照（TG-003，渲染回归的"牙齿"）
//
// 判据口径：
//   · `--baseline`：把全部场景各跑一次、抓帧存成 `50-verify/render/baseline/<sceneKey>.png`
//     （**基线是本仓自产**：本机没有 Windows 可比对，读数里如实标 baseline_source，
//      不冒充"与 Windows 基准一致"）；
//   · 默认：再跑一遍，逐像素与基线比 AE（ImageMagick `compare -metric AE`），
//     差异像素占比 ≤ 阈值（默认 1%）即"这一屏没退步"。
//
// 为什么这条判据值得存在：它是**后续改动的回归闸门** —— 渲染/输入/主题任何一处动过，
// 这一跑就能看出哪一屏像素变了。
//
// 用法：
//   node 50-verify/render/ae-compare.mjs --baseline      # 采集/刷新基线
//   node 50-verify/render/ae-compare.mjs                 # 与基线比对
//   node 50-verify/render/ae-compare.mjs --only WinFormsBasics --baseline   # 只重采一屏（manifest 合并）
//   node 50-verify/render/ae-compare.mjs --only WinFormsBasics,WpfTextDemo  # 只比对多屏（逗号分隔）
//
// `--only`：按 `sample`（如 `WinFormsBasics`）、`sample-variant`（如 `WinFormsBasics-default`）
//   或 `sceneKey`（如 `WpfFirstWindow-theme-aero`）精确匹配；多个值用逗号分隔
//   （`parseArgs` 只保留最后一个 `--only`，故不支持重复给）。一个都没匹配到会在起 Xvfb 之前直接 FAIL。

import fs from 'node:fs';
import path from 'node:path';
import { spawnSync } from 'node:child_process';
import { parseArgs, finish, abs, exists, which } from '../lib/run.mjs';
import { startXvfb, waitDisplay, startApp, findWindow, waitMapped, captureFrame, sleep, DOTNET_ROOT } from '../lib/app-session.mjs';

const started = Date.now();
const { opts } = parseArgs();
const doBaseline = Object.prototype.hasOwnProperty.call(opts, 'baseline') && opts.baseline !== '0' && opts.baseline !== 'false';
const thresholdPct = Number(opts.threshold || 1.0);
const BASE_DIR = abs('50-verify/render/baseline');

// 场景表：每条 = 样本 + 交互变体。变体让同一界面的**不同状态**各成一屏，
// 这样回归闸门不只盯"空窗口"，还能盯住"改过尺寸/滚过/换过主题"的帧。
const SCENES = [
  { sample: 'WpfFirstWindow', scr: 'SCR-01', variant: 'default' },
  { sample: 'WpfFirstWindow', scr: 'SCR-01', variant: 'resized', width: 720, height: 520 },
  { sample: 'WpfTextDemo', scr: 'SCR-02', variant: 'default' },
  { sample: 'WpfTextDemo', scr: 'SCR-02', variant: 'scrolled', scroll: 3 },
  { sample: 'WpfImageGallery', scr: 'SCR-03', variant: 'default' },
  { sample: 'WpfControlGallery', scr: 'SCR-04', variant: 'default' },
  { sample: 'WpfControlGallery', scr: 'SCR-04', variant: 'scrolled', scroll: 4 },
  { sample: 'WpfPrintDoc', scr: 'SCR-05', variant: 'default' },
  { sample: 'WpfPrintDoc', scr: 'SCR-05', variant: 'scrolled', scroll: 3 },
  // 主题变体：换主题字典后同一屏的像素应稳定（主题切换是 ACC-020 的覆盖面，这里只做回归锚点）
  { sample: 'WpfFirstWindow', scr: 'SCR-01', variant: 'theme-aero', theme: 'Aero' },
  { sample: 'WpfFirstWindow', scr: 'SCR-01', variant: 'theme-luna', theme: 'Luna' },
  { sample: 'WpfTextDemo', scr: 'SCR-02', variant: 'theme-aerolite', theme: 'AeroLite' },
  // 媒体/Ink（ACC-022/023）与 WinForms（ACC-028）两条切片均已落地，下面两屏不再豁免：
  // 挂 `pendingSlice` 的理由（"切片刻度未到"）已不成立，起不来就是 FAIL（2026-11-30 复核）。
  { sample: 'WpfMediaInk', scr: 'SCR-06', variant: 'default' },
  { sample: 'WinFormsBasics', scr: 'SCR-07', variant: 'default' },
];

const sceneKey = (sc) => (sc.variant && sc.variant !== 'default' ? `${sc.sample}-${sc.variant}` : sc.sample);
const ALL_KEYS = SCENES.map(sceneKey);

// 【--only 过滤】命中 `sample`、`sample-variant`（如 `WinFormsBasics-default`）或 `sceneKey`
//   任一即选中；多个值用逗号分隔。必须在**起 Xvfb 之前**判定，否则"过滤键写错"会被误读成"场景起不来"。
const sceneAliases = (sc) => [sc.sample, `${sc.sample}-${sc.variant}`, sceneKey(sc)];
const onlyGiven = Object.prototype.hasOwnProperty.call(opts, 'only');
const onlyWanted = [...new Set((typeof opts.only === 'string' ? opts.only : '').split(',').map((s) => s.trim()).filter(Boolean))];
const runScenes = onlyGiven
  ? SCENES.filter((sc) => sceneAliases(sc).some((k) => onlyWanted.includes(k)))
  : SCENES;
const onlyKeys = runScenes.map(sceneKey);
const onlyNote = onlyGiven ? `本次只覆盖 ${runScenes.length} 屏（过滤：${onlyKeys.join(', ') || '无匹配'}）` : '';
if (onlyGiven && !runScenes.length) {
  finish({
    acc: 'ACC-008', started, verdict: 'FAIL',
    expectRef: 'ACC-008：`--only` 必须命中至少一个场景',
    env: { mode: doBaseline ? 'baseline' : 'compare', only: onlyWanted, scene_count: 0, available_keys: ALL_KEYS },
    diff: [`--only 没匹配到任何场景：给了 ${onlyWanted.length ? onlyWanted.map((k) => `"${k}"`).join(', ') : '(空值)'}；`
      + `可用键（sample / sample-variant / sceneKey）：${ALL_KEYS.join(', ')}`],
  });
}

const missingEnv = ['Xvfb', 'xwd', 'convert', 'compare', 'identify'].filter((b) => !which(b));
if (missingEnv.length) {
  finish({ acc: 'ACC-008', started, verdict: 'SKIP', degrade: `环境缺件：${missingEnv.join(', ')}`,
    expectRef: 'ACC-008：多场景 PNG 与基准的 AE 指标在阈值内', diff: [`环境缺件：${missingEnv.join(', ')}`], env: {} });
}

const captureOne = async (scene) => {
  const { sample, scr } = scene;
  const xvfb = startXvfb(undefined, { screen: '1400x1000x24' });
  let app = null;
  try {
    if (!(await waitDisplay(xvfb.display))) return { sample, scr, ok: false, reason: `Xvfb ${xvfb.display} 未就绪` };
    app = await startApp({ sample, scr, display: xvfb.display, extraArgs: scene.theme ? ['--theme', scene.theme] : [] });
    if (!app.ok) return { sample, scr, ok: false, reason: app.reason || '被测对象不可用' };
    const win = await findWindow(xvfb.display, `${sample} [${scr}]`);
    if (!win) {
      const firstErr = app.trace().split(String.fromCharCode(10)).find((l) => /Exception|error/i.test(l)) || '';
      return { sample, scr, ok: false, reason: `25 s 内没等到窗口${firstErr ? `；首行：${firstErr.slice(0, 120)}` : ''}` };
    }
    // 【2026-11-30 读数诚实化】窗口没变成 IsViewable 时 `xwd -id` 会 `BadMatch`、
    //   `import -window` 也读不到 ⇒ 原来只报一句"抓帧失败"，把"窗口根本没映射"和
    //   "映射了但抓帧工具坏"混成一团。这里把未映射单独报出来（`SCR-07 WinFormsBasics`
    //   当前就是这种：`Map State: IsUnMapped`、`WM_STATE` 不存在）。
    if (!(await waitMapped(xvfb.display, win.id))) {
      return { sample, scr, ok: false, reason: `窗口 ${win.id} 40 s 内没有变成 IsViewable（xwd 会 BadMatch），无法抓帧` };
    }
    await sleep(1200);
    // 变体动作：改尺寸 / 滚轮下滚 / （换主题已在启动参数里）
    if (scene.width && scene.height) {
      spawnSync('sh', ['-c', `DISPLAY=${xvfb.display} xdotool windowsize ${win.id} ${scene.width} ${scene.height}`], { encoding: 'utf8', timeout: 15000 });
      await sleep(800);
    }
    if (scene.scroll) {
      const g = spawnSync('sh', ['-c', `DISPLAY=${xvfb.display} xwininfo -id ${win.id} | egrep "Absolute upper-left"`], { encoding: 'utf8' }).stdout || '';
      const gx = Number((g.match(/X:\s+(-?\d+)/) || [])[1] || 0);
      const gy = Number((g.match(/Y:\s+(-?\d+)/) || [])[1] || 0);
      const [cx, cy] = [gx + Math.floor(win.w / 2), gy + Math.floor(win.h / 2)];
      spawnSync('sh', ['-c', `DISPLAY=${xvfb.display} xdotool mousemove ${cx} ${cy} click 4 --repeat ${scene.scroll}`], { encoding: 'utf8', timeout: 20000 });
      await sleep(900);
    }
    const frame = await captureFrame(xvfb.display, win.id);
    return frame
      ? { sample, scr, ok: true, png: frame.png, width: frame.width, height: frame.height, colors: frame.colors, non_white_ratio: Number(frame.non_white_ratio.toFixed(4)) }
      : { sample, scr, ok: false, reason: '抓帧失败' };
  } finally {
    if (app && app.ok) app.kill();
    xvfb.kill();
  }
};

const aeRatio = (a, b) => {
  const r = spawnSync('compare', ['-metric', 'AE', a, b, 'null:'], { encoding: 'utf8', timeout: 60000 });
  const num = Number(((r.stderr || '').trim().split(/\s+/).pop() || '').replace(/[^0-9.]/g, ''));
  return Number.isFinite(num) ? num : null;
};

// 【2026-11-30 读数诚实化】**尺寸不同就不能算 AE**。
//   `compare -metric AE` 对两张尺寸不同的图**不报错**，只按重叠区数差异像素 ⇒ 读出来
//   是个"看着像百分数"的假读数。实证（2026-11-01 的读数）：10 屏 AE 9%~20%，
//   把 `ae_pixels/ae_pct` 反推总像素全是 480 000（= 800x600），而基线是 1000x667 等 ——
//   当时的差别是**窗口几何**（800x600 CW_USEDEFAULT 兜底），不是渲染退步。
//   这里先比尺寸：不一致就如实报"尺寸不一致"，不去产出一个没有意义的百分比。
const imageSize = (png) => {
  const r = spawnSync('identify', ['-format', '%wx%h', png], { encoding: 'utf8', timeout: 20000 });
  return (r.stdout || '').trim() || null;
};

const rows = [];
for (const scene of runScenes) {
  await sleep(500);
  const cap = await captureOne(scene);
  if (!cap.ok) { rows.push({ ...scene, ok: false, reason: cap.reason }); continue; }
  if (doBaseline) {
    fs.mkdirSync(BASE_DIR, { recursive: true });
    const dst = path.join(BASE_DIR, `${sceneKey(scene)}.png`);
    fs.copyFileSync(cap.png, dst);
    rows.push({ ...scene, key: sceneKey(scene), ok: true, baseline: path.relative(abs('.'), dst), colors: cap.colors, non_white_ratio: cap.non_white_ratio });
    continue;
  }
  const base = path.join(BASE_DIR, `${sceneKey(scene)}.png`);
  if (!fs.existsSync(base)) { rows.push({ ...scene, ok: false, reason: `无基线：${path.relative(abs('.'), base)}（先跑 --baseline）` }); continue; }
  const curSize = `${cap.width}x${cap.height}`;
  const baseSize = imageSize(base);
  if (baseSize && baseSize !== curSize) {
    rows.push({ ...scene, ok: false, width: cap.width, height: cap.height, baseline_size: baseSize,
      reason: `尺寸不一致：基线 ${baseSize} ≠ 本次 ${curSize} ⇒ AE 无意义（先确认窗口几何，或按 --baseline 重采）` });
    continue;
  }
  const ae = aeRatio(base, cap.png);
  const total = cap.width * cap.height;
  const pct = ae == null ? null : Number(((ae / total) * 100).toFixed(3));
  rows.push({ ...scene, ok: ae != null, width: cap.width, height: cap.height, ae_pixels: ae, ae_pct: pct, threshold_pct: thresholdPct, colors: cap.colors, non_white_ratio: cap.non_white_ratio, png: cap.png, baseline: path.relative(abs('.'), base) });
}

if (doBaseline) {
  const done = rows.filter((r) => r.ok);
  const failed = rows.filter((r) => !r.ok).map((r) => ({ sample: r.sample, scr: r.scr, variant: r.variant, reason: r.reason }));
  const entryOf = (r) => ({ sample: r.sample, scr: r.scr, variant: r.variant, baseline: r.baseline });
  const sameScene = (a, b) => a.sample === b.sample && a.scr === b.scr && a.variant === b.variant;
  let scenesOut = done.map(entryOf);
  let failedOut = failed;
  if (onlyGiven) {
    // 【--only 必须合并 manifest】只采一屏时若整体重写，其余 13 条的基线记录会被抹掉，
    //   看起来像"基线只剩一屏"。这里按 sample/scr/variant 去重：被选中的条目原地更新，
    //   未被选中的条目原样保留（顺序不变）；created 仍刷新。
    const manifestPath = path.join(BASE_DIR, 'manifest.json');
    let prev = { scenes: [], failed: [] };
    if (fs.existsSync(manifestPath)) {
      try { prev = JSON.parse(fs.readFileSync(manifestPath, 'utf8')); } catch { prev = { scenes: [], failed: [] }; }
    }
    const merged = Array.isArray(prev.scenes) ? prev.scenes.slice() : [];
    for (const r of done) {
      const i = merged.findIndex((m) => sameScene(m, r));
      if (i >= 0) merged[i] = entryOf(r); else merged.push(entryOf(r));
    }
    const mergedFailed = (Array.isArray(prev.failed) ? prev.failed : []).filter((f) => !rows.some((r) => sameScene(f, r)));
    mergedFailed.push(...failed);
    scenesOut = merged;
    failedOut = mergedFailed;
  }
  fs.mkdirSync(BASE_DIR, { recursive: true });
  fs.writeFileSync(path.join(BASE_DIR, 'manifest.json'), JSON.stringify({
    created: new Date().toISOString(),
    baseline_source: '本仓自产（本机无 Windows 可比对；ACC-008 的 Windows 基准待补）',
    scenes: scenesOut,
    failed: failedOut,
  }, null, 2) + '\n');
  finish({
    acc: 'ACC-008', started, expectRef: `ACC-008：基线采集${onlyGiven ? `；${onlyNote}` : ''}`,
    env: { dotnet_root: DOTNET_ROOT, mode: 'baseline', only: onlyKeys, scene_count: runScenes.length, scenes: rows, baseline_dir: path.relative(abs('.'), BASE_DIR) },
    verdict: done.length ? 'PASS' : 'FAIL',
    degrade: done.length < runScenes.length ? `基线覆盖 ${done.length}/${runScenes.length}（其余样本起不来，读数见 env.scenes）` : 'none',
    diff: rows.filter((r) => !r.ok).map((r) => `${r.sample}（${r.scr}）：${r.reason}`),
  });
}

// 【覆盖度收口 / 2026-12-01】compare 模式的 verdict 必须按**覆盖度**判，不能只看本次跑过的屏：
//   评审发现 `--only WinFormsBasics` 时读数只有 1 屏却是 `verdict=PASS`（`scene_count=1`），
//   极易被读成「ACC-008 全量 14 屏通过」。这里只收紧、不放宽：
//   · 只选中了一部分屏（`--only` 未选满 SCENES.length）⇒ 最高 DEGRADED，degrade / diff 写清未覆盖清单；
//   · 全部 14 屏都选中、都没超阈值、无 pendingSlice ⇒ 才允许 PASS。
//   `--baseline` 分支在上面已经 return，**不受此收口影响**（重采单屏仍按基线采集的 PASS 口径）。
const bad = rows.filter((r) => (!r.ok && !r.pendingSlice) || (r.ae_pct != null && r.ae_pct > thresholdPct));
const skipped = rows.filter((r) => !r.ok && r.pendingSlice);
const compared = rows.filter((r) => r.ok);
const coveredKeys = compared.map(sceneKey);
const uncoveredKeys = ALL_KEYS.filter((k) => !runScenes.map(sceneKey).includes(k));
const fullCoverage = runScenes.length === SCENES.length; // 未给 --only 时恒为真
const degradeParts = [];
if (skipped.length) {
  degradeParts.push(`切片刻度未到：${skipped.map((r) => `${r.sample}（${r.pendingSlice}）`).join('、')}；已比对 ${compared.length}/${runScenes.length} 屏`);
}
if (!fullCoverage) {
  degradeParts.push(`只覆盖 ${runScenes.length}/${SCENES.length} 屏（--only 生效），不能代表 ACC-008 全量；未覆盖 ${uncoveredKeys.length} 屏：${uncoveredKeys.join(', ')}`);
}
finish({
  acc: 'ACC-008',
  started,
  expectRef: onlyGiven
    ? `ACC-008：${onlyNote}；逐像素 AE 差异 ≤ ${thresholdPct}%（基线为本仓自产）`
    : `ACC-008：${SCENES.length} 屏逐像素 AE 差异 ≤ ${thresholdPct}%（基线为本仓自产）`,
  env: {
    dotnet_root: DOTNET_ROOT,
    mode: 'compare',
    threshold_pct: thresholdPct,
    only: onlyKeys,          // `--only` 选中的场景键（未给 --only 时 = 全部 14）
    scene_count: runScenes.length, // 本次真跑/真比的屏数（语义不变）
    covered: coveredKeys,    // 真正产出 AE 比对的屏（抓帧/基线/尺寸失败的不算覆盖）
    coverage: { covered: compared.length, selected: runScenes.length, total: SCENES.length, full: fullCoverage, missing: uncoveredKeys },
    baseline_source: exists('50-verify/render/baseline/manifest.json')
      ? (JSON.parse(fs.readFileSync(abs('50-verify/render/baseline/manifest.json'), 'utf8')).baseline_source || '本仓自产')
      : '本仓自产',
    scenes: rows,
  },
  verdict: bad.length ? 'FAIL' : degradeParts.length ? 'DEGRADED' : 'PASS',
  degrade: degradeParts.length ? degradeParts.join('；') : 'none',
  diff: bad.map((r) => (r.ok ? `${r.sample}：AE ${r.ae_pct}% > ${thresholdPct}%` : `${r.sample}（${r.scr}）：${r.reason}`))
    .concat(skipped.map((r) => `${r.sample}：切片未到（${r.pendingSlice}）—— ${r.reason}`))
    .concat(fullCoverage ? [] : [`未覆盖 ${uncoveredKeys.length}/${SCENES.length} 屏（本次未跑、无读数，不能算通过）：${uncoveredKeys.join(', ')}`]),
});
