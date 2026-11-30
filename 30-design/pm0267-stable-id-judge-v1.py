#!/usr/bin/env python3
# PM-0267 跨拍稳定标识判据 v1（2026-11-22，质量；未签，签后转正入清单）
#
# 判什么：同一控件在「两拍」之间是否拿到同一个稳定标识，而不是每拍 walk 序重排的 /ctl_N；
#         并检查语义位（set_state 推上去的位）有没有在第 2 拍回落基线 —— 回落＝「改回条件推」的签名。
#
# 口径（大肥鱼 2026-11-22 三条裁定，架构两级口径）：
#   ①「稳定」＝同一个控件跨拍同 id、控件消失后 id 不复用（复用必须可判）、树变后未变节点不动；
#   ② 否决「每拍 walk 序号」；「同快照内唯一」不算稳定；
#   ③ 重建事件由托管侧产生（分配新 id 时打一行 REBUILD role=… name=…）：无事件的 id 变化照旧判红。
#   句柄级 id 只在本实例有效（SESSION_SCOPED=1，重启重置），不许当跨会话持久 id。
#   红线四键（不许当稳定键）：/ctl_N、几何/坐标、name 单独、对象地址。
#
# 五道门：
#   G1 两拍必须不同（同快照 ⇒ SAME_SNAPSHOT/4；既无树变也无顺序变 ⇒ UNASSERTABLE/4）
#   G2 同一 (role,name) 两拍 id 必须相同；唯一例外＝带 REBUILD 事件（记 FACT，不判红）
#   G3 判别力：同一份数据按 /ctl_N 对齐必须暴露错配，否则 NO_DISCRIMINATION/4（证据不足，不许判过）
#   G4 树变后的增删：新增可拿新 id、删除可消失，未变节点 id 必须全保持（显式落一行）
#   G5 语义位跨拍不回落：A 拍某 id 带非基线位、B 拍同一 id 位没了 ⇒ SEM_REGRESSED/1
#
# G5 的机制（代码链，不是观测）：
#   托管每拍先 ClearControls(hwnd)（UiaBridge.cs:294）再 int id=1（:301）重建整棵树；
#   shim 侧重注册时把槽位清零 —— win32_atspi.c:2018 `n->has_value=0`、:2022
#   `n->has_semantic=0 /* 重注册后必须由托管侧重推，不许沿用旧位 */`。
#   所以「只在状态变化时推」会让第 2 拍起语义位回落基线（r2 注释同结论，见 UiaBridge.cs:136-139/:173-174）。
#   G5 只判现象（回落＝红）；要归因（条件推 / 未推 / 别的路径清位）须配 setstate 日志，本判据不替它归因。
#
# 快照格式（每行一节点；id=句柄级，sem=语义位可选；id 的派生由系统底层定，判据只当字符串）：
#   NODE id=<句柄级标识> role=<ROLE> name=<名称> ctl=<walk 序编号> [sem=<语义位>]
#   REBUILD role=<ROLE> name=<名称>          # 托管侧重建事件（可选行）
#   name 不许含空格（含空格请先转义成 %20），否则整行判格式不合规 ⇒ UNASSERTABLE。
#   sem 基线写法：省略、`-`、`0`、`0x0`、`base`。非基线示例：`FOCUSED`、`FOCUSED|FOCUSABLE`、`0x0000000c`。
#
# 用法：pm0267-stable-id-judge-v1.py --snap-a <A> --snap-b <B> [--id-only] | --selftest
#   --id-only：声明本窗只测标识、不测语义位（显式跳过 G5，打 SEM_PERSIST=SKIPPED_ID_ONLY）。
#   不带 --id-only 时，两拍都没有非基线语义位 ⇒ UNASSERTABLE/4（缺项不猜）。
# 退出：0 稳定成立；1 标识错配/复用 或 语义位回落；4 证据不足（同快照/无判别力/缺语义位/格式错）。
import argparse
import os
import re
import sys

BASE_TOKENS = {"", "-", "0", "0x0", "0x00000000", "base", "BASE", "none", "NONE"}


def is_nonbase(sem):
    if sem is None:
        return False
    return sem.strip() not in BASE_TOKENS


