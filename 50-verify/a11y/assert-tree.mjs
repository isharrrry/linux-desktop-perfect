#!/usr/bin/env node
// ACC-027：界面结构判据（MOD-86 / IF-071）—— 接 snapshot.mjs 的读数
//
// 三步：
//   ①判据自检（snapshot --selftest）：各差异类别的负向断言必须全过，否则判据本身不可信，判 FAIL；
//   ②取树并 diff（--fake 源）：role/name/states/actions/relations/child_count 逐列比，bounds 单列；
//      真树（--uia）另做几何自洽（K-1524：bounds_negative / bounds_out_of_parent / bounds_overlap_siblings，
//      TOL=1px、可滚动容器白名单）+ frame↔xwininfo 外部锚点（bounds_frame_anchor，TOL=1px；取不到只记
//      geometry_frame_checked=false 跳过，不判红），几何差异进 diffs 后与结构差异同权影响 verdict；
//   ③判定：fake 源只能证明「期望→桩→diff」通路，不能证明真桥，按 08 §1.5 判 DEGRADED（≠PASS）。
import fs from 'node:fs';
import path from 'node:path';
import { spawnSync } from 'node:child_process';
import { parseArgs, finish, abs, exists, ROOT } from '../lib/run.mjs';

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
    expectRef: 'ACC-027：元素属性表逐列吻合（含 relations/child_count，bounds 单列）+ 真树几何自洽',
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
// 【L13 读数保真 / 2026-12-01】`latestReadout` 只按文件名取最新：`snapshot --uia` 若在写读数前
//   异常退出（半截 tree JSON / 被 kill / 钩子缺失前抛错），最新读数会是**上一轮 `--fake` 的 PASS**
//   （runner=fake、diff=[]），于是「假树的 PASS」被当成「真树的 PASS」⇒ verdict=PASS 的假绿
//   （2026-12-01 实测复现：模拟 --uia 不落读数 → verdict=PASS，读数里 runner 还写着 uia-startup-hook）。
//   收紧两件事（只收紧、不放宽判定口径）：
//     ① 本次运行**必须新落一条读数**（比较运行前后的读数文件集合，旧文件一律不认）；
//     ② 该读数的 env.runner 必须是 `uia-startup-hook`（真树导出器）；fake/from-file/uia 错误读数不认。
const readoutDir = abs('50-verify/读数/ACC-027');
const readoutSet = () => {
  try { return new Set(fs.readdirSync(readoutDir).filter((f) => f.endsWith('.json') && !/^tree-/.test(f))); }
  catch { return new Set(); }
};
const newReadoutSince = (before) => {
  let names = [];
  try { names = fs.readdirSync(readoutDir).filter((f) => f.endsWith('.json') && !/^tree-/.test(f) && !before.has(f)).sort(); }
  catch { return null; }
  for (let i = names.length - 1; i >= 0; i -= 1) {
    try {
      const p = path.join(readoutDir, names[i]);
      return { file: path.relative(ROOT, p), data: JSON.parse(fs.readFileSync(p, 'utf8')) };
    } catch { /* 半截读数：继续看更早的一条 */ }
  }
  return null;
};
const beforeUia = readoutSet();
const uia = spawnSync('node', [snapshot, '--uia', '--scr', scr], { encoding: 'utf8', timeout: 300000 });
const uiaReadout = newReadoutSince(beforeUia);
const uiaData = uiaReadout?.data;
const uiaForThisScr = !!uiaData && uiaData.env?.scr === scr;
const uiaRunnerOk = uiaData?.env?.runner === 'uia-startup-hook';
const uiaNoTree = (uiaData?.diff || []).some((d) => d && d.kind === 'not_implemented');
const useUia = !!uiaReadout && uiaForThisScr && uiaRunnerOk && !uiaNoTree
  && (uiaData.verdict === 'PASS' || uiaData.verdict === 'FAIL');
const beforeFake = readoutSet();
if (!useUia) {
  spawnSync('node', [snapshot, '--fake', '--scr', scr], { encoding: 'utf8', timeout: 180000 });
}
const after = useUia ? uiaReadout : newReadoutSince(beforeFake);
// 真树没拿到时的现场（SCR-07 实测：钩子写出 {"error":"timeout: 30 s 内 WPF MainWindow 与 WinForms Application.OpenForms 都不可用"}）
const uiaDetail = String((uiaData?.diff || []).map((d) => (typeof d === 'string' ? d : d.detail || JSON.stringify(d)))[0] || '无读数')
  .replace(/^真树未导出：/, '');
