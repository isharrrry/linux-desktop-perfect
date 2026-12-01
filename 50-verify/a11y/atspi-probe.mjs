#!/usr/bin/env node
// AT-SPI over D-Bus 探针（TBL-012 / MOD-63）：私有会话总线 + at-spi-bus-launcher + registryd
// + WinFormsBasics(SCR-07)，用**独立 AT-SPI 客户端**读树并判定。
//
// 用法：
//   node 50-verify/a11y/atspi-probe.mjs            # 人读：树 + 判定；退出码 0=PASS 1=FAIL 2=ENV（环境缺件）
//   node 50-verify/a11y/atspi-probe.mjs --json     # 机读（含 digest，用于两次运行比对）
//   node 50-verify/a11y/atspi-probe.mjs --keep     # 保留整个本次运行目录（app.log / registryd.log）
//   LDP_XVFB_DISPLAY=:21 node .../atspi-probe.mjs  # 固定 display（串行复跑/人工盯屏）；
//                                                  #   不设则从 :200 起逐个探测空闲 display（不杀别人的 Xvfb）
//
// 读数（TBL-009 的「判据读数表 = JSON 文件集」）：每次运行都往
//   `50-verify/读数/ACC-027-atspi/<ISO 时间戳>-01.json` 落一条（该目录被 .gitignore 覆盖，只做本机证据）；
//   字段：acc / started / duration_ms / verdict / rc / steps / nodes / digest / env / evidence，
//   rc 与进程退出码同源（0 PASS / 1 FAIL / 2 ENV）。早退路径（缺件 → ENV）也落读数：判定在 finally 兜底写盘。
// 运行目录：每次 `mkdtemp($TMPDIR/ldp-atspi-)`；本次的证据在 `<run>/last/`（result.json + app.log +
//   registryd.log，读数的 evidence 指向它）。不带 `--keep` 时只清运行目录的其余件、留 `last/`。
//
// 判定分类（2026-12-01 收口）：
//   · PASS/FAIL 只看 `out.reason`（判据口径：frame + 6 控件 role/name + GetRole 数值）；
//   · 属于判据口径的三条断言（主 frame 的 GetChildren 非空、GetChildAtIndex(0) 与 GetChildren[0] 一致、
//     控件 Component.GetExtents 非零）失败时必须进 `out.reason` ⇒ 影响 verdict/rc（原来只打 FAIL 行、rc=0）；
//   · pyatspi（A4 独立客户端）缺失属环境缺件：step 记 FAIL、写进 `out.degrade`，不单独把 verdict 打成 FAIL
//     （gdbus 递归那条独立客户端仍要能取到树）；A1/A2 拓扑起不来等环境缺件判 ENV（rc=2）。
//
// 这是**独立于** LdpA11y 启动钩子的第二条通路：只读 AT-SPI over D-Bus（gdbus + pyatspi），
// 不读 `LDP_A11Y_DUMP` 的 JSON。
//
// 判定口径（IF-071 元素表 → AT-SPI，SCR-07）：
//   frame（role=frame 且 name === "WinFormsBasics"，与样本的 AccessibleName 一致）→ 6 个控件：
//     push button/确定、entry/输入、list/列表、combo box/下拉、panel/子窗体容器、menu bar/菜单
//   菜单项 文件 可选。role/name 缺任一项或 GetRole 数值不符都判 FAIL（不写 DEGRADED）。
//
// 控件节点从哪来（MOD-63 托管侧，**与 LdpA11y 无关**）：
//   AccName 只在托管内存里（Control.AccessibleName），本平台没有 COM 互操作 ⇒ 原生 shim
//   拿不到；所以本探针用 `DOTNET_STARTUP_HOOKS=40-build/appliers/winforms-a11y` 把
//   独立启动钩子挂到样本进程，钩子在 UI 线程反射遍历 OpenForms/Controls/ToolStrip.Items，
//   调 shim 的 wpf_atspi_register_control(_at) 注册节点。钩子缺失时本探针会现场
//   `dotnet build -c Release`（需要 /usr/bin/dotnet SDK；可用 LDP_SDK_DOTNET 覆盖）。
//   **产线化现状**：同一份钩子已由 `40-build/pack/install-runtime.mjs` 第 4 步装进
//   `<FX>/winforms-a11y.dll`，并由该步生成的 `<DOTNET_ROOT>/env.sh` 导出 `DOTNET_STARTUP_HOOKS`
//   （交付路径见 40-build/appliers/winforms-a11y/README.md）。本探针是判据侧的**独立**读数通路，
//   不依赖调用方 shell 是否 source 过 env.sh，仍按 applier 的构建产物自己挂一次。
//
// 拓扑（与 at-spi2 标准部署一致）：
//   ① 私有 session bus（dbus-daemon --session --print-address）
//   ② at-spi-bus-launcher --launch-immediately  → 提供 org.a11y.Bus.GetAddress + 起无障碍总线
//   ③ at-spi2-registryd（AT_SPI_BUS_ADDRESS=无障碍总线；**必须同时有 DISPLAY**，否则起不来）
//   ④ 样本应用 AT_SPI_BUS_ADDRESS=无障碍总线
// 注意：registryd 在**无障碍总线**上（不是 session bus），所以 ListNames 用 --address。
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { spawn, spawnSync } from 'node:child_process';

