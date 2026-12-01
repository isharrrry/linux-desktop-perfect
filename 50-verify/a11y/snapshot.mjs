#!/usr/bin/env node
// 界面快照与结构 diff（IF-071 / MOD-86 的判据侧实现）#界面快照器
//
// 判据口径见 04 §9.1（IF-071）：按 path join 逐列比较 role/name/states/actions/relations/child_count，
// value 可选（期望非 null 才比），bounds 只比位置、不参与结构判定（单列 bounds_diff）。
// 缺必填字段的快照视为无效快照（判 FAIL，不是 SKIP）；路径不稳定按 R-012 单独取证。
//
// 几何自洽（K-1524，只对真树生效）：expect 的 bounds 全为 null ⇒ 上面的 bounds_diff 恒为 0，
// 几何从没被任何判据覆盖。这里不加期望坐标（会让 SCR-07 变成窗口位置敏感），而按 IF-071 的
// 自洽口径比树自己：bounds_negative / bounds_out_of_parent / bounds_overlap_siblings（定义见 diffGeometry）。
// 残余缺口（整棵子树一致平移：父子包含与兄弟不重合都仍成立）由 frame↔`xwininfo` 的**外部锚点**兜底：
// 采集时把 frame 的 X 窗口绝对几何记进 `tree.env.frame_anchor`，判据要求 `frame.bounds` 与之一致（TOL=1px）；
// 取不到（无 DISPLAY/窗口已销毁/超时）只记 `geometry.frame_checked=false` 跳过，不判红。
// 生效范围：`--uia` 采集的真树；`--from <tree.json> --geometry` 是对树副本复放取证时的显式开关。
// `--fake` 的桩件回话不新增判据（桩件几何恒来自期望，判它等于自证）。
//
// 用法：
//   node 50-verify/a11y/snapshot.mjs --fake --scr SCR-01          # Fake AT-SPI 桩件取树并 diff
//   node 50-verify/a11y/snapshot.mjs --from <tree.json> --scr SCR-01  # 对已有树 diff
//   node 50-verify/a11y/snapshot.mjs --from <tree.json> --scr SCR-01 --geometry  # 对树副本复放几何自洽（取证用）
//   node 50-verify/a11y/snapshot.mjs --live --scr SCR-01          # WPF 侧真 AT-SPI 投影（MOD-81 未实现 → SKIP，不假成功）
//   node 50-verify/a11y/snapshot.mjs --selftest                   # 判据自检：各差异类别的负向断言
import fs from 'node:fs';
import path from 'node:path';
import { spawn, spawnSync } from 'node:child_process';
import { fileURLToPath } from 'node:url';

const HERE = path.dirname(fileURLToPath(import.meta.url));
const ROOT = path.resolve(HERE, '../..');
const argv = process.argv.slice(2);
const has = (f) => argv.includes(`--${f}`);
const val = (f, def) => {
  const i = argv.indexOf(`--${f}`);
  return i >= 0 && argv[i + 1] ? argv[i + 1] : def;
};
const SCR = val('scr', 'SCR-01');
const SCR_NUM = SCR.replace(/^SCR-/, '');
const EXPECT = path.join(ROOT, '50-verify/a11y/expect', `scr-${SCR_NUM}.json`);
const STUB = path.join(ROOT, '50-verify/fake/at-spi-stub.py');
const OUT_DIR = path.join(ROOT, '50-verify/读数/ACC-027');
const now = new Date();
const stamp = now.toISOString().replace(/[:.]/g, '-');

// IF-071 节点必填字段（缺一即无效快照）
const REQUIRED_NODE_FIELDS = ['path', 'role', 'name', 'states', 'actions', 'bounds', 'relations'];

function writeReadout(verdict, diff, tree, source, extra = {}) {
  fs.mkdirSync(OUT_DIR, { recursive: true });
  const file = path.join(OUT_DIR, `${stamp}-01.json`);
  fs.writeFileSync(
    file,
    JSON.stringify(
      {
        acc: 'ACC-027',
        tg: 'TG-012',
        rc: verdict === 'PASS' ? 0 : verdict === 'SKIP' ? 2 : 1,
        verdict,
        started: now.toISOString(),
        env: { runner: source, node: process.version, scr: SCR },
        expect_ref: path.relative(ROOT, EXPECT),
        diff,
        degrade: verdict === 'SKIP'
          ? 'MOD-81 的 WPF AT-SPI 投影未实现（本处 SKIP，不是 PASS）；WinForms 的控件级 AT-SPI 桥由 40-build/appliers/winforms-a11y + 50-verify/a11y/atspi-probe.mjs 覆盖'
          : 'none',
        ...extra,
      },
      null,
      2,
    ) + '\n',
    'utf8',
  );
  return file;
}

function writeTree(tree) {
  fs.mkdirSync(OUT_DIR, { recursive: true });
  const file = path.join(OUT_DIR, `tree-${SCR}.json`);
  fs.writeFileSync(file, JSON.stringify(tree, null, 2) + '\n', 'utf8');
  return file;
}

// relations 的项允许是字符串或对象（IF-071 未定细格式），比较前统一规范化
const relKey = (r) => (typeof r === 'string' ? r : JSON.stringify(r));

// value 允许字符串/数字/对象：先严格相等，再序列化相等，最后按「正则」前缀匹配字符串
const valueOk = (want, got) => {
  if (want === got) return true;
  if (JSON.stringify(want) === JSON.stringify(got)) return true;
  return nameOk(String(want), String(got));
};

const nameOk = (wantName, gotName) => {
  if (wantName === gotName) return true;
  const m = String(wantName).match(/^正则\s+(.*)$/);
  if (m) {
    try {
      return new RegExp(m[1]).test(String(gotName));
    } catch {
      return false;
    }
  }
  return false;
};

// 子节点数：按 path 段前缀统计（IF-071 的 child_count 口径）
function childCounts(nodes) {
  const map = new Map();
  const paths = new Set(nodes.map((n) => n.path));
  for (const n of nodes) map.set(n.path, 0);
  for (const n of nodes) {
    const segs = String(n.path).split('/');
    for (let i = 1; i < segs.length; i++) {
      const parent = segs.slice(0, i).join('/');
      if (paths.has(parent) && i === segs.length - 1) map.set(parent, (map.get(parent) || 0) + 1);
    }
  }
  return map;
}

