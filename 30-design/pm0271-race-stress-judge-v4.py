#!/usr/bin/env python3
# PM-0271 空 path 竞态：并发压测判据 v4（质量，2026-11-22；未签；v1/v2/v3 留档）
#
# ── v4 相对 v3 只多一件事：STALE_NODE 单列 + 只记 FACT，判定串/门槛/红绿定义一字不动 ──
# 背景：v3 客户端在 5 s 门槛上被 `AttributeError: 'NoneType' … getRoleName` 拦下一次
# （树变时 getChildAtIndex 返回 None）。v4 客户端把 None 计 STALE_NODE，不进 CLIENT_EXC。
# 因此判据要把两件的 STALE_NODE 各自打出来，并且**不许拿它判红**——
# 树变时节点被摘掉本来就会返回 None，拿它判红就是假红。
#   · OLD/NEW 行各多一个 stale_node=
#   · 预登记 FACT 行：两件都 >0 且 max>=1000 且 |OLD-NEW|/max>=0.5 ⇒ `FACT STALE_NODE_SKEW`
#     （只记 FACT，不改判定；阈值预先写死，事后不改）
#
# ── 相对 v2 只加「测试自身有效性」这一道门，判定串/红绿定义/最低量一字不动 ──
# v2 被运维的 stop 报障打穿的地方：客户端自己坏了（find_app 少传 flags → TypeError 被吞成
# SERVICE_LOST=1），旧件会「假红」、新件必判 NEW_STILL_ABORTS/1。测试的缺陷不许变成被测件的问题。
#
# v3 新增（其余原样）：
#   · 读 CLIENT_EXC；client-stats.txt 里没有这个字段 ⇒ 是 v2 客户端产物，直接 UNASSERTABLE/4
#   · CALLS == 0 ⇒ UNASSERTABLE/4（客户端没打起来，这一窗什么都没测）
#   · CLIENT_EXC > 0 ⇒ UNASSERTABLE/4（客户端自身异常：既不许判失败，也不许判成功）
#   新增两道门的优先级高于最低量门与公平门——测试没跑起来，不该被报成「量不够」。
#
# ── 沿用 v2（不放宽任何一条）──
#   · 最低量（每件独立判，不达标整轮 UNASSERTABLE/4）：RUN_SECONDS >= 600、TRAVERSE_CALLS >= 200000、
#     TRAVERSE_THREADS >= 2、TREE_CHANGES >= 150
#   · 形状门：run.txt 的 LOAD_SHAPE 必须是 pyatspi-fulltree-v2
#   · 同负载：|ΔRUN_SECONDS|/max <= 10%、|ΔTRAVERSE_CALLS|/max <= 20%
#   · 旧件红：OLD_abort > 0 或 OLD_fallback > 0 或 OLD_service_lost > 0   （不红 ⇒ TEST_NOT_RED/4）
#   · 新件红：NEW_abort > 0 或 NEW_service_lost > 0                       ⇒ NEW_STILL_ABORTS/1
#   · 新件防御被触发：NEW_fallback > 0（abort=0）                          ⇒ DEFENSE_TRIGGERED/4 + FACT
#   · 新件绿：abort=0 且 fallback=0 且 service_lost=0                     ⇒ PASS_RACE_FIXED/0
#
# 输入：两个目录（旧件、新件），各含
#   run.txt          RUN_SECONDS / TRAVERSE_THREADS / TRAVERSE_CALLS / TREE_CHANGES / PIECE_SHA / LOAD_SHAPE
#   client-stats.txt CALLS / NULL_CHILD_REFS / ERRORS / SERVICE_LOST / CLIENT_EXC / STALE_NODE
#   app-abort.txt    应用 stderr 里 `_dbus_check_is_valid_path` 行（grep 结果；空文件=0）
#   （缺任一文件或缺 CLIENT_EXC 字段 ⇒ UNASSERTABLE/4，不猜）
#
# 用法：pm0271-race-stress-judge-v4.py --old <dir> --new <dir> | --selftest
# 退出：0 旧件红且新件零 abort 零回退；1 新件仍红；4 测试无效/负载不同/证据缺
import argparse
import os
import re
import sys


def kv(path):
    d = {}
    if not os.path.isfile(path):
        return None
    for line in open(path, encoding="utf-8", errors="replace"):
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        if "=" in line:
            k, v = line.split("=", 1)
            d[k.strip()] = v.strip()
        elif " " in line:
            k, v = line.split(None, 1)
            d[k.strip()] = v.strip()
    return d


def count_lines(path):
    if not os.path.isfile(path):
        return None
    n = 0
    for line in open(path, encoding="utf-8", errors="replace"):
        if line.strip():
            n += 1
    return n


