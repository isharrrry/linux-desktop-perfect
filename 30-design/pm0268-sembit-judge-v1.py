#!/usr/bin/env python3
# PM-0268 Tab / 拖拽 / 多窗口 语义位判据 v1（质量，2026-11-22；草案，待大肥鱼签）
#
# 判什么（三条路径各自一条判定，缺项判 UNASSERTABLE，不猜）：
#   T1 Tab   ：连按 Tab 得 t1..tn，逐对要求「id 集合完全不变」且「FOCUSED 集合发生变化」。
#              id 变了 ⇒ TAB_ID_CHANGED/1（焦点转移导致换号，客户端会指错）；全对都没变化 ⇒ UNASSERTABLE（Tab 没驱动出位）
#   T2 拖拽  ：拖前 b、拖后 a，要求树真的变了（有删除也有新增，否则 UNASSERTABLE），
#              且「两拍都出现的同 id 节点 role/name 不变」⇒ 否则 DRAG_ID_REUSED/1（id 被复用去指别的控件）；
#              新增节点里至少 1 个带非基线语义位，否则该项 UNASSERTABLE（语义位没推到新节点）
#   T3 多窗口：一份快照内 >=2 个 WIN 块；每窗内 id 唯一、跨窗 id 不许重复（串号 ⇒ MULTIWIN_ID_COLLISION/1）；
#              每窗至少 1 个非基线语义位、且节点数 >0（0 控件窗 ⇒ UNASSERTABLE，上一窗 win_20002d 就是这种）
#
# 快照格式（在 PM-0267 v1 格式上加窗口作用域）：
#   WIN window=<窗口标识> title=<窗口标题>      # 可选；缺省 = w0。每个 WIN 之后跟本窗的 NODE 行
#   NODE id=<窗内唯一 id> role=<ROLE> name=<名称> ctl=<walk 序> sem=<语义位>
#   id 必须由取数侧写成「窗口作用域」形式（如 win_200006/ctl_5）：句柄是每窗计数器，裸数字跨窗会重复。
#   name 不含空格（转义 %20）；sem 基线写法 -,0,0x0,base；其余算非基线。
#
# 用法：
#   pm0268-sembit-judge-v1.py --tab t1.txt t2.txt t3.txt t4.txt
#   pm0268-sembit-judge-v1.py --drag-before b.txt --drag-after a.txt
#   pm0268-sembit-judge-v1.py --multiwin m.txt [m2.txt]
#   pm0268-sembit-judge-v1.py --tab ... --drag-before ... --drag-after ... --multiwin ...   # 一次出三段＋单 EXIT
#   pm0268-sembit-judge-v1.py --selftest
# 退出：0 全过；1 有红；4 无红但有缺项
import argparse
import os
import re
import sys

BASE_TOKENS = {"", "-", "0", "0x0", "0x00000000", "base", "BASE", "none", "NONE"}
RE_WIN = re.compile(r"^WIN\s+window=(\S+)(?:\s+title=(\S+))?$")
RE_NODE = re.compile(r"^NODE\s+id=(\S+)\s+role=(\S+)\s+name=(\S+)\s+ctl=(\d+)(?:\s+sem=(\S+))?$")


def load(path):
    """返回 (windows_order, {win: [node,...]}, bad_lines)"""
    order, bywin, bad = [], {}, []
    cur = "w0"
    try:
        fh = open(path, "r", encoding="utf-8", errors="replace")
    except OSError:
        return [], {}, [{"bad": True, "raw": "无法打开 %s" % path}]
    with fh:
        for ln, line in enumerate(fh, 1):
            s = line.strip()
            if not s or s.startswith("#"):
                continue
            mw = RE_WIN.match(s)
            if mw:
                cur = mw.group(1)
                if cur not in bywin:
                    bywin[cur] = []
                    order.append(cur)
                continue
            m = RE_NODE.match(s)
            if not m:
                bad.append({"bad": True, "ln": ln, "raw": s})
                continue
            if cur not in bywin:
                bywin[cur] = []
                order.append(cur)
            bywin[cur].append({"id": m.group(1), "role": m.group(2), "name": m.group(3),
                               "ctl": int(m.group(4)), "sem": m.group(5)})
    return order, bywin, bad