// 快照有效性：缺必填字段 / 字段类型不符 → 无效快照
function validateTree(tree) {
  const bad = [];
  for (const n of tree.nodes || []) {
    for (const f of REQUIRED_NODE_FIELDS) {
      if (!(f in n)) bad.push({ path: n.path ?? '?', kind: 'invalid_snapshot', field: f });
    }
    if (n.states && !Array.isArray(n.states)) bad.push({ path: n.path, kind: 'invalid_snapshot', field: 'states' });
    if (n.actions && !Array.isArray(n.actions)) bad.push({ path: n.path, kind: 'invalid_snapshot', field: 'actions' });
    if (n.relations && !Array.isArray(n.relations)) bad.push({ path: n.path, kind: 'invalid_snapshot', field: 'relations' });
  }
  return bad;
}

// 结构 diff：只用 path + role/name/states/actions/relations/child_count（+ 可选 value）
function diffTree(tree, expect, extraNodes = [], sessionLimited = []) {
  const diffs = [];
  // 无窗口管理器的会话（Xvfb 裸跑）：frame 的 `active` 状态不可达（焦点不由 WM 授予）。
  // 这不是实现缺陷，也不能假绿 —— 单独记账，读数里如实写 session_limited。
  const noWm = tree?.env?.wm === false;
  const windowTitle = tree?.window?.title || '';
  const nameOk2 = (wantName, gotName) => {
    // 元素属性表里的「与标题一致」= 该节点的可访问名等于窗口标题
    if (wantName === '与标题一致') return gotName === wantName || gotName === windowTitle || windowTitle.startsWith(String(gotName));
    return nameOk(wantName, gotName);
  };
  const got = new Map(tree.nodes.map((n) => [n.path, n]));
  const want = new Map(expect.nodes.map((n) => [n.path, n]));
  const gotCount = childCounts(tree.nodes);
  const wantCount = childCounts(expect.nodes);
  for (const [p, w] of want) {
    const g = got.get(p);
    if (!g) {
      // 【差异分类（R8-⑤）】找不到 path 时，先看它是否落在"下沉语义压平的容器"下：
      //   LdpA11y 的 Walk 对**没有 peer 的元素**采用下沉语义（子元素接续父 path 段），
      //   模板内部件（ContentPresenter/ItemsPresenter/ScrollViewer）会把子件的 path 压到父段上，
      //   于是"视觉顺序编号的属性表节点"找不到对应 path。
      //   这类差异**不是实现缺口**（改它要动 SCR-01/06 已正确的路径，代价大于收益），
      //   单独记为 structural=true，读数里如实分开统计（**不降低 verdict 标准**）。
      const parent = p.includes('/') ? p.slice(0, p.lastIndexOf('/')) : null;
      const parentGot = parent ? got.get(parent) : null;
      const parentKids = parent ? childCounts(tree.nodes).get(parent) ?? 0 : 0;
      const structural =
        (parentGot && parentKids === 0) ||          // 父节点在我们的树里没有子（被压平）
        (parentGot && (parentGot.role === 'panel' || parentGot.role === 'unknown'));
      diffs.push({ path: p, kind: 'missing_node', want: w.role, structural: !!structural });
      continue;
    }
    if (g.role !== w.role) diffs.push({ path: p, kind: 'role', want: w.role, got: g.role });
    if (!nameOk2(w.name, g.name)) diffs.push({ path: p, kind: 'name', want: w.name, got: g.name });
    for (const s of w.states || []) {
      const neg = s.startsWith('!');
      const key = neg ? s.slice(1) : s;
      const inGot = (g.states || []).includes(key);
      if (neg && inGot) diffs.push({ path: p, kind: 'state_forbidden', state: key });
      if (!neg && !inGot) {
        if (noWm && key === 'active' && w.role === 'frame') {
          sessionLimited.push({ path: p, state: key, reason: '无窗口管理器会话（env.wm=false），焦点不由 WM 授予' });
          continue;
        }
        diffs.push({ path: p, kind: 'state_missing', state: key });
      }
    }
    for (const a of w.actions || []) {
      // `—（负向断言）` = 该节点不应有任何动作，不是动作名（界面设计说明的元素属性表用法）
      if (String(a).startsWith('—')) continue;
      if (!(g.actions || []).includes(a)) diffs.push({ path: p, kind: 'action_missing', action: a });
    }
    // relations：期望关系缺失即「关系断裂」（IF-051 第 5 行）
    const gotRels = (g.relations || []).map(relKey);
    for (const r of w.relations || []) {
      if (!gotRels.includes(relKey(r))) diffs.push({ path: p, kind: 'relation_broken', relation: r });
    }
    // value：可选字段，期望非 null 才比
    if (w.value !== null && w.value !== undefined && !valueOk(w.value, g.value)) {
      diffs.push({ path: p, kind: 'value', want: w.value, got: g.value });
    }
    // child_count：桥给的与实测子数都要对得上
    const expectKids = wantCount.get(p) ?? 0;
    const bridgeKids = typeof g.child_count === 'number' ? g.child_count : expectKids;
    if (bridgeKids !== expectKids) diffs.push({ path: p, kind: 'child_count', want: expectKids, got: bridgeKids });
  }
  // 设计定义的六类结构差异里**没有** extra_node（04 §9.1）；树里多出来的节点单列在 extra_nodes，
  // 由调用方决定读法，不污染结构判定。
  for (const [p] of got) if (!want.has(p)) extraNodes.push({ path: p, role: got.get(p).role, name: got.get(p).name });
  return diffs;
}

// bounds 单列：只比位置，不参与结构判定（IF-071）
function diffBounds(tree, expect) {
  const out = [];
  const got = new Map(tree.nodes.map((n) => [n.path, n]));
  for (const w of expect.nodes) {
    if (!w.bounds) continue; // 期望未给几何时不判
    const g = got.get(w.path);
    if (!g || !g.bounds) {
      out.push({ path: w.path, kind: 'bounds_missing', want: w.bounds });
      continue;
    }
    const same = Array.isArray(w.bounds) && Array.isArray(g.bounds) && w.bounds.length === g.bounds.length && w.bounds.every((v, i) => v === g.bounds[i]);
    if (!same) out.push({ path: w.path, kind: 'bounds', want: w.bounds, got: g.bounds });
  }
  return out;
}

