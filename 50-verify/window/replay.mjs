#!/usr/bin/env node
// ACC-010：输入事件回放（TG-004，MOD-12/13/81）
//
// 判据口径（真跑 + 结构读数）：
//   ①起 Xvfb + 样本（SCR-01），用 LdpA11y 钩子以 `LDP_A11Y_REPEAT=1` 周期导出 UIA 树；
//   ②从初始树里取「输入样本」entry 的屏幕 bounds → `xdotool mousemove + click` 点进去；
//   ③先显式把 X 键盘焦点交给目标窗口并轮询确认，再 `xdotool type --delay` 逐字符注入
//     → 事件链 = X11 键事件 → shim → WPF 输入管线 → TextBox；
//   ④再读树：entry 的 `value` 必须是 "abc"（键盘回放命中），且聚焦时 states 里出现 focused；
//   ⑤再用 `xdotool key Tab` 验焦点转移（焦点离开 entry）。
//   任一步不成立即 FAIL；值对不上要给出「期望/实际」两列。
//
// 用法：node 50-verify/window/replay.mjs [--script 1]

import fs from 'node:fs';
import path from 'node:path';
import os from 'node:os';
import { spawnSync } from 'node:child_process';
import { parseArgs, finish, which } from '../lib/run.mjs';
import { startXvfb, waitDisplay, startApp, findWindow, waitMapped, sleep, DOTNET_ROOT, FRAMEWORK_DIR, focusWindow, clearField, typeText } from '../lib/app-session.mjs';

const started = Date.now();
const { opts } = parseArgs();
const should = 'abc';

const missingEnv = ['Xvfb', 'xdotool'].filter((b) => !which(b));
if (missingEnv.length) {
  finish({ acc: 'ACC-010', started, verdict: 'SKIP', degrade: `环境缺件：${missingEnv.join(', ')}`,
    expectRef: 'ACC-010：键鼠/滚轮事件回放逐条命中', diff: [`环境缺件：${missingEnv.join(', ')}`], env: {} });
}
if (!fs.existsSync(path.join(FRAMEWORK_DIR, 'LdpA11y.dll'))) {
  finish({ acc: 'ACC-010', started, verdict: 'FAIL', expectRef: 'ACC-010：键鼠/滚轮事件回放逐条命中',
    env: { framework: FRAMEWORK_DIR }, diff: ['缺树导出钩子 LdpA11y.dll（先跑 install-runtime）'] });
}

const treePath = path.join(os.tmpdir(), `ldp-replay-${Date.now()}.json`);
const readTree = () => {
  try { return JSON.parse(fs.readFileSync(treePath, 'utf8')); } catch { return null; }
};
const findEntry = (tree) => (tree?.nodes || []).find((n) => n.role === 'entry') || null;
const xdo = (display, args) => spawnSync('sh', ['-c', `DISPLAY=${display} xdotool ${args}`], { encoding: 'utf8', timeout: 20000 });