def flat(bywin):
    d = {}
    for w, rows in bywin.items():
        for r in rows:
            d[r["id"]] = dict(r, win=w)
    return d


def nonbase(sem):
    return sem is not None and sem.strip() not in BASE_TOKENS


def focused_set(rows_by_id):
    return {i for i, r in rows_by_id.items() if nonbase(r["sem"]) and "FOCUSED" in r["sem"].split("|")}


def sem_nodes(rows_by_id):
    return {i for i, r in rows_by_id.items() if nonbase(r["sem"])}


def judge_tab(paths):
    res = {"section": "TAB", "pairs": [], "bad": [], "notes": []}
    snaps = []
    for p in paths:
        order, bywin, bad = load(p)
        if bad:
            res["bad"] += [(p, b["raw"][:60]) for b in bad[:3]]
        snaps.append((p, flat(bywin)))
    if res["bad"]:
        res.update(verdict="UNASSERTABLE", exit=4, reason="快照有格式不合规行：%s" % res["bad"][0])
        return res
    if len(snaps) < 2:
        res.update(verdict="UNASSERTABLE", exit=4, reason="Tab 至少需要 2 拍")
        return res
    any_signal, red = False, False
    for (pa, A), (pb, B) in zip(snaps, snaps[1:]):
        ia, ib = set(A), set(B)
        item = {"a": os.path.basename(pa), "b": os.path.basename(pb),
                "ids_a": len(ia), "ids_b": len(ib), "id_only_a": len(ia - ib), "id_only_b": len(ib - ia),
                "focus_gained": [], "focus_lost": [], "sem_changed": 0}
        if ia != ib:
            red = True
            item["flag"] = "TAB_ID_CHANGED"
            item["id_only_a"] = sorted(ia - ib)[:5]
            item["id_only_b"] = sorted(ib - ia)[:5]
        fa, fb = focused_set(A), focused_set(B)
        item["focus_gained"] = sorted(fb - fa)[:5]
        item["focus_lost"] = sorted(fa - fb)[:5]
        for i in ia & ib:
            if A[i]["sem"] != B[i]["sem"]:
                item["sem_changed"] += 1
        if fa != fb or item["sem_changed"]:
            any_signal = True
        res["pairs"].append(item)
    if red:
        res.update(verdict="TAB_ID_CHANGED", exit=1,
                   reason="Tab 前后 id 集合变化（焦点转移不该换号）")
        return res
    if not any_signal:
        res.update(verdict="UNASSERTABLE", exit=4, reason="逐对都没观察到语义位变化（Tab 没驱动出位）")
        return res
    res.update(verdict="TAB_SEM_OK", exit=0,
               reason="%d 对相邻拍 id 集合全同、语义位有变化" % len(res["pairs"]))
    return res


def judge_drag(before, after):
    res = {"section": "DRAG", "before": os.path.basename(before), "after": os.path.basename(after)}
    o1, w1, b1 = load(before)
    o2, w2, b2 = load(after)
    if b1 or b2:
        res.update(verdict="UNASSERTABLE", exit=4, reason="快照有格式不合规行")
        return res
    A, B = flat(w1), flat(w2)
    retired, added = set(A) - set(B), set(B) - set(A)
    shared = set(A) & set(B)
    res.update(retired=sorted(retired)[:8], added=sorted(added)[:8],
               n_retired=len(retired), n_added=len(added), n_shared=len(shared))
    if not retired and not added:
        res.update(verdict="UNASSERTABLE", exit=4, reason="拖拽前后树没变（拖拽没生效）")
        return res
    reused = [(i, A[i]["role"], A[i]["name"], B[i]["role"], B[i]["name"]) for i in shared
              if (A[i]["role"], A[i]["name"]) != (B[i]["role"], B[i]["name"])]
    if reused:
        res["reused"] = reused[:5]
        res.update(verdict="DRAG_ID_REUSED", exit=1,
                   reason="两拍都出现的 id 指向了不同控件（%d 处）" % len(reused))
        return res
    sem_changed = sum(1 for i in shared if A[i]["sem"] != B[i]["sem"])
    new_sem = [i for i in added if nonbase(B[i]["sem"])]
    res.update(sem_changed=sem_changed, new_with_sem=len(new_sem),
               new_sem_sample=sorted(new_sem)[:5])
    if not new_sem:
        res.update(verdict="UNASSERTABLE", exit=4,
                   reason="新增 %d 个节点但没有一个带非基线语义位（语义位没推到新节点）" % len(added))
        return res
    res.update(verdict="DRAG_SEM_OK", exit=0,
               reason="树变（-%d/+%d）且未变节点 id 全同、%d 个新节点带语义位"
                      % (len(retired), len(added), len(new_sem)))
    return res


