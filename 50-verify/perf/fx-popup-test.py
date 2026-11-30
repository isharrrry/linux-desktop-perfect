#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""fx-popup-test.py — pm0106-accept.py 的判定器自检靶机（仅 Xvfb 测试用）

主窗口名含 Sourcetree；每 1.6s 显示/隐藏一个 65×24 无边框小窗（模拟 tooltip popup）。
用法：DISPLAY=:407 GDK_BACKEND=x11 python3 fx-popup-test.py [hide_every_s]
"""

import sys
import gi

gi.require_version("Gtk", "3.0")
from gi.repository import GLib, Gtk


class App:
    def __init__(self, hide_every=1.6):
        self.main = Gtk.Window(title="SourcetreePopupTest")
        self.main.set_default_size(600, 400)
        self.main.connect("destroy", Gtk.main_quit)
        self.label = Gtk.Label(label="popup cycle test")
        self.main.add(self.label)
        self.main.show_all()

        self.popup = Gtk.Window(type=Gtk.WindowType.POPUP)
        self.popup.set_decorated(False)
        self.popup.set_default_size(65, 24)
        self.popup.set_position(Gtk.WindowPosition.NONE)
        self.popup.move(240, 404)
        self.popup.add(Gtk.Label(label="tip"))
        self.visible = False
        self.hide_every = hide_every
        GLib.timeout_add(int(self.hide_every * 1000), self.toggle)

    def toggle(self):
        if self.visible:
            self.popup.hide()
        else:
            self.popup.show_all()
            self.popup.move(240, 404)
        self.visible = not self.visible
        return True


def main():
    App(float(sys.argv[1]) if len(sys.argv) > 1 else 1.6)
    Gtk.main()
    return 0


if __name__ == "__main__":
    sys.exit(main())
