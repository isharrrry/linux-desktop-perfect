#!/usr/bin/env node
/**
 * desensitize.mjs — 脱敏干跑/执行工具（默认 dry-run）。
 *
 * 规则唯一事实源：00-admin/脱敏规则.md 的 ```json desens-rules 块。
 * 本文件不硬编码任何真实产品名、私有路径、内网地址或可执行文件名。
 *
 * 用法：
 *   node 50-verify/tools/desensitize.mjs                 # dry-run 全仓报告
 *   node 50-verify/tools/desensitize.mjs --apply         # 真改（迁移期人工确认后）
 *   node 50-verify/tools/desensitize.mjs --category C1,C2
 *   node 50-verify/tools/desensitize.mjs --exclude '50-verify/external/**'
 *   node 50-verify/tools/desensitize.mjs --report /tmp/desens-dryrun.md
 *
 * 退出码：0 成功；1 参数/规则错误；2 --apply 幂等闸门拒绝；3 --apply 工作区不干净。
 */
import { execFileSync } from 'node:child_process';
import { createHash } from 'node:crypto';
import { readFileSync, writeFileSync, renameSync, existsSync } from 'node:fs';
import { dirname, basename, extname, join, resolve } from 'node:path';

const IMAGE_EXT = new Set(['.png', '.jpg', '.jpeg', '.gif', '.bmp', '.webp', '.svg', '.ico']);
const BINARY_EXT = new Set([
  '.dll', '.exe', '.so', '.pdb', '.zip', '.gz', '.ico', '.ttf', '.otf', '.woff', '.woff2',
  '.pfx', '.snk', '.a', '.o', '.bin', '.class', '.jar', '.nupkg',
]);

function usage(msg) {
  if (msg) console.error('ERROR: ' + msg);
  console.error('用法: node 50-verify/tools/desensitize.mjs [--apply] [--rules <md>] [--root <dir>]');
  console.error('       [--category C1,C2] [--exclude <glob>]... [--report <out.md>] [--skip-binary]');
  process.exit(1);
}

function parseArgs(argv) {
  const o = { apply: false, rules: '00-admin/脱敏规则.md', root: process.cwd(), categories: null, excludes: [], report: null, skipBinary: false, force: false };
  for (let i = 0; i < argv.length; i++) {
    const a = argv[i];
    const next = () => { if (i + 1 >= argv.length) usage('缺少参数值: ' + a); return argv[++i]; };
    switch (a) {
      case '--apply': o.apply = true; break;
      case '--rules': o.rules = next(); break;
      case '--root': o.root = resolve(next()); break;
      case '--category': o.categories = new Set(next().split(',').map(s => s.trim()).filter(Boolean)); break;
      case '--exclude': o.excludes.push(next()); break;
      case '--report': o.report = next(); break;
      case '--skip-binary': o.skipBinary = true; break;
      case '--force': o.force = true; break;
      case '-h': case '--help': usage(); break;
      default: usage('未知参数: ' + a);
    }
  }
  return o;
}

function loadRules(rulesPath) {
  if (!existsSync(rulesPath)) usage('规则文件不存在: ' + rulesPath);
  const raw = readFileSync(rulesPath, 'utf8');
  const m = raw.match(/```json desens-rules\s*\n([\s\S]*?)\n```/);
  if (!m) usage('规则文件缺少 ```json desens-rules 块: ' + rulesPath);
  let r;
  try { r = JSON.parse(m[1]); } catch (e) { usage('规则 JSON 解析失败: ' + e.message); }
  if (!Array.isArray(r.categories) || !r.categories.length) usage('规则 JSON 缺 categories');
  return r;
}

function globToRegExp(glob) {
  let s = glob.replace(/\\/g, '/');
  let re = '';
  for (let i = 0; i < s.length; i++) {
    const c = s[i];
    if (c === '*') {
      if (s[i + 1] === '*') { re += '.*'; i++; if (s[i + 1] === '/') i++; }
      else re += '[^/]*';
    } else if (c === '?') re += '[^/]';
    else re += c.replace(/[.+^${}()|[\]\\]/g, '\\$&');
  }
  return new RegExp('^' + re + '$');
}
const globCache = new Map();
function globMatch(path, glob) {
  if (!globCache.has(glob)) globCache.set(glob, globToRegExp(glob));
  return globCache.get(glob).test(path);
}
function anyGlob(path, globs) { return Array.isArray(globs) && globs.some(g => globMatch(path, g)); }

