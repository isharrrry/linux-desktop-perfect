#!/usr/bin/env node
// 版本登记校验器：#版本登记校验器
// 读 40-build/versions.lock（schema ldp-versions/1），对每条做**实测比对**。
// 版本值一律从钉点文件/系统读出，再与 lock 里的值比；本脚本不重复定义任何版本号。
// 用法：
//   node 50-verify/versions/check-versions.mjs
//   LDP_FX=<部署位 FX 目录> LDP_CL_A_PKG=<cl-a 包目录> LDP_CL_A_APP=<客户安装目录> \
//     node 50-verify/versions/check-versions.mjs
// 输出：`PASS n / FAIL m / SKIP k` + 每项一行 + skipped 清单；任一 FAIL ⇒ rc=1。
// SKIP 只用于「本机取不到该读数」（客户包/安装目录缺失、部署位缺失、客户件缺失），不计失败。
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import crypto from 'node:crypto';
import { spawnSync } from 'node:child_process';
import { fileURLToPath } from 'node:url';

const HERE = path.dirname(fileURLToPath(import.meta.url));
const ROOT = path.resolve(HERE, '../..');
const LOCK = path.join(ROOT, '40-build/versions.lock');
const PROPS = path.join(ROOT, '40-build/Directory.Packages.props');
const CECIL_CSPROJ = path.join(ROOT, '40-build/appliers/gong-dnd/gong-dnd.csproj');

const FX = process.env.LDP_FX || path.join(os.homedir(), '.local/share/ldp/dotnet/shared/Microsoft.WindowsDesktop.App/10.0.11');
const CL_A_PKG = process.env.LDP_CL_A_PKG || path.join(os.homedir(), 'clients/cl-a/pkg');
// 客户安装目录：刻意不给缺省（同《cl-a-复现说明》的 CL_A_ROOT 口径），未设则相关项计 SKIP
const CL_A_APP = process.env.LDP_CL_A_APP || '';

// ---------------------------------------------------------------- 最小 YAML 读取
// 只吃本仓 versions.lock 的固定形态（顶层标量 + entries 列表 + 每条一组标量），不引外部依赖。
function unquote(v) {
  const s = String(v == null ? '' : v).trim();
  if ((s.startsWith('"') && s.endsWith('"')) || (s.startsWith("'") && s.endsWith("'"))) return s.slice(1, -1);
  if (s === 'null' || s === '~') return null;
  return s;
}

function parseLock(text) {
  const meta = {};
  const entries = [];
  let cur = null;
  for (const raw of text.split('\n')) {
    const line = raw.replace(/\s+$/, '');
    if (!line.trim() || line.trim().startsWith('#')) continue;
    const item = /^\s*-\s+([A-Za-z0-9_-]+):\s*(.*)$/.exec(line);
    if (item) {
      cur = { [item[1]]: unquote(item[2]) };
      entries.push(cur);
      continue;
    }
    const kv = /^\s+([A-Za-z0-9_-]+):\s*(.*)$/.exec(line);
    if (kv && cur) {
      cur[kv[1]] = unquote(kv[2]);
      continue;
    }
    const top = /^([A-Za-z0-9_-]+):\s*(.*)$/.exec(line);
    if (top) {
      if (top[1] === 'entries') cur = null;
      else meta[top[1]] = unquote(top[2]);
    }
  }
  return { meta, entries };
}

// ---------------------------------------------------------------- 读数工具
function run(cmd, args) {
  const r = spawnSync(cmd, args, { encoding: 'utf8', timeout: 20000 });
  if (r.error) return { ok: false, out: '', err: String(r.error.message || r.error) };
  return { ok: r.status === 0, out: `${r.stdout || ''}${r.stderr || ''}`.trim() };
}

function readField(file, re, label) {
  if (!fs.existsSync(file)) return { ok: false, why: `钉点文件缺失：${label}` };
  const m = re.exec(fs.readFileSync(file, 'utf8'));
  if (!m) return { ok: false, why: `钉点字段缺失：${label}` };
  return { ok: true, value: m[1].trim() };
}

const propsProp = (name) => readField(PROPS, new RegExp(`<${name}>\\s*([^<]+?)\\s*</${name}>`), `${path.basename(PROPS)} <${name}>`);
const propsPackage = (id) => readField(PROPS, new RegExp(`<PackageVersion\\s+Include="${id}"\\s+Version="([^"]+)"`), `${path.basename(PROPS)} PackageVersion ${id}`);

function sha256(file) {
  return crypto.createHash('sha256').update(fs.readFileSync(file)).digest('hex');
}

