#!/usr/bin/env python3
# PM-0271 空 path 竞态：并发压测判据 v2（质量，2026-11-22；未签；v1 留档）
#
# 相对 v1 只改「最低量」与「线程门」，判定串、优先级、红绿定义一字不动（不放宽任何一条）：
#   - 最低量：RUN_SECONDS 180→600、TRAVERSE_CALLS 20000→200000（严格上升）
#   - 线程门：>=8 → >=2（新形状是 pyatspi 全树遍历，单线程串行是它的固有形状；
#             总负载由调用门 20 万 + 时长 600 s 兜住，不是把负载改小）
#   - 新增形状门：run.txt 必须写 LOAD_SHAPE=pyatspi-fulltree-v2，否则 UNASSERTABLE/4
#     （防「换了负载不说」；形状不符就不许拿来判）
#
# 判什么：同一压测（同时长、同 1 Hz 树变负载、同调用量级）分别跑旧件 ac1ac2ec… 与新件 abfcd54f…，
#         看「abort 次数」与「空 path 回退次数」。先证明测法在旧件上会红，才允许给新件绿。
#
# 预登记阈値（看数不改）：
#   最低量（每件独立判，不达标整轮 UNASSERTABLE/4）：RUN_SECONDS >= 600、TRAVERSE_CALLS >= 200000、
#     TRAVERSE_THREADS >= 2、TREE_CHANGES >= 150（1 Hz × 600 s 的 25% 容差）
#   形状：run.txt 里的 LOAD_SHAPE 必须是 pyatspi-fulltree-v2，否则 UNASSERTABLE/4
#   同负载（两件必须同负载，否则 UNASSERTABLE/4）：|ΔRUN_SECONDS|/max <= 10%、|ΔTRAVERSE_CALLS|/max <= 20%
#   旧件红：OLD_abort > 0 或 OLD_fallback > 0 或 OLD_service_lost > 0        （不红 ⇒ TEST_NOT_RED/4）
#   新件红：NEW_abort > 0 或 NEW_service_lost > 0                            ⇒ NEW_STILL_ABORTS/1
#   新件防御被触发：NEW_fallback > 0（abort=0）⇒ DEFENSE_TRIGGERED/4 + FACT（不算绿）
#   新件绿：abort=0 且 fallback=0 且 service_lost=0                          ⇒ PASS_RACE_FIXED/0
#
# 输入：两个目录（旧件、新件），各含
#   run.txt        RUN_SECONDS / TRAVERSE_THREADS / TRAVERSE_CALLS / TREE_CHANGES / PIECE_SHA
#   client-stats.txt CALLS / NULL_CHILD_REFS / ERRORS / SERVICE_LOST
#   app-abort.txt     应用 stderr 里 `_dbus_check_is_valid_path` 行（grep 结果；空文件=0）
#   （缺任一文件 ⇒ UNASSERTABLE/4，不猜）
#
# 用法：pm0271-race-stress-judge-v1.py --old <dir> --new <dir> | --selftest
# 退出：0 旧件红且新件零 abort 零回退；1 新件仍红；4 测法无效/负载不同/证据缺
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

    emit("OLD sha=%s shape=%s seconds=%.0f calls=%.0f threads=%.0f tree_changes=%.0f abort=%.0f fallback=%.0f service_lost=%.0f"
         % (O["sha"], O["shape"], O["seconds"], O["calls"], O["threads"], O["tree_changes"],
            O["abort"], O["fallback"], O["service_lost"]))
    emit("NEW sha=%s shape=%s seconds=%.0f calls=%.0f threads=%.0f tree_changes=%.0f abort=%.0f fallback=%.0f service_lost=%.0f"
         % (N["sha"], N["shape"], N["seconds"], N["calls"], N["threads"], N["tree_changes"],
            N["abort"], N["fallback"], N["service_lost"]))

    for tag, r in (("OLD", O), ("NEW", N)):
        if r["shape"] != "pyatspi-fulltree-v2":
            emit("VERDICT=UNASSERTABLE")
            emit("REASON=%s 的 LOAD_SHAPE=%r，不是预登记的 pyatspi-fulltree-v2（换负载必须重登记）"
                 % (tag, r["shape"]))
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