def load_run(d):
    run = kv(os.path.join(d, "run.txt"))
    stats = kv(os.path.join(d, "client-stats.txt"))
    abort_lines = count_lines(os.path.join(d, "app-abort.txt"))
    if run is None or stats is None or abort_lines is None:
        return None

    def num(x, k):
        try:
            return float(x.get(k, "nan"))
        except (TypeError, ValueError):
            return float("nan")
    return {
        "dir": d,
        "sha": run.get("PIECE_SHA", "?"),
        "shape": run.get("LOAD_SHAPE", "?"),
        "seconds": num(run, "RUN_SECONDS"),
        "threads": num(run, "TRAVERSE_THREADS"),
        "calls": num(run, "TRAVERSE_CALLS"),
        "tree_changes": num(run, "TREE_CHANGES"),
        "abort": float(abort_lines),
        "fallback": num(stats, "NULL_CHILD_REFS"),
        "service_lost": num(stats, "SERVICE_LOST"),
        "errors": num(stats, "ERRORS"),
        "client_calls": num(stats, "CALLS"),
        "client_exc": num(stats, "CLIENT_EXC"),
        "stale_node": num(stats, "STALE_NODE"),
    }


def min_volume(r):
    bad = []
    if not (r["seconds"] >= 600):
        bad.append("RUN_SECONDS=%.0f<600" % r["seconds"])
    if not (r["calls"] >= 200000):
        bad.append("TRAVERSE_CALLS=%.0f<200000" % r["calls"])
    if not (r["threads"] >= 2):
        bad.append("TRAVERSE_THREADS=%.0f<2" % r["threads"])
    if not (r["tree_changes"] >= 150):
        bad.append("TREE_CHANGES=%.0f<150" % r["tree_changes"])
    return bad


def client_invalid(r):
    """测试自身有效性（v3 新增）：客户端没打起来 / 客户端自己抛异常，两种都不许判。"""
    bad = []
    if not (r["client_exc"] == r["client_exc"]):        # nan ⇒ 字段缺失
        bad.append("client-stats.txt 缺 CLIENT_EXC 字段（v2 客户端产物不可判）")
    elif r["client_exc"] > 0:
        bad.append("CLIENT_EXC=%.0f>0（客户端自身异常，测的缺陷不许算被测件的）" % r["client_exc"])
    if not (r["client_calls"] == r["client_calls"]):
        bad.append("client-stats.txt 缺 CALLS 字段")
    elif r["client_calls"] <= 0:
        bad.append("CALLS=0（客户端没打起来）")
    return bad


def stale_skew(O, N):
    """STALE_NODE 两件相差是否「离谱」（v4 预登记阈值）。返回比值或 0。

    只用来决定要不要出一行 FACT，**不参与任何判定**。
    """
    a, b = O["stale_node"], N["stale_node"]
    if not (a == a and b == b):        # nan ⇒ 字段缺失，沉默
        return 0.0
    m = max(a, b)
    if m < 1000 or a <= 0 or b <= 0:
        return 0.0
    ratio = abs(a - b) / m
    return ratio if ratio >= 0.5 else 0.0


def near(a, b, tol):
    m = max(abs(a), abs(b))
    if m == 0:
        return True
    return abs(a - b) / m <= tol