def load_snapshot(path):
    rows, bad, rebuilds = [], [], []
    try:
        fh = open(path, "r", encoding="utf-8", errors="replace")
    except OSError:
        return [], [{"bad": True, "ln": 0, "raw": "无法打开 %s" % path}], []
    with fh:
        for ln, line in enumerate(fh, 1):
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            mr = re.match(r"^REBUILD\s+role=(\S+)\s+name=(\S+)$", line)
            if mr:
                rebuilds.append((mr.group(1), mr.group(2)))
                continue
            m = re.match(r"^NODE\s+id=(\S+)\s+role=(\S+)\s+name=(\S+)\s+ctl=(\d+)(?:\s+sem=(\S+))?$", line)
            if not m:
                bad.append({"bad": True, "ln": ln, "raw": line})
                continue
            rows.append({"id": m.group(1), "role": m.group(2), "name": m.group(3),
                         "ctl": int(m.group(4)), "sem": m.group(5), "ln": ln})
    return rows, bad, rebuilds


def judge(a_path, b_path, verbose=True, id_only=False):
    log = []

    def emit(s):
        log.append(s)
        if verbose:
            print(s)

    A, bad_a, rb_a = load_snapshot(a_path)
    B, bad_b, rb_b = load_snapshot(b_path)
    if not A or not B:
        emit("VERDICT=UNASSERTABLE")
        emit("REASON=快照缺失或无 NODE 行（A=%d B=%d）" % (len(A), len(B)))
        emit("EXIT=4")
        return 4
    if bad_a or bad_b:
        emit("VERDICT=UNASSERTABLE")
        emit("REASON=快照有格式不合规行（A=%d B=%d）：%s"
             % (len(bad_a), len(bad_b), (bad_a + bad_b)[0]["raw"][:60]))
        emit("EXIT=4")
        return 4

    # G1 禁止同快照自证（sem 也算进比对：只有语义位变的两拍不能证明 id 稳定）
    if [(r["id"], r["role"], r["name"], r["ctl"], r["sem"]) for r in A] == \
       [(r["id"], r["role"], r["name"], r["ctl"], r["sem"]) for r in B]:
        emit("VERDICT=SAME_SNAPSHOT")
        emit("REASON=两拍完全相同；同一快照不能证明跨拍稳定（G1）")
        emit("EXIT=4")
        return 4

    order_a = [(r["role"], r["name"]) for r in A]
    order_b = [(r["role"], r["name"]) for r in B]
    tree_change = set(order_a) != set(order_b)
    order_change = order_a != order_b
    emit("SNAP A=%d B=%d tree_change=%s order_change=%s"
         % (len(A), len(B), tree_change, order_change))
    if not (tree_change or order_change):
        emit("VERDICT=UNASSERTABLE")
        emit("REASON=两拍既无树变也无顺序变，测不到跨拍稳定（G1）")
        emit("EXIT=4")
        return 4

    def by_key(rows):
        d = {}
        for r in rows:
            d.setdefault((r["role"], r["name"]), []).append(r)
        return d

    ka, kb = by_key(A), by_key(B)
    common = sorted(set(ka) & set(kb))
    added, removed = sorted(set(kb) - set(ka)), sorted(set(ka) - set(kb))
    emit("PAIR common=%d onlyA=%d onlyB=%d" % (len(common), len(removed), len(added)))
    if not common:
        emit("VERDICT=UNASSERTABLE")
        emit("REASON=两拍没有可配对的同一控件（共同 (role,name)=0）")
        emit("EXIT=4")
        return 4

    # G2 同一控件两拍 id 必须相同；只有带 REBUILD 事件的合法重建才豁免（出 FACT，不判红）
    rebuild_set = set(rb_a) | set(rb_b)
    id_mismatch, id_changed_rebuilt = [], []
    for key in common:
        ia = {r["id"] for r in ka[key]}
        ib = {r["id"] for r in kb[key]}
        if ia == ib:
            continue
        line = "%s/%s: %s -> %s" % (key[0], key[1], sorted(ia), sorted(ib))
        if key in rebuild_set:
            id_changed_rebuilt.append(line)
        else:
            id_mismatch.append(line)
    matched = len(common) - len(id_mismatch) - len(id_changed_rebuilt)
    emit("ID_STABILITY matched=%d mismatch=%d rebuilt=%d"
         % (matched, len(id_mismatch), len(id_changed_rebuilt)))
    for m in id_mismatch[:5]:
        emit("  ID_MISMATCH " + m)
    for m in id_changed_rebuilt[:5]:
        emit("  FACT ID_CHANGE_REBUILT " + m)

    # id 复用：同一 id 在两拍指向不同 (role,name)；旧主人已消失的单独记为「删除后复用」
    id_a = {}
    for r in A:
        id_a.setdefault(r["id"], set()).add((r["role"], r["name"]))
    b_keys = {(r["role"], r["name"]) for r in B}
    reuse, reuse_after_delete = [], []
    for r in B:
        if r["id"] not in id_a:
            continue
        if (r["role"], r["name"]) in id_a[r["id"]]:
            continue
        old_keys = id_a[r["id"]]
        if not (old_keys & b_keys):
            reuse_after_delete.append("%s: 旧 %s → 新 %s/%s"
                                      % (r["id"], sorted(old_keys), r["role"], r["name"]))
        else:
            reuse.append("%s: %s/%s" % (r["id"], r["role"], r["name"]))
    emit("ID_REUSE=%d ID_REUSE_AFTER_DELETE=%d" % (len(reuse), len(reuse_after_delete)))
    for m in reuse[:5]:
        emit("  ID_REUSE " + m)
    for m in reuse_after_delete[:5]:
        emit("  ID_REUSE_AFTER_DELETE " + m)

    # 语义级只判「对位候选」：命中 ≥2 记 UNSTABLE 并列候选，命中 0 记 NO_MATCH（不当稳定键）
    sem_unstable = sem_no_match = 0
    for key in added:
        node = kb[key][0]
        if not node.get("sem"):
            continue
        cand = [r for r in A if r.get("sem") == node["sem"]]
        if len(cand) >= 2:
            sem_unstable += 1
            emit("  FACT SEM_UNSTABLE %s/%s key=%s candidates=%d"
                 % (key[0], key[1], node["sem"], len(cand)))
        elif not cand:
            sem_no_match += 1
            emit("  FACT SEM_NO_MATCH %s/%s key=%s" % (key[0], key[1], node["sem"]))
    emit("SEM_CANDIDATES unstable=%d no_match=%d" % (sem_unstable, sem_no_match))

    # G3 判别力：按 ctl 对齐必须出现错配
    ca, cb = {}, {}
    for r in A:
        ca[r["ctl"]] = (r["role"], r["name"])
    for r in B:
        cb[r["ctl"]] = (r["role"], r["name"])
    ctl_common = sorted(set(ca) & set(cb))
    ctl_mismatch = [n for n in ctl_common if ca[n] != cb[n]]
    emit("CTL_BASELINE compared=%d mismatch=%d" % (len(ctl_common), len(ctl_mismatch)))
    for n in ctl_mismatch[:5]:
        emit("  CTL_MISMATCH ctl=%d %s -> %s" % (n, ca[n], cb[n]))

    # G4 未变节点（同 (role,name) 配对者）的 id 保持情况，显式落一行供判词引用
    emit("G4 unchanged=%d ids_kept=%d added=%d removed=%d"
         % (len(common), matched, len(added), len(removed)))

    # G5 语义位跨拍不回落（判「改回条件推」的签名；只判现象，不归因）
    id_ma, id_mb = {}, {}
    for r in A:
        id_ma.setdefault(r["id"], r)
    for r in B:
        id_mb.setdefault(r["id"], r)
    shared_ids = sorted(set(id_ma) & set(id_mb))
    sem_regress, sem_changed = [], []
    nb_a = sum(1 for r in A if is_nonbase(r["sem"]))
    nb_b = sum(1 for r in B if is_nonbase(r["sem"]))
    for i in shared_ids:
        sa, sb = id_ma[i]["sem"], id_mb[i]["sem"]
        if not is_nonbase(sa):
            continue
        node = "%s(%s/%s)" % (i, id_ma[i]["role"], id_ma[i]["name"])
        if not is_nonbase(sb):
            sem_regress.append("%s: %s -> %s" % (node, sa, sb if sb else "基线/无"))
        elif sa != sb:
            sem_changed.append("%s: %s -> %s" % (node, sa, sb))
    if id_only:
        emit("SEM_PERSIST=SKIPPED_ID_ONLY nonbase_a=%d nonbase_b=%d" % (nb_a, nb_b))
    else:
        emit("SEM_PERSIST checked_ids=%d nonbase_a=%d nonbase_b=%d regressed=%d changed=%d"
             % (len(shared_ids), nb_a, nb_b, len(sem_regress), len(sem_changed)))
        for m in sem_regress[:5]:
            emit("  SEM_REGRESSED " + m)
        for m in sem_changed[:5]:
            emit("  FACT SEM_BITS_CHANGED " + m)
        if nb_a == 0 and nb_b == 0:
            emit("FACT SEM_NOT_STIMULATED 两拍都没有非基线语义位")

    # 判定：红优先于「证据不足」；证据不足优先于「过」
    if id_mismatch or reuse or reuse_after_delete:
        emit("VERDICT=ID_MISMATCH")
        emit("REASON=跨拍标识不稳 / id 被复用（G2）：漂移 %d、复用 %d、删除后复用 %d"
             % (len(id_mismatch), len(reuse), len(reuse_after_delete)))
        emit("EXIT=1")
        return 1
    if sem_regress:
        emit("VERDICT=SEM_REGRESSED")
        emit("REASON=同一 id 的语义位在 B 拍回落基线 %d 处（G5）：这是「改回条件推」的可观测签名，"
             "清 s_stateLast/s_valueLast 时不许把每拍无条件重推改回条件推" % len(sem_regress))
        emit("EXIT=1")
        return 1
    if not id_only and nb_a == 0 and nb_b == 0:
        emit("VERDICT=UNASSERTABLE")
        emit("REASON=本窗无任何非基线语义位（缺项不猜，G5 未观测）；纯标识窗请显式加 --id-only")
        emit("EXIT=4")
        return 4
    if not ctl_mismatch:
        emit("VERDICT=NO_DISCRIMINATION")
        emit("REASON=同一份数据按 /ctl_N 对齐也没有错配，证明不了新标识更好（G3）")
        emit("EXIT=4")
        return 4
    emit("VERDICT=PASS_STABLE_ID")
    emit("REASON=共同控件 %d 个两拍 id 全同、无复用；按 ctl 对齐暴露 %d 处错配（有判别力）%s"
         % (len(common), len(ctl_mismatch),
            "；语义位 checked=%d 无回落" % len(shared_ids) if not id_only and nb_a else ""))
    emit("EXIT=0")
    return 0