// ---------------------------------------------------------------- 几何自洽（K-1524）
// 【为什么不写期望坐标】`50-verify/a11y/expect/*.json` 的 `bounds` 全是 null（diffBounds 见 null 即跳过），
//   于是 `bounds_diff=0` 恒真、几何从未被覆盖（K-1524）。往 expect 里写死屏幕坐标会让判据依赖窗口位置/
//   DPI/字体（SCR-07 的 WinForms 侧真值是 `PointToScreen` 换算出来的绝对坐标），所以几何按 IF-071 的
//   **自洽断言**做：只比树内节点之间的相对关系，不需要任何外部基准。
// 【三条判定】
//   bounds_negative         可见节点（states 含 `visible` 且不含 `!visible`）的几何不得是「未回填哨兵」
//                           `[0,0,0,0]`（TreeDumper 的 WPF 分支 `catch { n.Bounds = new[] {0,0,0,0} }` 的写死值）
//                           或负宽高；
//   bounds_out_of_parent    可见子节点的矩形必须落在父矩形内，四周容差 TOL=1 像素（只吸收 `Math.Round` 取整
//                           误差）；父角色属于可滚动/裁剪容器白名单时豁免（子项坐标是内容坐标系，越出视口是正常形态）；
//   bounds_overlap_siblings 同父兄弟节点若都可见、都有正尺寸、角色都不是可叠加类，则矩形不允许完全重合
//                           （四边都在 TOL=1 内相等）——完全重合是「同 path/几何错位回填」的强信号；
//                           部分重叠是布局嵌套的正常形态，不报（只报强信号，避免误报）。
// 【生效范围】只对真树：`--uia`（判定路径）或 `--from + --geometry`（树副本取证）；`--fake` 不新增判据。
const TOL_PX = 1;
// 可滚动/裁剪容器（父角色白名单）：这些角色的子项允许越出父矩形——滚动/虚拟化/弹层语义下子项坐标在
// 内容坐标系里，越出视口不是几何缺陷。角色名只取 TBL-012 已登记的（list/combo box/document frame 等），
// 不新造角色名。
const SCROLL_PARENT_ROLES = new Set([
  'list',           // ListBox：虚拟化后按需滚动
  'list box',       // AT-SPI 的 list 别名
  'combo box',      // ComboBox：下拉弹层超出控件矩形
  'document frame', // FlowDocument：分页/滚动文档
  'text',           // 可滚动文本视图
  'table',          // DataGrid：虚拟化行
  'tree',
  'tree table',
  'page tab list',  // 标签条按需滚动
  'scroll pane',    // 滚动视口本身
  'menu',           // 菜单弹层
  'menu bar',       // 顶层菜单条的子项（下拉）常越出
]);
// 可叠加类角色：容器/文本/兜底角色共用同一矩形是正常形态（水印、占位、叠层布局、被压平的容器），
// 只有交互控件之间「矩形完全重合」才是强信号。`unknown`/`filler` 是未映射兜底（TBL-012/GAP-009）。
const STACKABLE_ROLES = new Set(['panel', 'label', 'unknown', 'filler']);

const parentPath = (p) => {
  const s = String(p);
  return s.includes('/') ? s.slice(0, s.lastIndexOf('/')) : null;
};
const nodeVisible = (n) => Array.isArray(n.states) && n.states.includes('visible') && !n.states.includes('!visible');
// bounds 只认 `[x, y, w, h]` 四个有限数字；null/缺字段/长度不符一律「无几何可判」（不判 FAIL）
const nodeRect = (n) => (Array.isArray(n.bounds) && n.bounds.length === 4 && n.bounds.every((v) => typeof v === 'number' && Number.isFinite(v))
  ? n.bounds
  : null);
const near = (a, b) => Math.abs(a - b) <= TOL_PX;
const rectEqual = (a, b) => near(a[0], b[0]) && near(a[1], b[1]) && near(a[2], b[2]) && near(a[3], b[3]);

// ---------------------------------------------------------------- frame↔xwininfo 外部锚点（K-1524 残余缺口）
// 三条自洽断言只比树内相对关系：整棵子树一起平移（例如 WinForms 分支把所有子控件都加上窗口原点）
// 既不越出父矩形、也不产生完全重合 ⇒ 三条全绿。这里给 frame 加**外部基准**：frame 的 bounds 必须等于
// `xwininfo -id <窗口 id>` 的 `Absolute upper-left X/Y` 与宽高（TOL=1px）。
// 取不到（无 DISPLAY / 没有窗口 id / 窗口已销毁 / 超时 / 输出不含几何）⇒ {ok:false, reason}，
// 判据侧只记 `frame_checked=false` 跳过，**不判红**：外部工具缺失不是实现缺陷。
function parseXwininfoGeometry(out) {
  const s = String(out || '');
  const num = (re) => { const m = s.match(re); return m ? Number(m[1]) : null; };
  const x = num(/Absolute upper-left X:\s*(-?\d+)/);
  const y = num(/Absolute upper-left Y:\s*(-?\d+)/);
  const w = num(/^\s*Width:\s*(\d+)\s*$/m);
  const h = num(/^\s*Height:\s*(\d+)\s*$/m);
  return [x, y, w, h].every((v) => Number.isInteger(v)) ? [x, y, w, h] : null;
}

function readFrameAnchor(display, windowId, opts = {}) {
  const timeoutMs = opts.timeoutMs ?? 5000;
  if (!display) return { ok: false, reason: '无 DISPLAY（采集侧没有 X 会话）' };
  const id = windowId == null || String(windowId).trim() === '' ? null : String(windowId).trim();
  if (!id) return { ok: false, reason: '没有窗口 id（树里的 window.id 与 findWindow 都没给）' };
  let r;
  try {
    r = spawnSync('xwininfo', ['-id', id], { encoding: 'utf8', timeout: timeoutMs, env: { ...process.env, DISPLAY: display } });
  } catch (e) {
    return { ok: false, reason: `xwininfo 调用失败：${e.message}` };
  }
  if (r.error) return { ok: false, reason: `xwininfo 调用失败：${r.error.code || r.error.message}` };
  if (r.status !== 0) {
    const first = String(r.stderr || r.stdout || '').trim().split('\n')[0] || '无输出';
    return { ok: false, reason: `xwininfo rc=${r.status}：${first}` };
  }
  const bounds = parseXwininfoGeometry(r.stdout);
  if (!bounds) return { ok: false, reason: 'xwininfo 输出里没有 Absolute upper-left X/Y 与宽高' };
  return { ok: true, id, bounds, source: `xwininfo -id ${id} @ DISPLAY=${display}` };
}

