#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""perf-fixture.py — Xvfb 上的 8 步计时靶机（仅用于验证 rdp-lag-bench 的测量引擎）

窗口名 RdpLagFixture，900x600：每次鼠标点击或按 F11，整窗换色并在左上角更新计数。
只用于 Xvfb 第二实例上的端到端自检，不用于目标机 :10。
"""

import random
import sys

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
from gi.repository import Gdk, Gtk


class Fixture(Gtk.Window):
    def __init__(self):
        super().__init__(title="RdpLagFixture")
        self.set_default_size(900, 600)
        self.set_position(Gtk.WindowPosition.CENTER)
        self.count = 0
        self.color = (0.15, 0.25, 0.45)
        self.area = Gtk.DrawingArea()
        self.area.set_size_request(900, 600)
        self.area.add_events(Gdk.EventMask.BUTTON_PRESS_MASK)
        self.area.set_can_focus(True)
        self.area.connect("draw", self.on_draw)
        self.area.connect("button-press-event", self.on_click)
        self.add(self.area)
        self.connect("key-press-event", self.on_key)
        self.connect("destroy", Gtk.main_quit)
        self.show_all()
        self.area.grab_focus()

    def bump(self):
        self.count += 1
        self.color = (random.random(), random.random(), random.random())
        self.area.queue_draw()

    def on_draw(self, widget, cr):
        cr.set_source_rgb(*self.color)
        cr.paint()
        cr.set_source_rgb(1.0, 1.0, 1.0)
        cr.select_font_face("Sans", 0, 0)
        cr.set_font_size(64)
        cr.move_to(60, 140)
        cr.show_text("clicks: %d" % self.count)
        return False

    def on_click(self, widget, event):
        self.bump()
        return True

    def on_key(self, widget, event):
        if event.keyval == Gdk.KEY_F11:
            self.bump()
            return True
        return False


def main():
    Fixture()
    Gtk.main()
    return 0


if __name__ == "__main__":
    sys.exit(main())