A_GREEN = """# PM-0267 快照 A（SELFTEST 合成件）
NODE id=row:table:master role=ROLE_TABLE_ROW name=master ctl=50
NODE id=row:table:branch role=ROLE_TABLE_ROW name=branch ctl=51
NODE id=row:table:tag role=ROLE_TABLE_ROW name=tag ctl=52
NODE id=row:table:remote role=ROLE_TABLE_ROW name=remote ctl=53
NODE id=row:table:stash role=ROLE_TABLE_ROW name=stash ctl=54
"""
B_GREEN = """# PM-0267 快照 B（SELFTEST 合成件，插一行导致 walk 序整体后移）
NODE id=row:table:master role=ROLE_TABLE_ROW name=master ctl=51
NODE id=row:table:branch role=ROLE_TABLE_ROW name=branch ctl=52
NODE id=row:table:tag role=ROLE_TABLE_ROW name=tag ctl=53
NODE id=row:table:remote role=ROLE_TABLE_ROW name=remote ctl=54
NODE id=row:table:stash role=ROLE_TABLE_ROW name=stash ctl=55
NODE id=row:table:newrow role=ROLE_TABLE_ROW name=newrow ctl=50
"""
B_CTL_SAME = """# PM-0267 快照 B（ctl 未动：无判别力）
NODE id=row:table:master role=ROLE_TABLE_ROW name=master ctl=50
NODE id=row:table:branch role=ROLE_TABLE_ROW name=branch ctl=51
NODE id=row:table:tag role=ROLE_TABLE_ROW name=tag ctl=52
NODE id=row:table:remote role=ROLE_TABLE_ROW name=remote ctl=53
NODE id=row:table:stash role=ROLE_TABLE_ROW name=stash ctl=54
NODE id=row:table:newrow role=ROLE_TABLE_ROW name=newrow ctl=55
"""
B_ID_REUSED = B_GREEN.replace("id=row:table:newrow", "id=row:table:master")
B_ID_SHIFTED = B_GREEN.replace("id=row:table:branch", "id=row:table:branchX")