// frame↔外部锚点：frame 的 bounds 与采集时 X 窗口的绝对几何一致（TOL=1px）。
// 这是「整棵子树一致平移」的唯一判据；取不到锚点时 checked=false 并在读数里写明跳过原因。
function checkFrameAnchor(tree) {
  const out = { checked: false, skip: null, frame_bounds: null, anchor: null, diff: null };
  const frame = (tree.nodes || []).find((n) => String(n.path) === '0') || null;
  if (!frame) { out.skip = '树里没有 path=0 的 frame 节点'; return out; }
  out.frame_bounds = nodeRect(frame);
  if (!out.frame_bounds) { out.skip = 'frame 的 bounds 不是 [x,y,w,h]'; return out; }
  if (Array.isArray(frame.states) && frame.states.includes('!visible')) {
    out.skip = 'frame 标了 !visible（窗口不可见，几何不锚）';
    return out;
  }
  const anchor = tree?.env?.frame_anchor || null;
  if (!anchor) { out.skip = '树里没有外部锚点（非 --uia 采集，或采集时取不到 xwininfo）'; return out; }
  if (anchor.ok !== true) { out.skip = anchor.reason || 'xwininfo 取不到'; return out; }
  const ab = Array.isArray(anchor.bounds) && anchor.bounds.length === 4
    && anchor.bounds.every((v) => typeof v === 'number' && Number.isFinite(v))
    ? anchor.bounds
    : null;
  if (!ab) { out.skip = '外部锚点里没有 [x,y,w,h]'; return out; }
  out.checked = true;
  out.anchor = { id: anchor.id ?? null, bounds: ab, source: anchor.source ?? null };
  if (!rectEqual(out.frame_bounds, ab)) {
    out.diff = {
      path: frame.path,
      kind: 'bounds_frame_anchor',
      frame_bounds: out.frame_bounds,
      anchor_bounds: ab,
      anchor_id: anchor.id ?? null,
      anchor_source: anchor.source ?? null,
      detail: 'frame 的 bounds 与 X 窗口的绝对几何不一致（整棵子树一致平移会命中这条：父子包含与兄弟不重合都仍成立）',
    };
  }
  return out;
}

function diffGeometry(tree) {
  const diffs = [];
  const info = { checked: 0, null_bounds: 0, zero_size: [] };
  const nodes = tree.nodes || [];
  const byPath = new Map(nodes.map((n) => [n.path, n]));
  const kidsByParent = new Map();
  for (const n of nodes) {
    const pp = parentPath(n.path);
    if (pp === null || !byPath.has(pp)) continue;
    if (!kidsByParent.has(pp)) kidsByParent.set(pp, []);
    kidsByParent.get(pp).push(n);
  }
  for (const n of nodes) {
    const b = nodeRect(n);
    if (!b) {
      if (n.bounds === null || n.bounds === undefined) info.null_bounds += 1;
      continue;
    }
    if (!nodeVisible(n)) continue; // 不可见节点的几何可以合法为 0/过期（SCR-06 的 D-015 标签就是 [344,126,0,0]）
    info.checked += 1;
    const [x, y, w, h] = b;
    if (w < 0 || h < 0) {
      diffs.push({ path: n.path, kind: 'bounds_negative', bounds: b, detail: '可见节点出现负宽高（几何回填算错）' });
    } else if (w === 0 && h === 0 && x === 0 && y === 0) {
      // [0,0,0,0]：TreeDumper 的 WPF 分支几何异常时写死的值 —— 这是「几何没回填」的哨兵，不是真实尺寸
      diffs.push({ path: n.path, kind: 'bounds_negative', bounds: b, detail: '可见节点几何是 [0,0,0,0]（几何未回填的写死值）' });
    } else if (w === 0 || h === 0) {
      // 真实零尺寸（原点是真的，只是尺寸为 0；实测 SCR-03 的 image 0/2 = [800,438,0,0]，无 Source）
      // 不判 FAIL —— 与上面的哨兵可区分，单列进读数供人看，但不参与 verdict。
      info.zero_size.push({ path: n.path, role: n.role, bounds: b });
    }
    // 越出父：只判可见子；子自身已是坏几何（负宽高/全零哨兵，上面已记账）时不重复判，
    // 父 bounds 缺失/全零哨兵时也跳过（缺失无从判、全零已在上面按 bounds_negative 记账）
    const parent = byPath.get(parentPath(n.path));
    const pb = parent ? nodeRect(parent) : null;
    const childBad = w < 0 || h < 0 || (w === 0 && h === 0 && x === 0 && y === 0);
    if (!childBad && pb && !(pb[2] === 0 && pb[3] === 0) && !SCROLL_PARENT_ROLES.has(parent.role)) {
      const inside = x >= pb[0] - TOL_PX && y >= pb[1] - TOL_PX
        && x + w <= pb[0] + pb[2] + TOL_PX && y + h <= pb[1] + pb[3] + TOL_PX;
      if (!inside) {
        diffs.push({
          path: n.path, kind: 'bounds_out_of_parent', parent: parent.path, parent_role: parent.role, bounds: b, parent_bounds: pb,
        });
      }
    }
  }
  // 兄弟完全重叠：同父 + 都可见 + 都正尺寸 + 角色都不可叠加
  for (const [pp, kids] of kidsByParent) {
    const vis = kids.filter((n) => nodeVisible(n) && nodeRect(n) && nodeRect(n)[2] > 0 && nodeRect(n)[3] > 0);
    for (let i = 0; i < vis.length; i += 1) {
      for (let j = i + 1; j < vis.length; j += 1) {
        const a = vis[i];
        const c = vis[j];
        if (STACKABLE_ROLES.has(a.role) || STACKABLE_ROLES.has(c.role)) continue;
        if (!rectEqual(nodeRect(a), nodeRect(c))) continue;
        diffs.push({
          path: c.path,
          kind: 'bounds_overlap_siblings',
          parent: pp,
          role: c.role,
          sibling: a.path,
          sibling_role: a.role,
          bounds: nodeRect(c),
          sibling_bounds: nodeRect(a),
        });
      }
    }
  }
  // frame↔xwininfo 外部锚点（K-1524 残余缺口）：取不到只记 frame_checked=false 跳过，不判红
  const fa = checkFrameAnchor(tree);
  if (fa.diff) diffs.push(fa.diff);
  info.frame_checked = fa.checked;
  if (fa.checked) info.frame_anchor = fa.anchor;
  else info.frame_skip = fa.skip;
  return { diffs, info };
}