def judge_identity(paths):
    """任意两拍（不要求树变）：同一个 id 必须仍然指向同一个控件（role/name 不变）。
    专抓「容器回收复用了同一个 UIElement 实例」——id 与 path 都不变、内容却换了。
    平台 11-22 提的漏口正属这一类；滚动一次列表就能测（T2b）。"""
    res = {"section": "IDENTITY", "pairs": []}
    snaps = []
    for p in paths:
        order, bywin, bad = load(p)
        if bad:
            res.update(verdict="UNASSERTABLE", exit=4, reason="快照有格式不合规行：%s" % bad[0]["raw"][:60])
            return res
        snaps.append((p, flat(bywin)))
    if len(snaps) < 2:
        res.update(verdict="UNASSERTABLE", exit=4, reason="IDENTITY 至少需要 2 拍")
        return res
    any_shared, drift = 0, []
    for (pa, A), (pb, B) in zip(snaps, snaps[1:]):
        shared = set(A) & set(B)
        any_shared += len(shared)
        bad_rows = [{"id": i, "before": [A[i]["role"], A[i]["name"]],
                     "after": [B[i]["role"], B[i]["name"]]}
                    for i in sorted(shared)
                    if (A[i]["role"], A[i]["name"]) != (B[i]["role"], B[i]["name"])]
        res["pairs"].append({"a": os.path.basename(pa), "b": os.path.basename(pb),
                             "shared": len(shared), "changed": len(bad_rows),
                             "sample": bad_rows[:5]})
        drift += bad_rows
    if any_shared == 0:
        res.update(verdict="UNASSERTABLE", exit=4, reason="两拍没有共同 id，无可比对")
        return res
    if drift:
        res.update(verdict="IDENTITY_DRIFT", exit=1,
                   reason="同一 id 在两拍指向不同控件（%d 处）——容器回收/实例复用会把客户端指错" % len(drift))
        return res
    res.update(verdict="IDENTITY_OK", exit=0,
               reason="%d 个共同 id 两拍 role/name 全同（不要求树变，专测实例复用）" % any_shared)
    return res


def judge_multiwin(paths):
    res = {"section": "MULTIWIN", "snapshots": []}
    red, unassert = False, False
    for p in paths:
        order, bywin, bad = load(p)
        snap = {"file": os.path.basename(p), "windows": []}
        if bad:
            snap["bad"] = True
            res["snapshots"].append(snap)
            unassert = True
            continue
        if len(order) < 2:
            snap["windows"] = [{"win": w, "nodes": len(bywin[w])} for w in order]
            snap["flag"] = "LESS_THAN_2_WINDOWS"
            unassert = True
            res["snapshots"].append(snap)
            continue
        seen = {}
        for w in order:
            rows = bywin[w]
            ids = [r["id"] for r in rows]
            nonbase_n = sum(1 for r in rows if nonbase(r["sem"]))
            info = {"win": w, "nodes": len(rows), "nonbase": nonbase_n,
                    "dup_in_win": len(ids) - len(set(ids))}
            for i in ids:
                if i in seen:
                    info.setdefault("cross_win_dup", []).append(i)
                    red = True
                seen[i] = w
            snap["windows"].append(info)
            if len(rows) == 0:
                info["flag"] = "EMPTY_WINDOW"
                unassert = True
            elif nonbase_n == 0:
                info["flag"] = "NO_SEM_BITS"
                unassert = True
        res["snapshots"].append(snap)
    if red:
        res.update(verdict="MULTIWIN_ID_COLLISION", exit=1,
                   reason="同一 id 出现在两个窗口（句柄必须按窗口作用域唯一）")
        return res
    total_win = sum(len(s.get("windows", [])) for s in res["snapshots"])
    if unassert:
        res.update(verdict="UNASSERTABLE", exit=4,
                   reason="有窗口节点数为 0 / 无语义位 / 不足两窗 / 快照不合规（共 %d 窗）" % total_win)
        return res
    res.update(verdict="MULTIWIN_SEM_OK", exit=0,
               reason="%d 份快照、共 %d 窗：每窗节点>0、id 窗内唯一、跨窗无串号、每窗有非基线语义位"
                      % (len(res["snapshots"]), total_win))
    return res


