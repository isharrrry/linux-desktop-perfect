#!/usr/bin/env python3
# PM-0271 空 path 竞态：压测客户端 v2（质量，2026-11-22；预登记形状 pyatspi-fulltree-v2）
#
# 为什么换形状：v1 只打 GetChildren，202 s / 25.7 万次调用压不红；14:58 事故的形状是
# 标准 pyatspi 全树遍历，而高暴露点是 Cache.GetItems（一次遍历整张节点表、逐节点拼 object path）。
# v2 两条线程并行：
#   T1 pyatspi 全树遍历：每轮重取 desktop → 找 app → DFS 到深度 12，逐节点 getRoleName/name/getState
#   T2 Cache.GetItems 全表重建：不睡眠连打，顺带数「返回项里出现 null path」的次数（= 新件防御命中）
#
# 计数口径（写进契约）：
#   TRAVERSE_CALLS = Cache.GetItems 次数 + 每节点 3 次（role/name/states）+ 子节点枚举次数
#   NULL_CHILD_REFS = Cache.GetItems 返回项里 path 或 parent 为 /org/a11y/atspi/null 的次数
#   注意：root 的 parent 天生是 null，所以只数「非 root 项」的 null（排除第一次出现的 root 自身）
#
# 用法：pm0271-race-stress-client-v2.py --secs 600 --out <dir> [--depth 12] [--no-pyatspi]
# 产出 <dir>/client-stats.txt
import argparse
import os
import sys
import threading
import time

NULL_PATH = "/org/a11y/atspi/null"
ADDR = os.environ.get("AT_SPI_BUS_ADDRESS") or "unix:path=/run/user/1000/at-spi/bus"


class Stats(object):
    def __init__(self):
        self.lock = threading.Lock()
        self.calls = self.refs = self.null_refs = 0
        self.errors = self.unknown_method = self.service_lost = 0

    def add(self, **kw):
        with self.lock:
            for k, v in kw.items():
                setattr(self, k, getattr(self, k) + v)

    def snap(self):
        with self.lock:
            return dict(calls=self.calls, refs=self.refs, null_refs=self.null_refs,
                        errors=self.errors, unknown_method=self.unknown_method,
                        service_lost=self.service_lost)


def gio_connect():
    from gi.repository import Gio
    return Gio.DBusConnection.new_for_address_sync(
        ADDR,
        Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT | Gio.DBusConnectionFlags.MESSAGE_BUS_CONNECTION,
        None, None)


def find_app(bus):
    r = bus.call_sync("org.freedesktop.DBus", "/org/freedesktop/DBus",
                      "org.freedesktop.DBus", "ListNames", None, None, 5000, None)
    for n in r.unpack()[0]:
        if "SourceTree" in n:
            return n
    return None


def classify(e):
    s = str(e)
    if any(t in s for t in ("ServiceUnknown", "NameHasNoOwner", "NoReply", "not provided")):
        return "service_lost"
    if "UnknownMethod" in s or "UnknownObject" in s:
        return "unknown_method"
    return "errors"


def thread_cache(st, deadline, threads_tag="cache"):
    from gi.repository import Gio
    try:
        bus = gio_connect()
        app = find_app(bus)
        if not app:
            st.add(service_lost=1)
            return
    except Exception:
        st.add(service_lost=1)
        return
    while time.time() < deadline:
        try:
            r = bus.call_sync(app, "/org/a11y/atspi/cache", "org.a11y.atspi.Cache",
                              "GetItems", None, None, Gio.DBusCallFlags.NONE, 3000, None)
        except Exception as e:
            k = classify(e)
            st.add(errors=1, **({k: 1} if k != "errors" else {}))
            if k == "service_lost":
                return
            continue
        st.add(calls=1)
        try:
            items = r.unpack()[0]
        except Exception:
            st.add(errors=1)
            continue
        nnull = 0
        nrefs = 0
        for idx, it in enumerate(items):
            try:
                own = it[0][1]
                parent = it[2][1]
            except Exception:
                continue
            nrefs += 1
            # root 的 parent 天生 null（正常），其余出现 null 就是防御回退命中
            if idx > 0 and (own == NULL_PATH or parent == NULL_PATH):
                nnull += 1
        st.add(refs=nrefs, null_refs=nnull)