const ARGS = new Set(process.argv.slice(2));
const JSON_OUT = ARGS.has('--json');
const KEEP = ARGS.has('--keep');
const STARTED = Date.now();
// 路径含空格/中文时 `new URL(...).pathname` 会把百分号编码留在串里 ⇒ 用 fileURLToPath
const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../..');
const DOTNET_ROOT = process.env.LDP_DOTNET_ROOT || path.join(os.homedir(), '.local/share/ldp/dotnet');
const FRAMEWORK = path.join(DOTNET_ROOT, 'shared/Microsoft.WindowsDesktop.App/10.0.11');
const SHIM = path.join(FRAMEWORK, 'libwpfwin32.so');
const SAMPLE_DIR = path.join(ROOT, '50-verify/samples/WinFormsBasics/bin/Release/net10.0');
const SAMPLE_DLL = path.join(SAMPLE_DIR, 'WinFormsBasics.dll');
const DOTNET = path.join(DOTNET_ROOT, 'dotnet');
// MOD-63 托管侧：独立启动钩子（**不是** LdpA11y 那条 JSON 通路）。产线化后 install-runtime.mjs
// 第 4 步把同一份产物装进 <FX>/winforms-a11y.dll 并由 env.sh 导出 DOTNET_STARTUP_HOOKS；
// 本探针不依赖那份 shell 环境，仍按 applier 构建产物自己挂到样本进程。
const HOOK_DIR = path.join(ROOT, '40-build/appliers/winforms-a11y');
const HOOK_DLL = path.join(HOOK_DIR, 'bin/Release/net10.0/winforms-a11y.dll');
const SDK_DOTNET = process.env.LDP_SDK_DOTNET || '/usr/bin/dotnet';
// 固定 display 只在显式给了 LDP_XVFB_DISPLAY 时用（串行复跑/人工盯屏）：固定模式下**会**清掉同编号的
// 旧 Xvfb（否则新 server 起不来、读数落到旧会话上）。未指定时从 :200 起逐个 `xdpyinfo` 探测空闲 display
// （参考 50-verify/lib/app-session.mjs 的 pickFreeDisplay）——默认值固定成 :41 会误杀别人的 Xvfb。
const PINNED_DISPLAY = process.env.LDP_XVFB_DISPLAY || '';
const DISPLAY_PROBE_FROM = 200;
const DISPLAY_PROBE_TRIES = 40;
let DISPLAY = PINNED_DISPLAY || null;
// 验收口径（IF-071 → AT-SPI）：frame 下 6 个控件的 role+name 必须全对
const FRAME_NAME = 'WinFormsBasics';
const EXPECT = [
  { role: 'push button', name: '确定' },
  { role: 'entry', name: '输入' },
  { role: 'list', name: '列表' },
  { role: 'combo box', name: '下拉' },
  { role: 'panel', name: '子窗体容器' },
  { role: 'menu bar', name: '菜单' },
];
// 读数目录（TBL-009：判据读数 = JSON 文件集）；目录本身被 .gitignore 覆盖（50-verify/读数/*）
const READOUT_DIR = path.join(ROOT, '50-verify/读数/ACC-027-atspi');
// 运行目录：每次一个独立 mkdtemp（TMPDIR 可覆盖），不碰固定 /tmp 路径 ⇒ 并发/复跑互不覆盖
const RUN = fs.mkdtempSync(path.join(os.tmpdir(), 'ldp-atspi-'));
const XDG = path.join(RUN, 'xdg');
// 证据目录落在**本次**运行目录里（读数的 evidence 指向它），不再复用上一次的固定目录
const EVIDENCE = path.join(RUN, 'last');
fs.mkdirSync(XDG, { recursive: true });

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const log = (...a) => { if (!JSON_OUT) console.log(...a); };
const out = {
  probe: 'atspi-probe', path_kind: 'independent-of-LdpA11y', display: DISPLAY, run: RUN,
  steps: [], apps: [], tree: [], digest: [], expected: [], verdict: null, reason: [],
  degrade: [], envFailure: false,
};
const pids = { xvfb: null, openbox: null, sessionBus: null, launcher: null, registry: null, app: null };

function sh(cmd, args = [], opts = {}) {
  const r = spawnSync(cmd, args, { encoding: 'utf8', timeout: opts.timeout ?? 15000, cwd: opts.cwd, env: { ...process.env, ...(opts.env || {}) } });
  return { rc: r.status, out: (r.stdout || '').trim(), err: (r.stderr || '').trim() };
}
// `gdbus call --session`：靠 DBUS_SESSION_BUS_ADDRESS 指到私有 session bus（与任务 A1 的命令同形）
const gdbusSession = (sessionAddr, dest, obj, method, ...args) =>
  sh('gdbus', ['call', '--session', '--dest', dest, '--object-path', obj, '--method', method, ...args],
    { env: { DBUS_SESSION_BUS_ADDRESS: sessionAddr } });
const gdbus = (addr, dest, obj, method, ...args) =>
  sh('gdbus', ['call', '--address', addr, '--dest', dest, '--object-path', obj, '--method', method, ...args]);