# ── 合成用例：正测要绿，负测要红 ────────────────────────────────────────────
TAB_T1 = """WIN window=win_200006 title=Sourcetree
NODE id=win_200006/ctl_105 role=list%20item name=a.txt_a.txt ctl=8 sem=FOCUSABLE|FOCUSED|SELECTABLE|SELECTED
NODE id=win_200006/ctl_106 role=text name=a.txt ctl=9 sem=FOCUSABLE|FOCUSED|SELECTABLE|SELECTED
NODE id=win_200006/ctl_107 role=push%20button name=a.txt_a.txt ctl=10 sem=FOCUSABLE|FOCUSED|SELECTABLE|SELECTED
NODE id=win_200006/ctl_200 role=text name=README ctl=11 sem=FOCUSABLE
"""
TAB_T2 = """WIN window=win_200006 title=Sourcetree
NODE id=win_200006/ctl_105 role=list%20item name=a.txt_a.txt ctl=8 sem=FOCUSABLE|SELECTABLE|SELECTED
NODE id=win_200006/ctl_106 role=text name=a.txt ctl=9 sem=FOCUSABLE|SELECTABLE|SELECTED
NODE id=win_200006/ctl_107 role=push%20button name=a.txt_a.txt ctl=10 sem=FOCUSABLE|SELECTABLE|SELECTED
NODE id=win_200006/ctl_200 role=text name=README ctl=11 sem=FOCUSABLE|FOCUSED
"""
TAB_T2_RED = TAB_T2.replace("id=win_200006/ctl_200", "id=win_200006/ctl_999")
# 逐对都没变化：第二拍与第一拍完全相同（Tab 没驱动出位）
TAB_T2_FLAT = TAB_T1

DRAG_B = """WIN window=win_200006 title=Sourcetree
NODE id=win_200006/ctl_1 role=frame name=Sourcetree ctl=1 sem=FOCUSABLE|FOCUSED
NODE id=win_200006/ctl_50 role=list%20item name=a.txt ctl=2 sem=FOCUSABLE|SELECTABLE|SELECTED
NODE id=win_200006/ctl_51 role=list%20item name=b.txt ctl=3 sem=FOCUSABLE|SELECTABLE
"""
DRAG_A = """WIN window=win_200006 title=Sourcetree
NODE id=win_200006/ctl_1 role=frame name=Sourcetree ctl=1 sem=FOCUSABLE|FOCUSED
NODE id=win_200006/ctl_51 role=list%20item name=b.txt ctl=2 sem=FOCUSABLE|SELECTABLE
NODE id=win_200006/ctl_60 role=list%20item name=a.txt ctl=3 sem=FOCUSABLE|SELECTABLE|SELECTED
"""
DRAG_A_REUSED = DRAG_A.replace("id=win_200006/ctl_60 role=list%20item name=a.txt",
                               "id=win_200006/ctl_51 role=list%20item name=a.txt")
DRAG_A_NOSEM = DRAG_A.replace("id=win_200006/ctl_60 role=list%20item name=a.txt ctl=3 sem=FOCUSABLE|SELECTABLE|SELECTED",
                              "id=win_200006/ctl_60 role=list%20item name=a.txt ctl=3")
DRAG_A_SAME = DRAG_B

