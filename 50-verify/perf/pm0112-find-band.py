#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""pm0112-find-band.py — 从一张清晰基线截图自动找「工具栏文字块」的窗口内相对框

用法：python3 pm0112-find-band.py <window.png> [--margin 4]
输出：band=(y0,y1) x=(x0,x1) min=<灰度最小> faded=<True/False>

算法（和 pm0112-toolbar-accept.py 完全同一套，几何无关，不做比例换算）：
  1. 垂直投影：逐行数 gray<128 的像素；跳过窗口边框 margin 列与整行背景
     （maxdark > 宽度一半的行）；
  2. 在窗口 10%..45% 高度范围内取**最上面**一段高度 ≥6 行、暗像素 ≥6 个的行带；
  3. 该行带内做列投影：合并间隔 ≤4 px 的连续暗列，取最宽的 ≥12 px 文字段；
  4. 在 (x0..x1, y0..y1) 上取灰度最小值 = 文字残墨。
"""
import sys
from pathlib import Path


def band_and_block(img, margin=4):
    g = img.convert("L")
    w, h = g.size
    inner = g.crop((margin, 0, max(margin + 1, w - margin), h))
    w2 = inner.width
    px = list(inner.getdata())
    dark = [0] * h
    for y in range(h):
        row = px[y * w2:(y + 1) * w2]
        dark[y] = sum(1 for v in row if v < 128)
    y_from, y_to = int(h * 0.10), int(h * 0.45)
    runs, cur = [], None
    for y in range(y_from, y_to):
        if dark[y] >= 6:
            cur = y if cur is None else cur
        else:
            if cur is not None:
                runs.append((cur, y - 1, max(dark[cur:y])))
                cur = None
    if cur is not None:
        runs.append((cur, y_to - 1, max(dark[cur:y_to])))
    runs = [r for r in runs if r[1] - r[0] + 1 >= 6 and r[2] <= w2 * 0.5]
    if not runs:
        return None
    y0, y1 = runs[0][0], runs[0][1] + 1
    band = g.crop((margin, y0, max(margin + 1, w - margin), y1))
    bw, bh = band.size
    bp = list(band.getdata())
    coldark = [0] * bw
    for y in range(bh):
        row = bp[y * bw:(y + 1) * bw]
        for x, v in enumerate(row):
            if v < 128:
                coldark[x] += 1
    cruns, cur = [], None
    for x in range(bw):
        if coldark[x] > 0:
            cur = x if cur is None else cur
        else:
            if cur is not None:
                cruns.append([cur, x - 1])
                cur = None
    if cur is not None:
        cruns.append([cur, bw - 1])
    merged = []
    for r in cruns:
        if merged and r[0] - merged[-1][1] <= 4:
            merged[-1][1] = r[1]
        else:
            merged.append(r)
    merged = [m for m in merged if m[1] - m[0] + 1 >= 12]
    if not merged:
        return None
    best = max(merged, key=lambda m: m[1] - m[0])
    x0 = max(0, best[0] + margin - 2)
    x1 = min(w, best[1] + margin + 3)
    box = (x0, y0, x1, y1)
    mn = min(img.convert("L").crop(box).getdata())
    return {"band": [y0, y1], "x": [x0, x1], "min": mn,
            "faded": mn >= 150, "size": [w, h]}


def print_result(p, r, box, frozen):
    print("img=%s size=%dx%d box=(%d,%d,%d,%d) min=%d faded=%s box_ok=%s"
          % (Path(p).name, r["size"][0], r["size"][1], box[0], box[1], box[2], box[3],
             r["min"], r["faded"], r["box_ok"]))
    if frozen:
        print("FROZEN_BOX=%d,%d,%d,%d" % box)
    if not r["box_ok"]:
        print("带未对齐：清晰基线上该框 min=%d ≥ 120，框没盖到字" % r["min"])


def main():
    from PIL import Image
    argv = sys.argv
    p = argv[1]
    margin = 4
    if "--margin" in argv:
        margin = int(argv[argv.index("--margin") + 1])
    box_in = None
    if "--box" in argv:
        box_in = tuple(int(v) for v in argv[argv.index("--box") + 1].split(","))
    expect_clear = "--expect-clear" in argv
    img = Image.open(p).convert("RGB")
    if box_in:
        x0, y0, x1, y1 = box_in
        mn = min(img.convert("L").crop((x0, y0, x1, y1)).getdata())
        r = {"min": mn, "faded": mn >= 150, "box_ok": True, "size": list(img.size)}
        if expect_clear and mn >= 120:
            r["box_ok"] = False
    else:
        r = band_and_block(img, margin)
        if not r:
            print("FATAL: 找不到工具栏文字带")
            return 2
        x0, y0 = r["x"][0], r["band"][0]
        x1, y1 = r["x"][1], r["band"][1]
        r["box_ok"] = r["min"] < 120
    print_result(p, r, (x0, y0, x1, y1), frozen=(box_in is None))
    if not r["box_ok"]:
        return 3
    return 0


if __name__ == "__main__":
    sys.exit(main())
