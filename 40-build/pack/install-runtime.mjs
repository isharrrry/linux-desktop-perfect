#!/usr/bin/env node
// MOD-52 分发侧：把自产 Runtime pack 安装到**用户目录**的 dotnet 根（SAFE-017：运行不提权）
//
// 为什么需要它：framework-dependent 应用要启动，宿主必须在 `DOTNET_ROOT/shared/` 下找到
// `Microsoft.WindowsDesktop.App/<ver>`。系统 dotnet 根是只读的（我们也不该往里装），
// 所以在用户目录造一个等价根：host 复用系统 host，`Microsoft.NETCore.App` 链接系统那位，
// `Microsoft.WindowsDesktop.App` 用自产 Runtime pack 的件。
//
// 用法：
//   node 40-build/pack/install-runtime.mjs                       # 安装/更新
//   node 40-build/pack/install-runtime.mjs --root ~/ldp-dotnet   # 指定根
//   node 40-build/pack/install-runtime.mjs --check               # 只检查是否已装且版本一致
//   node 40-build/pack/install-runtime.mjs --print               # 打印运行命令（不安装）
//
// 输出：<root>/shared/Microsoft.WindowsDesktop.App/<ver>/（有产物时含 MOD-63 托管钩子 winforms-a11y.dll）
//       + <root>/env.sh（DOTNET_ROOT / PATH 提示 + DOTNET_STARTUP_HOOKS 挂载点）
//   装完自动补跑 `FX=<ver 目录> DOTNET_ROOT=<root> sh 40-build/install-shims.sh`（见第 3 步）：
//   pack 里的 shim 是发布快照（会盖回刚构建的件），$FX 根下的 Win32 别名软链也不进 nupkg，两者只能由它重建。

import fs from 'node:fs';
import path from 'node:path';
import os from 'node:os';
import crypto from 'node:crypto';
import { execFileSync, spawnSync } from 'node:child_process';
import { fileURLToPath } from 'node:url';

const HERE = path.dirname(fileURLToPath(import.meta.url));
const ROOT = path.resolve(HERE, '../..');
const argv = process.argv.slice(2);
const has = (f) => argv.includes(`--${f}`);
const val = (f, def) => {
  const i = argv.indexOf(`--${f}`);
  return i >= 0 && argv[i + 1] ? path.resolve(argv[i + 1].replace(/^~/, os.homedir())) : def;
};

const VER = val('ver', '10.0.11');
const SYS_DOTNET = val('sys', '/usr/share/dotnet');
const DEST = val('root', path.join(os.homedir(), '.local/share/ldp/dotnet'));
const NUPKG = path.join(ROOT, `40-build/pack/out/Microsoft.WindowsDesktop.App.Runtime.linux-x64.${VER}.nupkg`);
const FX = path.join(DEST, 'shared/Microsoft.WindowsDesktop.App', VER);

const fail = (code, msg) => {
  console.error(`ERROR ${code} ${msg}`);
  process.exit(1);
};

if (has('print')) {
  console.log(`DOTNET_ROOT=${DEST}`);
  console.log(`${DEST}/dotnet <应用>.dll`);
  process.exit(0);
}

if (!fs.existsSync(NUPKG)) fail('LDP-E-PACK-205', `缺 Runtime pack：${path.relative(ROOT, NUPKG)}（先跑 node 40-build/pack/build-pack.mjs）`);

