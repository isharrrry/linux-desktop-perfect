#!/usr/bin/env node
// 第三方许可覆盖检查器
//
// 口径：`git ls-files` 里的「入库二进制」= 扩展名 .dll/.so/.exe/.dylib 的件
//   + 无扩展名但文件头是 ELF（0x7f ELF）或 PE（MZ）的件。
// 判定：每一件都必须在 THIRD-PARTY-NOTICE.md §2 里有**逐字路径**的行，且该行的
//   字节数与 sha256 必须与工作树实际文件一致。缺一 / 漂移一个即 rc=1。
//
// 用法：
//   node 50-verify/contract/check-third-party.mjs            # 覆盖 + sha256 对拍
//   node 50-verify/contract/check-third-party.mjs --no-sha   # 只查覆盖（新增件尚未定 sha 时）
//   node 50-verify/contract/check-third-party.mjs --json 50-verify/读数/contract
// 退出码：0 = 齐；1 = 缺失/漂移/字节数不符；2 = 环境问题（不在 git 仓、找不到 NOTICE）
import fs from 'node:fs';
import path from 'node:path';
import crypto from 'node:crypto';
import { spawnSync } from 'node:child_process';
import { fileURLToPath } from 'node:url';

const HERE = path.dirname(fileURLToPath(import.meta.url));
const ROOT = path.resolve(HERE, '../..');
const argv = process.argv.slice(2);
const flag = (name) => argv.includes('--' + name);
const opt = (name, def) => {
  const i = argv.indexOf('--' + name);
  return i >= 0 && argv[i + 1] ? argv[i + 1] : def;
};

const NOTICE = path.resolve(ROOT, opt('notice', 'THIRD-PARTY-NOTICE.md'));
const CHECK_SHA = !flag('no-sha');
const JSON_DIR = opt('json', null);

if (!fs.existsSync(NOTICE)) {
  console.error(`ERROR 找不到 ${path.relative(ROOT, NOTICE)}（先补 THIRD-PARTY-NOTICE.md）`);
  process.exit(2);
}

const ls = spawnSync('git', ['ls-files', '-z'], { cwd: ROOT, encoding: 'utf8' });
if (ls.status !== 0) {
  console.error(`ERROR git ls-files 失败：${(ls.stderr || '').trim() || 'not a git repository'}`);
  process.exit(2);
}
const tracked = ls.stdout.split('\0').filter(Boolean);

const BIN_EXT = /\.(dll|so|exe|dylib)$/i;
function isBinary(rel) {
  if (BIN_EXT.test(rel)) return { binary: true, why: 'ext' };
  let fd;
  try {
    fd = fs.openSync(path.join(ROOT, rel), 'r');
    const buf = Buffer.alloc(4);
    const n = fs.readSync(fd, buf, 0, 4, 0);
    if (n < 4) return { binary: false, why: '' };
    if (buf[0] === 0x7f && buf[1] === 0x45 && buf[2] === 0x4c && buf[3] === 0x46) return { binary: true, why: 'elf' };
    if (buf[0] === 0x4d && buf[1] === 0x5a) return { binary: true, why: 'pe' };
    return { binary: false, why: '' };
  } catch {
    return { binary: false, why: '' };
  } finally {
    if (fd !== undefined) fs.closeSync(fd);
  }
}

const sha256 = (rel) => crypto.createHash('sha256').update(fs.readFileSync(path.join(ROOT, rel))).digest('hex');
const bytes = (rel) => fs.statSync(path.join(ROOT, rel)).size;

const noticeText = fs.readFileSync(NOTICE, 'utf8');
const noticeLines = noticeText.split('\n');

