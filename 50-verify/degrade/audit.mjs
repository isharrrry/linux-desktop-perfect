#!/usr/bin/env node
// ACC-030：缺陷册核对（编号/现象/影响面/判据/状态 + 表头白名单 + 每行列数）
import fs from 'node:fs';
import { finish, abs, exists } from '../lib/run.mjs';

const started = Date.now();
const rel = '70-operate/已知坑清单.md';
if (!exists(rel)) {
  finish({ acc: 'ACC-030', started, verdict: 'FAIL', expectRef: 'ACC-030：缺陷册四要素齐全', diff: [`缺被测对象：${rel}`], env: {} });
}
const lines = fs.readFileSync(abs(rel), 'utf8').split('\n');

// 表头白名单（表头字符串漂移即 FAIL）：
// - 五列 = 现行口径，见 AGENTS.md §2 第 10 条；新增/现行缺陷表必须用它
// - 六列 = app-s §2 历史表（2026-11-30 收敛前的老格式），只读、不再扩展
const HDR_CANON = ['ID', '现象', '影响面', '判据/依据', '结论/状态'];
const HDR_LEGACY = ['编号', '项', '触发条件', '返回/行为', '判据', '状态'];
const WHITELIST = new Map([
  [HDR_CANON.join(' | '), { name: 'canonical-5', cols: HDR_CANON, fields: [[1, '现象'], [2, '影响面'], [3, '判据/依据'], [4, '结论/状态']] }],
  [HDR_LEGACY.join(' | '), { name: 'legacy-6', cols: HDR_LEGACY, fields: [[1, '项'], [2, '触发条件'], [3, '返回/行为'], [4, '判据']] }],
]);
const ID_CELL = /^(?:编号|ID|Id|id|序号)$/;
const isSep = (l) => /^\|[\s:|-]+\|?\s*$/.test(l);

const bad = [];
const tables = [];
let table = null; // 当前所在表：{ spec, kind, headerLine }
// 缺陷条目 = 每个编号的**首次出现**（定义行）；同编号后续再出现（附录/引用表）不算条目
const seen = new Set();
const rows = [];
for (let i = 0; i < lines.length; i += 1) {
  const l = lines[i];
  // 表头：本行以 | 开头，下一行是分隔行
  if (/^\|/.test(l) && i + 1 < lines.length && isSep(lines[i + 1])) {
    const hdr = l.split('|').map((c) => c.trim()).slice(1, -1);
    const isDefectTable = ID_CELL.test(hdr[0] || '');
    const spec = WHITELIST.get(hdr.join(' | ')) || null;
    table = { spec, isDefectTable, headerLine: i + 1 };
    if (isDefectTable) {
      tables.push({ headerLine: i + 1, header: hdr.join(' | '), name: spec ? spec.name : 'DRIFT' });
      if (!spec) bad.push(`第 ${i + 1} 行表头漂移（不在白名单）：${hdr.join(' | ')}`);
    }
    continue;
  }
  if (!/^\|/.test(l)) {
    table = null; // 表格被正文打断
    continue;
  }
  const m = l.match(/^\|\s*((?:D|K|X)-\d{3,4})\s*\|/);
  if (!m || seen.has(m[1])) continue;
  seen.add(m[1]);
  const r = l.split('|').map((c) => c.trim());
  rows.push(r);
  const id = r[1];
  if (table && table.isDefectTable) {
    // 缺陷表正文行：列数必须与表头一致，且表头登记的字段列非空
    const spec = table.spec;
    const cells = r.slice(1, -1);
    if (!spec) {
      bad.push(`${id}：所在表表头不在白名单（第 ${table.headerLine} 行），无法判定列序`);
      continue;
    }
    if (cells.length !== spec.cols.length) {
      bad.push(`${id}：列数 ${cells.length} ≠ 表头 ${spec.cols.length} 列（第 ${table.headerLine} 行 ${spec.name}）`);
      continue;
    }
    for (const [idx, name] of spec.fields) if (!cells[idx]) bad.push(`${id}：缺${name}`);
    continue;
  }
  // 非缺陷表（实验/引用表）里的 K/D/X 行：沿用旧口径，只要求不塌列
  const cells = r.slice(2, -1); // 去掉首尾空
  if (cells.length < 5) bad.push(`${id}：列数不足（${cells.length}）`);
}
const ids = rows.map((r) => r[1]);
if (!tables.some((t) => t.name === 'canonical-5')) bad.push('缺现行五列表头（AGENTS.md §2 第 10 条：| ID | 现象 | 影响面 | 判据/依据 | 结论/状态 |）');

// K-1323：K 号唯一性检查（只查正文条目；引用表行第 2 列是短值，不算正文）
const looksBody = (l) => {
  if (!/^\|\s*K-\d{3,4}\s*\|/.test(l)) return false;
  // 正文行满 5 列（至少 6 个管道）且第 2 列不是短引用值
  const cells = l.split('|');
  return cells.length >= 6 && (cells[2] || '').trim().length > 20;
};
const kIds = lines.filter(looksBody).map((l) => l.split('|')[1].trim());
const dupK = [...new Set(kIds.filter((v, i, arr) => arr.indexOf(v) !== i))];
for (const d of dupK) bad.push(`K 号撞车：${d}`);

const mustHave = ['D-001', 'D-002', 'K-001'];
const missingIds = mustHave.filter((m) => !ids.includes(m));
const env = {
  entries: rows.length,
  body_entries: kIds.length,
  dup_k: dupK.length,
  ids,
  required_missing: missingIds,
  defect_tables: tables,
  header_drift: tables.filter((t) => t.name === 'DRIFT').length,
  violations: bad.length,
};
const pass = rows.length > 0 && bad.length === 0 && missingIds.length === 0;
finish({ acc: 'ACC-030', started, env, expectRef: 'ACC-030：每条降级四要素齐全、无未登记静默失败',
  verdict: pass ? 'PASS' : 'FAIL',
  diff: pass ? [] : [...bad.slice(0, 5), ...missingIds.map((m) => `缺登记：${m}`), '说明：本判据只核缺陷册结构；实现期新增降级须回填'] });