if (has('check')) {
  const problems = [];
  const sha256 = (f) => crypto.createHash('sha256').update(fs.readFileSync(f)).digest('hex');
  if (!fs.existsSync(path.join(DEST, 'dotnet'))) problems.push(`缺 host：${path.join(DEST, 'dotnet')}`);
  if (!fs.existsSync(path.join(FX, 'PresentationFramework.dll'))) problems.push(`缺框架件：${path.join(FX, 'PresentationFramework.dll')}`);
  const deps = path.join(FX, 'Microsoft.WindowsDesktop.App.deps.json');
  if (!fs.existsSync(deps)) problems.push(`缺 deps.json：${deps}`);
  else {
    const d = JSON.parse(fs.readFileSync(deps, 'utf8'));
    if (d.runtimeTarget?.name && !d.runtimeTarget.name.includes('linux-x64')) {
      problems.push(`deps.json 的 runtimeTarget 不是 linux-x64：${d.runtimeTarget.name}`);
    }
  }
  // 【K-1522】重装（本脚本先 rm -rf $FX 再解包）会退化的正是「SDC 注入件」与「53 条别名」，
  //   不在这里查，就只能等跑 WinForms 判据时看到「控件全空白 / DllNotFound USER32.dll」。两项都进 problems。
  //   SDC 的期望值取 `40-build/versions.lock` 的 `System.Drawing.Common.dll` 条（登记值 = 该装的注入产物，
  //   与 50-verify/versions/check-versions.mjs 同源）；本地重建但还没部署/登记的产物只给提示，不判「装错」。
  const lockText = fs.readFileSync(path.join(ROOT, '40-build/versions.lock'), 'utf8');
  const lockSha = (name) => {
    const m = lockText.match(new RegExp(`- name: ${name.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')}\n(?:.*\n)*?    sha256: "([0-9a-f]{64})"`));
    return m ? m[1] : null;
  };
  const sdcInjected = path.join(ROOT, '40-build/system-drawing-common/bin/Release/linux-x64/System.Drawing.Common.injected.dll');
  const sdcDeployed = path.join(FX, 'System.Drawing.Common.dll');
  const sdcExpected = lockSha('System.Drawing.Common.dll');
  let sdcLine;
  let sdcHint = '';
  if (!sdcExpected) {
    problems.push('40-build/versions.lock 里找不到 System.Drawing.Common.dll 的 sha256（SDC 注入件无从判定）');
    sdcLine = 'SDC 注入件：锁内无期望值';
  } else if (!fs.existsSync(sdcDeployed)) {
    problems.push(`缺 SDC 注入件：${sdcDeployed}（WinForms 自绘会空白）`);
    sdcLine = `SDC 注入件：缺 ${path.basename(sdcDeployed)}`;
  } else {
    const got = sha256(sdcDeployed);
    if (got !== sdcExpected) {
      problems.push(`${path.basename(sdcDeployed)} 不是注入产物：实测 ${got.slice(0, 16)}… / 登记 ${sdcExpected.slice(0, 16)}…`
        + '（40-build/versions.lock；重装运行时后没盖上 SDC 注入件？WinForms 自绘会空白）');
    }
    sdcLine = `SDC 注入件：${path.basename(sdcDeployed)} sha256=${got.slice(0, 16)}…（${got === sdcExpected ? '= 登记值' : '≠ 登记值'} ${sdcExpected.slice(0, 16)}…）`;
    if (fs.existsSync(sdcInjected)) {
      const prod = sha256(sdcInjected);
      if (prod !== sdcExpected) {
        sdcHint = `提示：本地 sdc-inject 产物 sha256=${prod.slice(0, 16)}… 与登记值不同（重建后还没部署/登记）`;
      }
    }
  }
  // 三个自建 .so 由 install-shims.sh 从仓内构建产物装入 $FX 根（K-231：缺 libwpfwic.so 会让 WIC 链路整条不可用）。
  //   重装是 `rm -rf $FX` 再解包 ⇒ 这三件**不进 nupkg**，不会被解包带回来，只能靠 install-shims.sh 补。
  const selfBuiltSos = ['libwpfwin32.so', 'libwpfwic.so', 'libSystem.IO.Compression.Native.so'];
  const missingSos = selfBuiltSos.filter((n) => !fs.existsSync(path.join(FX, n)));
  if (missingSos.length) {
    problems.push(`缺自建 .so：${missingSos.map((n) => path.join(FX, n)).join(' ')}（重装运行时后没补跑 install-shims.sh？）`);
  }

  // 托管钩子（MOD-63）：install-runtime 把它装进 $FX，env.sh 把它挂到 DOTNET_STARTUP_HOOKS。
  //   两者缺任一项，AT-SPI 树里 WinForms 控件名/角色都没有（页面看着「控件无名」，且没有任何报错）。
  const hookPath = path.join(FX, 'winforms-a11y.dll');
  const hookThere = fs.existsSync(hookPath);
  if (!hookThere) {
    problems.push(`缺 WinForms 托管钩子：${hookPath}（先跑 node 40-build/appliers/winforms-a11y/build.mjs，再重装运行时）`);
  }
  const envSh = path.join(DEST, 'env.sh');
  let envHookPath = null;
  if (!fs.existsSync(envSh)) {
    problems.push(`缺 env.sh：${envSh}（DOTNET_STARTUP_HOOKS 挂载点无从检查）`);
  } else {
    const envText = fs.readFileSync(envSh, 'utf8');
    // 幂等写法把路径放在 `_LDP_STARTUP_HOOK=` 辅助变量里；早先生成的 env.sh 直接写在 export 行首。两种都认。
    const m = envText.match(/^_LDP_STARTUP_HOOK=['"]?([^'"\s]+)/m)
      || envText.match(/^export DOTNET_STARTUP_HOOKS=["']?([^:$\s"']+)/m);
    envHookPath = m ? m[1].trim() : null;
    // deb 版 env.sh 把挂载点写成 `$FX/winforms-a11y.dll`（`$FX` 到安装位才解析成 /opt/ldp/...）：
    // 本检查的对象是 `--root` 那棵树，故按被检查的 $FX 还原；用户目录版写的是绝对路径，走不到这里。
    if (envHookPath) envHookPath = envHookPath.replace(/^\$(\{FX\}|FX)/, FX);
    if (!envHookPath) problems.push(`env.sh 未导出 DOTNET_STARTUP_HOOKS：${envSh}（WinForms 控件名/角色会缺失）`);
    else if (!fs.existsSync(envHookPath)) problems.push(`env.sh 的 DOTNET_STARTUP_HOOKS 指向的文件不存在：${envHookPath}`);
  }

  // 别名期望集合取自 install-shims.sh 的 WIN32_ALIASES（那张表是唯一维护处，本文件不重抄名单）。
  // 只认行首的定义（注释里也有 `WIN32_ALIASES="` 字样，不能匹配到那里）。
  const aliasTable = fs.readFileSync(path.join(ROOT, '40-build/install-shims.sh'), 'utf8').match(/^WIN32_ALIASES="([\s\S]*?)"$/m);
  const expectedAliases = new Set(aliasTable ? aliasTable[1].trim().split(/\s+/).filter(Boolean) : []);
  const actualAliases = new Set();
  if (fs.existsSync(FX)) {
    for (const f of fs.readdirSync(FX)) {
      try {
        if (fs.readlinkSync(path.join(FX, f)) === 'libwpfwin32.so') actualAliases.add(f);
      } catch { /* 非软链，跳过 */ }
    }
  }
  // 只比条数会漏「名字被改/换过但条数不变」（例如 USER32.dll 改名成 USER32.dll.bak）；
  //   按名字集合做双向差：缺的、多的都进 problems。
  const aliasMissing = [...expectedAliases].filter((a) => !actualAliases.has(a)).sort();
  const aliasExtra = [...actualAliases].filter((a) => !expectedAliases.has(a)).sort();
  if (!aliasTable) problems.push('无法从 40-build/install-shims.sh 解析 WIN32_ALIASES 别名表（别名基数不可用）');
  else if (aliasMissing.length || aliasExtra.length) {
    problems.push(`Win32 别名软链与 WIN32_ALIASES 不一致（实测 ${actualAliases.size} 条 / 期望 ${expectedAliases.size} 条）`
      + `${aliasMissing.length ? `；缺 ${aliasMissing.length} 条：${aliasMissing.join(' ')}` : ''}`
      + `${aliasExtra.length ? `；多 ${aliasExtra.length} 条：${aliasExtra.join(' ')}` : ''}`
      + `（重装运行时后没补跑 install-shims.sh？FX=${FX}）`);
  }
  console.log(`  ${sdcLine}`);
  if (sdcHint) console.log(`  ${sdcHint}`);
  console.log(`  WinForms 托管钩子：${hookThere ? `winforms-a11y.dll 在场（${fs.statSync(hookPath).size} B）` : '缺 winforms-a11y.dll'}`);
  console.log(`  env.sh DOTNET_STARTUP_HOOKS：${envHookPath || '未导出'}`
    + `（${envHookPath ? (fs.existsSync(envHookPath) ? '文件存在' : '文件不存在') : '—'}）`);
  console.log(`  自建 .so：${selfBuiltSos.length - missingSos.length}/${selfBuiltSos.length} 在位（${selfBuiltSos.join(' / ')}）`);
  console.log(`  Win32 别名软链：${actualAliases.size}/${expectedAliases.size}`
    + `（名字集合${aliasMissing.length || aliasExtra.length ? '不一致' : '与 WIN32_ALIASES 一致'}）`);
  for (const p of problems) console.error(`ERROR ${p}`);
  console.log(`install-runtime --check: ${problems.length ? `问题 ${problems.length}` : '已安装且版本一致'}（DOTNET_ROOT=${DEST}）`);
  process.exit(problems.length ? 1 : 0);
}

if (has('smoke')) {
  // 冒烟：用安装好的根跑一个样本，抓「启动到哪一步」的可复算读数。
  // 会自起 Xvfb（无头会话基线：08 §3.1），并按 install-runtime 生成的启动环境注入
  // DOTNET_ReadyToRun=0（D-005：自产 pack 的 R2R 镜像在本机宿主上会 BadImageFormat，
  //   =1 时 WpfMediaInk 抛 TypeInitializationException/BadImageFormatException，见 0c95be2）
  // 与 WPF_LINUX_WIN32_SHIM。
  const sample = path.join(ROOT, '50-verify/samples/WpfFirstWindow/bin/Release/net10.0/WpfFirstWindow.dll');
  if (!fs.existsSync(sample)) fail('LDP-E-PACK-205', `样本未构建：${path.relative(ROOT, sample)}（先跑 node 50-verify/build/build-sample.mjs）`);
  const shim = path.join(FX, 'libwpfwin32.so');
  const display = `:${90 + Math.floor(Math.random() * 9)}`;
  const xvfb = spawnSync('sh', ['-c', `Xvfb ${display} -screen 0 1280x1024x24 >/dev/null 2>&1 & echo $!`], { encoding: 'utf8' });
  const xvfbPid = Number((xvfb.stdout || '').trim()) || 0;
  let result;
  try {
    await new Promise((r) => setTimeout(r, 1500));
    result = spawnSync(path.join(DEST, 'dotnet'), [sample, '--scr', 'SCR-01'], {
      encoding: 'utf8',
      timeout: 45000,
      env: {
        ...process.env,
        DOTNET_ROOT: DEST,
        DOTNET_ReadyToRun: '0',
        DISPLAY: display,
        WPF_LINUX_WIN32_SHIM: fs.existsSync(shim) ? shim : '',
        LD_LIBRARY_PATH: `${FX}/native:${process.env.LD_LIBRARY_PATH || ''}`,
      },
    });
  } finally {
    if (xvfbPid) try { process.kill(xvfbPid, 'SIGTERM'); } catch {}
  }
  const out = `${result.stdout || ''}${result.stderr || ''}`;
  const stages = [
    { key: 'host/framework 解析阶段', re: /deps\.json|host|framework/i },
    { key: 'Application 初始化阶段', re: /ApplicationInit|System\.Windows\.Application/ },
    { key: '窗口创建阶段', re: /CreateWindowEx|HwndWrapper|HwndSource/ },
    { key: '渲染提交阶段（DUCE Commit）', re: /DUCE|Commit\(\)|MediaContext/ },
  ];
  let stage = '未知阶段';
  for (const st of stages) if (st.re.test(out)) stage = st.key;
  const first = out.split('\n').find((l) => /Exception|error|Error/.test(l)) || '(无异常行)';
  const report = {
    generated_by: '40-build/pack/install-runtime.mjs --smoke',
    dotnet_root: DEST,
    framework: VER,
    display,
    env: { DOTNET_ReadyToRun: '0', WPF_LINUX_WIN32_SHIM: shim, DISPLAY: display },
    sample: path.relative(ROOT, sample),
    exit_code: result.status,
    timed_out: result.status === null,
    stage,
    first_line: first.slice(0, 240),
  };
  const dir = path.join(ROOT, '50-verify/读数/contract');
  fs.mkdirSync(dir, { recursive: true });
  const f = path.join(dir, `startup-${new Date().toISOString().replace(/[:.]/g, '-')}.json`);
  fs.writeFileSync(f, JSON.stringify(report, null, 2) + '\n', 'utf8');
  console.log(`install-runtime --smoke: 阶段=${stage}；首行=${first.slice(0, 180)}`);
  console.log(`  读数：${path.relative(ROOT, f)}`);
  process.exit(0);
}

// 1) host 与共享运行时
fs.mkdirSync(DEST, { recursive: true });
const hostBin = path.join(SYS_DOTNET, 'dotnet');
if (!fs.existsSync(hostBin)) fail('LDP-E-PACK-207', `系统 dotnet 根不可用：${hostBin}`);
// 原子替换：目标 host 可能正被跑着的应用占用（ETXTBSY），先写临时名再 rename
const hostTmp = path.join(DEST, '.dotnet.tmp');
fs.copyFileSync(hostBin, hostTmp);
fs.chmodSync(hostTmp, 0o755);
fs.renameSync(hostTmp, path.join(DEST, 'dotnet'));
const fxrSrc = path.join(SYS_DOTNET, 'host/fxr');
if (fs.existsSync(fxrSrc)) {
  const fxrDst = path.join(DEST, 'host/fxr');
  fs.rmSync(path.join(DEST, 'host'), { recursive: true, force: true });
  fs.mkdirSync(fxrDst, { recursive: true });
  for (const d of fs.readdirSync(fxrSrc)) {
    fs.cpSync(path.join(fxrSrc, d), path.join(fxrDst, d), { recursive: true });
  }
}
// Microsoft.NETCore.App：链接系统那位（不是我们的包，避免复制 70+ MB）
const netcoreVers = fs.existsSync(path.join(SYS_DOTNET, 'shared/Microsoft.NETCore.App'))
  ? fs.readdirSync(path.join(SYS_DOTNET, 'shared/Microsoft.NETCore.App')).sort()
  : [];
const netcoreVer = netcoreVers[netcoreVers.length - 1];
if (!netcoreVer) fail('LDP-E-PACK-207', '系统 dotnet 根下没有 Microsoft.NETCore.App 共享框架');
fs.mkdirSync(path.join(DEST, 'shared'), { recursive: true });
fs.rmSync(path.join(DEST, 'shared/Microsoft.NETCore.App'), { recursive: true, force: true });
fs.symlinkSync(path.join(SYS_DOTNET, 'shared/Microsoft.NETCore.App'), path.join(DEST, 'shared/Microsoft.NETCore.App'));

// 2) 自产 Microsoft.WindowsDesktop.App
fs.rmSync(path.join(DEST, 'shared/Microsoft.WindowsDesktop.App'), { recursive: true, force: true });
fs.mkdirSync(FX, { recursive: true });
execFileSync('unzip', ['-q', '-o', NUPKG, '-d', path.join(DEST, '.stage')], { stdio: 'pipe', timeout: 120000 });
const staged = path.join(DEST, '.stage/runtimes/linux-x64/lib/net10.0');
if (!fs.existsSync(staged)) fail('LDP-E-PACK-207', `Runtime pack 内无 runtimes/linux-x64/lib/net10.0：${path.relative(ROOT, NUPKG)}`);
for (const f of fs.readdirSync(staged)) {
  if (fs.statSync(path.join(staged, f)).isDirectory()) continue;
  fs.copyFileSync(path.join(staged, f), path.join(FX, f));
}
fs.rmSync(path.join(DEST, '.stage'), { recursive: true, force: true });
// native 资产（libwpfwin32.so 等）：框架加载器不找它们，运行时由 P/Invoke resolver 解析；
// 这里放进共享框架的 native/ 子目录，并写一个 env 提示，实际搜索路径由 resolver 负责。
const nativeStage = path.join(ROOT, `40-build/pack/out/.native-${VER}`);
fs.mkdirSync(nativeStage, { recursive: true });
execFileSync('unzip', ['-q', '-o', NUPKG, `runtimes/linux-x64/native/*`, '-d', nativeStage], { stdio: 'pipe', timeout: 120000 });
const nativeSrc = path.join(nativeStage, 'runtimes/linux-x64/native');
let nativeCount = 0;
if (fs.existsSync(nativeSrc)) {
  const dst = path.join(FX, 'native');
  fs.mkdirSync(dst, { recursive: true });
  for (const f of fs.readdirSync(nativeSrc)) {
    fs.copyFileSync(path.join(nativeSrc, f), path.join(dst, f));
    fs.chmodSync(path.join(dst, f), 0o755);
    nativeCount++;
  }
}
fs.rmSync(nativeStage, { recursive: true, force: true });

// shim 库同时放到框架根：DllImportResolver（wpf-port 的 Win32ShimResolver）先在本程序集目录找，
// 再在框架目录找；放根目录最省事，env 里的 WPF_LINUX_WIN32_SHIM 是第二条保险。
const shimSrc = path.join(FX, 'native/libwpfwin32.so');
if (fs.existsSync(shimSrc)) fs.copyFileSync(shimSrc, path.join(FX, 'libwpfwin32.so'));

// WinForms 自绘用的 System.Drawing.Common：**必须**是 sdc-inject 注入过的构建
//   （pack 里的原件没有 IGraphics/IHdcContext 注入 ⇒ WinForms 的 DeviceContextHdcScope 派发失败，
//     ToolStrip/自绘控件全空白，实测见 c3 轮）。注入产物来自自建 SDC：
//     cd 40-build/system-drawing-common && dotnet build SystemDrawingCommon.Linux.csproj -c Release
//     sh 40-build/appliers/sdc-inject/apply.sh
//   有产物就盖上；没有就只告警（不静默：这条会直接让 WinForms 样本变空白，码 LDP-E-PACK-211）。
const sdcInjected = path.join(ROOT, '40-build/system-drawing-common/bin/Release/linux-x64/System.Drawing.Common.injected.dll');
const sdcDest = path.join(FX, 'System.Drawing.Common.dll');
if (fs.existsSync(sdcInjected)) {
  fs.copyFileSync(sdcInjected, sdcDest);
  console.log(`SDC 注入件已覆盖：${path.relative(ROOT, sdcInjected)} → System.Drawing.Common.dll`);
} else {
  console.warn('WARN  LDP-E-PACK-211 缺 sdc-inject 注入产物：WinForms 自绘（ToolStrip/控件文字）会空白；'
    + '先构建 40-build/system-drawing-common 并跑 sh 40-build/appliers/sdc-inject/apply.sh');
}

// 3) 自建原生件 + Win32 别名：**每次重装都必须补跑 install-shims.sh**
// 【为什么不能省】
//   a. 上面第 2 步从 nupkg 拷进 $FX 的 `libwpfwin32.so` 是**pack 构建时的发布快照**（旧件），
//      会把仓内刚构建好的 native-shim 盖回去 —— 部署位实际跑的不是最新 shim；
//   b. 第 2 步先 `rm -rf $FX` 重铺框架目录，$FX 根下那 53 条 Win32 别名软链
//      （USER32.dll → libwpfwin32.so 等，K-345）**随目录一起消失**；软链不进 nupkg，
//      只能由 install-shims.sh 重建。缺了它们，WinForms 的 [DllImport("USER32.dll")]
//      直接找不到库（K-014/K-345）。
//   ⇒ 这一步是重装的必要环节，不是可选优化：失败一律 fail()（码 LDP-E-PACK-212），绝不静默放过。
const shimsScript = path.join(ROOT, '40-build/install-shims.sh');
const shimsEnv = { ...process.env, FX, DOTNET_ROOT: DEST };
let shimsStdout = '';
try {
  shimsStdout = execFileSync('sh', [shimsScript], { env: shimsEnv, stdio: 'pipe', encoding: 'utf8', timeout: 120000 });
} catch (e) {
  const detail = `${e.stderr || ''}${e.stdout || ''}`.trim().split('\n').filter(Boolean).slice(0, 8).join('\n  ');
  fail('LDP-E-PACK-212',
    `重装运行时后 install-shims.sh 执行失败：自建 .so / Win32 别名没补上（WinForms 会找不到 USER32.dll 等，K-014/K-345）；`
    + `重跑：FX=${FX} DOTNET_ROOT=${DEST} sh ${path.relative(ROOT, shimsScript)}`
    + `\n  原始报错：\n  ${detail || e.message}`);
}
// 件数直接数脚本的输出行（"装入 <name>  (<n> 字节)"）；别名数按部署位实测口径数（find -lname 的等价物）
const shimsInstalled = (shimsStdout.match(/^装入 /gm) || []).length;
let aliasesInstalled = 0;
for (const f of fs.readdirSync(FX)) {
  try {
    if (fs.readlinkSync(path.join(FX, f)) === 'libwpfwin32.so') aliasesInstalled++;
  } catch { /* 非软链，跳过 */ }
}
for (const line of shimsStdout.split('\n').filter(Boolean)) console.log(`  ${line}`);
console.log(`install-shims: 自建 .so ${shimsInstalled} 个 + Win32 别名软链 ${aliasesInstalled} 条 → ${FX}`);

// 4) MOD-61/MOD-63：AT-SPI 桥的托管钩子（WinForms 控件名/角色只能从托管侧取）
// 【为什么必须是托管钩子】Marshal.GetIUnknownForObject 在 .NET on Linux 抛
//   PlatformNotSupportedException；WinForms 自己的 WM_GETOBJECT 路径又因缺
//   OLEAUT32!LoadRegTypeLib 崩 ⇒ 原生 shim 做不了 oleacc/IAccessible 替身。
//   为什么见 40-build/appliers/winforms-a11y/README.md。
// 有产物就装（install -m 644）；没有只告警不 fail：无 .NET SDK 的机器仍可装运行时，
// 只是 AT-SPI 树里 WinForms 控件名/角色缺失（不静默，码 LDP-E-PACK-213）。
const hookSrc = path.join(ROOT, '40-build/appliers/winforms-a11y/bin/Release/net10.0/winforms-a11y.dll');
const hookDest = path.join(FX, 'winforms-a11y.dll');
const hookInstalled = fs.existsSync(hookSrc);
if (hookInstalled) {
  execFileSync('install', ['-m', '644', hookSrc, hookDest], { stdio: 'pipe', timeout: 120000 });
  console.log(`MOD-61 托管钩子已装入：${hookDest}（${fs.statSync(hookDest).size} B）`);
} else {
  console.warn('WARN  LDP-E-PACK-213 缺 winforms-a11y 托管钩子：AT-SPI 树里 WinForms 控件名/角色会缺失；'
    + '先跑 node 40-build/appliers/winforms-a11y/build.mjs');
}

fs.writeFileSync(
  path.join(DEST, 'env.sh'),
  [
    '# 由 40-build/pack/install-runtime.mjs 生成（SAFE-017：用户目录安装，不提权）',
    `export DOTNET_ROOT=${DEST}`,
    `export PATH=${DEST}:$PATH`,
    `export LD_LIBRARY_PATH=${FX}/native:\${LD_LIBRARY_PATH:-}`,
    '# D-005：自产 pack 的 R2R 镜像在本机宿主上会 BadImageFormat，=1 时 WpfMediaInk 抛',
    '#   TypeInitializationException/BadImageFormatException（实测见 0c95be2）⇒ 与判据侧同口径关掉 R2R',
    'export DOTNET_ReadyToRun=0',
    '# P/Invoke 的 Win32 面映射到自产 shim（MOD-02/03）',
    `export WPF_LINUX_WIN32_SHIM=${FX}/libwpfwin32.so`,
    '# MOD-61/MOD-63：AT-SPI 桥的托管钩子（WinForms 控件名只能从托管侧取；见 40-build/appliers/winforms-a11y/README.md）',
    ...(hookInstalled
      ? [
        '# 幂等：`source` 两次不能变成 `<路径>:<路径>`（.NET 会当成两个钩子重复加载）。',
        '# 已含该路径就跳过，只在未挂载时前置一条。',
        `_LDP_STARTUP_HOOK="${FX}/winforms-a11y.dll"`,
        'case ":${DOTNET_STARTUP_HOOKS:-}:" in',
        '  *":$_LDP_STARTUP_HOOK:"*) ;;',
        '  *) export DOTNET_STARTUP_HOOKS="$_LDP_STARTUP_HOOK${DOTNET_STARTUP_HOOKS:+:$DOTNET_STARTUP_HOOKS}" ;;',
        'esac',
        'unset _LDP_STARTUP_HOOK',
        '# 不想要这个桥就 `unset DOTNET_STARTUP_HOOKS`（WPF 不受影响；WinForms 控件名会退化为空）',
      ]
      : [
        '# 托管钩子未安装（见 LDP-E-PACK-213），故不设 DOTNET_STARTUP_HOOKS；',
        '# 需要时先跑 node 40-build/appliers/winforms-a11y/build.mjs，再重跑本安装',
      ]),
    'unset DISPLAY 2>/dev/null || true',
    '',
  ].join('\n'),
  'utf8',
);

const manifest = {
  generated_by: '40-build/pack/install-runtime.mjs',
  dotnet_root: DEST,
  framework: 'Microsoft.WindowsDesktop.App',
  version: VER,
  source_nupkg: path.relative(ROOT, NUPKG),
  netcore_app: netcoreVer,
  files: fs.readdirSync(FX).filter((f) => f.endsWith('.dll')).length,
  natives: nativeCount,
};
fs.writeFileSync(path.join(DEST, 'install-manifest.json'), JSON.stringify(manifest, null, 2) + '\n', 'utf8');
console.log(`install-runtime: ${DEST} ← ${path.relative(ROOT, NUPKG)}（框架件 ${manifest.files} 个、原生件 ${nativeCount} 个、NETCore ${netcoreVer}）`);
console.log(`  source ${path.join(DEST, 'env.sh')} && ${DEST}/dotnet <应用>.dll`);
