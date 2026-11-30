#!/usr/bin/env python3
"""peek_nodes.py - 快速看一份枚举 report.json 的 action 覆盖面。

用法: python3 peek_nodes.py REPORT.json [节点名 ...]
默认查 文件状态 / History / Search。
"""
import json
import sys


def main(argv):
    if len(argv) < 2:
        print("usage: peek_nodes.py REPORT.json [name ...]")
        return 2
    path = argv[1]
    wants = argv[2:] or ["文件状态", "History", "Search"]
    data = json.load(open(path, encoding="utf-8"))
    nodes = (data.get("stages") or {}).get("enumerate", {}).get("nodes") or []
    print("nodes=%d" % len(nodes))
    ctl = [x for x in nodes if "ctl_" in (x.get("path") or "")]
    win = [x for x in nodes if "ctl_" not in (x.get("path") or "")]
    print("ctl_nodes=%d ctl_with_actions=%d"
          % (len(ctl), sum(1 for x in ctl if (x.get("n_actions") or 0) > 0)))
    print("win_nodes=%d win_with_actions=%d"
          % (len(win), sum(1 for x in win if (x.get("n_actions") or 0) > 0)))
    for x in nodes:
        name = (x.get("name") or "").strip()
        if name in wants:
            print("NODE name=%s path=%s n_actions=%s actions=%s"
                  % (name, x.get("path"), x.get("n_actions"), x.get("actions")))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