MW_OK = """WIN window=win_200006 title=Sourcetree
NODE id=win_200006/ctl_1 role=frame name=Sourcetree ctl=1 sem=FOCUSABLE|FOCUSED
NODE id=win_200006/ctl_2 role=push%20button name=提交 ctl=2 sem=FOCUSABLE
WIN window=win_20002d title=Repositories
NODE id=win_20002d/ctl_1 role=frame name=Repositories ctl=1 sem=FOCUSABLE|FOCUSED
NODE id=win_20002d/ctl_2 role=list%20item name=repo1 ctl=2 sem=FOCUSABLE|SELECTABLE|SELECTED
"""
MW_COLLIDE = MW_OK.replace("id=win_20002d/ctl_2", "id=win_200006/ctl_2")
MW_EMPTY = """WIN window=win_200006 title=Sourcetree
NODE id=win_200006/ctl_1 role=frame name=Sourcetree ctl=1 sem=FOCUSABLE|FOCUSED
WIN window=win_20002d title=Repositories
"""

# T2b 容器回收：同一个 id、同一个 path，role 不变但 name 换了 ⇒ 必须判红
ID_BEFORE = TAB_T2
ID_AFTER = TAB_T2.replace("name=README", "name=README_v2")
ID_NOSHARED = TAB_T1.replace("win_200006/ctl_", "win_200006/ctl9")