// ---------------------------------------------------------------- 自检：各差异类别的负向断言

if (has('selftest')) {
  const base = {
    nodes: [
      { path: '0', role: 'frame', name: 'Win', states: ['showing'], actions: ['focus'], bounds: [0, 0, 100, 100], value: null, relations: [] },
      { path: '0/0', role: 'label', name: 'L1', states: ['visible'], actions: [], bounds: [10, 10, 50, 20], value: 'hi', relations: [{ kind: 'labelled-by', target: '0/1' }] },
      { path: '0/1', role: 'entry', name: 'E1', states: ['enabled'], actions: ['set-text'], bounds: [10, 40, 50, 20], value: null, relations: [] },
    ],
  };
  const clone = (o) => JSON.parse(JSON.stringify(o));
  const cases = [];
  const add = (id, mutate, wantKinds) => {
    const t = clone(base);
    mutate(t);
    const d = diffTree(t, base);
    const kinds = [...new Set(d.map((x) => x.kind))].sort();
    const ok = JSON.stringify(kinds) === JSON.stringify([...wantKinds].sort());
    cases.push({ id, ok, got: kinds, want: wantKinds, diff: d.length });
  };
  add('equal', () => {}, []);
  add('missing_node', (t) => t.nodes.splice(2, 1), ['missing_node']);
  add('role', (t) => { t.nodes[1].role = 'button'; }, ['role']);
  add('name', (t) => { t.nodes[1].name = 'X'; }, ['name']);
  add('state_missing', (t) => { t.nodes[1].states = []; }, ['state_missing']);
  add('action_missing', (t) => { t.nodes[2].actions = []; }, ['action_missing']);
  add('relation_broken', (t) => { t.nodes[1].relations = []; }, ['relation_broken']);
  add('value', (t) => { t.nodes[1].value = 'bye'; }, ['value']);
  add('child_count', (t) => { t.nodes[0].child_count = 5; }, ['child_count']);
  // extra_node 不在设计六类里 → 让它在「结构差异」里消失、在 extra_nodes 里出现（成对断言）
  {
    const t = clone(base);
    t.nodes.push({ path: '0/2', role: 'label', name: 'X', states: [], actions: [], bounds: [0, 0, 1, 1], value: null, relations: [] });
    const extra = [];
    const structural = diffTree(t, base, extra).length;
    cases.push({ id: 'extra_node', ok: structural === 0 && extra.length === 1, got: { structural, extra: extra.length }, want: 'structural=0 extra=1' });
  }
  // bounds 单列：不进入结构 diff
  const b1 = clone(base);
  b1.nodes[1].bounds = [99, 99, 1, 1];
  const boundsOnly = { structural: diffTree(b1, base).length, bounds: diffBounds(b1, base).length };
  cases.push({ id: 'bounds_separate', ok: boundsOnly.structural === 0 && boundsOnly.bounds === 1, got: boundsOnly, want: 'structural=0 bounds=1' });
  // 几何自洽（K-1524）：三条 FAIL 类别（负宽高与全零哨兵都归 bounds_negative，故负向共 4 条）
  // + 四条「不该报」的对照（可滚动白名单/可叠加角色/不可见节点/真实零尺寸）+ frame↔xwininfo
  // 外部锚点 3 条（一致平移红/对齐绿/取不到则跳过），证明这套断言既「能变红」也「不是见几何就报」。
  const geomBase = () => ({
    nodes: [
      { path: '0', role: 'frame', name: 'Win', states: ['showing'], actions: [], bounds: [0, 0, 200, 200] },
      { path: '0/0', role: 'push button', name: 'A', states: ['visible'], actions: [], bounds: [10, 10, 60, 20] },
      { path: '0/1', role: 'push button', name: 'B', states: ['visible'], actions: [], bounds: [80, 10, 60, 20] },
      { path: '0/2', role: 'panel', name: 'P', states: ['visible'], actions: [], bounds: [10, 40, 100, 50] },
      { path: '0/2/0', role: 'label', name: 'L', states: ['visible'], actions: [], bounds: [10, 40, 100, 50] },
      { path: '0/3', role: 'label', name: 'H', states: ['!visible'], actions: [], bounds: [0, 0, 0, 0] },
    ],
  });
  const gcase = (id, mutate, wantKinds, wantZero = 0) => {
    const t = geomBase();
    mutate(t);
    const g = diffGeometry(t);
    const kinds = [...new Set(g.diffs.map((x) => x.kind))].sort();
    const ok = JSON.stringify(kinds) === JSON.stringify([...wantKinds].sort()) && g.info.zero_size.length === wantZero;
    cases.push({ id, ok, got: { kinds, zero_size: g.info.zero_size.length }, want: { kinds: wantKinds, zero_size: wantZero } });
  };
  gcase('bounds_negative', (t) => { t.nodes[1].bounds = [0, 0, 0, 0]; }, ['bounds_negative']);
  gcase('bounds_negative_neg_size', (t) => { t.nodes[1].bounds = [10, 10, -5, 20]; }, ['bounds_negative']);
  gcase('bounds_out_of_parent', (t) => { t.nodes[1].bounds = [150, 10, 60, 20]; }, ['bounds_out_of_parent']);
  gcase('bounds_overlap_siblings', (t) => { t.nodes[2].bounds = [10, 10, 60, 20]; }, ['bounds_overlap_siblings']);
  // 可滚动容器白名单：document frame 的子项越出父矩形是滚动语义，不报
  gcase('bounds_scroll_container_ok', (t) => { t.nodes[3].role = 'document frame'; t.nodes[4].bounds = [10, 40, 100, 500]; }, []);
  // 可叠加类角色：label 与 push button 同矩形不算强信号（水印/占位），不报
  gcase('bounds_stackable_overlap_ok', (t) => { t.nodes[2].role = 'label'; t.nodes[2].bounds = [10, 10, 60, 20]; }, []);
  // 不可见节点：`!visible` 的 [0,0,0,0] 合法（SCR-06 的 D-015 标签就是这种），不报
  gcase('bounds_invisible_zero_ok', () => {}, []);
  // 真实零尺寸（原点非 0）：只进读数 zero_size，不判 FAIL（SCR-03 的 image 0/2 实测 [800,438,0,0]）
  gcase('bounds_zero_size_info', (t) => { t.nodes[1].bounds = [10, 10, 0, 0]; }, [], 1);
  // frame↔xwininfo 外部锚点（K-1524 残余缺口）：用**伪造的 xwininfo 输出**走解析路径，
  // 证明「整棵子树一致平移」能变红，且锚点缺失只跳过、不判红。
  const fakeXwininfo = (x, y, w, h) => [
    'xwininfo: Window id: 0x200005 "Win"', '',
    `  Absolute upper-left X:  ${x}`, `  Absolute upper-left Y:  ${y}`,
    `  Width: ${w}`, `  Height: ${h}`, '  Depth:  24', '',
  ].join('\n');
  const anchorFrom = (out) => {
    const b = parseXwininfoGeometry(out);
    return b ? { ok: true, id: '0x200005', bounds: b, source: 'xwininfo -id 0x200005（selftest 伪造输出）' } : { ok: false, reason: '输出无几何' };
  };
  const anchorBase = () => {
    const t = geomBase();
    t.env = { runner: 'uia-startup-hook', frame_anchor: anchorFrom(fakeXwininfo(0, 0, 200, 200)) };
    return t;
  };
  const acase = (id, mutate, wantChecked, wantKinds) => {
    const t = anchorBase();
    mutate(t);
    const g = diffGeometry(t);
    const kinds = [...new Set(g.diffs.map((x) => x.kind))].sort();
    const ok = g.info.frame_checked === wantChecked && JSON.stringify(kinds) === JSON.stringify([...wantKinds].sort());
    cases.push({ id, ok, got: { frame_checked: g.info.frame_checked, kinds, skip: g.info.frame_skip ?? null }, want: { frame_checked: wantChecked, kinds: wantKinds } });
  };
  // ①整棵子树一致 +100,+100：三条旧自洽断言全绿，只有 frame 外部锚点红（缺口本身）
  acase('bounds_frame_anchor_mismatch', (t) => {
    for (const n of t.nodes) n.bounds = [n.bounds[0] + 100, n.bounds[1] + 100, n.bounds[2], n.bounds[3]];
  }, true, ['bounds_frame_anchor']);
  // ②frame 与锚点一致 → 绿
  acase('bounds_frame_anchor_ok', () => {}, true, []);
  // ③取不到 xwininfo（无 DISPLAY/窗口已销毁/超时）→ frame_checked=false，跳过且不红
  //    这里直接走 readFrameAnchor 的「无 DISPLAY」分支（真实失败路径，不是手写一个 ok:false）
  acase('bounds_frame_anchor_unavailable', (t) => { t.env.frame_anchor = readFrameAnchor('', '0x200005'); }, false, []);
  // 无效快照：缺必填字段
  const inv = clone(base);
  delete inv.nodes[1].relations;
  cases.push({ id: 'invalid_snapshot', ok: validateTree(inv).some((x) => x.kind === 'invalid_snapshot'), got: validateTree(inv), want: 'invalid_snapshot' });
  // 路径稳定性：同一棵树两次 diff 的 path 序列一致（R-012 的最小子集）
  const p1 = base.nodes.map((n) => n.path).join(',');
  const p2 = clone(base).nodes.map((n) => n.path).join(',');
  cases.push({ id: 'path_stable', ok: p1 === p2, got: p1 === p2, want: true });

  const failed = cases.filter((c) => !c.ok);
  for (const c of cases) console.log(`  ${c.ok ? 'PASS' : 'FAIL'} ${c.id}${c.ok ? '' : ` want=${JSON.stringify(c.want)} got=${JSON.stringify(c.got)}`}`);
  console.log(`snapshot --selftest: ${cases.length - failed.length}/${cases.length} 通过`);
  process.exit(failed.length ? 1 : 0);
}

