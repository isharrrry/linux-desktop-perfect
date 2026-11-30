#!/usr/bin/env python3
"""pixdiff.py - region-wise pixel diff report for AT-SPI tier2 evidence.

Why: a whole-window `compare -metric AE > 0` can be satisfied by unrelated
noise (app notification badge, focus ring) while the content area is unchanged.
This tool splits the diff by region so "view really switched" can be judged by
numbers instead of one aggregate.

Usage:
  python3 pixdiff.py BEFORE.png AFTER.png [--content-y N] [--band N]
                      [--crop X,Y,W,H] [--crop ...]

Output (ASCII only):
  SIZE / TOTAL_AE / BBOX / CONTENT / TOP / PER-BAND / X_RANGE / CROP lines

Exit codes: 0 ok, 1 size mismatch or unreadable file, 2 bad usage.
"""
import sys

try:
    from PIL import Image, ImageChops
except Exception as exc:  # pragma: no cover
    print("FATAL no Pillow: %r" % (exc,))
    sys.exit(1)


def parse_crop(text):
    parts = text.split(",")
    if len(parts) != 4:
        raise ValueError("crop needs X,Y,W,H got %r" % (text,))
    return tuple(int(p) for p in parts)


def main(argv):
    if len(argv) < 3:
        print("usage: pixdiff.py BEFORE AFTER [--content-y N] [--band N] [--crop X,Y,W,H]...")
        return 2
    before, after = argv[1], argv[2]
    content_y = None
    band = 40
    crops = []
    i = 3
    while i < len(argv):
        key = argv[i]
        if key == "--content-y":
            content_y = int(argv[i + 1])
            i += 2
        elif key == "--band":
            band = int(argv[i + 1])
            i += 2
        elif key == "--crop":
            try:
                crops.append(parse_crop(argv[i + 1]))
            except ValueError as exc:
                print("BADARG %s" % exc)
                return 2
            i += 2
        else:
            print("BADARG unknown %r" % key)
            return 2
    if band <= 0:
        print("BADARG band must be > 0")
        return 2

    try:
        a = Image.open(before).convert("RGB")
        b = Image.open(after).convert("RGB")
    except Exception as exc:
        print("FATAL open %r" % (exc,))
        return 1
    if a.size != b.size:
        print("SIZE_MISMATCH %s vs %s" % (a.size, b.size))
        return 1

    w, h = a.size
    diff = ImageChops.difference(a, b)
    bbox = diff.getbbox()
    mask = diff.convert("L").point(lambda v: 255 if v else 0)
    data = mask.tobytes()
    pitch = len(data) // h

    row_counts = [0] * h
    col_hits = set()
    total = 0
    for y in range(h):
        row = data[y * pitch:(y + 1) * pitch]
        n = 0
        for x, v in enumerate(row):
            if v:
                n += 1
                col_hits.add(x)
        row_counts[y] = n
        total += n

    print("SIZE=%dx%d TOTAL_AE=%d BBOX=%s" % (w, h, total, bbox))
    if content_y is not None:
        cy = max(0, min(h, content_y))
        below = sum(row_counts[cy:])
        print("CONTENT y>=%d AE=%d | TOP y<%d AE=%d"
              % (cy, below, cy, total - below))

    print("PER-BAND band=%dpx" % band)
    for y0 in range(0, h, band):
        y1 = min(y0 + band, h)
        n = sum(row_counts[y0:y1])
        if n:
            print("  y=%d-%d AE=%d" % (y0, y1, n))

    if col_hits:
        print("X_RANGE=%d..%d distinct_cols=%d"
              % (min(col_hits), max(col_hits), len(col_hits)))

    for (x, y, cw, chh) in crops:
        x0, y0 = max(0, x), max(0, y)
        x1, y1 = min(w, x + cw), min(h, y + chh)
        if x1 <= x0 or y1 <= y0:
            print("CROP %d,%d,%d,%d AE=OUT_OF_BOUNDS" % (x, y, cw, chh))
            continue
        n = 0
        for yy in range(y0, y1):
            n += sum(1 for v in data[yy * pitch + x0:yy * pitch + x1] if v)
        print("CROP x=%d..%d y=%d..%d AE=%d" % (x0, x1, y0, y1, n))

    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