function waitFor(fn, ms, step = 250) {
  return (async () => {
    const t0 = Date.now();
    for (;;) {
      const v = await fn();
      if (v) return v;
      if (Date.now() - t0 > ms) return null;
      await sleep(step);
    }
  })();
}
function killPid(pid, sig = 'SIGTERM') { if (!pid) return; try { process.kill(pid, sig); } catch { /* 已退出 */ } }
function alive(pid) { if (!pid) return false; try { process.kill(pid, 0); return true; } catch { return false; } }
// 前置依赖探测：必需的可执行件用 `command -v` 判在场（缺件 → ENV、rc=2；读数由 finally 兜底落盘）
function which(bin) { return sh('sh', ['-c', `command -v ${bin}`]).rc === 0; }
function displayInUse(display) { return sh('xdpyinfo', [], { env: { DISPLAY: display } }).rc === 0; }
function pickFreeDisplay() {
  for (let i = 0; i < DISPLAY_PROBE_TRIES; i += 1) {
    const d = `:${DISPLAY_PROBE_FROM + i}`;
    if (!displayInUse(d)) return d;
  }
  return null;
}
// spawn 的 'error'（ENOENT/EACCES）是**异步事件**：没有监听会以未捕获异常崩在写读数之前，
//   所以所有子进程统一走 launch()，错误按 key 记进 procErrors，由 procFailure() 转成 ENV。
const procErrors = [];
function launch(key, cmd, args, opts = {}) {
  const cp = spawn(cmd, args, opts);
  pids[key] = cp.pid || null;
  cp.on('error', (e) => { procErrors.push({ key, msg: `${path.basename(cmd)}: ${(e && (e.code || e.message)) || String(e)}` }); });
  return cp;
}
function procErrorText(key) {
  return procErrors.filter((x) => !key || x.key === key).map((x) => x.msg).join('；');
}
function envFail(msg) { out.reason.push(msg); out.envFailure = true; return true; }
function procFailure(what, key) {
  const text = procErrorText(key);
  if (!text) return false;
  return envFail(`进程起不来（${what}）：${text}`);
}
function killByMarker(marker) {
  const r = sh('bash', ['-c', `pgrep -af ${JSON.stringify(marker)} || true`]);
  for (const line of r.out.split('\n')) {
    const pid = Number(line.trim().split(/\s+/)[0]);
    if (pid && pid !== process.pid) { killPid(pid); }
  }
}
function saveEvidence() {
  try {
    fs.rmSync(EVIDENCE, { recursive: true, force: true });
    fs.mkdirSync(EVIDENCE, { recursive: true });
    for (const f of ['app.log', 'registryd.log']) {
      const src = path.join(RUN, f);
      if (fs.existsSync(src)) fs.copyFileSync(src, path.join(EVIDENCE, f));
    }
    fs.writeFileSync(path.join(EVIDENCE, 'result.json'), JSON.stringify(out, null, 2));
  } catch { /* 证据保留失败不影响判定 */ }
}
// 落判据读数（TBL-009 口径：判据读数表 = JSON 文件集）。文件名与仓内其他读数一致：
//   `<ISO 时间戳，:/. → ->`>-01.json`；rc 与进程退出码同源（0 PASS / 1 FAIL / 2 ENV）。
function writeReadout() {
  try {
    const startedAt = new Date(STARTED).toISOString();
    const ts = startedAt.replace(/[:.]/g, '-');
    const rc = out.verdict === 'PASS' ? 0 : out.verdict === 'FAIL' ? 1 : 2;
    fs.mkdirSync(READOUT_DIR, { recursive: true });
    const file = path.join(READOUT_DIR, `${ts}-01.json`);
    const readout = {
      acc: 'ACC-027-atspi',
      tg: 'TG-012',
      started: startedAt,
      duration_ms: Date.now() - STARTED,
      verdict: out.verdict,
      rc,
      expect_ref: 'IF-071 / TBL-012：SCR-07 的 frame + 6 个控件经 WinForms 控件级 AT-SPI 桥（40-build/appliers/winforms-a11y 启动钩子 + MOD-63）以 role+name 暴露，独立客户端（gdbus / pyatspi）读数一致',
      steps: out.steps,
      nodes: out.tree.map((n) => ({ path: n.path, role: n.role, name: n.name })),
      digest: out.digest,
      env: {
        display: DISPLAY, runner: 'node', cwd: path.basename(ROOT), node: process.version,
        xvfb_screen: '1600x1000x24', sample: 'WinFormsBasics', hook_dll: out.hookDll || null,
      },
      degrade: out.degrade,
      reason: out.reason,
      evidence: EVIDENCE,
    };
    fs.writeFileSync(file, JSON.stringify(readout, null, 2) + '\n', 'utf8');
    return path.relative(ROOT, file);
  } catch (e) {
    console.error('读数写入失败：' + (e && e.message ? e.message : String(e)));
    return null;
  }
}
function cleanup() {
  killPid(pids.app); killPid(pids.registry); killPid(pids.launcher);
  killByMarker(path.join(RUN, 'xdg/at-spi/')); // launcher 起的无障碍总线（命令行含本 run 专属 socket 路径）
  killPid(pids.sessionBus); killPid(pids.openbox); killPid(pids.xvfb);
  if (!KEEP) {
    // 子进程（dconf / at-spi-bus-launcher 的收尾）可能在 rm 之后又写回 XDG 目录 ⇒ 等一拍再删一次。
    // 只清运行目录本身，`last/`（本次证据，读数里的 evidence 指向它）留档。
    for (let i = 0; i < 3; i += 1) {
      try {
        for (const name of fs.readdirSync(RUN)) {
          if (name === 'last') continue;
          fs.rmSync(path.join(RUN, name), { recursive: true, force: true });
        }
      } catch { /* 保留诊断 */ }
      try {
        if (fs.readdirSync(RUN).every((n) => n === 'last')) break;
      } catch { break; }
      sh('sleep', ['0.3']);
    }
  }
}
process.on('SIGINT', () => { cleanup(); process.exit(130); });
process.on('SIGTERM', () => { cleanup(); process.exit(143); });