function dpkgVersion(pkg) {
  const r = run('dpkg-query', ['-W', "-f=${Version}\n", pkg]);
  if (!r.ok) return { ok: false, why: `dpkg-query 查不到 ${pkg}` };
  const v = r.out.split('\n').map((s) => s.trim()).filter(Boolean)[0];
  return v ? { ok: true, value: v } : { ok: false, why: `dpkg-query 返回空：${pkg}` };
}

function commandPath(bin) {
  const r = run('sh', ['-c', `command -v ${bin}`]);
  return r.ok && r.out ? r.out.split('\n')[0].trim() : '';
}

function fcHasFamily(family) {
  const r = run('fc-list', []);
  if (!r.ok) return { ok: false, why: 'fc-list 不可用' };
  const hit = r.out.split('\n').filter((l) => l.includes(family));
  return hit.length ? { ok: true, value: String(hit.length) } : { ok: false, why: `fc-list 未命中家族 ${family}` };
}

// 客户包 *.deps.json 里按「包名/版本」取实际版本（不预设版本值）
function depsJsonVersion(dir, pkg) {
  if (!fs.existsSync(dir)) return { ok: false, why: `客户包目录不存在：${path.basename(dir)}（可用 LDP_CL_A_PKG 指定）` };
  const files = fs.readdirSync(dir).filter((n) => n.endsWith('.deps.json'));
  if (!files.length) return { ok: false, why: `${path.basename(dir)} 无 deps.json` };
  const re = new RegExp(`"${pkg.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')}/([^"/]+)"`);
  for (const f of files) {
    const m = re.exec(fs.readFileSync(path.join(dir, f), 'utf8'));
    if (m) return { ok: true, value: m[1], where: f };
  }
  return { ok: false, why: `${files.length} 份 deps.json 均未出现 ${pkg}` };
}