def judge(old_dir, new_dir, verbose=True):
    out = []

    def emit(s):
        out.append(s)
        if verbose:
            print(s)

    O = load_run(old_dir)
    N = load_run(new_dir)
    if O is None or N is None:
        emit("VERDICT=UNASSERTABLE")
        emit("REASON=证据缺文件（run.txt / client-stats.txt / app-abort.txt 任一缺失）")
        emit("EXIT=4")
        return 4

    for tag, r in (("OLD", O), ("NEW", N)):
        emit("%s sha=%s shape=%s seconds=%.0f calls=%.0f threads=%.0f tree_changes=%.0f "
             "abort=%.0f fallback=%.0f service_lost=%.0f stale_node=%.0f client_exc=%.0f client_calls=%.0f"
             % (tag, r["sha"], r["shape"], r["seconds"], r["calls"], r["threads"],
                r["tree_changes"], r["abort"], r["fallback"], r["service_lost"],
                r["stale_node"], r["client_exc"], r["client_calls"]))

    # v4：STALE_NODE 单列 + 只记 FACT（预登记阈值：两件都 >0、max>=1000、|差|/max>=0.5）
    sk = stale_skew(O, N)
    if sk:
        emit("FACT STALE_NODE_SKEW OLD=%d NEW=%d 比值=%.2f（只记 FACT，不改判定；"
             "树变时节点被摘掉返回 None 是该形状的正常伴随现象）"
             % (int(O["stale_node"]), int(N["stale_node"]), sk))

    for tag, r in (("OLD", O), ("NEW", N)):
        if r["shape"] != "pyatspi-fulltree-v2":
            emit("VERDICT=UNASSERTABLE")
            emit("REASON=%s 的 LOAD_SHAPE=%r，不是预登记的 pyatspi-fulltree-v2（换负载必须重登记）"
                 % (tag, r["shape"]))
            emit("EXIT=4")
            return 4

    # v3 新增门：测试自身有效性，优先于量门与公平门
    for tag, r in (("OLD", O), ("NEW", N)):
        bad = client_invalid(r)
        if bad:
            emit("VERDICT=UNASSERTABLE")
            emit("REASON=%s 侧测试自身无效：%s" % (tag, "; ".join(bad)))
            emit("EXIT=4")
            return 4

    for tag, r in (("OLD", O), ("NEW", N)):
        bad = min_volume(r)
        if bad:
            emit("VERDICT=UNASSERTABLE")
            emit("REASON=%s 压测最低量不够：%s" % (tag, "; ".join(bad)))
            emit("EXIT=4")
            return 4
    if not near(O["seconds"], N["seconds"], 0.10) or not near(O["calls"], N["calls"], 0.20):
        emit("VERDICT=UNASSERTABLE")
        emit("REASON=两件负载不同（seconds %.0f vs %.0f、calls %.0f vs %.0f）⇒ 不可比"
             % (O["seconds"], N["seconds"], O["calls"], N["calls"]))
        emit("EXIT=4")
        return 4

    old_red = (O["abort"] > 0) or (O["fallback"] > 0) or (O["service_lost"] > 0)
    if not old_red:
        emit("VERDICT=TEST_NOT_RED")
        emit("REASON=旧件 %s 上 abort=0 fallback=0 service_lost=0：压测没在旧件上变红，"
             "不能拿新件的绿当结论（加负载/延长/换路径再跑）" % O["sha"])
        emit("EXIT=4")
        return 4

    if N["abort"] > 0 or N["service_lost"] > 0:
        emit("VERDICT=NEW_STILL_ABORTS")
        emit("REASON=新件 %s 仍有 abort=%d / service_lost=%d ⇒ 竞态未修好"
             % (N["sha"], int(N["abort"]), int(N["service_lost"])))
        emit("EXIT=1")
        return 1
    if N["fallback"] > 0:
        emit("FACT DEFENSE_TRIGGERED 新件空 path 回退 %d 次（abort=0）" % int(N["fallback"]))
        emit("VERDICT=DEFENSE_TRIGGERED")
        emit("REASON=新件 %s abort=0，但空 path 回退 %d 次 ⇒ 防御被触发（竞态仍在，只是被兜住），不算绿"
             % (N["sha"], int(N["fallback"])))
        emit("EXIT=4")
        return 4

    emit("VERDICT=PASS_RACE_FIXED")
    emit("REASON=旧件 %s 红（abort=%d fallback=%d）→ 新件 %s 零 abort 零回退，同负载（%.0f s / %.0f calls）"
         % (O["sha"], int(O["abort"]), int(O["fallback"]), N["sha"], N["seconds"], N["calls"]))
    emit("EXIT=0")
    return 0


def write_run(d, sha, secs, threads, calls, chg, stats, abort_lines,
              shape="pyatspi-fulltree-v2", client_exc=0, client_calls=None, stale=0):
    os.makedirs(d, exist_ok=True)
    with open(os.path.join(d, "run.txt"), "w", encoding="utf-8") as fh:
        fh.write("PIECE_SHA=%s\nLOAD_SHAPE=%s\nRUN_SECONDS=%d\nTRAVERSE_THREADS=%d\n"
                 "TRAVERSE_CALLS=%d\nTREE_CHANGES=%d\n"
                 % (sha, shape, secs, threads, calls, chg))
    with open(os.path.join(d, "client-stats.txt"), "w", encoding="utf-8") as fh:
        fh.write("CALLS=%d\nREFS=0\nNULL_CHILD_REFS=%d\nERRORS=%d\nUNKNOWN_METHOD=0\n"
                 "SERVICE_LOST=%d\nELAPSED=%.1f\nCLIENT_EXC=%d\nSTALE_NODE=%d\n"
                 % (calls if client_calls is None else client_calls, stats["fallback"],
                    stats["errors"], stats["service_lost"], float(secs), client_exc, stale))
    with open(os.path.join(d, "app-abort.txt"), "w", encoding="utf-8") as fh:
        for _ in range(abort_lines):
            fh.write("dbus[1]: arguments to dbus_message_iter_append_basic() were incorrect, "
                     "assertion \"_dbus_check_is_valid_path (*string_p)\" failed\n")