// NOTICE §2 的行格式：| # | `path` | 361472 | `sha256` | 组件 | 处置 |
function findRow(rel) {
  for (const line of noticeLines) {
    if (!line.includes('`' + rel + '`')) continue;
    const m = line.match(/\|\s*(\d+)\s*\|\s*`[^`]+`\s*\|\s*(\d+)\s*\|\s*`([0-9a-f]{64})`\s*\|/);
    if (m) return { line, bytes: Number(m[2]), sha: m[3] };
    return { line, bytes: null, sha: null }; // 命中路径但行格式不对
  }
  return null;
}

const binaries = [];
for (const rel of tracked) {
  const r = isBinary(rel);
  if (r.binary) binaries.push({ rel, why: r.why });
}

const missing = [];
const badFormat = [];
const byteDrift = [];
const shaDrift = [];
const ok = [];

for (const { rel } of binaries) {
  const row = findRow(rel);
  if (!row) { missing.push(rel); continue; }
  if (row.bytes === null) { badFormat.push(rel); continue; }
  const realBytes = bytes(rel);
  if (row.bytes !== realBytes) byteDrift.push({ rel, notice: row.bytes, real: realBytes });
  if (CHECK_SHA) {
    const realSha = sha256(rel);
    if (row.sha !== realSha) shaDrift.push({ rel, notice: row.sha, real: realSha });
  }
  ok.push(rel);
}

const licDir = path.join(ROOT, '00-admin', 'licenses');
const licFiles = fs.existsSync(licDir) ? fs.readdirSync(licDir) : [];
const licWithSpdx = licFiles.filter((f) => {
  if (f === 'README.md') return false;
  const head = fs.readFileSync(path.join(licDir, f), 'utf8').split('\n', 1)[0] || '';
  return /^SPDX-License-Identifier:\s*\S+/.test(head);
});

const verdict = missing.length || badFormat.length || byteDrift.length || shaDrift.length ? 'FAIL' : 'OK';
const lines = [
  `git ls-files: ${tracked.length} 件 / 入库二进制: ${binaries.length} 件 ` +
    `(dll·so·exe·dylib ${binaries.filter((b) => b.why === 'ext').length} / ELF ${binaries.filter((b) => b.why === 'elf').length} / PE ${binaries.filter((b) => b.why === 'pe').length})`,
  `NOTICE 命中: ${binaries.length - missing.length - badFormat.length}/${binaries.length}`,
  `字节数一致: ${binaries.length - missing.length - badFormat.length - byteDrift.length}` +
    (byteDrift.length ? ` / 不符 ${byteDrift.length}` : ''),
  CHECK_SHA
    ? `sha256 一致: ${ok.length - shaDrift.length}` + (shaDrift.length ? ` / 不符 ${shaDrift.length}` : '')
    : 'sha256: 跳过（--no-sha）',
  `00-admin/licenses/: ${licFiles.length} 个文件（带首行 SPDX: ${licWithSpdx.length}；索引 README.md 除外）`,
  `verdict=${verdict}`,
];

for (const rel of missing) console.error(`MISSING  ${rel}  —— NOTICE §2 无此行（入库二进制必须逐件声明）`);
for (const rel of badFormat) console.error(`BADROW   ${rel}  —— 命中行缺「| # | \`path\` | 字节 | \`sha256\` |」格式，无法对拍`);
for (const d of byteDrift) console.error(`BYTES    ${d.rel}  —— NOTICE ${d.notice} B ≠ 实际 ${d.real} B`);
for (const d of shaDrift) console.error(`SHA256   ${d.rel}  —— NOTICE ${d.notice} ≠ 实际 ${d.real}`);

console.log(lines.join('\n'));

if (JSON_DIR) {
  const dir = path.resolve(ROOT, JSON_DIR);
  fs.mkdirSync(dir, { recursive: true });
  const out = path.join(dir, 'check-third-party.json');
  fs.writeFileSync(
    out,
    JSON.stringify(
      {
        generated_at: new Date().toISOString(),
        verdict,
        tracked: tracked.length,
        binaries: binaries.map((b) => b.rel),
        ok,
        missing,
        bad_format: badFormat,
        byte_drift: byteDrift,
        sha_drift: shaDrift,
        licenses: { files: licFiles.length, with_spdx_first_line: licWithSpdx.length },
      },
      null,
      2,
    ) + '\n',
  );
  console.log(`JSON: ${path.relative(ROOT, out)}`);
}

process.exit(verdict === 'OK' ? 0 : 1);