# 合法重建：branch 的元素被重建（带托管侧 REBUILD 事件）⇒ id 变了但允许，且必须出 FACT
B_REBUILD = B_GREEN.replace("id=row:table:branch", "id=row:table:branchR") + \
    "REBUILD role=ROLE_TABLE_ROW name=branch\n"

# 语义级只作对位候选：新行 sem 命中 2 个旧节点 ⇒ 记 UNSTABLE，但不改判定
A_SEM = """# PM-0267 快照 A（SELFTEST 合成件，带语义键）
NODE id=h:1 role=ROLE_TABLE_ROW name=master ctl=50 sem=s:dup
NODE id=h:2 role=ROLE_TABLE_ROW name=branch ctl=51 sem=s:dup
NODE id=h:3 role=ROLE_TABLE_ROW name=tag ctl=52 sem=s:tag
"""
B_SEM = """# PM-0267 快照 B（SELFTEST 合成件，带语义键，插行导致 walk 序后移）
NODE id=h:1 role=ROLE_TABLE_ROW name=master ctl=51 sem=s:dup
NODE id=h:2 role=ROLE_TABLE_ROW name=branch ctl=52 sem=s:dup
NODE id=h:3 role=ROLE_TABLE_ROW name=tag ctl=53 sem=s:tag
NODE id=h:9 role=ROLE_TABLE_ROW name=newrow ctl=50 sem=s:dup
"""