function gitFiles(root) {
  const out = execFileSync('git', ['ls-files', '-z'], { cwd: root, maxBuffer: 1 << 30 });
  return out.toString('utf8').split('\0').filter(Boolean);
}

function isBinaryBuf(buf) {
  const n = Math.min(buf.length, 8192);
  for (let i = 0; i < n; i++) if (buf[i] === 0) return true;
  return false;
}
function looksBinaryByExt(p) { return BINARY_EXT.has(extname(p).toLowerCase()); }

function addFlags(re, flags) {
  const f = new Set((flags || 'g').split(''));
  f.add('g'); f.delete('y');
  return [...f].join('');
}
function reFor(rule) {
  try { return new RegExp(rule.re, addFlags(rule.flags || 'g')); }
  catch (e) { usage(`规则正则非法 [${rule.re}]: ${e.message}`); }
}

function countMatches(text, rule) {
  const re = reFor(rule);
  let c = 0, m;
  while ((m = re.exec(text)) !== null) { c++; if (m.index === re.lastIndex) re.lastIndex++; if (c > 10_000_000) break; }
  return c;
}
function mask(s) {
  if (s == null) return '';
  if (s.length <= 2) return '*'.repeat(s.length);
  if (s.length <= 4) return s[0] + '***' + s[s.length - 1];
  return s.slice(0, 2) + '***' + s.slice(-2);
}
function sample(text, rule, width = 24) {
  const re = reFor(rule);
  const m = re.exec(text);
  if (!m) return '';
  const start = Math.max(0, m.index - width);
  const end = Math.min(text.length, m.index + m[0].length + width);
  const ctx = text.slice(start, end).replace(/\s+/g, ' ');
  const masked = ctx.split(m[0]).join('«' + mask(m[0]) + '»');
  return (start > 0 ? '…' : '') + masked + (end < text.length ? '…' : '');
}

/** 该规则的替换值：variants（按 pathGlob）优先，其次规则自身 to；返回 {manual,to} */
function resolveReplacement(cat, rule, file) {
  if (Array.isArray(cat.variants)) {
    for (const v of cat.variants) {
      if (v.pathGlob && anyGlob(file, v.pathGlob)) {
        if (v.manual) return { manual: true, to: rule.to || cat.replacement };
        return { manual: false, to: v.to ?? rule.to ?? cat.replacement };
      }
    }
  }
  const manual = anyGlob(file, cat.manualGlobs || []);
  return { manual, to: rule.to ?? cat.replacement };
}

function categoryHit(cat, file, text) {
  let occ = 0, manual = anyGlob(file, cat.manualGlobs || []);
  const samples = [];
  for (const rule of cat.rules) {
    const c = countMatches(text, rule);
    if (!c) continue;
    occ += c;
    const r = resolveReplacement(cat, rule, file);
    if (r.manual) manual = true;
    if (samples.length < 2) samples.push({ count: c, sample: sample(text, rule), to: r.to, manual: r.manual });
  }
  return { occ, manual, samples };
}

function applyCategories(text, file, categories, record) {
  let out = text, total = 0;
  for (const cat of categories) {
    if (anyGlob(file, cat.manualGlobs || [])) continue;
    for (const rule of cat.rules) {
      const r = resolveReplacement(cat, rule, file);
      if (r.manual) continue;
      if (r.to == null) continue;
      const re = reFor(rule);
      let c = 0;
      out = out.replace(re, (...args) => { c++; return typeof r.to === 'string' ? r.to.replace(/\$(\d)/g, (_, d) => args[+d] ?? '') : r.to; });
      if (c) { total += c; if (record) record[cat.id] = (record[cat.id] || 0) + c; }
    }
  }
  return { text: out, total };
}

function sha8(buf) { return createHash('sha256').update(buf).digest('hex').slice(0, 8); }
function sha256hex(buf) { return createHash('sha256').update(buf).digest('hex'); }

function fmtInt(n) { return n.toLocaleString('en-US'); }
function pct(n, d) { return d ? (100 * n / d).toFixed(2) + '%' : '0%'; }

