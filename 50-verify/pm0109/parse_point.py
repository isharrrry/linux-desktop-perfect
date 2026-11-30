#!/usr/bin/env python3
"""parse_point.py - 从 shim 的 DoAction 日志行里取出屏幕点/客户区点，兼容旧新两种格式。

为什么需要：新件按大肥鱼要求会同时打印「屏幕点 / 窗口原点 / 客户区点」，
旧脚本用 awk 取行尾字段，格式一变就会把客户区点当成屏幕点，一跑就废。

用法:
  python3 parse_point.py "<日志行>" "<窗口原点 x,y>"

输出(可直接 eval):
  PT_SCREEN=x,y          # 屏幕坐标下的控件中心（用于和 injected click 比对）
  PT_CLIENT=a,b          # 客户区坐标（用于在窗口截图上取像素）
  PT_SOURCE=label|derived

判定顺序:
  1) 行里带「客户区点」/ client 标签 → 直接用它，屏幕点由它加原点得到
  2) 行里带「屏幕点」/ screen 标签  → 用它，客户区点减原点得到
  3) 都没有（旧格式 "... ⇒ 注入点 268,262"）→ 视为屏幕点，派生客户区点
"""
import re
import sys

PAIR = re.compile(r"(-?\d+)\s*,\s*(-?\d+)")


def labeled(line, *labels):
    """取标签后第一个 x,y 对。"""
    for lab in labels:
        idx = line.find(lab)
        if idx >= 0:
            m = PAIR.search(line[idx + len(lab):])
            if m:
                return (int(m.group(1)), int(m.group(2)))
    return None


def main(argv):
    if len(argv) < 3:
        print("usage: parse_point.py \"<log line>\" \"<win x,y>\"")
        return 2
    line = argv[1]
    try:
        ox, oy = [int(v) for v in argv[2].replace("+", "").split(",")]
    except ValueError:
        print("BADARG origin %r" % argv[2])
        return 2

    client = labeled(line, "客户区点", "客户区", "client")
    screen = labeled(line, "屏幕点", "屏幕坐标", "screen")

    if client:
        pt_client = client
        pt_screen = (client[0] + ox, client[1] + oy)
        src = "label_client"
    elif screen:
        pt_screen = screen
        pt_client = (screen[0] - ox, screen[1] - oy)
        src = "label_screen"
    else:
        m = labeled(line, "注入点", "inject")
        if not m:
            allp = PAIR.findall(line)
            m = (int(allp[-1][0]), int(allp[-1][1])) if allp else None
        if not m:
            print("NO_POINT")
            return 1
        pt_screen = m
        pt_client = (pt_screen[0] - ox, pt_screen[1] - oy)
        src = "derived_screen"

    print("PT_SCREEN=%d,%d" % pt_screen)
    print("PT_CLIENT=%d,%d" % pt_client)
    print("PT_SOURCE=%s" % src)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
