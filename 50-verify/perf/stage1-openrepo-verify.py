#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""stage1-openrepo-verify.py — 阶段 1「打开新仓库不崩」日志判定器（只读）

判据（大肥鱼 2026-11-17 定，QAA 核日志）：
  探针日志（最后一条 `init pid=` 之后）必须按序出现：
    dump1 ok → OpenRepoInTab -> True → DRAGABLZITEMS=2
    （其后、dump2 ok 之前恰好 2 条 `data=RepoTabViewModel`，每条含 anim=False 与 rt=MatrixTransform）
    → dump2 ok → done
  应用日志：`RenderTransform.ScaleX` / `KeyNotFoundException` / `application is terminating` 各 0 次。

用法：
  python3 stage1-openrepo-verify.py \
    --probe-log /tmp/dnprobe2.log --app-log /tmp/stage1-openrepo.log --out <dir>
退出码：0 PASS / 1 FAIL / 2 缺探针日志
"""

import argparse
import json
import re
import sys
from datetime import datetime
from pathlib import Path

BASE = Path("/home/links-dev/netTest/GitProj/linux-desktop-perfect/50-verify/perf")
CRASH = ["RenderTransform.ScaleX", "KeyNotFoundException", "application is terminating"]


def read_text(path):
    try:
        return Path(path).read_text(encoding="utf-8", errors="replace")
    except Exception:
        return None


def pick_run(lines):
    """取最后一条 init pid= 之后的内容（探针可能是 append 模式）。"""
    idx = None
    for i, line in enumerate(lines):
        if re.search(r"init pid=\d+", line):
            idx = i
    return lines[idx:] if idx is not None else lines, idx


def first_index(lines, needle, start=0):
    for i in range(start, len(lines)):
        if needle in lines[i]:
            return i
    return None


def main():
    ap = argparse.ArgumentParser(description="阶段1 打开新仓库不崩：日志判定")
    ap.add_argument("--probe-log", default="/tmp/dnprobe2.log")
    ap.add_argument("--app-log", default="/tmp/stage1-openrepo.log")
    ap.add_argument("--out", default=None)
    args = ap.parse_args()

    out = Path(args.out).resolve() if args.out else (
        BASE / "readings" / ("stage1-openrepo-%s" % datetime.now().strftime("%Y%m%d-%H%M%S")))
    out.mkdir(parents=True, exist_ok=True)

    probe_txt = read_text(args.probe_log)
    app_txt = read_text(args.app_log)
    if probe_txt is None:
        print("FATAL: 缺探针日志 %s" % args.probe_log)
        return 2
    checks = []
    ok = True

    def check(name, passed, detail):
        nonlocal ok
        ok = ok and passed
        checks.append({"check": name, "pass": passed, "detail": detail})

    if probe_txt is None:
        check("probe-log-exists", False, "缺 %s" % args.probe_log)
    else:
        lines, init_idx = pick_run(probe_txt.splitlines())
        check("probe-log-exists", True,
              "取最后一条 init 之后 %d 行（init 行号 %s）" % (len(lines), init_idx))
        i_d1 = first_index(lines, "dump1 ok")
        i_open = first_index(lines, "OpenRepoInTab -> True")
        i_items = first_index(lines, "DRAGABLZITEMS=2")
        i_d2 = first_index(lines, "dump2 ok")
        i_done = first_index(lines, "done")
        seq = [i_d1, i_open, i_items, i_d2, i_done]
        check("probe-sequence", None not in seq and seq == sorted(seq),
              "indices dump1/OpenRepo/items2/dump2/done = %s" % seq)
        if i_items is not None and i_d2 is not None:
            item_lines = [l for l in lines[i_items + 1:i_d2] if "data=RepoTabViewModel" in l]
            good_items = (len(item_lines) == 2 and
                          all("anim=False" in l and "rt=MatrixTransform" in l for l in item_lines))
            check("dragablz-items", good_items,
                  "在 DRAGABLZITEMS=2 与 dump2 之间找到 %d 条 RepoTabViewModel；anim/rt 合规=%s" % (
                      len(item_lines),
                      all("anim=False" in l and "rt=MatrixTransform" in l for l in item_lines)))
        else:
            check("dragablz-items", False, "缺 DRAGABLZITEMS=2 或 dump2 ok")

    if app_txt is None:
        check("app-log-exists", False, "缺 %s" % args.app_log)
    else:
        low = app_txt.lower()
        counts = {k: low.count(k.lower()) for k in CRASH}
        check("app-log-no-crash", all(v == 0 for v in counts.values()), str(counts))

    summary = {
        "kind": "stage1-openrepo-verify",
        "probe_log": args.probe_log, "app_log": args.app_log,
        "checks": checks, "verdict": "PASS" if ok else "FAIL",
        "judged_at": datetime.now().astimezone().isoformat(timespec="seconds"),
    }
    (out / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2),
                                      encoding="utf-8")
    lines = ["# 阶段 1 · 打开新仓库不崩（日志判定）", ""]
    for c in checks:
        lines.append("- [%s] %s：%s" % ("PASS" if c["pass"] else "FAIL", c["check"], c["detail"]))
    lines += ["", "**RESULT %s**" % summary["verdict"]]
    (out / "summary.md").write_text("\n".join(lines) + "\n", encoding="utf-8")

    print("== stage1-openrepo-verify ==")
    for c in checks:
        print("[%s] %s: %s" % ("PASS" if c["pass"] else "FAIL", c["check"], c["detail"]))
    print("RESULT %s" % summary["verdict"])
    print("raw: %s" % out)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