if (!fs.existsSync(EXPECT)) {
  console.error(`ERROR 期望文件缺失：${path.relative(ROOT, EXPECT)}（先跑界面图生成器 --emit-expect）`);
  process.exit(1);
}
const expect = JSON.parse(fs.readFileSync(EXPECT, 'utf8'));

let tree;
if (has('uia')) {
  // 真 UIA 树：用 DOTNET_STARTUP_HOOKS 把 LdpA11y 挂到样本进程，导出 IF-071 形状的 JSON。
  // 注意口径：这是 UIA（AutomationPeer）树，不是 AT-SPI 总线对象；env.runner=uia-startup-hook。
  const { startXvfb, waitDisplay, startApp, findWindow, waitMapped, sleep, DOTNET_ROOT, FRAMEWORK_DIR } = await import('../lib/app-session.mjs');
  const treePath = path.join(OUT_DIR, `tree-${SCR}-uia.json`);
  fs.mkdirSync(OUT_DIR, { recursive: true });
  fs.rmSync(treePath, { force: true });
  const hook = path.join(FRAMEWORK_DIR, 'LdpA11y.dll');
  if (!fs.existsSync(hook)) {
    const file = writeReadout('FAIL', [{ kind: 'not_implemented', detail: `缺树导出钩子：${hook}（先跑 node 40-build/wpf-port/build-port.mjs --map 并安装 LdpA11y.dll）` }], { nodes: [] }, 'uia');
    console.log(`snapshot --uia: 缺钩子，读数 FAIL：${path.relative(ROOT, file)}`);
    process.exit(1);
  }
  const xvfb = startXvfb();
  let app = null;
  // frame↔xwininfo 外部锚点（K-1524 残余缺口）：必须在 finally 杀 X/应用之前取
  // （xwininfo 读的是活的 X 窗口；应用退出窗口即销毁、Xvfb 一收 DISPLAY 就不可用）。
  let frameAnchor = null;
  try {
    if (!(await waitDisplay(xvfb.display))) throw new Error(`Xvfb ${xvfb.display} 未就绪`);
    // 钩子靠环境变量挂载：startApp 用的是固定 env，这里直接起进程（复用其路径解析）
    const { spawn } = await import('node:child_process');
    // ⚠️ `--scr` → 样本的映射：修前这里**硬编码 WpfFirstWindow**，于是
    //   传 `--scr SCR-06` 拿到的仍是 SCR-01 的树（11 个节点 vs 属性表 8 个），
    //   判据读数是"FAIL 且差异巨大"，很容易被误读成"样本结构不对"。
    const SCR_SAMPLE = {
      'SCR-01': ['WpfFirstWindow', 'WpfFirstWindow'],
      'SCR-02': ['WpfTextDemo', 'WpfTextDemo'],
      'SCR-03': ['WpfImageGallery', 'WpfImageGallery'],
      'SCR-04': ['WpfControlGallery', 'WpfControlGallery'],
      'SCR-05': ['WpfPrintDoc', 'WpfPrintDoc'],
      'SCR-06': ['WpfMediaInk', 'WpfMediaInk'],
      'SCR-07': ['WinFormsBasics', 'WinFormsBasics'],
    };
    const [sampleDir, sampleTitle] = SCR_SAMPLE[SCR] || SCR_SAMPLE['SCR-01'];
    const dll = path.resolve(ROOT, `50-verify/samples/${sampleDir}/bin/Release/net10.0/${sampleDir}.dll`);
    const out = fs.openSync(path.join(OUT_DIR, 'app-uia.log'), 'w');
    app = spawn(path.join(DOTNET_ROOT, 'dotnet'), [dll, '--scr', SCR], {
      cwd: path.dirname(dll),
      stdio: ['ignore', out, out],
      env: {
        ...process.env,
        DOTNET_ROOT,
        DOTNET_ReadyToRun: process.env.LDP_READY_TO_RUN ?? '0',
        DISPLAY: xvfb.display,
        WPF_LINUX_WIN32_SHIM: path.join(FRAMEWORK_DIR, 'libwpfwin32.so'),
        DOTNET_STARTUP_HOOKS: hook,
        LDP_A11Y_DUMP: treePath,
        LDP_A11Y_SCREEN: SCR,
      },
    });
    const win = await findWindow(xvfb.display, `${sampleTitle} [${SCR}]`);
    if (win) await waitMapped(xvfb.display, win.id);
    // 等钩子写出树（最多 40 s）
    let waited = 0;
    while (!fs.existsSync(treePath) && waited < 40000) { await sleep(250); waited += 250; }
    // 【K-1524 残余缺口】frame↔xwininfo 外部锚点：窗口 id 优先取树里 IF-071 的 `window.id`
    // （TreeDumper 当前未写该字段，缺失时回落 findWindow 命中的 X 窗口 id）。
    // 取不到时不判红：readFrameAnchor 返回 {ok:false,reason}，读数里记 geometry.frame_checked=false。
    let anchorId = win?.id ?? null;
    try { anchorId = JSON.parse(fs.readFileSync(treePath, 'utf8'))?.window?.id ?? anchorId; } catch { /* 树还没写好：仍可用 findWindow 的 id */ }
    frameAnchor = readFrameAnchor(xvfb.display, anchorId);
  } finally {
    if (app) try { app.kill('SIGTERM'); } catch {}
    xvfb.kill();
  }
  if (!fs.existsSync(treePath)) {
    const file = writeReadout('FAIL', [{ kind: 'not_implemented', detail: '40 s 内没有导出 UIA 树（先看读数目录的 app-uia.log）' }], { nodes: [] }, 'uia');
    console.log(`snapshot --uia: 未导出树，读数 FAIL：${path.relative(ROOT, file)}`);
    process.exit(1);
  }
  // 【L14 原子读：2026-12-01】钩子侧已改成「临时文件 + rename」（TreeDumper.WriteAtomic），
  //   但这里仍要防两件事：旧版钩子/被 kill 的进程留下的半截文件；人工放进来的截断文件。
  //   解析失败=真树不可用（not_implemented），落 FAIL 读数后退出 —— 不许抛 TypeError 让上层
  //   「看不到读数」再去捡上一轮的旧读数（那正是 L13 假绿的入口）。
  try {
    tree = JSON.parse(fs.readFileSync(treePath, 'utf8'));
  } catch (e) {
    const file = writeReadout('FAIL', [{ kind: 'not_implemented', detail: `真树文件不是完整 JSON：${e.message}` }], { nodes: [] }, 'uia');
    console.log(`snapshot --uia: 真树文件不可解析，读数 FAIL：${path.relative(ROOT, file)}`);
    process.exit(1);
  }
  // 钩子导出失败时写的是常量文案 `{"error":"timeout: 30 s 内 WPF MainWindow 与 WinForms Application.OpenForms 都不可用"}`（SCR-07 现场）。
  //   原来这里直接往下走 `tree.nodes.map` ⇒ TypeError 崩掉、**一条读数都不落**，
  //   上层只能靠"有没有读数"猜，最后被 fake 源顶成 DEGRADED —— 失败现场丢失。
  //   现在把 error 当成 not_implemented 如实落一条读数（FAIL，不是静默）。
  if (tree.error || !Array.isArray(tree.nodes)) {
    const file = writeReadout('FAIL', [{ kind: 'not_implemented', detail: `真树未导出：${tree.error || '树里没有 nodes'}` }], { nodes: [] }, 'uia');
    console.log(`snapshot --uia: 真树未导出，读数 FAIL：${path.relative(ROOT, file)}`);
    process.exit(1);
  }
  // 锚点写进树（`tree.env.frame_anchor`）：`--from --geometry` 复放树副本时用的是**采集时的外部基准**，
  // 所以整棵树被人为平移后仍会红（其余三条自洽断言对平移不敏感、仍绿）。
  if (frameAnchor) tree.env = { ...(tree.env || {}), frame_anchor: frameAnchor };
}

