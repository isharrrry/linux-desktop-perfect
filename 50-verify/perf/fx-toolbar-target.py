#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""fx-toolbar-target.py — pm0112-toolbar-accept.py 的自检靶机（仅 Xvfb 用）

行为：窗口 600×500，工具栏文字在窗口内 y≈100；指针进入「行」条带（y=300..340）
时工具栏文字变成近白（模拟 ④b 的近透明），离开恢复。
用途：验证判定器的「悬停→AE 变大→FAIL」「中性点→AE≈0→PASS」链路。
"""

import gi

gi.require_version("Gtk", "3.0")
from gi.repository import Gtk, Gdk, GLib

W, H = 600, 500
ROW_Y0, ROW_Y1 = 300, 340
TOOL_Y = 100
LABELS = ["提交", "拉取", "推送", "获取", "分支", "合并"]


class App:
    def __init__(self, sticky=0):
        # sticky: 0=移开即恢复；1=移开后保持退化，直到窗口尺寸变化（模拟 :10 现象）；
        #         2=移开后永远保持退化（模拟「不恢复」缺陷）
        self.sticky = sticky
        self.win = Gtk.Window(title="SourcetreeToolbarTest")
        self.win.set_default_size(W, H)
        self.win.move(60, 40)
        self.win.connect("destroy", Gtk.main_quit)
        self.area = Gtk.DrawingArea()
        self.area.set_size_request(W, H)
        self.area.add_events(Gdk.EventMask.POINTER_MOTION_MASK)
        self.area.connect("motion-notify-event", self.on_motion)
        self.win.connect("configure-event", self.on_configure)
        self.area.connect("draw", self.on_draw)
        self.win.add(self.area)
        self.win.show_all()
        self.faded = False
        # 周期性重绘：让「有渲染活动」这条外部探针（/proc/<pid>/io 增量）成立
        GLib.timeout_add(250, self._tick)

    def _tick(self):
        self.area.queue_draw()
        return True

    def on_motion(self, w, ev):
        in_row = ROW_Y0 <= ev.y <= ROW_Y1
        if in_row and not self.faded:
            self.faded = True
            self.area.queue_draw()
        elif not in_row and self.faded and self.sticky == 0:
            self.faded = False
            self.area.queue_draw()
        return False

    def on_configure(self, w, ev):
        # sticky=1：窗口尺寸一变就重绘成清晰（模拟「重绘刺激能恢复」）
        if self.sticky == 1 and ev.width and ev.height and self.faded:
            self.faded = False
            self.area.queue_draw()
        return False

    def on_draw(self, w, cr):
        cr.set_source_rgb(1, 1, 1)
        cr.paint()
        cr.select_font_face("Sans")
        cr.set_font_size(16)
        # 工具栏：hover 行时近透明（和背景几乎同色）
        if self.faded:
            cr.set_source_rgb(0.96, 0.96, 0.96)
        else:
            cr.set_source_rgb(0.10, 0.10, 0.10)
        for i, t in enumerate(LABELS):
            cr.move_to(20 + i * 90, TOOL_Y)
            cr.show_text(t)
        # 行区
        if self.faded:
            cr.set_source_rgb(0.93, 0.96, 1.0)
            cr.rectangle(0, ROW_Y0, W, ROW_Y1 - ROW_Y0)
            cr.fill()
        cr.set_source_rgb(0.15, 0.15, 0.15)
        cr.move_to(20, ROW_Y0 + 26)
        cr.show_text("?? difftest.txt")
        cr.move_to(20, ROW_Y0 + 58)
        cr.show_text("?? README.md")


def main():
    import sys
    sticky = int(sys.argv[1]) if len(sys.argv) > 1 else 0
    App(sticky)
    Gtk.main()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