// ---------------------------------------------------------------- 各类实测
// 返回 {ok:true, actual, src, extra} / {ok:false, why} / {skip:true, why}
const MEASURE = {
  // ① 基线 + ⑥ 工具
  Ubuntu: () => {
    const f = '/etc/os-release';
    if (!fs.existsSync(f)) return { skip: true, why: '/etc/os-release 不存在' };
    const m = /^VERSION="([0-9]+\.[0-9]+\.[0-9]+)/m.exec(fs.readFileSync(f, 'utf8'));
    return m ? { ok: true, actual: m[1], src: '/etc/os-release' } : { skip: true, why: '/etc/os-release 无 VERSION 三元组' };
  },
  'Linux kernel': () => {
    const r = run('uname', ['-r']);
    return r.ok ? { ok: true, actual: r.out, src: 'uname -r' } : { skip: true, why: r.err || 'uname 不可用' };
  },
  glibc: () => {
    const r = run('ldd', ['--version']);
    if (!r.ok) return { skip: true, why: r.err || 'ldd 不可用' };
    const first = r.out.split('\n')[0];
    const m = /(\d+\.\d+)$/.exec(first);
    return m ? { ok: true, actual: m[1], src: 'ldd --version' } : { skip: true, why: `ldd 输出无法解析：${first}` };
  },
  binutils: () => {
    const r = run('ld', ['--version']);
    if (!r.ok) return { skip: true, why: r.err || 'ld 不可用' };
    const first = r.out.split('\n')[0];
    const m = /(\d+\.\d+(?:\.\d+)?)\s*$/.exec(first);
    return m ? { ok: true, actual: m[1], src: 'ld --version' } : { skip: true, why: `ld 输出无法解析：${first}` };
  },
  gcc: () => {
    const full = run('gcc', ['-dumpfullversion']);
    const short = run('gcc', ['-dumpversion']);
    if (!full.ok && !short.ok) return { skip: true, why: full.err || 'gcc 不可用' };
    return { ok: true, actual: (full.ok ? full.out : short.out).split('\n')[0].trim(), src: 'gcc -dumpfullversion / -dumpversion' };
  },
  node: () => {
    if (!commandPath('node')) return { skip: true, why: 'node 未安装' };
    const r = run('node', ['--version']);
    return r.ok ? { ok: true, actual: r.out.replace(/^v/, ''), src: 'node --version' } : { skip: true, why: 'node --version 失败' };
  },
  python3: () => {
    const d = dpkgVersion('python3.10');
    return d.ok ? { ok: true, actual: d.value, src: 'dpkg-query python3.10' } : { skip: true, why: d.why };
  },
  xdotool: () => {
    const d = dpkgVersion('xdotool');
    return d.ok ? { ok: true, actual: d.value, src: 'dpkg-query xdotool' } : { skip: true, why: d.why };
  },
  Xvfb: () => {
    const d = dpkgVersion('xvfb');
    return d.ok ? { ok: true, actual: d.value, src: 'dpkg-query xvfb' } : { skip: true, why: d.why };
  },
  ImageMagick: () => {
    const d = dpkgVersion('imagemagick');
    return d.ok ? { ok: true, actual: d.value, src: 'dpkg-query imagemagick' } : { skip: true, why: d.why };
  },

  // ② 运行时
  'dotnet SDK': () => {
    const r = run('dotnet', ['--version']);
    return r.ok ? { ok: true, actual: r.out.split('\n')[0].trim(), src: 'dotnet --version' } : { skip: true, why: r.err || 'dotnet 不可用' };
  },
  'Microsoft.WindowsDesktop.App': () => {
    const p = propsProp('WindowsDesktopPackVersion');
    if (!p.ok) return { ok: false, why: p.why };
    const dir = path.basename(FX);
    const extra = fs.existsSync(FX) ? (dir === p.value ? '' : `部署位目录名 ${dir} ≠ ${p.value}`) : '部署位不存在，只做钉点比对';
    return { ok: true, actual: p.value, src: `${path.basename(PROPS)} <WindowsDesktopPackVersion>`, extra };
  },
  'Microsoft.WindowsDesktop.App.Ref': () => {
    const p = propsProp('WindowsDesktopPackVersion');
    if (!p.ok) return { ok: false, why: p.why };
    const refRoot = path.join(os.homedir(), '.nuget/packages/microsoft.windowsdesktop.app.ref');
    const extra = !fs.existsSync(refRoot)
      ? 'NuGet ref 包目录缺失，只做钉点比对'
      : fs.readdirSync(refRoot).includes(p.value)
        ? ''
        : `NuGet ref 目录无 ${p.value}`;
    return { ok: true, actual: p.value, src: `${path.basename(PROPS)} <WindowsDesktopPackVersion>`, extra };
  },
  RID: () => {
    const p = propsProp('RuntimeIdentifier');
    return p.ok ? { ok: true, actual: p.value, src: `${path.basename(PROPS)} <RuntimeIdentifier>` } : { ok: false, why: p.why };
  },
  TFM: () => {
    const p = propsProp('TargetFramework');
    return p.ok ? { ok: true, actual: p.value, src: `${path.basename(PROPS)} <TargetFramework>` } : { ok: false, why: p.why };
  },

  // ③ 托管依赖
  SkiaSharp: () => {
    const p = propsPackage('SkiaSharp');
    return p.ok ? { ok: true, actual: p.value, src: `${path.basename(PROPS)} PackageVersion SkiaSharp` } : { ok: false, why: p.why };
  },
  'Dirkster.AvalonDock': () => {
    const d = depsJsonVersion(CL_A_PKG, 'Dirkster.AvalonDock');
    if (!d.ok) return { skip: true, why: d.why };
    return { ok: true, actual: d.value, src: `deps.json（${path.basename(CL_A_PKG)}/${d.where}）` };
  },
  ScottPlot: () => {
    const d = depsJsonVersion(CL_A_PKG, 'ScottPlot');
    if (!d.ok) return { skip: true, why: d.why };
    return { ok: true, actual: d.value, src: `deps.json（${path.basename(CL_A_PKG)}/${d.where}）` };
  },
  'Mono.Cecil': () => {
    const r = readField(CECIL_CSPROJ, /<PackageReference\s+Include="Mono\.Cecil"\s+Version="([^"]+)"/, 'gong-dnd.csproj PackageReference Mono.Cecil');
    return r.ok ? { ok: true, actual: r.value, src: '40-build/appliers/gong-dnd/gong-dnd.csproj' } : { ok: false, why: r.why };
  },
  'GongSolutions.Wpf.DragDrop': () => {
    const cands = [
      CL_A_APP ? path.join(CL_A_APP, 'GongSolutions.Wpf.DragDrop.dll') : '',
      path.join(CL_A_PKG, 'GongSolutions.Wpf.DragDrop.dll'),
    ].filter(Boolean);
    const dll = cands.find((p) => fs.existsSync(p));
    if (!dll) {
      return {
        skip: true,
        why: CL_A_APP
          ? `客户安装目录与客户包内均无 GongSolutions.Wpf.DragDrop.dll`
          : '客户安装目录未提供（LDP_CL_A_APP 未设），客户包内也无此件',
      };
    }
    const utf16 = fs.readFileSync(dll).toString('utf16le');
    // 只用「预发布版本」形态的通用正则取实测值；登记值是否命中由主流程统一比对
    const m = /(\d+\.\d+\.\d+-[a-z]+\.[0-9]+)/.exec(utf16);
    return m ? { ok: true, actual: m[1], src: 'PE 版本资源（utf16）' } : { ok: false, why: 'PE 版本资源里找不到「x.y.z-tag.n」形态的预发布版本' };
  },
};

