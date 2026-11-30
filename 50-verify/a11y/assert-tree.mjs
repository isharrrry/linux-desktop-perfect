#!/usr/bin/env node
// ACC-027：界面结构判据（MOD-86 / IF-071）—— 接 snapshot.mjs 的读数
//
// 三步：
//   ①判据自检（snapshot --selftest）：各差异类别的负向断言必须全过，否则判据本身不可信，判 FAIL；
//   ②取树并 diff（--fake 源）：role/name/states/actions/relations/child_count 逐列比，bounds 单列；
//   ③判定：fake 源只能证明「期望→桩→diff」通路，不能证明真桥，按 08 §1.5 判 DEGRADED（≠PASS）。
import fs from 'node:fs';
import path from 'node:path';
import { spawnSync } from 'node:child_process';
import { parseArgs, finish, abs, exists, latestReadout } from '../lib/run.mjs';

const started = Date.now();
const { opts } = parseArgs();
const scr = opts.scr || 'SCR-01';
const expectRel = `50-verify/a11y/expect/scr-${scr.replace(/^SCR-/, '')}.json`;
if (!exists(expectRel)) {
  finish({ acc: 'ACC-027', started, verdict: 'FAIL', expectRef: `ACC-027：${scr} 元素属性表逐列吻合`,
    diff: [`缺被测对象：${expectRel}（界面图生成器 --emit-expect）`], env: { scr } });
}
const snapshot = abs('50-verify/a11y/snapshot.mjs');

// ①判据自检
const self = spawnSync('node', [snapshot, '--selftest'], { encoding: 'utf8', timeout: 120000 });
const selfOut = (self.stdout || '').trim().split('\n');
const selfLine = selfOut[selfOut.length - 1] || '';
if (self.status !== 0) {
  finish({
    acc: 'ACC-027', started, verdict: 'FAIL',
    expectRef: 'ACC-027：元素属性表逐列吻合（含 relations/child_count，bounds 单列）',
    env: { scr, selftest_rc: self.status, selftest: selfLine },
    diff: ['判据自检失败（snapshot --selftest 未全过），读数不可信', ...selfOut.filter((l) => l.includes('FAIL')).slice(0, 5)],
  });
}

// ②取树并 diff：优先真 UIA 树（--uia，DOTNET_STARTUP_HOOKS 挂 LdpA11y），
//    真树不可用（未安装/未实现）时才回落 fake 源 —— 回落的判定必须是 DEGRADED，不是 PASS。
//
// 【读数保真 / 2026-11-30】真树读数必须在**回落 fake 之前**取：
//   fake 桩件是拿期望文件回话的（永远 PASS），先回落再取 `latestReadout` 会把真树的
//   FAIL（SCR-02/03/04/05 实测 12/12/27/3 处结构差异）整条盖成 DEGRADED，
//   结构差异数在最新读数里**完全不可见** —— 与 08 §1.5「verdict 不许自证」相反。
//   现在：真树给了 PASS/FAIL 就采信；只有「没拿到真树」（not_implemented / 空的 error 树）才回落。
const uia = spawnSync('node', [snapshot, '--uia', '--scr', scr], { encoding: 'utf8', timeout: 300000 });
const uiaReadout = latestReadout('ACC-027');
const uiaData = uiaReadout?.data;
const uiaForThisScr = !!uiaData && uiaData.env?.scr === scr;
const uiaNoTree = (uiaData?.diff || []).some((d) => d && d.kind === 'not_implemented');
const useUia = uiaForThisScr && !uiaNoTree && (uiaData.verdict === 'PASS' || uiaData.verdict === 'FAIL');
if (!useUia) {
  spawnSync('node', [snapshot, '--fake', '--scr', scr], { encoding: 'utf8', timeout: 180000 });
}
const after = useUia ? uiaReadout : latestReadout('ACC-027');
// 真树没拿到时的现场（SCR-07 实测：钩子写出 {"error":"timeout: MainWindow 未在 60 s 内出现"}）
const uiaDetail = String((uiaData?.diff || []).map((d) => (typeof d === 'string' ? d : d.detail || JSON.stringify(d)))[0] || '无读数')
  .replace(/^真树未导出：/, '');
const uiaFailNote = useUia
  ? null
  : `真树未导出：${uiaDetail}${scr === 'SCR-07' ? '（SCR-07 的窗口由 WinForms 提供，依赖 ACC-028）' : ''}`;
const env = {
  scr,
  selftest: selfLine,
  snapshot_rc: useUia ? uia.status : -1,
  snapshot: after?.file,
  runner: useUia ? 'uia-startup-hook' : 'fake',
  bounds_diff: (after?.data?.bounds_diff || []).length,
  extra_nodes: (after?.data?.extra_nodes || []).length,
  session_limited: (after?.data?.session_limited || []).length,
  // 每屏的结构差异总数与 missing_node 数：验收要求「7 屏逐屏数字」，直接写进读数
  structural_diffs: useUia ? (uiaData.diff || []).length : null,
  missing_node: useUia ? (uiaData.diff || []).filter((d) => d && d.kind === 'missing_node').length : null,
  ...(uiaFailNote ? { uia_error: uiaFailNote } : {}),
};
// ③判定：DEGRADED 不算通过
// 真 UIA 树：PASS/FAIL 直接采信；fake 源：结构通路通过也只能判 DEGRADED（08 §1.5）
const verdict = after?.data?.verdict === 'PASS'
  ? (useUia ? 'PASS' : 'DEGRADED')
  : after?.data?.verdict === 'FAIL' ? 'FAIL' : 'SKIP';
const diffs = after?.data?.diff?.map((d) => (typeof d === 'string' ? d : JSON.stringify(d))) || [];
finish({
  acc: 'ACC-027', started, env,
  expectRef: 'ACC-027：节点 role/name/states/actions/relations/child_count 与期望一致',
  verdict,
  degrade: verdict === 'DEGRADED'
    ? `fake 源只验结构数据通路；真树未拿到（08 §1.5：DEGRADED≠PASS）${uiaFailNote ? `——${uiaFailNote}` : ''}`
    : 'none',
  diff: verdict === 'DEGRADED' || verdict === 'SKIP'
    ? [uiaFailNote || '真树未拿到，回落 fake 源', `snapshot 读数：${after?.file || '无'}`]
    : [...diffs.slice(0, 5), `snapshot 读数：${after?.file || '无'}`],
});