function step(name, ok, detail) {
  out.steps.push({ name, ok, detail });
  log(`${ok ? 'PASS' : 'FAIL'} ${name}${detail ? ' :: ' + String(detail).slice(0, 400) : ''}`);
}
function parseRefs(s) {
  return [...s.matchAll(/\('([^']*)',\s*(?:objectpath\s*)?'([^']*)'\)/g)].map((m) => ({ bus: m[1], path: m[2] }));
}
const quote1 = (s) => s.match(/'([^']*)'/)?.[1] ?? null;
// ListNames 的返回顺序不保证（D-Bus 规范未定义）⇒ 排序后再落读数，保证两次运行可比
const namesOf = (s) => [...String(s || '').matchAll(/'([^']+)'/g)].map((m) => m[1]).sort().join(', ');

// 前置依赖：被测对象（文件）+ 探针自己要用到的可执行件（`command -v` 判在场）。
// 缺任一项都是**环境缺件** ⇒ verdict=ENV、rc=2，读数照落（finally 兜底），不是判据 FAIL。
const REQUIRED_FILES = [
  [DOTNET, 'dotnet'], [SHIM, 'libwpfwin32.so'], [SAMPLE_DLL, 'WinFormsBasics.dll'],
  ['/usr/libexec/at-spi-bus-launcher', 'at-spi-bus-launcher'], ['/usr/libexec/at-spi2-registryd', 'at-spi2-registryd'],
];
const REQUIRED_BINS = ['Xvfb', 'xdpyinfo', 'xwininfo', 'openbox', 'dbus-daemon', 'gdbus'];