const FONT_PKG = {
  'Noto Sans CJK SC': 'fonts-noto-cjk',
  'DejaVu Sans': 'fonts-dejavu-core',
  'Liberation Sans': 'fonts-liberation',
};

function measure(entry) {
  const name = entry.name;
  if (name === 'jq') {
    // 登记为「未安装」时，缺命令 = PASS、有命令 = FAIL（由主流程按登记值比对）
    return { ok: true, actual: commandPath('jq') ? '已安装' : '未安装', src: 'command -v jq' };
  }
  if (entry.kind === 'system-lib') {
    const d = dpkgVersion(name);
    return d.ok ? { ok: true, actual: d.value, src: `dpkg-query ${name}` } : { ok: false, why: d.why };
  }
  if (entry.kind === 'font') {
    const pkg = FONT_PKG[name];
    if (!pkg) return { skip: true, why: `无家族→包映射：${name}` };
    const d = dpkgVersion(pkg);
    if (!d.ok) return { ok: false, why: d.why };
    const f = fcHasFamily(name);
    if (!f.ok) return { ok: false, why: f.why };
    return { ok: true, actual: d.value, src: `dpkg-query ${pkg} + fc-list`, extra: `fc-list 命中 ${f.value} 条` };
  }
  if (entry.kind === 'deployed-binary') {
    if (!fs.existsSync(FX)) return { skip: true, why: `部署位不存在（可用 LDP_FX 指定）` };
    const f = path.join(FX, name);
    if (!fs.existsSync(f)) return { skip: true, why: `部署位缺件：${name}` };
    return { ok: true, actual: sha256(f), src: `sha256 ${name}`, extra: `${fs.statSync(f).size} B` };
  }
  const m = MEASURE[name];
  if (!m) return { skip: true, why: `无检法（kind=${entry.kind}）` };
  return m();
}

// ---------------------------------------------------------------- 主流程
if (!fs.existsSync(LOCK)) {
  console.error(`check-versions: 缺 ${path.relative(ROOT, LOCK)}`);
  process.exit(2);
}
const { meta, entries } = parseLock(fs.readFileSync(LOCK, 'utf8'));
if (meta.schema !== 'ldp-versions/1') {
  console.error(`check-versions: schema 应为 ldp-versions/1，实测 ${meta.schema}`);
  process.exit(2);
}
if (!entries.length) {
  console.error('check-versions: entries 为空');
  process.exit(2);
}

const rows = entries.map((e) => {
  const m = measure(e);
  const want = String(e.version);
  if (!m || m.skip) return { name: e.name, kind: e.kind, status: 'SKIP', want, got: '', why: (m && m.why) || '取不到读数' };
  if (!m.ok) return { name: e.name, kind: e.kind, status: 'FAIL', want, got: '', why: m.why };
  const got = String(m.actual);
  const expected = e.kind === 'deployed-binary' ? String(e.sha256) : want;
  const pass = got === expected;
  return {
    name: e.name,
    kind: e.kind,
    status: pass ? 'PASS' : 'FAIL',
    want: expected,
    got,
    src: m.src,
    extra: m.extra || '',
    why: pass ? '' : `期望 ${expected} / 实测 ${got}（${m.src}）`,
  };
});

const pass = rows.filter((r) => r.status === 'PASS');
const fail = rows.filter((r) => r.status === 'FAIL');
const skip = rows.filter((r) => r.status === 'SKIP');

const pad = (s, n) => {
  const w = [...String(s)].reduce((a, ch) => a + (ch.charCodeAt(0) > 0x2e80 ? 2 : 1), 0);
  return String(s) + ' '.repeat(Math.max(0, n - w));
};

console.log(`PASS ${pass.length} / FAIL ${fail.length} / SKIP ${skip.length}   （schema=${meta.schema}，条目 ${entries.length}）`);
for (const r of rows) {
  const right =
    r.status === 'SKIP'
      ? `跳过：${r.why}`
      : `${r.got}${r.extra ? `（${r.extra}）` : ''}${r.status === 'FAIL' ? `  ← ${r.why}` : ''}`;
  console.log(`[${r.status}] ${pad(r.name, 34)}${pad(r.kind, 17)}${right}`);
}
if (skip.length) {
  console.log(`\nskipped（${skip.length}）：`);
  for (const r of skip) console.log(`  - ${r.name}：${r.why}`);
} else {
  console.log('\nskipped（0）：无');
}
if (fail.length) {
  console.log(`\nFAIL 明细（${fail.length}）：`);
  for (const r of fail) console.log(`  - ${r.name}（${r.kind}）：${r.why}`);
}
process.exit(fail.length ? 1 : 0);