def thread_pyatspi(st, deadline, depth):
    try:
        import pyatspi
    except Exception as e:
        print("PYATSPI_UNAVAILABLE %r" % (e,), file=sys.stderr)
        return
    while time.time() < deadline:
        t_round = time.time()
        try:
            desk = pyatspi.Registry.getDesktop(0)
            app = None
            for a in desk:
                try:
                    if "SourceTree" in str(a.name):
                        app = a
                        break
                except Exception:
                    continue
            if app is None:
                st.add(errors=1)
                time.sleep(0.2)
                continue
            stack = [(app, 0)]
            visited = 0
            while stack and time.time() < deadline:
                node, d = stack.pop()
                try:
                    node.getRoleName()
                    _ = node.name
                    node.getState().getStates()
                    st.add(calls=3)
                except Exception as e:
                    k = classify(e)
                    st.add(errors=1, **({k: 1} if k != "errors" else {}))
                    if k == "service_lost":
                        return
                    continue
                visited += 1
                if d < depth:
                    try:
                        n = node.getChildCount()
                        st.add(calls=1)
                    except Exception as e:
                        k = classify(e)
                        st.add(errors=1, **({k: 1} if k != "errors" else {}))
                        if k == "service_lost":
                            return
                        continue
                    for i in range(min(n, 16)):
                        try:
                            stack.append((node.getChildAtIndex(i), d + 1))
                            st.add(calls=1)
                        except Exception as e:
                            k = classify(e)
                            st.add(errors=1, **({k: 1} if k != "errors" else {}))
                            if k == "service_lost":
                                return
                if time.time() - t_round > 30:
                    break
        except Exception as e:
            k = classify(e)
            st.add(errors=1, **({k: 1} if k != "errors" else {}))
            if k == "service_lost":
                return
            time.sleep(0.2)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--secs", type=int, default=600)
    ap.add_argument("--out", required=True)
    ap.add_argument("--depth", type=int, default=12)
    ap.add_argument("--no-pyatspi", action="store_true")
    a = ap.parse_args()
    st = Stats()
    t0 = time.time()
    deadline = t0 + a.secs
    ths = [threading.Thread(target=thread_cache, args=(st, deadline), daemon=True)]
    if not a.no_pyatspi:
        ths.append(threading.Thread(target=thread_pyatspi, args=(st, deadline, a.depth), daemon=True))
    for t in ths:
        t.start()
    for t in ths:
        t.join(timeout=a.secs + 60)
    # 等落盘：保证被 deadline 杀掉前也能写出统计（v1 在这一步丢过数）
    s = st.snap()
    elapsed = time.time() - t0
    os.makedirs(a.out, exist_ok=True)
    with open(os.path.join(a.out, "client-stats.txt"), "w", encoding="utf-8") as fh:
        fh.write("CALLS=%d\nREFS=%d\nNULL_CHILD_REFS=%d\nERRORS=%d\nUNKNOWN_METHOD=%d\nSERVICE_LOST=%d\nELAPSED=%.1f\n"
                 % (s["calls"], s["refs"], s["null_refs"], s["errors"],
                    s["unknown_method"], s["service_lost"], elapsed))
    print("CALLS=%d REFS=%d NULL_CHILD_REFS=%d ERRORS=%d UNKNOWN_METHOD=%d SERVICE_LOST=%d ELAPSED=%.1f"
          % (s["calls"], s["refs"], s["null_refs"], s["errors"],
             s["unknown_method"], s["service_lost"], elapsed))
    return 0


if __name__ == "__main__":
    sys.exit(main())
