#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""tier1-check.py — PM-0109 档1 判据：8 步流程用到的控件是否可从 AT-SPI 树定位

判据口径（先红后绿）：
  档1 不是「树里有节点」就算过，要按 8 步流程真正用到的 7 个控件逐个点名。
  每个目标给出 期望角色 + 名字别名（中文/英文），命中记 HIT 并给 path，否则 MISS。
  结论三态：7/7 = PASS；1..6 = PARTIAL（列出缺哪几个）；0 = NONE（基线）。

用法：
  python3 tier1-check.py <report.json> [--all-nodes]
退出码：0=PASS 2=PARTIAL 3=NONE 1=读不了报告
"""
import json
import sys
import os

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
try:
    from rolemap import name as role_name
except Exception:
    def role_name(v, d=None):
        return d if d is not None else str(v)

# (序号, 步骤名, 期望角色集合, 名字别名小写)
TARGETS = [
    # 角色表按实测补：SourceTree 工具栏按钮的 AutomationPeer 角色是 text（不是 push button），
    # 见 [UIA] sample 里 `tool bar:MainToolbar;text:提交;text:History;text:Search`。
    (1, "项目 tab",     {"page tab", "tab", "page tab list", "text"}, ["stgit", "仓库", "repo"]),
    (2, "history 页签", {"page tab", "tab", "page tab list", "text"}, ["历史", "history", "log"]),
    (3, "提交按钮",     {"push button", "button", "menu item", "toggle button", "text"}, ["提交", "commit"]),
    (4, "暂存所有",     {"push button", "button", "menu item", "text"}, ["暂存全部", "暂存所有", "stage all", "全部暂存"]),
    (5, "第一个暂存项", ["list item", "table cell", "table row", "text", "label"], ["a.txt"]),
    (6, "取消所有暂存", {"push button", "button", "menu item", "text"}, ["取消所有暂存", "取消暂存", "unstage all", "取消全部暂存"]),
    # 第7项按大肥鱼 11-18 裁定拆两条：7a 窗口实体（能枚举到 frame）；7b close 后消失
    # （由 run481.sh 的 CLOSE_TEST 单独判）。不造等价控件节点。
    (7, "关窗口(7a窗口实体)", {"frame", "window"}, []),
]
CLOSE_HINTS = ("close", "关闭", "退出")


def norm(s):
    return (s or "").strip().lower()


def nrole(n):
    rn = str(n.get("role_name") or "")
    if rn.isdigit():
        return norm(role_name(int(rn)))
    return norm(rn) if rn else norm(role_name(n.get("role"), ""))


IGNORE_ROLE = False


def hits(n, roles, aliases):
    if not IGNORE_ROLE and nrole(n) not in roles:
        return False
    if not aliases:      # 空别名 = 只看角色（窗口实体判据）
        return True
    name = norm(n.get("name"))
    acts = " ".join(norm(a[0]) for a in (n.get("actions") or []) if a)
    for a in aliases:
        # 短别名（中文 2 字）必须精确相等，避免 `text:0`/`text:文件(_F)` 之类误命中；
        # 长别名（英文/词组）允许包含，兼顾 "(F)" 后缀和大小写。
        if name == a:
            return True
        if len(a) >= 4 and (a in name or a in acts):
            return True
    return False


def main():
    if len(sys.argv) < 2:
        print("用法: python3 tier1-check.py <report.json> [--all-nodes]")
        return 1
    path = sys.argv[1]
    show_all = "--all-nodes" in sys.argv
    global IGNORE_ROLE
    IGNORE_ROLE = "--ignore-role" in sys.argv
    try:
        d = json.load(open(path, encoding="utf-8"))
    except Exception as e:
        print("REPORT_UNREADABLE %s: %s" % (path, e))
        return 1

    enum = (d.get("stages") or {}).get("enumerate") or {}
    nodes = enum.get("nodes") or []
    print("REPORT %s" % path)
    print("APP %s  节点=%d  最大深度=%d" % (
        enum.get("app_name"), len(nodes),
        max([n.get("depth", 0) for n in nodes], default=0)))

    if show_all or len(nodes) <= 40:
        print("--- 树内全部节点 ---")
        for n in nodes:
            print("  d%-2s %-14s %-30r actions=%s path=%s" % (
                n.get("depth"), nrole(n) or "?", n.get("name"),
                [a[0] for a in (n.get("actions") or [])], n.get("path")))
        print("---")

    hit, missing = 0, []
    for idx, label, roles, aliases in TARGETS:
        if isinstance(roles, (list, tuple)):   # 有序：按优先级逐角色找，避免 text 抢在 list item 前面
            found = None
            for _r in roles:
                found = next((n for n in nodes if hits(n, {_r}, aliases)), None)
                if found:
                    break
        else:
            found = next((n for n in nodes if hits(n, roles, aliases)), None)
        if found is None and idx == 7:
            for n in nodes:
                if nrole(n) in ("frame", "window"):
                    if any(any(h in norm(a[0]) for h in CLOSE_HINTS)
                           for a in (n.get("actions") or [])):
                        found = n
                        break
        if found:
            hit += 1
            print("[%d] %-14s HIT   role=%-12s name=%r path=%s" % (
                idx, label, nrole(found), found.get("name"), found.get("path")))
        else:
            missing.append(idx)
            print("[%d] %-14s MISS  期望角色∈%s 名字别名=%s" % (idx, label, sorted(roles), aliases))

    print("NOTE 7b(close 后窗口消失) 由 run481.sh 的 CLOSE_TEST 单独判")
    if IGNORE_ROLE:
        print("MODE ignore-role（只看名字；用于 shim GetRole 未修时的参考值，不作档1判据）")
    print("HIT=%d/%d" % (hit, len(TARGETS)))
    if hit == len(TARGETS):
        print("CONCL TIER1_PASS")
        return 0
    if hit == 0:
        print("CONCL TIER1_NONE 一个目标控件都定位不到；树里只有 %s" % (
            sorted({nrole(n) for n in nodes}) or ["空"]))
        return 3
    print("CONCL TIER1_PARTIAL 缺=%s" % missing)
    return 2


if __name__ == "__main__":
    sys.exit(main())