# 删除后 id 复用：stash 在 B 消失，其 id h:3 被 newrow 占用 ⇒ 必须判红
A_DEL = """# PM-0267 快照 A（SELFTEST 合成件）
NODE id=h:1 role=ROLE_TABLE_ROW name=master ctl=50
NODE id=h:2 role=ROLE_TABLE_ROW name=branch ctl=51
NODE id=h:3 role=ROLE_TABLE_ROW name=stash ctl=52
"""
B_DEL = """# PM-0267 快照 B（SELFTEST 合成件，删 stash 后把它的 id 给了新行）
NODE id=h:1 role=ROLE_TABLE_ROW name=master ctl=51
NODE id=h:2 role=ROLE_TABLE_ROW name=branch ctl=52
NODE id=h:3 role=ROLE_TABLE_ROW name=newrow ctl=50
"""

# G5 语义位跨拍保持 / 回落（大肥鱼 11-22 要求的负测：改回条件推必须判红）
A_SEMP = """# PM-0267 快照 A（SELFTEST 合成件，驱动后带语义位）
NODE id=h:1 role=ROLE_TABLE_ROW name=master ctl=50 sem=FOCUSED
NODE id=h:2 role=ROLE_TABLE_ROW name=branch ctl=51 sem=FOCUSED|FOCUSABLE
NODE id=h:3 role=ROLE_TABLE_ROW name=tag ctl=52
"""
B_SEMP = """# PM-0267 快照 B（SELFTEST 合成件，插行后 walk 序后移，语义位仍被每拍重推）
NODE id=h:1 role=ROLE_TABLE_ROW name=master ctl=51 sem=FOCUSED
NODE id=h:2 role=ROLE_TABLE_ROW name=branch ctl=52 sem=FOCUSED|FOCUSABLE
NODE id=h:3 role=ROLE_TABLE_ROW name=tag ctl=53
NODE id=h:9 role=ROLE_TABLE_ROW name=newrow ctl=50
"""
# 条件推：shim 每拍清槽位，第 2 拍没人重推 ⇒ master 的 FOCUSED 回落基线
B_SEMP_REGRESS = B_SEMP.replace("name=master ctl=51 sem=FOCUSED", "name=master ctl=51")
# 条件推最坏形态：第 2 拍所有语义位全回落
B_SEMP_ALL_LOST = """# PM-0267 快照 B（SELFTEST 合成件，条件推：第 2 拍语义位全回落）
NODE id=h:1 role=ROLE_TABLE_ROW name=master ctl=51
NODE id=h:2 role=ROLE_TABLE_ROW name=branch ctl=52
NODE id=h:3 role=ROLE_TABLE_ROW name=tag ctl=53
NODE id=h:9 role=ROLE_TABLE_ROW name=newrow ctl=50
"""