if (has('live')) {
  const probe = spawnSync('sh', ['-c', 'busctl --user list 2>/dev/null | grep -c a11y || true'], { encoding: 'utf8' });
  const n = Number((probe.stdout || '0').trim()) || 0;
  const file = writeReadout('SKIP', [{ kind: 'not_implemented', detail: `MOD-81 的 WPF AT-SPI 投影未实现（本处 SKIP）；WinForms 的控件级 AT-SPI 桥由 40-build/appliers/winforms-a11y + 50-verify/a11y/atspi-probe.mjs 覆盖；总线上 a11y 服务数=${n}` }], { nodes: [] }, 'live');
  console.log(`snapshot --live: 真桥未实现，读数标 SKIP（不是 PASS）：${path.relative(ROOT, file)}`);
  process.exit(0);
}

if (tree) {
  // --uia 已取到真 UIA 树，继续走下面的校验与 diff
} else if (has('from')) {
  const from = path.resolve(ROOT, val('from'));
  tree = JSON.parse(fs.readFileSync(from, 'utf8'));
} else if (has('fake')) {
  const child = spawn('python3', [STUB, '--serve', '--expect', EXPECT], { stdio: ['ignore', 'pipe', 'pipe'] });
  const ready = await new Promise((resolve, reject) => {
    let buf = '';
    const t = setTimeout(() => reject(new Error('桩件 30 s 内未 READY')), 30000);
    child.stdout.on('data', (d) => {
      buf += d.toString();
      const line = buf.split('\n').find((l) => l.startsWith('READY '));
      if (line) {
        clearTimeout(t);
        resolve(JSON.parse(line.slice('READY '.length)));
      }
    });
    child.on('exit', (c) => reject(new Error(`桩件提前退出 rc=${c}`)));
  }).catch((e) => {
    console.error(`ERROR 起 Fake AT-SPI 失败：${e.message}`);
    child.kill('SIGTERM');
    process.exit(1);
  });
  const nodes = [];
  for (const w of expect.nodes) {
    const r = spawnSync('python3', [STUB, '--query', w.path, '--address', ready.address, '--json'], { encoding: 'utf8', timeout: 20000 });
    if (r.status !== 0) {
      console.error(`ERROR 查询 ${w.path} 失败：${(r.stderr || '').trim().split('\n')[0]}`);
      child.kill('SIGTERM');
      process.exit(1);
    }
    const got = JSON.parse(r.stdout).node;
    nodes.push({
      path: got.path,
      role: got.role,
      name: got.name,
      states: got.states || [],
      actions: got.actions || [],
      bounds: got.bounds ?? null,
      value: got.value ?? null,
      relations: got.relations ?? [],
    });
  }
  child.kill('SIGTERM');
  tree = {
    app: { name: 'LinuxDesktopPerfect sample', scr: SCR },
    window: { name: expect.nodes[0] ? expect.nodes[0].name : SCR },
    env: { runner: 'fake', atspi: 'FakeStub', address_kind: 'private-dbus' },
    seq: 1,
    nodes,
  };
} else {
  console.error('用法：--fake | --from <tree.json> | --live | --selftest');
  process.exit(1);
}

