#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""pm0139-compare.py —— 只读对比两次 PM-0139 批次（不碰 :10、不写任何文件）

用法：
  python3 pm0139-compare.py <report.json> [<report2.json> ...]
只打印结构概览 + 每批的 n / p50 / 区间 / 极差，便于逐桶对比。
"""
import json
import sys


def batches(d):
    if isinstance(d, dict):
        for k in ("batches", "results", "groups", "buckets"):
            v = d.get(k)
            if isinstance(v, list):
                return v
        return []
    return d if isinstance(d, list) else []


def pick(b, *names, default=None):
    for n in names:
        if isinstance(b, dict) and n in b:
            return b[n]
    return default


def key_of(b):
    f = lambda *ns: pick(b, *ns)
    return "run=%s phase=%s n=%s" % (f("run_id", "run"), f("phase", "x_phase"), f("counted", "n", "frames_total"))


def main(argv):
    for p in argv[1:]:
        with open(p, encoding="utf-8") as fh:
            d = json.load(fh)
        print("=" * 20, p)
        if isinstance(d, dict):
            print("top_keys:", [k for k in d.keys()])
            for k, v in d.items():
                if not isinstance(v, list):
                    print("   %s = %s" % (k, json.dumps(v, ensure_ascii=False)[:240]))
        bs = batches(d)
        print("n_batches:", len(bs))
        if bs:
            print("batch_keys:", sorted(bs[0].keys()) if isinstance(bs[0], dict) else type(bs[0]))
            for b in bs:
                if not isinstance(b, dict):
                    print("  raw:", b)
                    continue
                print("  " + key_of(b))
                print("     " + json.dumps(b, ensure_ascii=False)[:600])
        print()


if __name__ == "__main__":
    main(sys.argv)
