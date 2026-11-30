#!/usr/bin/env python3
"""bytefind.py - 在二进制里按字节查多个候选串并计数（不依赖 locale/编码猜测）。

用法: python3 bytefind.py FILE [FILE ...]
"""
import sys

CAND = [
    ("UTF8 点击", bytes.fromhex("e782b9e587bb")),
    ("UTF8 点", bytes.fromhex("e782b9")),
    ("UTF8 击", bytes.fromhex("e587bb")),
    ("GBK 点击", bytes.fromhex("b5e3bbf7")),
    ("UTF16LE 点击", bytes.fromhex("b970fb51")),
    ("UTF8 激活窗口", bytes.fromhex("e6bf80e6b4bbe7aa97e58fa3")),
    ("ASCII Activate this window", b"Activate this window"),
    ("UTF8 控件 bounds=", bytes.fromhex("e68ea7e4bbb6") + b" bounds="),
    ("UTF8 注入点", bytes.fromhex("e6b3a8e585a5e782b9")),
    ("UTF8 控件无", bytes.fromhex("e68ea7e4bbb6e697a0")),
]


def count_all(buf, needle):
    n = 0
    off = 0
    first = -1
    while True:
        i = buf.find(needle, off)
        if i < 0:
            break
        if first < 0:
            first = i
        n += 1
        off = i + 1
    return n, first


def scan_dir(root, needle, max_size=200 * 1024 * 1024):
    import os
    hits = []
    for dirpath, _dirs, files in os.walk(root):
        for fn in files:
            fp = os.path.join(dirpath, fn)
            try:
                if os.path.getsize(fp) > max_size:
                    continue
                with open(fp, "rb") as f:
                    if needle in f.read():
                        hits.append(fp)
            except OSError:
                continue
    return hits


def main(argv):
    if len(argv) < 2:
        print("usage: bytefind.py FILE [FILE ...]")
        return 2
    if argv[1] == "--scan":
        needle = bytes.fromhex(argv[2])
        for root in argv[3:]:
            for fp in scan_dir(root, needle):
                print("HIT %s" % fp)
        return 0
    for path in argv[1:]:
        try:
            with open(path, "rb") as f:
                buf = f.read()
        except OSError as exc:
            print("OPEN_FAIL %s: %s" % (path, exc))
            continue
        print("FILE %s size=%d" % (path, len(buf)))
        for label, needle in CAND:
            n, first = count_all(buf, needle)
            print("  %-28s count=%d first_off=%s" % (label, n, first))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