def make_fixtures(root):
    os.makedirs(root, exist_ok=True)
    files = {
        "a.txt": A_GREEN, "b_green.txt": B_GREEN,
        "b_ctl_same.txt": B_CTL_SAME,
        "b_id_reused.txt": B_ID_REUSED,
        "b_id_shifted.txt": B_ID_SHIFTED,
        "a_self.txt": A_GREEN,
        "a_sem.txt": A_SEM,
        "b_sem.txt": B_SEM,
        "a_del.txt": A_DEL,
        "b_del.txt": B_DEL,
        "b_rebuild.txt": B_REBUILD,
        "a_semp.txt": A_SEMP,
        "b_semp.txt": B_SEMP,
        "b_semp_regress.txt": B_SEMP_REGRESS,
        "b_semp_all_lost.txt": B_SEMP_ALL_LOST,
        "a_bad.txt": "# 坏格式\nNODE id=h:1 role=ROLE name=with space ctl=50\n",
    }
    paths = {}
    for name, body in files.items():
        p = os.path.join(root, name)
        with open(p, "w", encoding="utf-8") as fh:
            fh.write(body)
        paths[name] = p
    return paths


def run_selftest(root):
    import contextlib
    import io
    p = make_fixtures(root)
    # (name, A, B, want_rc, want_verdict, id_only)
    cases = [
        ("green_stable", p["a.txt"], p["b_green.txt"], 0, "PASS_STABLE_ID", True),
        ("red_id_reused", p["a.txt"], p["b_id_reused.txt"], 1, "ID_MISMATCH", True),
        ("red_id_shifted", p["a.txt"], p["b_id_shifted.txt"], 1, "ID_MISMATCH", True),
        ("red_no_discrimination", p["a.txt"], p["b_ctl_same.txt"], 4, "NO_DISCRIMINATION", True),
        ("red_same_snapshot", p["a.txt"], p["a_self.txt"], 4, "SAME_SNAPSHOT", True),
        ("red_missing", p["a.txt"], os.path.join(root, "nope.txt"), 4, "UNASSERTABLE", True),
        ("green_sem_unstable_fact", p["a_sem.txt"], p["b_sem.txt"], 0, "PASS_STABLE_ID", False),
        ("red_reuse_after_delete", p["a_del.txt"], p["b_del.txt"], 1, "ID_MISMATCH", True),
        ("green_rebuilt_allowed", p["a.txt"], p["b_rebuild.txt"], 0, "PASS_STABLE_ID", True),
        # G5：大肥鱼 11-22 要求的负测——改回条件推必须判红
        ("green_sem_persist", p["a_semp.txt"], p["b_semp.txt"], 0, "PASS_STABLE_ID", False),
        ("red_sem_regressed", p["a_semp.txt"], p["b_semp_regress.txt"], 1, "SEM_REGRESSED", False),
        ("red_sem_all_lost", p["a_semp.txt"], p["b_semp_all_lost.txt"], 1, "SEM_REGRESSED", False),
        ("unassert_sem_not_stimulated", p["a.txt"], p["b_green.txt"], 4, "UNASSERTABLE", False),
        ("red_bad_format", p["a_bad.txt"], p["b_green.txt"], 4, "UNASSERTABLE", True),
    ]
    fails = []
    for name, a, b, want_rc, want_v, id_only in cases:
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = judge(a, b, verbose=True, id_only=id_only)
        out = buf.getvalue()
        m = re.search(r"^VERDICT=(\S+)$", out, re.M)
        got = m.group(1) if m else ""
        ok = (rc == want_rc and got == want_v)
        print("SELFTEST_CASE=%s want=%s/%d got=%s/%d %s"
              % (name, want_v, want_rc, got, rc, "OK" if ok else "MISMATCH"))
        if not ok:
            print("---- 输出回放 " + name + " ----")
            print(out.rstrip())
            fails.append(name)
    print("SELFTEST_CASES=%d FAILURES=%d" % (len(cases), len(fails)))
    print("SELFTEST=%s" % ("PASS" if not fails else "FAIL " + ",".join(fails)))
    return 0 if not fails else 1


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--snap-a")
    ap.add_argument("--snap-b")
    ap.add_argument("--id-only", action="store_true",
                    help="本窗只测标识，不测语义位（显式跳过 G5）")
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--selftest-dir", default="/home/links-dev/deploy-artifacts/pm0267/selftest-v1")
    a = ap.parse_args()
    if a.selftest:
        return run_selftest(a.selftest_dir)
    if not a.snap_a or not a.snap_b:
        print("USAGE=--snap-a <A> --snap-b <B> [--id-only] | --selftest")
        print("VERDICT=UNASSERTABLE")
        print("EXIT=4")
        return 4
    return judge(a.snap_a, a.snap_b, id_only=a.id_only)


if __name__ == "__main__":
    sys.exit(main())
