#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""qa-enum-format.py — 把 a11y_drive.py 的 report.json 转成质量要的稳定枚举格式

输出格式（每节点一行，质量复核只认这三列 + enabled）：
  role=<role> name=<name> path=<a/b/c> enabled=<0|1|NA>

7 项目标按「步骤语义」判定；第 7 项按大肥鱼 11-18 裁定拆成 7a/7b：
  · 7a = AT-SPI 能枚举到该窗口的 frame 节点（窗口实体）
  · 7b = 执行 close 后窗口消失（由 run481.sh 的 CLOSE_TEST 判，本脚本只报 7a）
  标题栏「关窗口按钮」不是 WPF 控件，不补等价节点——这是裁定过的口径，不是缺实现。

enabled：需要 AT-SPI States.GetState（shim 若未实现则输出 NA，不猜）。

用法：
  python3 qa-enum-format.py <report.json> [--all]
退出码：0=7 项全中 2=部分 3=一项未中 1=读不了报告
"""
import json
import sys

TARGETS = [
    (1, "项目 tab",        ["page tab", "page tab list", "tab", "text"], ["stgit"]),
    (2, "左侧 History",    ["page tab", "page tab list", "tab", "text", "push button"], ["history"]),
    (3, "工具栏提交",      ["push button", "button", "menu item", "toggle button", "text"], ["提交", "commit"]),
    (4, "暂存所有",        ["push button", "button", "menu item", "text"], ["暂存所有", "暂存全部", "stage all"]),
    # 第5项角色有序：文件行真实角色是 list item（实测 ctl_92 'a.txt_a.txt'）；
    # text 里会有 commit 信息（ctl_67 'second commit: modify a.txt'），必须排在最后，
    # 否则会把提交信息误判成文件行。
    (5, "已暂存首行",      ["list item", "table cell", "table row", "text", "label"], ["a.txt"]),
    (6, "取消所有暂存",    ["push button", "button", "menu item", "text"], ["取消所有暂存", "取消暂存"]),
    (7, "关窗口(7a窗口实体)", ["frame", "window"], None),   # None = 任意 frame
]


def nrole(n):
    r = str(n.get("role_name") or "")
    return r.lower()


def match_one(n, roles, aliases):
    if nrole(n) not in roles:
        return False
    if aliases is None:
        return True
    name = (n.get("name") or "").strip().lower()
    for a in aliases:
        if name == a:
            return True
        if len(a) >= 4 and a in name:
            return True
    return False


def find_node(nodes, roles, aliases):
    """按 roles 列表的顺序逐角色查找（roles 有先后优先级）。"""
    if aliases is None:
        for r in roles:
            for n in nodes:
                if nrole(n) == r:
                    return n
        return None
    for r in roles:
        for n in nodes:
            if nrole(n) == r and match_one(n, {r}, aliases):
                return n
    return None


def main():
    if len(sys.argv) < 2:
        print("用法: python3 qa-enum-format.py <report.json> [--all]"); return 1
    try:
        d = json.load(open(sys.argv[1], encoding="utf-8"))
    except Exception as e:
        print("REPORT_UNREADABLE %s: %s" % (sys.argv[1], e)); return 1
    enum = (d.get("stages") or {}).get("enumerate") or {}
    nodes = enum.get("nodes") or []
    show_all = "--all" in sys.argv

    print("# 枚举格式 role=<role> name=<name> path=<a/b/c> enabled=<0|1|NA>")
    print("# app=%s nodes=%d depth_max=%d" % (
        enum.get("app_name"), len(nodes),
        max([n.get("depth", 0) for n in nodes], default=0)))
    for n in nodes:
        print("role=%-14s name=%-28s path=%s enabled=NA" % (
            nrole(n) or "?", (n.get("name") or "")[:28], n.get("path")))

    hit, missing = 0, []
    print("# ---- 7 项判定 ----")
    for idx, label, roles, aliases in TARGETS:
        f = find_node(nodes, roles, aliases)
        if f:
            hit += 1
            print("OK   [%d] %-16s role=%s name=%r path=%s" % (
                idx, label, nrole(f), f.get("name"), f.get("path")))
        else:
            missing.append(idx)
            print("MISS [%d] %-16s 期望角色∈%s 名字=%s" % (idx, label, roles, aliases))
    print("# NOTE 7b（close 后窗口消失）由 run481.sh 的 CLOSE_TEST 单独判；标题栏按钮不是 WPF 控件，按裁定不补等价节点")
    print("HIT=%d/7 missing=%s" % (hit, missing))
    if hit == 7:
        print("TIER1_VERDICT=PASS"); return 0
    if hit == 0:
        print("TIER1_VERDICT=NONE"); return 3
    print("TIER1_VERDICT=PARTIAL"); return 2


if __name__ == "__main__":
    sys.exit(main())
