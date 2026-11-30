#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""PM-0272 8 小时浸泡：判据 v1（质量，2026-11-22；预登记，跑前生效）

输入：浸泡目录（运维脚本 pm0271-soak-8h.sh 产出）
  soak-result.txt        SOAK_SECONDS/ABORTS/ABORT_LOG_LINES/BURSTS/TREE_CHANGES/SHIM_SHA/
                         MANAGED_SHA/FINAL_GEOM/FRESH/LOG_ROTATIONS/RSS_MAX_KB
  burst-*/client-stats.txt   每段客户端的 CALLS/NULL_CHILD_REFS/SERVICE_LOST/CLIENT_EXC/STALE_NODE

口径（先看数不改，改门槛必须重登记）：
  量门   SOAK_SECONDS >= 28800；BURSTS >= 96；TOTAL_CALLS >= 4500000
         —— 4,500,000 是按**实际负载形状**算的：96 段 × 30 s × ≥1,500 次/s ≈ 4,320,000，
            留余量取 4.5M。注意：项目经理骨架里的「≥2,000 万」对应的是**常开客户端**形状
            （8 h 连续 ≈6,000 万），与本脚本「每 300 s 打 30 s」的 10% 占空比不兼容；
            若改成常开形状，必须重登记，不许拿 20M 去判 4.5M 的形状。
  红    ABORTS > 0 或 ABORT_LOG_LINES > 0（任何 `_dbus_check_is_valid_*`）或
        任一 burst 的 NULL_CHILD_REFS > 0 或 SERVICE_LOST > 0      ⇒ SOAK_RED/1
  绿    ABORTS==0 且 ABORT_LOG_LINES==0 且 所有 burst NULL_CHILD_REFS==0 且 SERVICE_LOST==0 且
        CLIENT_EXC==0 且 量门过 且 恢复核过                      ⇒ PASS_SOAK_8H/0
  无效  CLIENT_EXC>0 / BURSTS==0 / 缺字段 / 量门不过 / 恢复核不过  ⇒ UNASSERTABLE/4
恢复核：SHIM_SHA 必须是本批常驻件（默认 7dce43e4…，可 --expect-shim 覆盖）、MANAGED_SHA=cd9b633b…、
        FINAL_GEOM 含 600x518、FRESH >= 1。
