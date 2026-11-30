#!/usr/bin/env python3
# PM-0271 空 path 竞态：压测客户端（质量，2026-11-22）
#
# 干两件事：① 高频并发调用 AT-SPI 读接口当负载；② 数「子节点引用里出现 null path 的次数」——
# 那就是新件 atspi_safe_path 的回退命中（防御被触发），也是旧件拼 reply 崩溃的同一窗口。
#
# 用法：pm0271-race-stress-client.py --secs 200 --threads 8 --out <dir>
# 产出 <dir>/client-stats.txt：CALLS / REFS / NULL_CHILD_REFS / ERRORS / UNKNOWN_METHOD / SERVICE_LOST / ELAPSED
# 说明：每线程独占一条 bus 连接；GetChildren 打满节点清单（Cache.GetItems 取一次）。
import argparse
import os
import sys
import threading
import time

from gi.repository import Gio

ADDR = os.environ.get("AT_SPI_BUS_ADDRESS") or "unix:path=/run/user/1000/at-spi/bus"
NULL_PATH = "/org/a11y/atspi/null"


def connect():
    return Gio.DBusConnection.new_for_address_sync(
        ADDR,
        Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT | Gio.DBusConnectionFlags.MESSAGE_BUS_CONNECTION,
        None, None)


def app_name(bus):
    r = bus.call_sync("org.freedesktop.DBus", "/org/freedesktop/DBus",
                      "org.freedesktop.DBus", "ListNames", None, None,
                      Gio.DBusCallFlags.NONE, 5000, None)
    for n in r.unpack()[0]:
        if "SourceTree" in n:
            return n
    raise SystemExit("NO_APP")


def all_paths(bus, app):
    r = bus.call_sync(app, "/org/a11y/atspi/cache", "org.a11y.atspi.Cache",
                      "GetItems", None, None, Gio.DBusCallFlags.NONE, 8000, None)
    paths = []
    for it in r.unpack()[0]:
        try:
            p = it[0][1]
        except Exception:
            continue
        if isinstance(p, str) and p.startswith("/org/a11y/atspi/accessible/"):
            paths.append(p)
    return paths


class S(object):
    def __init__(self):
        self.lock = threading.Lock()
        self.calls = self.refs = self.null_refs = 0
        self.errors = self.unknown_method = self.service_lost = 0

    def add(self, **kw):
        with self.lock:
            for k, v in kw.items():
                setattr(self, k, getattr(self, k) + v)


def worker(st, paths, deadline):
    try:
        bus = connect()
        app = app_name(bus)
    except SystemExit:
        st.add(service_lost=1)
        return
    except Exception:
        st.add(errors=1)
        return
    while time.time() < deadline:
        for p in paths:
            if time.time() >= deadline:
                break
            try:
                r = bus.call_sync(app, p, "org.a11y.atspi.Accessible", "GetChildren",
                                  None, None, Gio.DBusCallFlags.NONE, 3000, None)
            except Exception as e:
                msg = str(e)
                if "ServiceUnknown" in msg or "NameHasNoOwner" in msg or "NoReply" in msg:
                    st.add(service_lost=1, errors=1)
                    return
                if "UnknownMethod" in msg or "UnknownObject" in msg:
                    st.add(unknown_method=1, errors=1)
                else:
                    st.add(errors=1)
                continue
            nrefs = 0
            nnull = 0
            try:
                for ref in r.unpack()[0]:
                    nrefs += 1
                    if len(ref) >= 2 and ref[1] == NULL_PATH:
                        nnull += 1
            except Exception:
                st.add(errors=1)
                continue
            st.add(calls=1, refs=nrefs, null_refs=nnull)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--secs", type=int, default=200)
    ap.add_argument("--threads", type=int, default=8)
    ap.add_argument("--out", required=True)
    ap.add_argument("--max-nodes", type=int, default=400)
    a = ap.parse_args()
    bus = connect()
    app = app_name(bus)
    paths = all_paths(bus, app)[:a.max_nodes]
    print("APP=%s NODES=%d THREADS=%d SECS=%d" % (app, len(paths), a.threads, a.secs))
    st = S()
    t0 = time.time()
    deadline = t0 + a.secs
    ths = [threading.Thread(target=worker, args=(st, paths, deadline), daemon=True)
           for _ in range(a.threads)]
    for t in ths:
        t.start()
    for t in ths:
        t.join(timeout=a.secs + 30)
    elapsed = time.time() - t0
    os.makedirs(a.out, exist_ok=True)
    with open(os.path.join(a.out, "client-stats.txt"), "w", encoding="utf-8") as fh:
        fh.write("CALLS=%d\nREFS=%d\nNULL_CHILD_REFS=%d\nERRORS=%d\nUNKNOWN_METHOD=%d\nSERVICE_LOST=%d\nELAPSED=%.1f\n"
                 % (st.calls, st.refs, st.null_refs, st.errors, st.unknown_method, st.service_lost, elapsed))
    print("CALLS=%d REFS=%d NULL_CHILD_REFS=%d ERRORS=%d UNKNOWN_METHOD=%d SERVICE_LOST=%d ELAPSED=%.1f"
          % (st.calls, st.refs, st.null_refs, st.errors, st.unknown_method, st.service_lost, elapsed))
    return 0


if __name__ == "__main__":
    sys.exit(main())