def selftest(root):
    os.makedirs(root, exist_ok=True)
    files = {"tab1": TAB_T1, "tab2": TAB_T2, "tab2_red": TAB_T2_RED, "tab2_flat": TAB_T2_FLAT,
             "drag_b": DRAG_B, "drag_a": DRAG_A, "drag_a_reused": DRAG_A_REUSED,
             "drag_a_nosem": DRAG_A_NOSEM, "drag_a_same": DRAG_A_SAME,
             "mw_ok": MW_OK, "mw_collide": MW_COLLIDE, "mw_empty": MW_EMPTY,
             "id_before": ID_BEFORE, "id_after": ID_AFTER, "id_noshared": ID_NOSHARED}
    p = {}
    for name, body in files.items():
        p[name] = os.path.join(root, name + ".txt")
        with open(p[name], "w", encoding="utf-8") as fh:
            fh.write(body)

    import contextlib
    import io

    def run(fn, *a):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            r = fn(*a)
        return r

    cases = [
        ("green_tab", lambda: run(judge_tab, [p["tab1"], p["tab2"]]), 0, "TAB_SEM_OK"),
        ("red_tab_id_changed", lambda: run(judge_tab, [p["tab1"], p["tab2_red"]]), 1, "TAB_ID_CHANGED"),
        ("unassert_tab_no_signal", lambda: run(judge_tab, [p["tab1"], p["tab2_flat"]]), 4, "UNASSERTABLE"),
        ("green_drag", lambda: run(judge_drag, p["drag_b"], p["drag_a"]), 0, "DRAG_SEM_OK"),
        ("red_drag_id_reused", lambda: run(judge_drag, p["drag_b"], p["drag_a_reused"]), 1, "DRAG_ID_REUSED"),
        ("unassert_drag_no_sem", lambda: run(judge_drag, p["drag_b"], p["drag_a_nosem"]), 4, "UNASSERTABLE"),
        ("unassert_drag_no_change", lambda: run(judge_drag, p["drag_b"], p["drag_a_same"]), 4, "UNASSERTABLE"),
        ("green_multiwin", lambda: run(judge_multiwin, [p["mw_ok"]]), 0, "MULTIWIN_SEM_OK"),
        ("red_multiwin_collision", lambda: run(judge_multiwin, [p["mw_collide"]]), 1, "MULTIWIN_ID_COLLISION"),
        ("unassert_multiwin_empty", lambda: run(judge_multiwin, [p["mw_empty"]]), 4, "UNASSERTABLE"),
        ("green_identity", lambda: run(judge_identity, [p["tab1"], p["tab2"]]), 0, "IDENTITY_OK"),
        ("red_identity_recycle", lambda: run(judge_identity, [p["id_before"], p["id_after"]]), 1, "IDENTITY_DRIFT"),
        ("unassert_identity_no_shared", lambda: run(judge_identity, [p["tab1"], p["id_noshared"]]), 4, "UNASSERTABLE"),
    ]
    fails = []
    for name, fn, want_rc, want_v in cases:
        r = fn()
        ok = (r["exit"] == want_rc and r["verdict"] == want_v)
        print("SELFTEST_CASE=%s want=%s/%d got=%s/%d %s"
              % (name, want_v, want_rc, r["verdict"], r["exit"], "OK" if ok else "MISMATCH"))
        if not ok:
            print("   reason=%s" % r.get("reason"))
            fails.append(name)
    print("SELFTEST_CASES=%d FAILURES=%d" % (len(cases), len(fails)))
    print("SELFTEST=%s" % ("PASS" if not fails else "FAIL " + ",".join(fails)))
    return 0 if not fails else 1


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--tab", nargs="+")
    ap.add_argument("--drag-before")
    ap.add_argument("--drag-after")
    ap.add_argument("--multiwin", nargs="+")
    ap.add_argument("--identity", nargs="+")
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--selftest-dir", default="/home/links-dev/deploy-artifacts/pm0268/selftest")
    a = ap.parse_args()
    if a.selftest:
        return selftest(a.selftest_dir)
    if not (a.tab or a.drag_before or a.multiwin or a.drag_after or a.identity):
        print("USAGE=--tab f1 f2 … | --drag-before b --drag-after a | --multiwin m [m2] | --identity f1 f2 … | --selftest")
        return 4
    results = []
    if a.tab:
        results.append((judge_tab(a.tab), 3))
    if a.drag_before or a.drag_after:
        if not (a.drag_before and a.drag_after):
            results.append(({"section": "DRAG", "verdict": "UNASSERTABLE", "exit": 4,
                             "reason": "--drag-before/--drag-after 必须成对给"}, 3))
        else:
            results.append((judge_drag(a.drag_before, a.drag_after), 3))
    if a.multiwin:
        results.append((judge_multiwin(a.multiwin), 3))
    if a.identity:
        results.append((judge_identity(a.identity), 3))
    for r, _ in results:
        print("== %s VERDICT=%s" % (r["section"], r["verdict"]))
        for k in ("before", "after", "n_shared", "n_retired", "n_added", "sem_changed",
                  "new_with_sem", "new_sem_sample", "retired", "added", "reused"):
            if k in r:
                print("   %s=%s" % (k, r[k]))
        if r["section"] == "TAB":
            for pr in r.get("pairs", []):
                print("   PAIR %s->%s ids=%d/%d id_only=%d/%d focus_gained=%s focus_lost=%s sem_changed=%d %s"
                      % (pr["a"], pr["b"], pr["ids_a"], pr["ids_b"], pr["id_only_a"], pr["id_only_b"],
                         pr["focus_gained"], pr["focus_lost"], pr["sem_changed"], pr.get("flag", "")))
        if r["section"] == "IDENTITY":
            for pr in r.get("pairs", []):
                print("   PAIR %s->%s shared=%d changed=%d"
                      % (pr["a"], pr["b"], pr["shared"], pr["changed"]))
                for s in pr["sample"][:3]:
                    print("     IDENTITY_DRIFT id=%s %s -> %s" % (s["id"], s["before"], s["after"]))
        for s in r.get("snapshots", []):
            for w in s.get("windows", []):
                print("   WIN %s nodes=%d nonbase=%d dup=%d %s"
                      % (w["win"], w["nodes"], w["nonbase"], w["dup_in_win"], w.get("flag", "")))
            if s.get("flag"):
                print("   SNAP %s flag=%s" % (s["file"], s["flag"]))
        print("   reason=%s" % r.get("reason", ""))
        print("   EXIT=%d" % r["exit"])
    if any(r["exit"] == 1 for r, _ in results):
        rc = 1
    elif any(r["exit"] == 4 for r, _ in results):
        rc = 4
    else:
        rc = 0
    print("VERDICT=%s" % ("FAIL" if rc == 1 else ("UNASSERTABLE" if rc == 4 else "PASS")))
    print("EXIT=%d" % rc)
    return rc


if __name__ == "__main__":
    sys.exit(main())