退出：0 绿；1 红；4 无效
"""
import argparse
import glob
import os
import re
import sys

EXPECT_SHIM = "7dce43e4cace5d3a6a1c1918ed519793d337c7989a7aa993b602ebcbba91a29b"
EXPECT_MANAGED = "cd9b633bf6ca208f475edf9a7ec868caf68aedf84adec34877d83b6811d352f3"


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
    return d


def num(d, k):
    try:
        return float(d.get(k, "nan"))
    except (TypeError, ValueError):
        return float("nan")


def load(d):
    r = kv(os.path.join(d, "soak-result.txt"))
    if r is None:
        return None
    bursts = []
    for p in sorted(glob.glob(os.path.join(d, "burst-*", "client-stats.txt"))):
        s = kv(p)
        if s is None:
            continue
        bursts.append(dict(
            dir=os.path.basename(os.path.dirname(p)),
            calls=num(s, "CALLS"),
            null_refs=num(s, "NULL_CHILD_REFS"),
            service_lost=num(s, "SERVICE_LOST"),
            client_exc=num(s, "CLIENT_EXC"),
            stale=num(s, "STALE_NODE"),
        ))
    return dict(res=r, bursts=bursts)


def judge(d, expect_shim=EXPECT_SHIM, verbose=True):
    out = []

    def emit(s):
        out.append(s)
        if verbose:
            print(s)

    L = load(d)
    if L is None:
        emit("VERDICT=UNASSERTABLE")
        emit("REASON=缺 soak-result.txt")
        emit("EXIT=4")
        return 4
    r, bursts = L["res"], L["bursts"]
    secs, aborts, assert_total = num(r, "SOAK_SECONDS"), num(r, "ABORTS"), num(r, "ABORT_LOG_LINES")
    nburst, churns = num(r, "BURSTS"), num(r, "TREE_CHANGES")
    shim, managed = r.get("SHIM_SHA", "?"), r.get("MANAGED_SHA", "?")
    geom, fresh = r.get("FINAL_GEOM", ""), num(r, "FRESH")
    tot_calls = sum(b["calls"] for b in bursts if b["calls"] == b["calls"])
    tot_null = sum(b["null_refs"] for b in bursts if b["null_refs"] == b["null_refs"])
    tot_lost = sum(b["service_lost"] for b in bursts if b["service_lost"] == b["service_lost"])
    tot_exc = sum(b["client_exc"] for b in bursts if b["client_exc"] == b["client_exc"])
    tot_stale = sum(b["stale"] for b in bursts if b["stale"] == b["stale"])

    emit("SOAK seconds=%.0f bursts=%.0f tree_changes=%.0f aborts=%.0f assert_lines=%.0f rotations=%s"
         % (secs, nburst, churns, aborts, assert_total, r.get("LOG_ROTATIONS", "?")))
    emit("SHIM=%s MANAGED=%s GEOM=%r FRESH=%s" % (shim[:16], managed[:16], geom, r.get("FRESH", "?")))
    emit("BURSTS_SUMMED=%d TOTAL_CALLS=%.0f NULL_CHILD_REFS=%.0f SERVICE_LOST=%.0f CLIENT_EXC=%.0f STALE_NODE=%.0f"
         % (len(bursts), tot_calls, tot_null, tot_lost, tot_exc, tot_stale))

    bad = []
    for k in ("SOAK_SECONDS", "ABORTS", "ABORT_LOG_LINES", "BURSTS", "SHIM_SHA", "MANAGED_SHA"):
        if k not in r:
            bad.append("缺字段 %s" % k)
    if len(bursts) == 0:
        bad.append("没有 burst-*/client-stats.txt 段")
    if bad:
        emit("VERDICT=UNASSERTABLE")
        emit("REASON=证据不完整：%s" % "; ".join(bad))
        emit("EXIT=4")
        return 4

    if tot_exc > 0:
        emit("VERDICT=UNASSERTABLE")
        emit("REASON=客户端自身异常 CLIENT_EXC=%.0f>0（测试缺陷不许算被测件）" % tot_exc)
        emit("EXIT=4")
        return 4

    vol = []
    if not (secs >= 28800):
        vol.append("SOAK_SECONDS=%.0f<28800" % secs)
    if not (nburst >= 96):
        vol.append("BURSTS=%.0f<96" % nburst)
    if not (tot_calls >= 4500000):
        vol.append("TOTAL_CALLS=%.0f<4500000" % tot_calls)
    if vol:
        emit("VERDICT=UNASSERTABLE")
        emit("REASON=量门不过：%s" % "; ".join(vol))
        emit("EXIT=4")
        return 4

    rec = []
    if shim != expect_shim:
        rec.append("SHIM_SHA=%s 不是本批常驻件 %s" % (shim[:16], expect_shim[:16]))
    if managed != EXPECT_MANAGED:
        rec.append("MANAGED_SHA=%s 不是 %s" % (managed[:16], EXPECT_MANAGED[:16]))
    if "600x518" not in geom:
        rec.append("FINAL_GEOM=%r 不含 600x518" % geom)
    if not (fresh >= 1):
        rec.append("FRESH=%s <1" % r.get("FRESH", "?"))
    if rec:
        emit("VERDICT=UNASSERTABLE")
        emit("REASON=恢复核不过：%s" % "; ".join(rec))
        emit("EXIT=4")
        return 4

    red = []
    if aborts > 0:
        red.append("ABORTS=%.0f" % aborts)
    if assert_total > 0:
        red.append("ABORT_LOG_LINES=%.0f（_dbus_check_is_valid_*）" % assert_total)
    if tot_null > 0:
        red.append("NULL_CHILD_REFS=%.0f" % tot_null)
    if tot_lost > 0:
        red.append("SERVICE_LOST=%.0f" % tot_lost)
    if red:
        emit("VERDICT=SOAK_RED")
        emit("REASON=浸泡期出现：%s" % "; ".join(red))
        emit("EXIT=1")
        return 1

    emit("VERDICT=PASS_SOAK_8H")
    emit("REASON=%.0f s / %d 段 / %.0f 次调用 / 断言 0 / 空 path 0 / 服务丢失 0 / 客户端异常 0，恢复核通过"
         % (secs, len(bursts), tot_calls))
    emit("EXIT=0")
    return 0


def write_case(root, name, secs=28800, aborts=0, assert_lines=0, nburst=96,
               calls_per=50000, null_refs=0, service_lost=0, client_exc=0,
               shim=EXPECT_SHIM, managed=EXPECT_MANAGED, geom="600x518+144,96", fresh=3):
    d = os.path.join(root, name)
    os.makedirs(d, exist_ok=True)
    with open(os.path.join(d, "soak-result.txt"), "w", encoding="utf-8") as fh:
        fh.write("PM=PM-0271 SOAK\nSOAK_SECONDS=%d\nBURSTS=%d\nTREE_CHANGES=%d\nABORTS=%d\n"
                 "ABORT_LOG_LINES=%d\nSHIM_SHA=%s\nMANAGED_SHA=%s\nFINAL_GEOM=%s\nFRESH=%d\n"
                 "LOG_ROTATIONS=8\nRSS_MAX_KB=500000\n"
                 % (secs, nburst, nburst * 5, aborts, assert_lines, shim, managed, geom, fresh))
    for i in range(1, int(nburst) + 1):
        bd = os.path.join(d, "burst-%d" % i)
        os.makedirs(bd, exist_ok=True)
        with open(os.path.join(bd, "client-stats.txt"), "w", encoding="utf-8") as fh:
            fh.write("CALLS=%d\nNULL_CHILD_REFS=%d\nSERVICE_LOST=%d\nCLIENT_EXC=%d\nSTALE_NODE=2\n"
                     % (calls_per, null_refs, service_lost, client_exc))
    return d


def selftest(root):
    import shutil
    if os.path.isdir(root):
        shutil.rmtree(root)
    cases = [
        ("green_8h", {}, 0, "PASS_SOAK_8H"),
        ("red_abort", dict(aborts=1), 1, "SOAK_RED"),
        ("red_assert_utf8", dict(assert_lines=1), 1, "SOAK_RED"),
        ("red_null_refs", dict(null_refs=1), 1, "SOAK_RED"),
        ("red_service_lost", dict(service_lost=1), 1, "SOAK_RED"),
        ("unassert_client_exc", dict(client_exc=1), 4, "UNASSERTABLE"),
        ("unassert_short", dict(secs=3600, nburst=12), 4, "UNASSERTABLE"),
        ("unassert_low_calls", dict(calls_per=1000), 4, "UNASSERTABLE"),
        ("unassert_recovery", dict(shim="ac1ac2ec" + "0" * 56), 4, "UNASSERTABLE"),
    ]
    fails = []
    import contextlib
    import io
    for name, kw, want_rc, want_v in cases:
        d = write_case(root, name, **kw)
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = judge(d, verbose=True)
        text = buf.getvalue()
        m = re.search(r"^VERDICT=(\S+)$", text, re.M)
        got = m.group(1) if m else ""
        ok = (rc == want_rc and got == want_v)
        print("SELFTEST_CASE=%s want=%s/%d got=%s/%d %s"
              % (name, want_v, want_rc, got, rc, "OK" if ok else "MISMATCH"))
        if not ok:
            print(text.rstrip())
            fails.append(name)
    print("SELFTEST_CASES=%d FAILURES=%d" % (len(cases), len(fails)))
    print("SELFTEST=%s" % ("PASS" if not fails else "FAIL " + ",".join(fails)))
    return 0 if not fails else 1


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir")
    ap.add_argument("--expect-shim", default=EXPECT_SHIM)
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--selftest-dir", default="/tmp/pm0272-soak-selftest")
    a = ap.parse_args()
    if a.selftest:
        return selftest(a.selftest_dir)
    if not a.dir:
        print("USAGE=pm0272-soak-judge-v1.py --dir <soak dir> | --selftest")
        print("VERDICT=UNASSERTABLE")
        print("EXIT=4")
        return 4
    return judge(a.dir, a.expect_shim)


if __name__ == "__main__":
    sys.exit(main())