function classifyImage(file, classes) {
  for (const c of classes) if (anyGlob(file, c.globs)) return c;
  return { id: 'other', label: '未分类（需人工判定）', action: 'review' };
}

function batchOf(file, isBin) {
  if (isBin) return 'B4';
  const e = extname(file).toLowerCase();
  if (e === '.md') return 'B1';
  if (['.sh', '.mjs', '.py', '.cs', '.c', '.h'].includes(e)) return 'B2';
  if (!e && file.startsWith('70-operate/启动器/')) return 'B2';
  return 'B3';
}

function main() {
  const opt = parseArgs(process.argv.slice(2));
  const rules = loadRules(resolve(opt.root, opt.rules));
  const root = opt.root;
  const cats = rules.categories
    .filter(c => !opt.categories || opt.categories.has(c.id))
    .sort((a, b) => (a.order ?? 999) - (b.order ?? 999));

  const files = gitFiles(root);
  const excluded = [];
  const tracked = [];
  for (const f of files) {
    if (anyGlob(f, ['.git/**', ...(rules.excludeDefault || [])]) || anyGlob(f, opt.excludes)) { excluded.push(f); continue; }
    tracked.push(f);
  }

  const catStats = {};
  for (const c of cats) catStats[c.id] = { id: c.id, label: c.label, textFiles: 0, textOcc: 0, binFiles: 0, binOcc: 0, manualFiles: 0, autoOcc: 0, ruleStats: c.rules.map(r => ({ re: r.re, files: 0, occ: 0, example: '' })), top: [] };
  const fileRows = [];
  const binRows = [];
  const imgFiles = [];
  const effective = {};
  const residual = {};
  let textScanned = 0, binScanned = 0, textAutoFiles = 0;
  let totalUnique = 0, totalManualOcc = 0;

  for (const f of tracked) {
    const abs = join(root, f);
    let buf;
    try { buf = readFileSync(abs); } catch { continue; }
    const isImg = IMAGE_EXT.has(extname(f).toLowerCase());
    const binBuf = isBinaryBuf(buf);
    const isBin = binBuf || looksBinaryByExt(f) || (isImg && extname(f).toLowerCase() !== '.svg');
    if (isImg) {
      let dims = '';
      if (!binBuf) {
        const m = buf.toString('utf8').match(/<svg[^>]*\bwidth="([^"]+)"[^>]*\bheight="([^"]+)"/i);
        if (m) dims = `${m[1]}x${m[2]}`;
      }
      imgFiles.push({ file: f, bytes: buf.length, sha8: sha8(buf), dims });
      if (isBin) continue; // 位图：只入截图清单，不做文本扫描
    }
    if (isBin) {
      binScanned++;
      if (opt.skipBinary) continue;
      const decodings = [['latin1', buf.toString('latin1')]];
      if (buf.length % 2 === 0) decodings.push(['utf16le', buf.toString('utf16le')]);
      for (const c of cats) {
        let occ = 0; const details = [];
        for (const rule of c.rules) {
          let best = 0, enc = '';
          for (const [name, s] of decodings) {
            if (s.indexOf('\\u0000') !== -1 && name === 'latin1') { /* no-op */ }
            const n = countMatches(s, rule);
            if (n > best) { best = n; enc = name; }
          }
          if (best) { occ += best; details.push({ re: rule.re, n: best, enc }); }
        }
        if (occ) {
          catStats[c.id].binFiles++; catStats[c.id].binOcc += occ;
          binRows.push({ file: f, category: c.id, occ, details, bytes: buf.length, sha8: sha8(buf) });
        }
      }
      continue;
    }

    textScanned++;
    const text = buf.toString('utf8');
    let fileOcc = 0, fileManual = anyGlob(f, rules.reportOnlyGlobs || []); const fileCats = [];
    for (const c of cats) {
      const hit = categoryHit(c, f, text);
      if (!hit.occ) continue;
      const st = catStats[c.id];
      st.textFiles++; st.textOcc += hit.occ;
      if (hit.manual) { st.manualFiles++; fileManual = true; } else st.autoOcc += hit.occ;
      if (hit.samples.length && !st.top.some(t => t.file === f)) st.top.push({ file: f, occ: hit.occ, sample: hit.samples[0].sample });
      for (const rs of st.ruleStats) {
        const n = countMatches(text, { re: rs.re, flags: c.rules.find(r => r.re === rs.re)?.flags || 'g' });
        if (n) { rs.files++; rs.occ += n; if (!rs.example) rs.example = sample(text, { re: rs.re, flags: c.rules.find(r => r.re === rs.re)?.flags || 'g' }); }
      }
      fileOcc += hit.occ; fileCats.push(c.id);
      if (fileManual && hit.manual) totalManualOcc += hit.occ;
    }
    if (fileOcc) {
      fileRows.push({ file: f, occ: fileOcc, cats: fileCats, manual: fileManual, batch: batchOf(f, false) });
      for (const c of fileCats) {
        const s = catStats[c].top;
        if (!s.some(t => t.file === f)) s.push({ file: f, occ: fileOcc, sample: '' });
      }
    }

    // 幂等/0 残留自检：对每个文件做内存替换（人工类别在 applyCategories 内跳过），再扫残余
    if (fileOcc) {
      textAutoFiles++;
      const rec = {};
      const r1 = applyCategories(text, f, cats, rec);
      totalUnique += r1.total;
      for (const [cid, n] of Object.entries(rec)) effective[cid] = (effective[cid] || 0) + n;
      for (const c of cats) {
        let skipped = anyGlob(f, c.manualGlobs || []);
        if (!skipped && Array.isArray(c.variants)) {
          for (const v of c.variants) if (v.manual && v.pathGlob && anyGlob(f, v.pathGlob)) { skipped = true; break; }
        }
        if (skipped) continue;
        let left = 0;
        for (const rule of c.rules) left += countMatches(r1.text, rule);
        if (left) residual[c.id] = (residual[c.id] || 0) + left;
        if (c.audit) for (const a of c.audit) residual[c.id] = (residual[c.id] || 0) + countMatches(r1.text, a);
      }
    }
  }

  for (const c of cats) catStats[c.id].top.sort((a, b) => b.occ - a.occ);

  // ---------- 截图清单 ----------
  const imgClasses = rules.screenshotClasses || [];
  const imgByClass = new Map();
  const imgByDir = new Map();
  for (const im of imgFiles) {
    const c = classifyImage(im.file, imgClasses);
    if (!imgByClass.has(c.id)) imgByClass.set(c.id, { cls: c, rows: [] });
    imgByClass.get(c.id).rows.push(im);
    const d = dirname(im.file);
    if (!imgByDir.has(d)) imgByDir.set(d, { files: 0, bytes: 0, rows: [] });
    const x = imgByDir.get(d); x.files++; x.bytes += im.bytes; x.rows.push(im);
  }
  const imgTotalBytes = imgFiles.reduce((a, b) => a + b.bytes, 0);
  const imgTotalFiles = imgFiles.length;

  // ---------- 分批 ----------
  const batchDefs = rules.batches || [];
  const batchStats = new Map(batchDefs.map(b => [b.id, { def: b, files: 0, occ: 0, manualFiles: 0, unique: 0, examples: [] }]));
  for (const row of fileRows) {
    const b = batchStats.get(row.batch); if (!b) continue;
    b.files++; b.occ += row.occ;
    if (row.manual) b.manualFiles++;
    if (b.examples.length < 3) b.examples.push(row.file);
    // 每文件的唯一替换数
    const abs = join(root, row.file);
    let buf; try { buf = readFileSync(abs); } catch { continue; }
    if (isBinaryBuf(buf)) continue;
    const rec = {};
    const r = applyCategories(buf.toString('utf8'), row.file, cats, rec);
    b.unique += r.total;
  }
  // 二进制归 B4
  if (batchStats.has('B4')) {
    const b4 = batchStats.get('B4');
    b4.files = new Set([...binRows.map(r => r.file), ...imgFiles.map(r => r.file)]).size;
    b4.occ = binRows.reduce((a, r) => a + r.occ, 0);
    b4.binFiles = new Set(binRows.map(r => r.file)).size;
    b4.imgFiles = imgTotalFiles;
  }

  // ---------- 路径重命名 ----------
  const renameRows = [];
  for (const rn of rules.pathRenames || []) {
    const matched = tracked.filter(f => f === rn.from || f.startsWith(rn.from.replace(/\/$/, '') + '/'));
    renameRows.push({ from: rn.from, to: rn.to, count: matched.length, sample: matched.slice(0, 3) });
  }

  // ---------- 报告 ----------
  const L = [];
  const now = new Date().toISOString().replace('T', ' ').replace(/\..*$/, 'Z');
  L.push('# 脱敏干跑报告（dry-run）');
  L.push('');
  L.push(`- 生成：${now}`);
  L.push(`- 仓库：${root}`);
  L.push(`- 规则源：${opt.rules}（schema=${rules.schema}，codeName=${rules.codeName}）`);
  L.push(`- 模式：${opt.apply ? '**APPLY**' : 'dry-run（只读）'}`);
  L.push(`- 范围：git 跟踪 ${files.length} 文件；扫描 ${tracked.length}；排除 ${excluded.length}；文本 ${textScanned}；二进制 ${binScanned}；图片 ${imgTotalFiles}`);
  L.push('');
  L.push('## 1. 汇总表（按类别）');
  L.push('');
  L.push('| 类别 | 标签 | 文本文件 | 文本处数 | 二进制文件 | 二进制处数 | 人工文件 | 可自动处数 |');
  L.push('|---|---|---:|---:|---:|---:|---:|---:|');
  for (const c of cats) {
    const s = catStats[c.id];
    L.push(`| ${c.id} | ${c.label} | ${s.textFiles} | ${fmtInt(s.textOcc)} | ${s.binFiles} | ${s.binOcc} | ${s.manualFiles} | ${fmtInt(s.autoOcc)} |`);
  }
  L.push('');
  L.push(`> 全仓「实际替换处数」（按顺序去重，仅自动文件）：**${fmtInt(totalUnique)}**；人工处理处数上限：${fmtInt(totalManualOcc)}。`);
  L.push('> C2 与 C1 有包含关系（exe 名内含产品名），「文本处数」为各规则独立命中，不可相加；实际替换以去重列为准。');
  L.push('');

  L.push('## 2. 类别明细（规则级读数 + 打码示例）');
  for (const c of cats) {
    const s = catStats[c.id];
    L.push('');
    L.push(`### ${c.id} ${c.label}`);
    L.push('');
    L.push('| 规则 | 文件数 | 处数 | 示例（打码） |');
    L.push('|---|---:|---:|---|');
    s.ruleStats.forEach((rs, i) => {
      if (!rs.files) return;
      L.push(`| r${i + 1} | ${rs.files} | ${fmtInt(rs.occ)} | ${rs.example.replace(/\|/g, '\\|')} |`);
    });
    if (s.top.length) {
      L.push('');
      L.push('Top 文件：');
      L.push('');
      L.push('| 文件 | 处数 | 示例（打码） |');
      L.push('|---|---:|---|');
      for (const t of s.top.slice(0, 10)) {
        let ex = t.sample;
        if (!ex) {
          const buf = readFileSync(join(root, t.file));
          const text = buf.toString('utf8');
          for (const rule of c.rules) { ex = sample(text, rule); if (ex) break; }
        }
        L.push(`| \`${t.file}\` | ${fmtInt(t.occ)} | ${(ex || '').replace(/\|/g, '\\|')} |`);
      }
    }
  }
  L.push('');
  L.push('### 2.9 逐文件命中表（file / 类别 / 处数 / 示例）');
  L.push('');
  L.push('| 文件 | 类别 | 处数（含重叠） | 批 | 人工 | 示例（打码） |');
  L.push('|---|---|---:|---|---|---|');
  for (const row of fileRows.slice().sort((a, b) => a.file.localeCompare(b.file))) {
    let ex = '';
    try {
      const t = readFileSync(join(root, row.file), 'utf8');
      outer: for (const cid of row.cats) {
        const c = cats.find(x => x.id === cid);
        for (const rule of c.rules) { ex = sample(t, rule); if (ex) break outer; }
      }
    } catch { /* ignore */ }
    L.push(`| \`${row.file}\` | ${row.cats.join(',')} | ${row.occ} | ${row.batch} | ${row.manual ? '是' : '否'} | ${ex.replace(/\|/g, '\\|')} |`);
  }
  L.push('');

  L.push('## 3. 截图清单');
  L.push('');
  const nonIco = imgFiles.filter(x => !x.file.toLowerCase().endsWith('.ico'));
  const nonIcoBytes = nonIco.reduce((a, b) => a + b.bytes, 0);
  L.push(`口径 A（任务书命令：png/jpg/jpeg/gif/bmp/webp/svg）：**${nonIco.length} 文件 / ${fmtInt(nonIcoBytes)} B**。`);
  L.push(`口径 B（含 .ico 图标资源）：**${imgTotalFiles} 文件 / ${fmtInt(imgTotalBytes)} B**。`);
  L.push('');
  L.push('### 3.1 按目录汇总');
  L.push('');
  L.push('| 目录 | 文件数 | 总字节 | 前 5 代表（sha8 / B） |');
  L.push('|---|---:|---:|---|');
  const dirRows = [...imgByDir.entries()].sort((a, b) => b[1].bytes - a[1].bytes);
  for (const [d, x] of dirRows) {
    const top = x.rows.slice().sort((a, b) => b.bytes - a.bytes).slice(0, 5).map(r => `${basename(r.file)} ${r.sha8}/${r.bytes}`).join('；');
    L.push(`| \`${d}\` | ${x.files} | ${fmtInt(x.bytes)} | ${top} |`);
  }
  L.push('');
  L.push('### 3.2 分类汇总（① 移出 / ② 可留 / ③ 移出）');
  L.push('');
  L.push('| 类 | 文件数 | 字节 | 占图片字节 | 处置 | 代表（sha8 / B） |');
  L.push('|---|---:|---:|---:|---|---|');
  const classOrder = ['ui-screenshot', 'icon-logo', 'pixel-fixture', 'diagram', 'upstream-resource', 'other'];
  for (const id of classOrder) {
    const x = imgByClass.get(id); if (!x) continue;
    const bytes = x.rows.reduce((a, b) => a + b.bytes, 0);
    const top = x.rows.slice().sort((a, b) => b.bytes - a.bytes).slice(0, 3).map(r => `${basename(r.file)} ${r.sha8}/${r.bytes}`).join('；');
    L.push(`| ${id}（${x.cls.label}） | ${x.rows.length} | ${fmtInt(bytes)} | ${pct(bytes, imgTotalBytes)} | ${x.cls.action} | ${top} |`);
  }
  L.push('');
  L.push('### 3.3 逐文件清单');
  L.push('');
  L.push('| 文件 | 字节 | sha8 | 类 | 处置 |');
  L.push('|---|---:|---|---|---|');
  for (const im of imgFiles.slice().sort((a, b) => a.file.localeCompare(b.file))) {
    const c = classifyImage(im.file, imgClasses);
    L.push(`| \`${im.file}\` | ${im.bytes} | ${im.sha8} | ${c.id} | ${c.action} |`);
  }
  L.push('');

  L.push('## 4. 二进制命中清单（只报告，不修改）');
  L.push('');
  if (!binRows.length) L.push('（无）');
  else {
    L.push('| 文件 | 类别 | 处数 | 编码 | 字节 | sha8 |');
    L.push('|---|---|---:|---|---:|---|');
    for (const br of binRows) {
      L.push(`| \`${br.file}\` | ${br.category} | ${br.occ} | ${[...new Set(br.details.map(d => d.enc))].join(',')} | ${br.bytes} | ${br.sha8} |`);
    }
  }
  L.push('');
  L.push('### 4.1 4 个微软框架 DLL（必须移出，改取件脚本）');
  L.push('');
  L.push('| 文件 | 字节 | sha256 |');
  L.push('|---|---:|---|');
  let dllBytes = 0;
  for (const d of rules.dlls || []) {
    const p = join(root, d.path);
    const ok = existsSync(p);
    const actual = ok ? readFileSync(p) : null;
    const actualSha = actual ? sha256hex(actual) : 'MISSING';
    dllBytes += d.bytes;
    L.push(`| \`${d.path}\` | ${fmtInt(d.bytes)} | ${d.sha256}（实测 ${actualSha.slice(0, 8)}${actualSha === d.sha256 ? '，一致' : ''}） |`);
  }
  L.push('');
  L.push(`> 4 件合计 **${fmtInt(dllBytes)} B**（${(dllBytes / 1048576).toFixed(1)} MiB）。`);
  L.push('');

  L.push('## 5. 分批方案（按实测）');
  L.push('');
  L.push('| 批 | 标签 | 命中文件 | 命中处数 | 人工文件 | 唯一替换处数 | 示例文件 |');
  L.push('|---|---|---:|---:|---:|---:|---|');
  for (const b of batchDefs) {
    const s = batchStats.get(b.id);
    L.push(`| ${b.id} | ${b.label} | ${s.files} | ${fmtInt(s.occ)} | ${s.manualFiles} | ${fmtInt(s.unique)} | ${s.examples.map(x => '`' + x + '`').join('；') || '—'} |`);
  }
  L.push('');
  for (const b of batchDefs) {
    L.push(`- **${b.id} ${b.label}** 人工复核点：${b.review.join('；')}`);
  }
  L.push('');

  L.push('## 6. 路径重命名清单（本任务只列不改）');
  L.push('');
  L.push('| 现路径 | 新路径 | 命中跟踪文件数 | 样例 |');
  L.push('|---|---|---:|---|');
  for (const r of renameRows) {
    L.push(`| \`${r.from}\` | \`${r.to}\` | ${r.count} | ${r.sample.map(x => '`' + x + '`').join('；') || '—'} |`);
  }
  L.push('');

  L.push('## 7. 幂等 / 0 残留自检（仅自动文件）');
  L.push('');
  let idemOk = true;
  for (const c of cats) {
    const left = residual[c.id] || 0;
    if (left > 0) idemOk = false;
    L.push(`- ${c.id}: 二次扫描残留 ${left} 处 ${left > 0 ? '**FAIL**' : 'PASS'}`);
  }
  L.push('');
  L.push(`**结论：${idemOk ? 'PASS（替换结果不再命中源规则）' : 'FAIL（替换值命中了源规则，需修规则）'}**`);
  L.push('');
  L.push(`- 排除清单（${excluded.length}）：${excluded.slice(0, 20).map(x => '`' + x + '`').join('；') || '—'}${excluded.length > 20 ? ' …' : ''}`);
  L.push('');

  L.push('## 8. 白名单与例外（从规则文件读取，工具不硬编码）');
  L.push('');
  L.push('### 8.1 白名单（不替换）');
  L.push('');
  L.push('| ID | 模式 | 理由 |');
  L.push('|---|---|---|');
  for (const w of rules.whitelist || []) L.push(`| ${w.id} | \`${w.re.replace(/\|/g, '\\|')}\` | ${w.why} |`);
  L.push('');
  L.push('### 8.2 例外（只报告，必须人工处理）');
  L.push('');
  L.push('| ID | 位置 | 行/范围 | 理由 |');
  L.push('|---|---|---|---|');
  for (const x of rules.exceptions || []) L.push(`| ${x.id} | \`${x.file}\` | ${x.lines} | ${x.why} |`);
  L.push('');

  const scrubRe = (rules.scrubPatterns || []).map(p => new RegExp(p, 'g'));
  const scrub = (s) => scrubRe.reduce((acc, re) => acc.replace(re, '«REDACTED»'), s);
  const report = scrub(L.join('\n'));
  if (opt.report) writeFileSync(opt.report, report + '\n');

  if (opt.apply) {
    if (!idemOk) { console.error('APPLY 拒绝：幂等自检 FAIL'); process.exit(2); }
    const dirty = execFileSync('git', ['status', '--porcelain'], { cwd: root }).toString('utf8').trim();
    if (dirty && !opt.force) { console.error('APPLY 拒绝：工作区不干净（用 --force 覆盖）'); process.exit(3); }
    let changed = 0;
    for (const row of fileRows) {
      if (row.manual) continue;
      const abs = join(root, row.file);
      const buf = readFileSync(abs);
      const before = buf.toString('utf8');
      const r = applyCategories(before, row.file, cats, {});
      if (r.text !== before) {
        const tmp = abs + '.desens.tmp';
        writeFileSync(tmp, r.text);
        renameSync(tmp, abs);
        changed++;
      }
    }
    console.error(`APPLY：已改 ${changed} 个文件（人工文件 ${fileRows.filter(r => r.manual).length} 个未动）`);
  } else {
    process.stdout.write(report + '\n');
  }
}

main();