async function main() {
  for (const [p, what] of REQUIRED_FILES) {
    if (!fs.existsSync(p)) out.reason.push(`缺被测对象：${p}（${what}）`);
  }
  for (const bin of REQUIRED_BINS) {
    if (!which(bin)) out.reason.push(`缺外部依赖：${bin}（PATH 里没有）`);
  }
  if (out.reason.length) { out.envFailure = true; return; } // 环境缺件（运行时/守护进程/工具）⇒ ENV，不是判据 FAIL

  // ── 0b. 托管侧启动钩子（构建产物；缺失时用 SDK 现场构建）─────────────────
  let hookBuiltNow = false;
  if (!fs.existsSync(HOOK_DLL)) {
    const b = sh(SDK_DOTNET, ['build', '-c', 'Release', '--nologo', '-v', 'q'], { cwd: HOOK_DIR, timeout: 180000 });
    if (b.rc !== 0) {
      out.reason.push('构建 40-build/appliers/winforms-a11y 失败：' + (b.err || b.out).slice(0, 500));
      return;
    }
    hookBuiltNow = true;
  }
  if (!fs.existsSync(HOOK_DLL)) {
    out.reason.push(`托管启动钩子不存在：${HOOK_DLL}`);
    return;
  }
  out.hookDll = HOOK_DLL;
  step('托管启动钩子可用', true, HOOK_DLL + (hookBuiltNow ? '（本次现场构建）' : '（已存在）'));

  // ── 1. X 会话 ────────────────────────────────────────────────────────────
  if (PINNED_DISPLAY) {
    DISPLAY = PINNED_DISPLAY;
    // 固定模式（串行复跑/人工盯屏）：先清掉同编号的旧 Xvfb，否则新 server 起不来、读数落到旧会话上
    const old = sh('bash', ['-c', `pgrep -f '^Xvfb ${DISPLAY} ' || true`]);
    for (const line of old.out.split('\n')) { const pid = Number(line.trim()); if (pid) killPid(pid); }
    await sleep(400);
  } else {
    // 未固定：从 :200 起探测空闲 display（**不**清别人的 Xvfb —— 同 display 跑着的是别人的会话）
    DISPLAY = pickFreeDisplay();
    if (!DISPLAY) {
      envFail(`探测不到空闲 display：:${DISPLAY_PROBE_FROM} 起 ${DISPLAY_PROBE_TRIES} 个编号都被占用（可用 LDP_XVFB_DISPLAY 指定）`);
      return;
    }
  }
  out.display = DISPLAY;
  launch('xvfb', 'Xvfb', [DISPLAY, '-screen', '0', '1600x1000x24', '-ac'], { stdio: 'ignore' });
  let xok = !!(await waitFor(() => displayInUse(DISPLAY), 15000));
  // 探测→启动之间可能被别的 run 抢到同号：`xdpyinfo` 通了但自己的 Xvfb 已退出 ⇒ 那不是自己的会话，别往上挂
  if (xok && !alive(pids.xvfb)) { xok = false; procErrors.push({ key: 'xvfb', msg: `Xvfb ${DISPLAY}: 进程已退出（同号 display 被并发占用？）` }); }
  step('Xvfb 起在 ' + DISPLAY, !!xok, xok ? 'xdpyinfo ok' : (procErrorText('xvfb') || 'xdpyinfo 失败'));
  if (!xok) { envFail(`Xvfb 起不来（display ${DISPLAY}）：${procErrorText('xvfb') || '15 s 内 xdpyinfo 连不上'}`); return; }
  launch('openbox', 'openbox', [], { stdio: 'ignore', env: { ...process.env, DISPLAY } });
  await sleep(600);
  // openbox 缺件/立刻退出 = 环境缺件：没有 EWMH 记账，窗口树/属性读数不可信（也会让 spawn 的 'error' 崩掉探针）
  const obOk = !procFailure('openbox', 'openbox') && alive(pids.openbox);
  if (!obOk) {
    if (!procErrorText('openbox')) envFail(`openbox 起不来（display ${DISPLAY}）：无窗口管理器时窗口树/EWMH 读数不可信`);
    return;
  }

  // ── 2. 私有 session bus ──────────────────────────────────────────────────
  const busSock = path.join(RUN, 'session-bus');
  const dbus = sh('dbus-daemon', ['--session', '--fork', '--print-address=1', '--print-pid=1', '--address=unix:path=' + busSock]);
  const lns = dbus.out.split('\n').filter(Boolean);
  const sessionAddr = lns[0] || '';
  pids.sessionBus = Number(lns[1] || 0) || null;
  const env = { ...process.env, DBUS_SESSION_BUS_ADDRESS: sessionAddr, XDG_RUNTIME_DIR: XDG, DISPLAY };
  out.sessionAddress = sessionAddr;
  step('session bus 起来', !!sessionAddr && !!pids.sessionBus, `addr=${sessionAddr} pid=${pids.sessionBus || '?'}`);
  if (!sessionAddr || !pids.sessionBus) { envFail(`session bus 起不来：${dbus.err || 'dbus-daemon 无输出'}`); return; }

  // ── 3. org.a11y.Bus（A1 第一条）─────────────────────────────────────────
  launch('launcher', '/usr/libexec/at-spi-bus-launcher', ['--launch-immediately'], { stdio: 'ignore', env });
  const addrReply = await waitFor(() => {
    const r = gdbusSession(sessionAddr, 'org.a11y.Bus', '/org/a11y/bus', 'org.a11y.Bus.GetAddress');
    return quote1(r.out);
  }, 10000);
  out.a11yAddress = addrReply;
  step('org.a11y.Bus.GetAddress 有返回（--session）', !!addrReply, addrReply || '10 s 内无返回');
  if (!addrReply) {
    const launcherErr = procErrorText('launcher');
    envFail('org.a11y.Bus.GetAddress 10 s 内无返回（at-spi-bus-launcher 未就绪'
      + (launcherErr ? '：' + launcherErr : '') + '）');
    return;
  }

  // 无障碍总线上的初始名字（registryd 之前）
  out.a11yNamesBeforeRegistry = namesOf(gdbus(addrReply, 'org.freedesktop.DBus', '/org/freedesktop/DBus',
    'org.freedesktop.DBus.ListNames').out);

  // ── 4. registryd（A1 第二条）─────────────────────────────────────────────
  const regLog = fs.openSync(path.join(RUN, 'registryd.log'), 'w');
  launch('registry', '/usr/libexec/at-spi2-registryd', ['--use-gnome-session'],
    { stdio: ['ignore', regLog, regLog], env: { ...env, AT_SPI_BUS_ADDRESS: addrReply } });
  const namesHaveRegistry = await waitFor(async () => {
    const r = gdbus(addrReply, 'org.freedesktop.DBus', '/org/freedesktop/DBus', 'org.freedesktop.DBus.ListNames');
    return r.out.includes('org.a11y.atspi.Registry') ? r.out : null;
  }, 10000);
  out.a11yNames = namesHaveRegistry ? namesOf(namesHaveRegistry) : null;
  step('registryd 在无障碍总线上（ListNames 含 org.a11y.atspi.Registry）', !!namesHaveRegistry,
    namesHaveRegistry ? namesOf(namesHaveRegistry) : '10 s 内无');

  // ── 5. 样本应用 ──────────────────────────────────────────────────────────
  const appLog = path.join(RUN, 'app.log');
  const appOut = fs.openSync(appLog, 'w');
  launch('app', DOTNET, [SAMPLE_DLL, '--scr', 'SCR-07'], {
    cwd: SAMPLE_DIR, stdio: ['ignore', appOut, appOut],
    env: {
      ...env, DOTNET_ROOT,
      DOTNET_ReadyToRun: '0', WPF_LINUX_WIN32_SHIM: SHIM,
      LD_LIBRARY_PATH: path.join(FRAMEWORK, 'native') + ':' + (process.env.LD_LIBRARY_PATH || ''),
      AT_SPI_BUS_ADDRESS: addrReply, WPF_LINUX_KEY_DIAG: '1',
      WPF_LINUX_ATSPI: '1',
      DOTNET_STARTUP_HOOKS: HOOK_DLL,
    },
  });
  await sleep(200); // 等 spawn 的 'error'（异步事件）落地：缺件一律走 ENV，不在 40 s 窗口超时后误判 FAIL
  if (procFailure('样本 dotnet', 'app')) return;
  const appLogText = () => { try { return fs.readFileSync(appLog, 'utf8'); } catch { return ''; } };

  const win = await waitFor(() => {
    const r = sh('bash', ['-c', `DISPLAY=${DISPLAY} xwininfo -root -tree 2>/dev/null | grep -m1 'WinFormsBasics \\[SCR-07\\]' || true`]);
    return r.out || null;
  }, 40000);
  if (!win) {
    const tail = appLogText().split('\n').filter(Boolean).slice(-16).join(' | ');
    step('样本窗口映射', false, '40 s 内没看到窗口；app.log 末尾：' + tail.slice(0, 900));
    out.reason.push('样本窗口 40 s 内未映射（见 app.log 末尾）');
    return;
  }
  step('样本窗口映射', true, win.trim().slice(0, 140));

  const appName = await waitFor(async () => {
    const r = gdbus(addrReply, 'org.freedesktop.DBus', '/org/freedesktop/DBus', 'org.freedesktop.DBus.ListNames');
    const m = r.out.match(/'(org\.a11y\.atspi\.(?!Registry)[^']+)'/);
    return m ? m[1] : null;
  }, 15000);
  step('应用在无障碍总线上（well-known）', !!appName, appName || '15 s 内未出现 org.a11y.atspi.<App>');
  if (!appName) return;
  out.appBusName = appName;
  out.a11yNamesAfterApp = namesOf(gdbus(addrReply, 'org.freedesktop.DBus', '/org/freedesktop/DBus',
    'org.freedesktop.DBus.ListNames').out);

  const atspiLines = appLogText().split('\n').filter((l) => l.includes('[ATSPI]'));
  out.appTrace = atspiLines.slice(0, 60);
  step('Socket.Embed 已发送', atspiLines.some((l) => l.includes('Socket.Embed 已发送')),
    atspiLines.filter((l) => l.includes('Embed')).join(' | ') || '无线索');
  step('registry 回写 Application.Id（Embed 被接受）', atspiLines.some((l) => l.includes('Application.Id')),
    atspiLines.filter((l) => l.includes('Application.Id')).join(' | ') || '无线索');
  const regAppFailure = atspiLines.find((l) => l.includes('RegisterApplication'));
  out.registerApplication = regAppFailure || null;

  // ── 6. registry root → 本应用（A2）───────────────────────────────────────
  const regChildren = gdbus(addrReply, 'org.a11y.atspi.Registry', '/org/a11y/atspi/accessible/root',
    'org.a11y.atspi.Accessible.GetChildren');
  out.registryChildren = regChildren.out || regChildren.err;
  const regRefs = parseRefs(regChildren.out);
  const regNames = [];
  for (const ref of regRefs) {
    const nm = gdbus(addrReply, ref.bus, ref.path, 'org.a11y.atspi.Accessible.GetName');
    regNames.push(`${ref.bus} ${ref.path} -> ${quote1(nm.out) ?? nm.err}`);
  }
  out.registryAppNames = regNames;
  step('registry root 的 GetChildren 含本应用', regNames.some((s) => s.includes('WinFormsBasics')),
    regNames.join(' | ').slice(0, 400) || '空');

  // ── 7. 应用根递归（path/role/name）──────────────────────────────────────
  async function dumpNode(bus, obj, index, relPath, depth) {
    const role = gdbus(addrReply, bus, obj, 'org.a11y.atspi.Accessible.GetRoleName');
    const name = gdbus(addrReply, bus, obj, 'org.a11y.atspi.Accessible.GetName');
    const node = {
      index, path: relPath, dbus_path: obj, bus,
      role: quote1(role.out) ?? (role.err || '?'),
      name: quote1(name.out) ?? (name.err || '?'),
      children: [],
    };
    out.tree.push(node);
    out.digest.push(`${relPath}\t${node.role}\t${node.name}`);
    if (depth <= 0) return node;
    const kids = gdbus(addrReply, bus, obj, 'org.a11y.atspi.Accessible.GetChildren');
    const refs = parseRefs(kids.out);
    for (let i = 0; i < refs.length; i += 1) {
      node.children.push(await dumpNode(refs[i].bus, refs[i].path, i, relPath ? `${relPath}/${i}` : `${i}`, depth - 1));
    }
    return node;
  }
  const appRootChildren = gdbus(addrReply, appName, '/org/a11y/atspi/accessible/wpf/root',
    'org.a11y.atspi.Accessible.GetChildren');
  out.appRootChildren = appRootChildren.out || appRootChildren.err;
  const roots = parseRefs(appRootChildren.out);

  // 托管桥是异步挂载（后台线程等 OpenForms → UI 线程注册）⇒ 先等 6 个控件出现再取树。
  const frameRefs = [];
  for (const r of roots) {
    const role = gdbus(addrReply, r.bus, r.path, 'org.a11y.atspi.Accessible.GetRoleName');
    const nm = gdbus(addrReply, r.bus, r.path, 'org.a11y.atspi.Accessible.GetName');
    if (quote1(role.out) === 'frame' && /^WinFormsBasics/.test(quote1(nm.out) || '')) frameRefs.push(r);
  }
  let bridgeWaitedMs = 0, bridgeSeen = [], frameName = null;
  while (bridgeWaitedMs < 25000) {
    const seen = new Set();
    for (const fr of frameRefs) {
      const fn = gdbus(addrReply, fr.bus, fr.path, 'org.a11y.atspi.Accessible.GetName');
      frameName = quote1(fn.out);
      const kids = gdbus(addrReply, fr.bus, fr.path, 'org.a11y.atspi.Accessible.GetChildren');
      for (const k of parseRefs(kids.out)) {
        const nm = gdbus(addrReply, k.bus, k.path, 'org.a11y.atspi.Accessible.GetName');
        const v = quote1(nm.out);
        if (v) seen.add(v);
      }
    }
    bridgeSeen = [...seen];
    if (EXPECT.every((e) => seen.has(e.name)) && frameName === FRAME_NAME) break;
    await sleep(500);
    bridgeWaitedMs += 500;
  }
  out.frameNameSeen = frameName;
  step('托管桥把 6 个控件注册进 AT-SPI 树', EXPECT.every((e) => bridgeSeen.includes(e.name)),
    `等待上限 25 s；frame 下已见 name=[${bridgeSeen.join(', ')}]`);
  step('frame name 取 AccessibleName', frameName === FRAME_NAME,
    `want ${JSON.stringify(FRAME_NAME)} got ${JSON.stringify(frameName)}`);

  for (let i = 0; i < roots.length; i += 1) await dumpNode(roots[i].bus, roots[i].path, i, `${i}`, 2);
  step('应用根 GetChildren 有节点', roots.length > 0, `${roots.length} 个顶层节点`);

  // A3 的方法面：GetChildAtIndex 必须与 GetChildren[0] 同源（上游 libatspi 会用它按序号取）
  const appRootPath = '/org/a11y/atspi/accessible/wpf/root';
  const byIndex = gdbus(addrReply, appName, appRootPath, 'org.a11y.atspi.Accessible.GetChildAtIndex', '0');
  out.getChildAtIndex0 = byIndex.out || byIndex.err;
  const idxRef = parseRefs(byIndex.out)[0];
  step('应用根 GetChildAtIndex(0) 返回 (so)', !!idxRef,
    byIndex.out || byIndex.err || '无返回');
  // 【判据口径 / 2026-12-01 收口】GetChildAtIndex(0) 与 GetChildren[0] 必须同源（上游 libatspi 按序号取子）。
  //   原来只打 FAIL 行、不进 out.reason ⇒ rc=0；现在失败即进 reason，影响 verdict/rc。
  const idxSame = !!idxRef && !!roots[0] && idxRef.path === roots[0].path;
  step('GetChildAtIndex(0) 与 GetChildren[0] 一致', idxSame,
    `idx=${idxRef ? idxRef.path : '?'} children0=${roots[0] ? roots[0].path : '?'}`);
  if (!idxSame) {
    out.reason.push(`GetChildAtIndex(0) 与 GetChildren[0] 不一致：idx=${idxRef ? idxRef.path : '?'} children0=${roots[0] ? roots[0].path : '?'}`);
  }
  // 主 frame 的 childCount：现在应为 0（控件不在树里）——失败原因的直接读数
  const primaryFrame = out.tree.find((n) => n.role === 'frame' && /^WinFormsBasics/.test(n.name) && n.name.includes('SCR-07'))
    || out.tree.find((n) => n.role === 'frame' && /^WinFormsBasics/.test(n.name));
  if (primaryFrame) {
    const cc = gdbus(addrReply, primaryFrame.bus, primaryFrame.dbus_path, 'org.a11y.atspi.Accessible.GetChildren');
    out.frameChildCount = parseRefs(cc.out).length;
    // 【判据口径 / 2026-12-01 收口】主 frame 没有子节点 = 6 控件没挂上（桥没生效），必须进 reason。
    const frameOk = out.frameChildCount > 0;
    step('主 frame 的 GetChildren 非空（6 控件的挂载点）', frameOk,
      `frame=${primaryFrame.dbus_path} name=${JSON.stringify(primaryFrame.name)} children=${out.frameChildCount}`);
    if (!frameOk) {
      out.reason.push(`主 frame 的 GetChildren 为空（控件没挂上）：frame=${primaryFrame.dbus_path} name=${JSON.stringify(primaryFrame.name)}`);
    }
  }

  // ── 8. 独立客户端 pyatspi（A4）──────────────────────────────────────────
  const py = path.join(RUN, 'desktop.py');
  fs.writeFileSync(py, `
import json, pyatspi
d = pyatspi.Registry.getDesktop(0)
apps = []
for app in d:
    item = {"name": app.name, "role": app.getRoleName(), "childCount": app.childCount, "children": []}
    for i in range(app.childCount):
        c = app.getChildAtIndex(i)
        node = {"i": i, "name": c.name, "role": c.getRoleName(),
                "childCount": c.childCount,
                "showing": c.getState().contains(pyatspi.STATE_SHOWING), "children": []}
        for j in range(c.childCount):
            g = c.getChildAtIndex(j)
            node["children"].append({"i": j, "name": g.name, "role": g.getRoleName(),
                                     "childCount": g.childCount})
        item["children"].append(node)
    apps.append(item)
print(json.dumps(apps, ensure_ascii=False))
`);
  const pyHave = sh('python3', ['-c', 'import pyatspi']).rc === 0;
  if (!pyHave) {
    // A4 允许的回落：没有 pyatspi 时上面的 gdbus 递归就是独立客户端读数（不是伪造）。
    //   环境缺件 ⇒ 记 step FAIL + out.degrade，不单独把 verdict 打成 FAIL；gdbus 递归拿不到树时才 FAIL。
    out.pyatspi = null;
    out.degrade.push('A4 退化：pyatspi 不可用（python3 import pyatspi 失败），改用 gdbus 递归作为独立客户端读数');
    step('pyatspi 可用（独立客户端 A）', false, 'python3 import pyatspi 失败；用 gdbus 递归作为独立客户端 B');
  } else {
    const pyRun = sh('python3', [py], { env: { ...env, AT_SPI_BUS_ADDRESS: addrReply } });
    if (pyRun.rc === 0) { try { out.pyatspi = JSON.parse(pyRun.out); } catch { out.pyatspi = { error: 'json parse' }; } }
    else out.pyatspi = { error: pyRun.err.slice(0, 500) };
    const pyApp = Array.isArray(out.pyatspi) ? out.pyatspi.find((a) => a.name && a.name.includes('WinFormsBasics')) : null;
    step('pyatspi 桌面枚举到本应用', !!pyApp, pyApp ? `app=${pyApp.name} children=${pyApp.childCount}` : JSON.stringify(out.pyatspi).slice(0, 300));
    if (!pyApp) {
      out.degrade.push(`A4 退化：pyatspi 桌面没有枚举到本应用（${JSON.stringify(out.pyatspi).slice(0, 200)}），独立客户端读数以 gdbus 递归为准`);
    }
    if (pyApp) out.digest.push(...pyApp.children.map((c) => `py:${c.i}\t${c.role}\t${c.name}`));
  }

  // A3：控件 GetRole 数值必须与 TBL-012 一致（本机 Atspi.Role 实测值）
  const ROLE_IDS = { 'push button': 43, 'entry': 79, 'list': 31, 'combo box': 11, 'panel': 39, 'menu bar': 34 };
  out.roleIds = [];
  const roleBad = [];
  for (const e of EXPECT) {
    const hit = out.tree.find((n) => n.role === e.role && n.name === e.name);
    if (!hit) { out.roleIds.push(`${e.name}: 未找到节点`); roleBad.push(e.name); continue; }
    const r = gdbus(addrReply, hit.bus, hit.dbus_path, 'org.a11y.atspi.Accessible.GetRole');
    const num = Number((r.out.match(/uint32\s+(\d+)/) || [])[1]);
    out.roleIds.push(`${e.name}: ${r.out || r.err}`);
    if (num !== ROLE_IDS[e.role]) {
      roleBad.push(e.name);
      out.reason.push(`控件 GetRole 不符：${e.name} want ${ROLE_IDS[e.role]} got ${r.out || r.err}`);
    }
  }
  step('控件 GetRole 数值与 TBL-012 一致', roleBad.length === 0, out.roleIds.join(' | '));

  // 控件 bounds 的真实性：托管钩子的 PointToScreen 反射若失效，GetExtents 会是 0 宽高
  const buttonNode = out.tree.find((n) => n.role === 'push button' && n.name === '确定');
  if (buttonNode) {
    const ext = gdbus(addrReply, buttonNode.bus, buttonNode.dbus_path, 'org.a11y.atspi.Component.GetExtents', '0');
    out.buttonExtents = ext.out || ext.err;
    const m = (ext.out || '').match(/\(\s*(-?\d+),\s*(-?\d+),\s*(\d+),\s*(\d+)\s*\)/);
    // 【判据口径 / 2026-12-01 收口】extents 全 0 = 托管钩子的 PointToScreen 反射失效（bounds 不是控件真实位置），
    //   原来只打 FAIL 行、rc=0；现在失败即进 reason，影响 verdict/rc。按钮节点缺失另有「缺控件」reason 兜底。
    const extOk = !!m && Number(m[3]) > 0 && Number(m[4]) > 0;
    step('控件 Component.GetExtents 非零（bounds 来自控件）', extOk, out.buttonExtents);
    if (!extOk) {
      out.reason.push(`控件 Component.GetExtents 不合格（bounds 非控件真实位置）：${out.buttonExtents}`);
    }
  }

  // ── 9. 判定 ─────────────────────────────────────────────────────────────
  out.expected = EXPECT;
  const frame = out.tree.find((n) => n.role === 'frame' && n.name === FRAME_NAME);
  if (!frame) {
    const got = out.tree.filter((n) => n.role === 'frame').map((n) => JSON.stringify(n.name)).join(', ');
    out.reason.push(`没有 role=frame 且 name === ${JSON.stringify(FRAME_NAME)} 的节点（实际 frame: [${got}]）`);
  }
  for (const e of EXPECT) {
    if (!out.tree.find((n) => n.role === e.role && n.name === e.name)) {
      out.reason.push(`缺控件：role=${e.role} name=${e.name}`);
    }
  }
  out.verdict = out.reason.length === 0 ? 'PASS' : 'FAIL';
  if (out.verdict === 'PASS') out.digest.sort();
}