const treeFile = writeTree(tree);
const invalid = validateTree(tree);
const extraNodes = [];
const sessionLimited = [];
const structDiffs = diffTree(tree, expect, extraNodes, sessionLimited);
// 几何自洽只对真树生效（K-1524）：`--uia` 是判定路径；`--from + --geometry` 只用于对树副本复放取证。
//   `--fake` 的桩件是拿期望文件回话的（几何恒来自期望），判它等于自证，故不启用。
const geometryEnabled = has('uia') || (has('from') && has('geometry'));
const geometry = geometryEnabled ? diffGeometry(tree) : { diffs: [], info: null };
const diffs = [...structDiffs, ...geometry.diffs];
const bounds = diffBounds(tree, expect);
const verdict = invalid.length || diffs.length ? 'FAIL' : 'PASS';
const file = writeReadout(verdict, [...invalid, ...diffs], tree, tree.env?.runner || 'from-file', {
  bounds_diff: bounds,
  extra_nodes: extraNodes,
  session_limited: sessionLimited,
  geometry: geometry.info ? { ...geometry.info, diffs: geometry.diffs.length } : { enabled: false, note: '非真树路径（--fake/--from 未加 --geometry），几何自洽不参与判定' },
});
const byKind = [...invalid, ...diffs].reduce((m, d) => ((m[d.kind] = (m[d.kind] || 0) + 1), m), {});
// 【差异分类（R8-⑤）】把 `missing_node` 里落在"下沉语义压平的容器"下的那些单独计数。
//   读数的 `结构差异` 总数**不变**（不降低标准），只是额外给出 `其中结构性=N`，
//   让"还差多少是真缺口、多少是投影模型的固有差异"一眼可见。
const structuralCount = diffs.filter((d) => d.structural === true).length;
console.log(`snapshot: ${SCR} 节点 ${tree.nodes.length}/${expect.nodes.length}；结构差异 ${structDiffs.length}${structuralCount ? `（其中结构性=${structuralCount}）` : ''}${structDiffs.length ? ` ${JSON.stringify(byKind)}` : ''}；几何自洽 ${geometryEnabled ? `${geometry.diffs.length}（已检 ${geometry.info.checked}，缺几何 ${geometry.info.null_bounds}，真实零尺寸 ${geometry.info.zero_size.length}，frame 锚点 ${geometry.info.frame_checked ? '已检' : `跳过：${geometry.info.frame_skip}`}）` : '不判（非真树路径）'}；bounds 单列 ${bounds.length}；多余节点 ${extraNodes.length}；会话受限 ${sessionLimited.length}`);
console.log(`  tree：${path.relative(ROOT, treeFile)}`);
console.log(`  读数：${path.relative(ROOT, file)}（verdict=${verdict}）`);
process.exit(verdict === 'PASS' ? 0 : 1);
