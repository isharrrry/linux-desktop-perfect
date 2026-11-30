#!/usr/bin/env python3
"""viewstate.py - decide which sidebar view is currently active from a screenshot.

Motivation: tier2 driving "History" is worthless when History is already the
active view (the click then only moves focus; content area AE stays 0 while a
notification badge can still make whole-window AE > 0).

Modes
  probe: dump background colour down a vertical strip so the highlight colour
         and row positions can be measured instead of guessed.
  judge: classify one row rect as ACTIVE/INACTIVE by highlight-blue pixel share.

Usage
  python3 viewstate.py probe PNG --x 30 --y0 140 --y1 250 [--step 1]
  python3 viewstate.py judge PNG --rect X,Y,W,H [--label History]
"""
import sys

from PIL import Image

# Tuned on SourceTree on :482 (FX). Highlight row = saturated blue fill.
def is_highlight(px):
    r, g, b = px
    return b >= 150 and b - r >= 60 and g <= 190


def scan_bands(img, rect, min_share=50.0, min_run=3):
    """Return [(y0, y1, share_max)] for rows whose highlight-blue share >= min_share."""
    w, h = img.size
    x, y, cw, ch = rect
    x0, y0 = max(0, x), max(0, y)
    x1, y1 = min(w, x + cw), min(h, y + ch)
    if x1 <= x0 or y1 <= y0:
        return []
    span = x1 - x0
    runs = []
    cur = None
    for yy in range(y0, y1):
        hit = 0
        for xx in range(x0, x1):
            if is_highlight(img.getpixel((xx, yy))):
                hit += 1
        share = 100.0 * hit / span
        if share >= min_share:
            if cur is None:
                cur = [yy, yy, share]
            else:
                cur[1] = yy
                if share > cur[2]:
                    cur[2] = share
        else:
            if cur is not None:
                runs.append(cur)
                cur = None
    if cur is not None:
        runs.append(cur)
    return [tuple(r) for r in runs if (r[1] - r[0] + 1) >= min_run]


def active_at(img, x, y, r=4, min_share=50.0):
    """点周围 (2r+1)^2 内高亮蓝占比 >= min_share 视为该点为选中态。"""
    w, h = img.size
    x0, y0 = max(0, x - r), max(0, y - r)
    x1, y1 = min(w, x + r + 1), min(h, y + r + 1)
    total = 0
    hit = 0
    for yy in range(y0, y1):
        for xx in range(x0, x1):
            total += 1
            if is_highlight(img.getpixel((xx, yy))):
                hit += 1
    return total > 0 and (100.0 * hit / total) >= min_share