def write_run(d, sha, secs, threads, calls, chg, stats, abort_lines, shape="pyatspi-fulltree-v2"):
    os.makedirs(d, exist_ok=True)
    with open(os.path.join(d, "run.txt"), "w", encoding="utf-8") as fh:
        fh.write("PIECE_SHA=%s\nLOAD_SHAPE=%s\nRUN_SECONDS=%d\nTRAVERSE_THREADS=%d\nTRAVERSE_CALLS=%d\nTREE_CHANGES=%d\n"
                 % (sha, shape, secs, threads, calls, chg))
    with open(os.path.join(d, "client-stats.txt"), "w", encoding="utf-8") as fh:
        fh.write("CALLS=%d\nNULL_CHILD_REFS=%d\nERRORS=%d\nSERVICE_LOST=%d\n"
                 % (calls, stats["fallback"], stats["errors"], stats["service_lost"]))
    with open(os.path.join(d, "app-abort.txt"), "w", encoding="utf-8") as fh:
        for i in range(abort_lines):
            fh.write("dbus[1]: arguments to dbus_message_iter_append_basic() were incorrect, "
                     "assertion \"_dbus_check_is_valid_path (*string_p)\" failed\n")


def selftest(root):
    base = {"fallback": 0, "errors": 0, "service_lost": 0}
    old_red = dict(base, fallback=0)
    cases = []
    d = os.path.join(root, "c1_old"); write_run(d, "ac1ac2ec", 600, 2, 220000, 200, old_red, 1)
    d = os.path.join(root, "c1_new"); write_run(d, "abfcd54f", 600, 2, 220000, 200, base, 0)
    cases.append(("green_fixed", os.path.join(root, "c1_old"), os.path.join(root, "c1_new"), 0, "PASS_RACE_FIXED"))

    d = os.path.join(root, "c2_old"); write_run(d, "ac1ac2ec", 600, 2, 220000, 200, base, 0)
    d = os.path.join(root, "c2_new"); write_run(d, "abfcd54f", 600, 2, 220000, 200, base, 0)
    cases.append(("unassert_not_red", os.path.join(root, "c2_old"), os.path.join(root, "c2_new"), 4, "TEST_NOT_RED"))

    d = os.path.join(root, "c3_old"); write_run(d, "ac1ac2ec", 600, 2, 220000, 200, base, 1)
    d = os.path.join(root, "c3_new"); write_run(d, "abfcd54f", 600, 2, 220000, 200, base, 1)
    cases.append(("red_new_aborts", os.path.join(root, "c3_old"), os.path.join(root, "c3_new"), 1, "NEW_STILL_ABORTS"))

    d = os.path.join(root, "c4_old"); write_run(d, "ac1ac2ec", 600, 2, 220000, 200, base, 2)
    d = os.path.join(root, "c4_new"); write_run(d, "abfcd54f", 600, 2, 220000, 200,
                                                dict(base, fallback=3), 0)
    cases.append(("defense_triggered", os.path.join(root, "c4_old"), os.path.join(root, "c4_new"), 4, "DEFENSE_TRIGGERED"))

    d = os.path.join(root, "c5_old"); write_run(d, "ac1ac2ec", 600, 2, 220000, 200, base, 1)
    d = os.path.join(root, "c5_new"); write_run(d, "abfcd54f", 1200, 2, 220000, 400, base, 0)
    cases.append(("unassert_fairness", os.path.join(root, "c5_old"), os.path.join(root, "c5_new"), 4, "UNASSERTABLE"))

    d = os.path.join(root, "c6_old"); write_run(d, "ac1ac2ec", 120, 4, 50000, 40, base, 1)
    d = os.path.join(root, "c6_new"); write_run(d, "abfcd54f", 120, 4, 50000, 40, base, 0)
    cases.append(("unassert_volume", os.path.join(root, "c6_old"), os.path.join(root, "c6_new"), 4, "UNASSERTABLE"))

    d = os.path.join(root, "c7_old"); write_run(d, "ac1ac2ec", 600, 2, 220000, 200, base, 1, shape="unknown-v1")
    d = os.path.join(root, "c7_new"); write_run(d, "abfcd54f", 600, 2, 220000, 200, base, 0)
    cases.append(("unassert_shape", os.path.join(root, "c7_old"), os.path.join(root, "c7_new"), 4, "UNASSERTABLE"))

    fails = []
    import contextlib
    import io
    for name, od, nd, want_rc, want_v in cases:
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = judge(od, nd, verbose=True)
        text = buf.getvalue()
        m = re.search(r"^VERDICT=(\S+)$", text, re.M)
        got = m.group(1) if m else ""
        ok = (rc == want_rc and got == want_v)
        print("SELFTEST_CASE=%s want=%s/%d got=%s/%d %s" % (name, want_v, want_rc, got, rc, "OK" if ok else "MISMATCH"))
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
    ap.add_argument("--selftest-dir", default="/home/links-dev/deploy-artifacts/pm0271/selftest")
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