def selftest(root):
    base = {"fallback": 0, "errors": 0, "service_lost": 0}
    cases = []

    def mk(tag, sha, secs=600, threads=2, calls=220000, chg=200, stats=None, abort=0,
           shape="pyatspi-fulltree-v2", client_exc=0, client_calls=None, stale=0):
        d = os.path.join(root, tag)
        write_run(d, sha, secs, threads, calls, chg, stats or base, abort,
                  shape=shape, client_exc=client_exc, client_calls=client_calls, stale=stale)
        return d

    cases.append(("green_fixed", mk("c1_old", "ac1ac2ec", abort=1),
                  mk("c1_new", "abfcd54f"), 0, "PASS_RACE_FIXED"))

    cases.append(("unassert_not_red", mk("c2_old", "ac1ac2ec"),
                  mk("c2_new", "abfcd54f"), 4, "TEST_NOT_RED"))

    cases.append(("red_new_aborts", mk("c3_old", "ac1ac2ec", abort=1),
                  mk("c3_new", "abfcd54f", abort=1), 1, "NEW_STILL_ABORTS"))

    cases.append(("defense_triggered", mk("c4_old", "ac1ac2ec", abort=2),
                  mk("c4_new", "abfcd54f", stats=dict(base, fallback=3)), 4, "DEFENSE_TRIGGERED"))

    cases.append(("unassert_fairness", mk("c5_old", "ac1ac2ec", abort=1),
                  mk("c5_new", "abfcd54f", secs=1200, chg=400), 4, "UNASSERTABLE"))

    cases.append(("unassert_volume", mk("c6_old", "ac1ac2ec", secs=120, threads=4, calls=50000,
                                        chg=40, abort=1),
                  mk("c6_new", "abfcd54f", secs=120, threads=4, calls=50000, chg=40), 4, "UNASSERTABLE"))

    cases.append(("unassert_shape", mk("c7_old", "ac1ac2ec", abort=1, shape="unknown-v1"),
                  mk("c7_new", "abfcd54f"), 4, "UNASSERTABLE"))

    # v3 新增的两道门：客户端自己坏了，两种都不许判
    cases.append(("unassert_client_exc", mk("c8_old", "ac1ac2ec", abort=1, client_exc=1),
                  mk("c8_new", "abfcd54f"), 4, "UNASSERTABLE"))

    cases.append(("unassert_calls_zero", mk("c9_old", "ac1ac2ec", abort=1, client_calls=0),
                  mk("c9_new", "abfcd54f"), 4, "UNASSERTABLE"))

    # v4：STALE_NODE 只记 FACT —— 差得离谱也照样判绿，只是多一行 FACT
    cases.append(("stale_skew_fact_only", mk("c10_old", "ac1ac2ec", abort=1, stale=100),
                  mk("c10_new", "abfcd54f", stale=5000), 0, "PASS_RACE_FIXED",
                  "STALE_NODE_SKEW", None))
    cases.append(("stale_small_no_fact", mk("c11_old", "ac1ac2ec", abort=1, stale=5),
                  mk("c11_new", "abfcd54f", stale=20), 0, "PASS_RACE_FIXED",
                  None, "STALE_NODE_SKEW"))

    fails = []
    import contextlib
    import io
    for case in cases:
        name, od, nd, want_rc, want_v = case[:5]
        must = case[5] if len(case) > 5 else None
        mustnot = case[6] if len(case) > 6 else None
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = judge(od, nd, verbose=True)
        text = buf.getvalue()
        m = re.search(r"^VERDICT=(\S+)$", text, re.M)
        got = m.group(1) if m else ""
        ok = (rc == want_rc and got == want_v)
        if must and must not in text:
            ok = False
        if mustnot and mustnot in text:
            ok = False
        print("SELFTEST_CASE=%s want=%s/%d got=%s/%d %s"
              % (name, want_v, want_rc, got, rc, "OK" if ok else "MISMATCH"))
        if not ok:
            print("---- 输出回放 " + name + " ----")
            print(text.rstrip())
            fails.append(name)
    print("SELFTEST_CASES=%d FAILURES=%d" % (len(cases), len(fails)))
    print("SELFTEST=%s" % ("PASS" if not fails else "FAIL " + ",".join(fails)))
    return 0 if not fails else 1


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--old")
    ap.add_argument("--new")
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--selftest-dir", default="/home/links-dev/deploy-artifacts/pm0271/selftest-v3")
    a = ap.parse_args()
    if a.selftest:
        return selftest(a.selftest_dir)
    if not (a.old and a.new):
        print("USAGE=--old <dir> --new <dir> | --selftest")
        print("VERDICT=UNASSERTABLE")
        print("EXIT=4")
        return 4
    return judge(a.old, a.new)


if __name__ == "__main__":
    sys.exit(main())