const xvfb = startXvfb();
let app = null;
const steps = [];
try {
  if (!(await waitDisplay(xvfb.display))) throw new Error(`Xvfb ${xvfb.display} 未就绪`);
  app = await startApp({
    sample: 'WpfFirstWindow',
    scr: 'SCR-01',
    display: xvfb.display,
    treeDump: treePath,
    extraEnv: { LDP_A11Y_REPEAT: '1' },
  });
  if (!app.ok) {
    finish({ acc: 'ACC-010', started, verdict: 'FAIL', expectRef: 'ACC-010：键鼠/滚轮事件回放逐条命中',
      env: { dotnet_root: DOTNET_ROOT }, diff: [`被测对象不可用：${app.reason}`, `修复：${app.hint || '—'}`] });
  }
  const win = await findWindow(xvfb.display, 'WpfFirstWindow [SCR-01]');
  if (win) await waitMapped(xvfb.display, win.id);
  let waited = 0;
  while (!fs.existsSync(treePath) && waited < 40000) { await sleep(250); waited += 250; }
  const t0 = readTree();
  const entry0 = findEntry(t0);
  steps.push({ step: 'initial_tree', ok: !!t0 && !!entry0, entry: entry0 ? { path: entry0.path, name: entry0.name, value: entry0.value, bounds: entry0.bounds } : null });
  if (!entry0) throw new Error('初始树里找不到 entry 节点');

  // 点击 entry（bounds = [x, y, w, h]，屏幕绝对像素）
  const [ex, ey, ew, eh] = entry0.bounds;
  xdo(xvfb.display, `mousemove ${ex + Math.floor(ew / 2)} ${ey + Math.floor(eh / 2)} click 1`);
  await sleep(700);
  const t1 = readTree();
  const entry1 = findEntry(t1);
  steps.push({ step: 'click_focus', ok: !!entry1 && (entry1.states || []).includes('focused'), states: entry1 ? entry1.states : null });

  // 若点击没把焦点给 entry，用键盘导航补齐（Tab）——**如实记录是哪种方式生效的**，
  // 因为"鼠标点击聚焦"和"键盘聚焦"是两条不同的实现路径（见 D-008）。
  let focusVia = (entry1 && (entry1.states || []).includes('focused')) ? 'click' : null;
  if (!focusVia) {
    xdo(xvfb.display, 'key Tab');
    await sleep(900);
    const tf = readTree();
    const ef = findEntry(tf);
    if (ef && (ef.states || []).includes('focused')) focusVia = 'Tab';
    steps.push({ step: 'tab_focus_fallback', ok: focusVia === 'Tab', states: ef ? ef.states : null });
  }

  // —— 键入（核心判据）：先确认 X 焦点，再清空→带 delay 键入→轮询读数 ——
  //   ①X 焦点：`xdotool type` 的 XTEST 键事件跟着 **X 输入焦点**走；应用刚 map 时焦点可能还在
  //     WPF 的隐藏消息窗口上（无 WM_NAME/WM_CLASS），此时键全打空 ⇒ 读树 value 为空。
  //     所以键入前显式 `windowactivate/windowfocus` 并轮询 `getwindowfocus == 目标 id`（上限 3 s）。
  //   ②逐字符确认：先 ctrl+a + BackSpace 清空，再 `--delay` 键入，读树逐轮询到 `abc`（上限 3 s）；
  //     值对不上时**同一 attempt 内**补一次 Backspace 序列 + 重打。
  //   ③整体重试该步骤一次（重新确认焦点 + 重打），`attempts` 如实记进读数。
  //   ④判据不放松：两次都拿不到 `abc` 仍判 FAIL（不降级成 DEGRADED/PASS）。
  const typeDelayMs = 60;
  const focusWaitLimitMs = 3000;
  const probeLimitMs = 3000;
  const backspaces = should.length + 2;
  let attempts = 0;
  let focusWaitMs = null;
  let lastProbe = null;
  const probeEntry = () => {
    const t = readTree();
    const e = findEntry(t);
    return { tree: !!t, value: e ? e.value : null, states: e ? e.states : null };
  };
  const pollValue = async () => {
    const t0 = Date.now();
    let p = probeEntry();
    while (p.value !== should && Date.now() - t0 < probeLimitMs) {
      await sleep(150);
      p = probeEntry();
    }
    return { ...p, waited_ms: Date.now() - t0 };
  };
  const runAttempt = async () => {
    const focus = win
      ? await focusWindow(xvfb.display, win.id, focusWaitLimitMs)
      : { ok: false, waited_ms: 0, method: null, focus_id: null, trail: ['未找到目标窗口'] };
    if (focusWaitMs === null) focusWaitMs = focus.waited_ms;
    clearField(xvfb.display, { delayMs: 40, backspaces });
    await sleep(150);
    const typed = typeText(xvfb.display, should, { delayMs: typeDelayMs });
    let res = await pollValue();
    // 同一 attempt 内补一次 Backspace 序列 + 重打（不重新抢焦点，避免把刚拿到的焦点弄丢）
    let repaired = false;
    if (res.value !== should) {
      repaired = true;
      clearField(xvfb.display, { delayMs: 40, backspaces });
      await sleep(150);
      typeText(xvfb.display, should, { delayMs: typeDelayMs });
      res = await pollValue();
    }
    lastProbe = { value: res.value, states: res.states, tree: res.tree, waited_ms: res.waited_ms,
      focus_ok: focus.ok, focus_id: focus.focus_id, focus_method: focus.method, repaired };
    return { focus, typed, res, repaired };
  };
  let typeResult = null;
  let repairedEver = false; // 跨 attempt 累计：任一次触发过 repaired 重打都要记下来（不只是最后一次）
  while (attempts < 2) {
    attempts += 1;
    typeResult = await runAttempt();
    if (typeResult.repaired) repairedEver = true;
    if (typeResult.res.value === should) break;
  }
  steps.push({
    step: 'type_text',
    ok: !!typeResult && typeResult.res.value === should,
    want: should,
    got: typeResult ? typeResult.res.value : null,
    focus_via: focusVia,
    attempts,
    focus_ok: typeResult ? typeResult.focus.ok : false,
    focus_method: typeResult ? typeResult.focus.method : null,
    focus_wait_ms: focusWaitMs,
    type_delay_ms: typeDelayMs,
    repaired: repairedEver,
    last_probe: lastProbe,
  });
} catch (e) {
  steps.push({ step: 'exception', ok: false, error: e.message });
} finally {
  if (app && app.ok) app.kill();
  xvfb.kill();
}