main().catch((e) => { out.reason.push('异常：' + (e && e.stack ? e.stack.split('\n')[0] : String(e))); })
  .finally(async () => {
    // 早退/异常路径的 verdict 兜底：环境缺件 → ENV（rc=2），其余 → FAIL（rc=1）；不许留 null 让下游猜
    if (!out.verdict) out.verdict = out.envFailure ? 'ENV' : 'FAIL';
    const readout = writeReadout();
    out.readout = readout;
    saveEvidence();
    if (!JSON_OUT) {
      log('\n===== A1/A2 总线读数 =====');
      log('a11y_names_before_registry=' + out.a11yNamesBeforeRegistry);
      log('a11y_names_after_registry=' + out.a11yNames);
      log('a11y_names_after_app=' + out.a11yNamesAfterApp);
      log('register_application=' + out.registerApplication);
      log('registry_children=' + out.registryChildren);
      for (const s of out.registryAppNames || []) log('  registry_ref ' + s);
      log('\n===== AT-SPI 树（应用根递归 depth=2，独立客户端 gdbus 读数）=====');
      for (const n of out.tree) {
        const depth = n.path.split('/').length - 1;
        log(`${'  '.repeat(depth)}[${n.path}] role=${n.role} name=${JSON.stringify(n.name)} path=${n.dbus_path}`);
      }
      if (Array.isArray(out.pyatspi)) {
        log('\n===== pyatspi 桌面（独立客户端）=====');
        for (const a of out.pyatspi) {
          log(`app=${JSON.stringify(a.name)} role=${a.role} childCount=${a.childCount}`);
          for (const c of a.children) {
            log(`  [${c.i}] ${c.role} name=${JSON.stringify(c.name)} childCount=${c.childCount}`);
            for (const g of c.children || []) log(`    [${c.i}/${g.i}] ${g.role} name=${JSON.stringify(g.name)} childCount=${g.childCount}`);
          }
        }
      }
      log('\n===== 判定 =====');
      log('verdict=' + out.verdict);
      for (const r of out.reason) log('  - ' + r);
      for (const d of out.degrade) log('  ~ ' + d);
      log('display=' + (DISPLAY || '（未探测：前置缺件早退）') + ' evidence=' + EVIDENCE + (KEEP ? ' run_dir=' + RUN : ''));
      log('readout=' + (readout || '（写入失败）'));
    } else {
      console.log(JSON.stringify(out, null, 2));
    }
    cleanup();
    process.exit(out.verdict === 'PASS' ? 0 : (out.verdict === 'FAIL' ? 1 : 2));
  });