const uiaReject = !uiaReadout
  ? '本次 --uia 未落读数'
  : !uiaForThisScr
    ? `本次最新读数 scr=${uiaData?.env?.scr ?? '?'}（不是 ${scr}）`
    : !uiaRunnerOk
      ? `本次最新读数 runner=${uiaData?.env?.runner ?? '?'}（不是 uia-startup-hook，属旧读数/非真树）`
      : uiaNoTree || (uiaData.verdict !== 'PASS' && uiaData.verdict !== 'FAIL')
        ? ''
        : `读数 verdict=${uiaData.verdict}`;
// 【2026-12-01 文案与现状对齐】SCR-07 的树导出**不是**缺桥：LdpA11y 钩子的 TreeDumper 已有
//   WinForms 反射分支（遍历 Application.OpenForms / Controls），所以拿不到树时先看现场读数，
//   别把它归因成「WinForms 侧没桥」。控件级 AT-SPI 投影是**另一条通路**，由 atspi-probe.mjs 覆盖。
const scrap07Note = '（SCR-07 的窗口由 WinForms 提供：LdpA11y 钩子的 TreeDumper 已有 WinForms 反射分支'
  + '（遍历 Application.OpenForms / Controls，不经 WPF Application.MainWindow）；'
  + '拿不到树时先看 50-verify/读数/ACC-027/app-uia.log 与本轮 50-verify/读数/ACC-027/tree-SCR-07-uia.json，'
  + '不要归因成「WinForms 侧缺桥」。控件级 AT-SPI 投影是另一条通路，见 50-verify/a11y/atspi-probe.mjs）';
const uiaFailNote = useUia
  ? null
  : `真树未导出：${uiaDetail}${uiaReject ? `（${uiaReject}）` : ''}${scr === 'SCR-07' ? scrap07Note : ''}`;
const env = {
  scr,
  selftest: selfLine,
  snapshot_rc: useUia ? uia.status : -1,
  snapshot: after?.file,
  runner: useUia ? 'uia-startup-hook' : 'fake',
  // L13：本次 --uia 落下的读数文件与它自报的 runner（fake 的 PASS 读数不得冒充真树）
  uia_readout: uiaReadout?.file ?? null,
  uia_runner: uiaData?.env?.runner ?? null,
  bounds_diff: (after?.data?.bounds_diff || []).length,
  // 几何自洽（K-1524）：真树判了多少节点的几何、报出几处几何差异、几处真实零尺寸（读数透出，不改判定）
  geometry_checked: after?.data?.geometry?.checked ?? null,
  geometry_diff: after?.data?.geometry?.diffs ?? null,
  // frame↔xwininfo 外部锚点（K-1524 残余缺口）：是否锚上、锚点几何、跳过原因（读数透出，不改判定）
  geometry_frame_checked: after?.data?.geometry?.frame_checked ?? null,
  geometry_frame_anchor: after?.data?.geometry?.frame_anchor ?? null,
  geometry_frame_skip: after?.data?.geometry?.frame_skip ?? null,
  bounds_zero_size: (after?.data?.geometry?.zero_size || []).length,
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
  expectRef: 'ACC-027：节点 role/name/states/actions/relations/child_count 与期望一致；真树另判几何自洽（TOL=1px，含 frame↔xwininfo 外部锚点）',
  verdict,
  degrade: verdict === 'DEGRADED'
    ? `fake 源只验结构数据通路；真树未拿到（08 §1.5：DEGRADED≠PASS）${uiaFailNote ? `——${uiaFailNote}` : ''}`
    : verdict === 'SKIP' ? '真树与 fake 源都没有落下读数（见 50-verify/读数/ACC-027/app-uia.log）' : 'none',
  diff: verdict === 'DEGRADED' || verdict === 'SKIP'
    ? [uiaFailNote || '真树未拿到，回落 fake 源', `snapshot 读数：${after?.file || '无'}`]
    // FAIL 时把全量结构差异写进读数（验收要「全量 diff」，不再只留前 5 条）
    : [...diffs, `snapshot 读数：${after?.file || '无'}`],
});