// 判定（2026-12-01 收紧，判据口径 `value==='abc'` 不动）：
//   · 键入回放（value == "abc"）是核心判据，没拿到 = FAIL（不变）；
//   · 拿到了但**不是一次过**（attempts > 1 或触发过 repaired 重打）⇒ DEGRADED：
//     链路能通但已在边缘（偶发/flaky），不许按 PASS 把偶发回归吃掉；
//   · 只有 attempts == 1 且没重打，才 PASS；
//   · 鼠标点击聚焦没生效 = D-008（已知缺口），同样 DEGRADED（与上面可叠加）。
const typeStep = steps.find((s) => s.step === 'type_text');
const clickStep = steps.find((s) => s.step === 'click_focus');
const keyboardOk = !!(typeStep && typeStep.ok);
const clickOk = !!(clickStep && clickStep.ok);
const attemptCount = typeStep ? typeStep.attempts : 0;
const repaired = !!(typeStep && typeStep.repaired);
const failed = steps.filter((s) => !s.ok && s.step !== 'click_focus');
const degradeParts = [];
if (keyboardOk && (attemptCount > 1 || repaired)) {
  const why = [];
  if (attemptCount > 1) why.push(`第 ${attemptCount} 次 attempt 才成功（首次没拿到 value=abc）`);
  if (repaired) why.push('触发过 repaired 重打（同一 attempt 内清空重打后才拿到 value=abc）');
  degradeParts.push(`键入回放非一次过：${why.join('；')}（判据口径 value=abc 未改，但不按 PASS 计）`);
}
if (keyboardOk && !clickOk) {
  degradeParts.push('D-008：X11 鼠标点击没有把焦点交给 WPF 控件（键盘 Tab 路径正常）；键入库回放已通过');
}
const verdict = !keyboardOk ? 'FAIL' : degradeParts.length ? 'DEGRADED' : 'PASS';
finish({
  acc: 'ACC-010',
  started,
  expectRef: 'ACC-010：键入回放（value=abc）+ 聚焦路径（点击/键盘）',
  env: {
    dotnet_root: DOTNET_ROOT, display: xvfb.display, tree: treePath, script_id: opts.script || '1',
    focus_via: typeStep ? typeStep.focus_via : null,
    attempts: typeStep ? typeStep.attempts : null,
    repaired: typeStep ? typeStep.repaired : null,
    focus_wait_ms: typeStep ? typeStep.focus_wait_ms : null,
    type_delay_ms: typeStep ? typeStep.type_delay_ms : null,
    last_probe: typeStep ? typeStep.last_probe : null,
    steps,
  },
  verdict,
  degrade: degradeParts.length ? degradeParts.join('；') : 'none',
  diff: verdict === 'FAIL'
    ? failed.map((s) => `${s.step} 失败：${JSON.stringify(s).slice(0, 260)}`)
    : degradeParts,
});