def main(argv):
    if len(argv) < 4:
        print("usage: viewstate.py probe|judge PNG ...")
        return 2
    mode, path = argv[1], argv[2]
    args = argv[3:]
    img = Image.open(path).convert("RGB")
    w, h = img.size

    if mode == "probe":
        x = 30
        y0, y1, step = 0, h, 1
        i = 0
        while i < len(args):
            if args[i] == "--x":
                x = int(args[i + 1]); i += 2
            elif args[i] == "--y0":
                y0 = int(args[i + 1]); i += 2
            elif args[i] == "--y1":
                y1 = int(args[i + 1]); i += 2
            elif args[i] == "--step":
                step = int(args[i + 1]); i += 2
            else:
                print("BADARG %r" % args[i]); return 2
        y0, y1 = max(0, y0), min(h, y1)
        for y in range(y0, y1, max(1, step)):
            print("y=%d rgb=%s" % (y, img.getpixel((x, y))))
        return 0

    if mode == "judge":
        rect = None
        label = "?"
        i = 0
        while i < len(args):
            if args[i] == "--rect":
                rect = tuple(int(v) for v in args[i + 1].split(",")); i += 2
            elif args[i] == "--label":
                label = args[i + 1]; i += 2
            else:
                print("BADARG %r" % args[i]); return 2
        if not rect or len(rect) != 4:
            print("BADARG need --rect X,Y,W,H"); return 2
        x, y, cw, ch = rect
        x0, y0 = max(0, x), max(0, y)
        x1, y1 = min(w, x + cw), min(h, y + ch)
        if x1 <= x0 or y1 <= y0:
            print("JUDGE label=%s verdict=OUT_OF_BOUNDS" % label); return 2
        hit = 0
        total = 0
        for yy in range(y0, y1):
            for xx in range(x0, x1):
                total += 1
                if is_highlight(img.getpixel((xx, yy))):
                    hit += 1
        share = (100.0 * hit / total) if total else 0.0
        verdict = "ACTIVE" if share >= 25.0 else "INACTIVE"
        print("JUDGE label=%s rect=%d,%d,%d,%d blue_px=%d/%d share=%.1f%% verdict=%s"
              % (label, x0, y0, x1 - x0, y1 - y0, hit, total, share, verdict))
        return 0

    if mode == "rows":
        rect = None
        min_share = 50.0
        min_run = 3
        i = 0
        while i < len(args):
            if args[i] == "--rect":
                rect = tuple(int(v) for v in args[i + 1].split(",")); i += 2
            elif args[i] == "--min-share":
                min_share = float(args[i + 1]); i += 2
            elif args[i] == "--min-run":
                min_run = int(args[i + 1]); i += 2
            else:
                print("BADARG %r" % args[i]); return 2
        if not rect or len(rect) != 4:
            print("BADARG need --rect X,Y,W,H"); return 2
        bands = scan_bands(img, rect, min_share, min_run)
        print("ROWS bands=%d" % len(bands))
        for (b0, b1, sh) in bands:
            print("BAND y=%d-%d h=%d share_max=%.1f%%" % (b0, b1, b1 - b0 + 1, sh))
        return 0

    if mode == "compare":
        if len(argv) < 5:
            print("usage: viewstate.py compare BEFORE AFTER --rect X,Y,W,H --point X,Y")
            return 2
        img2 = Image.open(argv[3]).convert("RGB")
        rect = None
        point = None
        min_share = 50.0
        min_run = 3
        i = 1
        while i < len(args):
            if args[i] == "--rect":
                rect = tuple(int(v) for v in args[i + 1].split(",")); i += 2
            elif args[i] == "--point":
                try:
                    point = tuple(int(v) for v in args[i + 1].split(","))
                except ValueError:
                    print("BADARG bad --point %r" % (args[i + 1],)); return 2
                i += 2
            elif args[i] == "--min-share":
                min_share = float(args[i + 1]); i += 2
            elif args[i] == "--min-run":
                min_run = int(args[i + 1]); i += 2
            else:
                print("BADARG %r" % args[i]); return 2
        if not rect or not point:
            print("BADARG need --rect and --point"); return 2
        b0 = scan_bands(img, rect, min_share, min_run)
        b1 = scan_bands(img2, rect, min_share, min_run)
        px, py = point
        sel_before = active_at(img, px, py)
        sel_after = active_at(img2, px, py)
        # 原视图：before 里不含点击点 y 的导航蓝带（跳过顶部页签条）
        nav_bands = [bb for bb in b0 if not (bb[0] <= py <= bb[1]) and bb[0] >= 40]
        origin_deselected = 1 if nav_bands else 0
        nav_xmax = 0
        cand = []
        for (y0b, y1b, _s) in nav_bands:
            yy = (y0b + y1b) // 2
            xs = [xx for xx in range(rect[0], min(img.size[0], rect[0] + rect[2]))
                  if is_highlight(img.getpixel((xx, yy)))]
            if not xs:
                continue
            cand.append(max(xs) + 1)
            cx = (min(xs) + max(xs)) // 2
            if active_at(img2, cx, yy):
                origin_deselected = 0
        if cand:
            nav_xmax = min(cand)
        print("NAV_XMAX=%d" % nav_xmax)
        print("BANDS_BEFORE=%s" % [(a, b) for (a, b, _s) in b0])
        print("BANDS_AFTER=%s" % [(a, b) for (a, b, _s) in b1])
        print("POINT_SELECTED_BEFORE=%d" % (1 if sel_before else 0))
        print("POINT_SELECTED_AFTER=%d" % (1 if sel_after else 0))
        print("ORIGIN_DESELECTED=%d" % origin_deselected)
        print("TARGET_NOT_ACTIVE=%d" % (0 if sel_before else 1))
        return 0

    print("BADARG unknown mode %r" % mode)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
