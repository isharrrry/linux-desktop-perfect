#!/usr/bin/env python3
# PM-0271 空 path 竞态：压测客户端 v3（质量，2026-11-22；预登记形状 pyatspi-fulltree-v2；v1/v2 留档）
#
# ── 为什么出 v3（运维 15:4x stop 报障，判据能看懂、但客户端打不起来）──
# v2 的 find_app 调 call_sync 少传了 Gio.DBusCallFlags.NONE：
#   call_sync(..., None, None, 5000, None)  ⇒ 5000 落进 flags 槽
#   ⇒ TypeError: Expected a Gio.DBusCallFlags, but got int
#   ⇒ 被 except 吞成 SERVICE_LOST=1 ⇒ cache 线程直接 return
#   ⇒ CALLS=0 / REFS=0 / NULL_CHILD_REFS=0 / SERVICE_LOST=1
# 后果比没压测更糟：旧件会「假红」（service_lost>0），新件必判 NEW_STILL_ABORTS/1。
#
# ── v3 四处改动（判定串、红绿定义、阈值一字不动）──
# ① call_sync 参数重核并修 find_app。全件只有 2 处 call_sync、1 处 new_for_address_sync：
#    Gio.DBusConnection.call_sync(bus_name, object_path, interface_name, method_name,
#                                 parameters, reply_type, flags, timeout_msec, cancellable)  ← 9 个位置参数
#      AUDIT① find_app ListNames：parameters=None reply_type=None flags=Gio.DBusCallFlags.NONE
#                                 timeout=5000 cancellable=None                （v2 缺 flags，v3 补）
#      AUDIT② GetItems        ：parameters=None reply_type=None flags=Gio.DBusCallFlags.NONE
#                                 timeout=3000 cancellable=None                （v2 已对，未动）
#      AUDIT③ new_for_address_sync(address, flags, cancellable, observer)       （v2 已对，未动）
# ② 新增 CLIENT_EXC：任何 Python 异常都进这里，绝不再进 SERVICE_LOST。
#    SERVICE_LOST 只认 GLib.Error 且错误名 ∈ ServiceUnknown/NameHasNoOwner/NoReply/not provided。
#    另出两个分项只做取证：CLIENT_EXC_LOCAL（本地代码/签名错，v2 的 TypeError 属这类）、
#    CLIENT_EXC_REMOTE（pyatspi 侧非 GLib 异常）。判据只看 CLIENT_EXC 总数。
#    节点在 1 Hz 树变中被销毁的「陈旧引用」异常单列 STALE_NODE，只记 FACT。
# ③ 线程顶层兜住：任一驱动线程整个死掉 ⇒ THREADS_DIED+1 且 CLIENT_EXC+1。
#    v2 的失败形态正是「线程无声 return」，外面只看得到 CALLS=0。
# ④ 掉线不再直接 return：被测件崩了以后窗脚本会把它拉起来，客户端等它回来接着打。
#    不重连的话，红窗一崩调用量就被截断（<20 万）⇒ 公平门与最低量门把红证据判成 UNASSERTABLE。
#    这一条只增负载、不放松任何门槛。SERVICE_LOST 按「掉线事件」计（一次掉线 1，接回来才允许再计）。
#
# ── v4（为什么还要再出一版）──
# v3 在 5 s 门槛上被自己拦住一次：`CLIENT_EXC=1`、`CALLS=9271`，样本是
#   AttributeError: 'NoneType' object has no attribute 'getRoleName'
# 根因：树变时 `getChildAtIndex(i)` 会返回 None（节点在两次 IPC 之间被摘掉），
# v3 把 None 压栈、随后对 None 调 getRoleName() ⇒ 被记成客户端缺陷。
# 这是树变的正常伴随现象，不是被测件的缺陷、也不是客户端的缺陷。
#
# v4 改动（判定串/门槛/红绿定义一字不动）：
#   ① `None` 子节点（以及 getState() 返回 None）跳过并计 `STALE_NODE`，**不进 CLIENT_EXC**；
#      遍历体抽成 `walk_tree()`，四类 None 兜口（desk / app 候选 / child / pop 出来的节点）。
#   ② `STALE_NODE` **只记 FACT、不算红**：树变时节点被摘掉本来就会返回 None，拿它判红就是假红。
#      旧件、新件各自计数，由判据 v4 单列并只在「差得离谱」时出一行 FACT。
#   ③ 其它异常照旧进 CLIENT_EXC（v3 的语义不变，门槛不变）。
#
# 计数口径（写进契约，判据按字面实现）：
#   TRAVERSE_CALLS = Cache.GetItems 次数 + 每节点 3 次（role/name/states）+ 子节点枚举次数
#   NULL_CHILD_REFS = Cache.GetItems 返回项里「非 root 项」的 own path 或 parent 为
#                     /org/a11y/atspi/null 的次数（root 的 parent 天生 null，不算）
#   SERVICE_LOST = 掉线事件数    CLIENT_EXC = 客户端自身异常总数（>0 ⇒ 判 UNASSERTABLE）
#
# 用法：pm0271-race-stress-client-v3.py --secs 600 --out <dir> [--depth 12] [--no-pyatspi]
#       pm0271-race-stress-client-v3.py --selftest
# 产出 <dir>/client-stats.txt
import argparse
import os
import sys
import threading
import time

NULL_PATH = "/org/a11y/atspi/null"
ADDR = os.environ.get("AT_SPI_BUS_ADDRESS") or "unix:path=/run/user/1000/at-spi/bus"

# D-Bus 侧「服务没了」的错误名：只有这些算被测件的问题
SERVICE_ERR_NAMES = ("ServiceUnknown", "NameHasNoOwner", "NoReply", "not provided")
UNKNOWN_ERR_NAMES = ("UnknownMethod", "UnknownObject")
# 节点在树变中被销毁的陈旧引用：树变的正常伴随现象，只记 FACT，不进 CLIENT_EXC
STALE_ERR_NAMES = ("defunct", "invalidated", "Object does not exist", "No such object")
# 本地代码/签名错：只可能是客户端自己的缺陷（v2 的 TypeError 就在这里）
CLIENT_EXC_TYPES = (TypeError, AttributeError, NameError, ImportError, KeyError, IndexError)


class Stats(object):
    def __init__(self):
        self.lock = threading.Lock()
        self.calls = 0
        self.refs = 0
        self.null_refs = 0
        self.errors = 0
        self.unknown_method = 0
        self.service_lost = 0
        self.stale_node = 0
        self.client_exc = 0
        self.client_exc_local = 0
        self.client_exc_remote = 0
        self.reconnects = 0
        self.threads_died = 0
        self.exc_samples = []

    def add(self, **kw):
        with self.lock:
            for k, v in kw.items():
                if k == "sample":
                    if len(self.exc_samples) < 3:
                        self.exc_samples.append(" ".join(str(v).split())[:200])
                    continue
                setattr(self, k, getattr(self, k) + v)

    def snap(self):
        with self.lock:
            return dict(calls=self.calls, refs=self.refs, null_refs=self.null_refs,
                        errors=self.errors, unknown_method=self.unknown_method,
                        service_lost=self.service_lost, stale_node=self.stale_node,
                        client_exc=self.client_exc, client_exc_local=self.client_exc_local,
                        client_exc_remote=self.client_exc_remote, reconnects=self.reconnects,
                        threads_died=self.threads_died,
                        exc_samples=list(self.exc_samples))


class Lost(object):
    """掉线按「事件」计：一次掉线只加 1，接回来之后才允许再计。"""

    def __init__(self):
        self.f = False

    def hit(self, st):
        if not self.f:
            self.f = True
            st.add(service_lost=1)

    def ok(self):
        self.f = False


def _is_glib_error(e):
    try:
        from gi.repository import GLib
        return isinstance(e, GLib.Error)
    except Exception:
        return False


def classify(e):
    """把异常分成 5 类。铁律：非 GLib 异常绝不可能返回 service_lost。"""
    if isinstance(e, CLIENT_EXC_TYPES):
        return "client_exc_local"
    if not _is_glib_error(e):
        s = str(e)
        if any(t in s for t in STALE_ERR_NAMES):
            return "stale_node"
        return "client_exc_remote"
    s = str(e)
    if any(t in s for t in SERVICE_ERR_NAMES):
        return "service_lost"
    if any(t in s for t in UNKNOWN_ERR_NAMES):
        return "unknown_method"
    return "dbus_other"


def note_exc(st, e, lost=None):
    """记一条异常，返回分类。service_lost 走 Lost 事件计数。"""
    k = classify(e)
    st.add(errors=1, sample="%s: %s" % (type(e).__name__, e))
    if k == "service_lost":
        if lost is not None:
            lost.hit(st)
        else:
            st.add(service_lost=1)
    elif k == "unknown_method":
        st.add(unknown_method=1)
    elif k == "stale_node":
        st.add(stale_node=1)
    elif k == "client_exc_local":
        st.add(client_exc=1, client_exc_local=1)
    elif k == "client_exc_remote":
        st.add(client_exc=1, client_exc_remote=1)
    return k


def gio_connect():
    from gi.repository import Gio
    return Gio.DBusConnection.new_for_address_sync(
        ADDR,
        Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT | Gio.DBusConnectionFlags.MESSAGE_BUS_CONNECTION,
        None, None)


def _flags_none():
    from gi.repository import Gio
    return Gio.DBusCallFlags.NONE


def find_app(bus):
    # AUDIT① 9 个位置参数：parameters=None reply_type=None flags=NONE timeout=5000 cancellable=None
    r = bus.call_sync("org.freedesktop.DBus", "/org/freedesktop/DBus",
                      "org.freedesktop.DBus", "ListNames",
                      None, None, _flags_none(), 5000, None)
    for n in r.unpack()[0]:
        if "SourceTree" in n:
            return n
    return None


def count_refs(items):
    """返回 (nrefs, nnull)。非 root 项（idx>0）出现 null path 才算防御回退命中。"""
    nrefs = nnull = 0
    for idx, it in enumerate(items):
        try:
            own = it[0][1]
            parent = it[2][1]
        except Exception:
            continue
        nrefs += 1
        if idx > 0 and (own == NULL_PATH or parent == NULL_PATH):
            nnull += 1
    return nrefs, nnull


def thread_cache(st, deadline):
    from gi.repository import Gio
    bus = None
    app = None
    lost = Lost()
    awaiting = False
    while time.time() < deadline:
        if bus is None:
            try:
                bus = gio_connect()
            except Exception as e:
                note_exc(st, e)
                time.sleep(0.5)
                continue
        if app is None:
            try:
                app = find_app(bus)
            except Exception as e:
                k = note_exc(st, e, lost)
                if k in ("service_lost", "client_exc_local"):
                    try:
                        bus.close_sync(None)
                    except Exception:
                        pass
                    bus = None
                time.sleep(0.3)
                continue
            if not app:
                lost.hit(st)          # 掉线按事件计，轮询期间不重复加
                awaiting = True
                time.sleep(0.5)
                continue
            if awaiting:
                st.add(reconnects=1)  # 被测件被拉起来了，接着打
                awaiting = False
            lost.ok()
        try:
            # AUDIT② 9 个位置参数：parameters=None reply_type=None flags=NONE timeout=3000 cancellable=None
            r = bus.call_sync(app, "/org/a11y/atspi/cache", "org.a11y.atspi.Cache",
                              "GetItems", None, None, _flags_none(), 3000, None)
        except Exception as e:
            k = note_exc(st, e, lost)
            if k == "service_lost":
                app = None
                awaiting = True
            elif k == "client_exc_local":
                try:
                    bus.close_sync(None)
                except Exception:
                    pass
                bus = None
                app = None
            continue
        st.add(calls=1)
        try:
            items = r.unpack()[0]
        except Exception as e:
            note_exc(st, e)
            continue
        nrefs, nnull = count_refs(items)
        st.add(refs=nrefs, null_refs=nnull)


def walk_tree(st, root, depth, deadline, lost):
    """pyatspi 全树遍历（v4 抽出，便于自测）。

    树变中被摘掉的节点会返回 None —— 那是正常伴随现象：计 STALE_NODE（只记 FACT，
    不算红、不进 CLIENT_EXC），不许当成客户端缺陷。其余异常照旧走 note_exc。
    """
    stack = [(root, 0)]
    while stack and time.time() < deadline:
        node, d = stack.pop()
        if node is None:              # 压栈之后、pop 之前被摘掉
            st.add(stale_node=1)
            continue
        try:
            node.getRoleName()
            _ = node.name
            state = node.getState()
            if state is None:         # 状态对象在树变中被摘掉
                st.add(stale_node=1)
                continue
            state.getStates()
            st.add(calls=3)
        except Exception as e:
            note_exc(st, e, lost)
            continue
        if d >= depth:
            continue
        try:
            n = node.getChildCount()
            st.add(calls=1)
        except Exception as e:
            note_exc(st, e, lost)
            continue
        for i in range(min(n, 16)):
            try:
                child = node.getChildAtIndex(i)
                st.add(calls=1)
            except Exception as e:
                note_exc(st, e, lost)
                continue
            if child is None:         # 子节点被摘掉：跳过并计数，不抛异常
                st.add(stale_node=1)
                continue
            stack.append((child, d + 1))


def thread_pyatspi(st, deadline, depth):
    try:
        import pyatspi
    except Exception as e:
        note_exc(st, e)               # ImportError ⇒ CLIENT_EXC>0 ⇒ 判据判 UNASSERTABLE，不再静默
        return
    lost = Lost()
    while time.time() < deadline:
        t_round = time.time()
        try:
            desk = pyatspi.Registry.getDesktop(0)
            if desk is None:          # 桌面在树变瞬间取不到：记 STALE_NODE，不记异常
                st.add(stale_node=1)
                time.sleep(0.2)
                continue
            app = None
            for a in desk:
                if a is None:         # 枚举里混进 None：同上
                    st.add(stale_node=1)
                    continue
                try:
                    if "SourceTree" in str(a.name):
                        app = a
                        break
                except Exception as e:
                    note_exc(st, e, lost)
                    continue
            if app is None:
                lost.hit(st)
                time.sleep(0.2)
                continue
            lost.ok()
            # 保留 v3 的「单轮 ≤30 s」上限：一轮超时就重取 desktop 再来（负载形状不变）
            walk_tree(st, app, depth, min(deadline, t_round + 30.0), lost)
        except Exception as e:
            note_exc(st, e, lost)
            time.sleep(0.2)


def _guarded(st, fn, *args):
    """线程顶层兜住：驱动线程整个死掉必须变成 CLIENT_EXC，不许无声 return。"""
    try:
        fn(*args)
    except BaseException as e:  # noqa: BLE001  —— 兜住是为了记账，不是为了吞
        st.add(threads_died=1, errors=1,
               sample="THREAD_DIED %s: %s" % (type(e).__name__, e))
        if isinstance(e, CLIENT_EXC_TYPES) or not isinstance(e, Exception):
            st.add(client_exc=1, client_exc_local=1)
        else:
            st.add(client_exc=1, client_exc_remote=1)


def run(secs, depth, out, use_pyatspi=True):
    st = Stats()
    t0 = time.time()
    deadline = t0 + secs
    ths = [threading.Thread(target=_guarded, args=(st, thread_cache, st, deadline), daemon=True)]
    if use_pyatspi:
        ths.append(threading.Thread(target=_guarded, args=(st, thread_pyatspi, st, deadline, depth),
                                    daemon=True))
    for t in ths:
        t.start()
    for t in ths:
        t.join(timeout=secs + 60)
    s = st.snap()
    elapsed = time.time() - t0
    os.makedirs(out, exist_ok=True)
    path = os.path.join(out, "client-stats.txt")
    with open(path, "w", encoding="utf-8") as fh:
        fh.write("CALLS=%d\nREFS=%d\nNULL_CHILD_REFS=%d\nERRORS=%d\nUNKNOWN_METHOD=%d\n"
                 "SERVICE_LOST=%d\nELAPSED=%.1f\n"
                 % (s["calls"], s["refs"], s["null_refs"], s["errors"],
                    s["unknown_method"], s["service_lost"], elapsed))
        fh.write("CLIENT_EXC=%d\nCLIENT_EXC_LOCAL=%d\nCLIENT_EXC_REMOTE=%d\n"
                 "STALE_NODE=%d\nRECONNECTS=%d\nTHREADS_STARTED=%d\nTHREADS_DIED=%d\n"
                 % (s["client_exc"], s["client_exc_local"], s["client_exc_remote"],
                    s["stale_node"], s["reconnects"], len(ths), s["threads_died"]))
        fh.write("# 以下只做取证，不进判定\n")
        for i, smp in enumerate(s["exc_samples"], 1):
            fh.write("EXC_SAMPLE_%d=%s\n" % (i, smp))
    print("CALLS=%d REFS=%d NULL_CHILD_REFS=%d ERRORS=%d UNKNOWN_METHOD=%d SERVICE_LOST=%d "
          "CLIENT_EXC=%d STALE_NODE=%d RECONNECTS=%d THREADS_DIED=%d ELAPSED=%.1f"
          % (s["calls"], s["refs"], s["null_refs"], s["errors"], s["unknown_method"],
             s["service_lost"], s["client_exc"], s["stale_node"], s["reconnects"],
             s["threads_died"], elapsed))
    return 0


# ─────────────────────────── 自测（可在无 gi 的机器上跑） ───────────────────────────
def _fake_reply(names):
    class R(object):
        def unpack(self):
            return (names,)
    return R()


class _FakeBus(object):
    def __init__(self, names):
        self.names = names
        self.calls = []

    def call_sync(self, *a):
        self.calls.append(a)
        return _fake_reply(self.names)


class _FakeState(object):
    def getStates(self):
        return 0


class _FakeNode(object):
    """假的 pyatspi 节点：state='ok'|'none'|'raise'，children 里可以塞 None 模拟树变摘节点。"""

    def __init__(self, role="push button", label="n", children=(), state="ok"):
        self.role = role
        self._label = label
        self._children = list(children)
        self._state = state

    @property
    def name(self):
        return self._label

    def getRoleName(self):
        return self.role

    def getState(self):
        if self._state == "none":
            return None
        if self._state == "raise":
            raise AttributeError("'NoneType' object has no attribute 'getState'")
        return _FakeState()

    def getChildCount(self):
        return len(self._children)

    def getChildAtIndex(self, i):
        return self._children[i]


def selftest():
    fails = []
    seen = []

    def check(name, ok, detail=""):
        seen.append(name)
        print("SELFTEST_CASE=%s %s%s" % (name, "OK" if ok else "MISMATCH",
                                         "" if ok else " :: " + detail))
        if not ok:
            fails.append(name)

    # ① find_app 的 9 个位置参数（v2 的 bug 必须被这条抓住）
    global _flags_none
    real_flags = _flags_none
    _flags_none = lambda: 0
    try:
        bus = _FakeBus(["org.freedesktop.DBus", ":1.7", "org.a11y.atspi.SourceTree"])
        got = find_app(bus)
        a = bus.calls[0] if bus.calls else ()
        check("find_app_found", got == "org.a11y.atspi.SourceTree", "got=%r" % (got,))
        check("find_app_argc9", len(a) == 9, "argc=%d" % len(a))
        if len(a) == 9:
            check("find_app_flags_slot", a[6] == 0, "a[6]=%r（flags 槽）" % (a[6],))
            check("find_app_timeout_slot", a[7] == 5000, "a[7]=%r（timeout 槽）" % (a[7],))
            check("find_app_cancellable_slot", a[8] is None, "a[8]=%r" % (a[8],))
        bus2 = _FakeBus(["org.freedesktop.DBus"])
        check("find_app_absent", find_app(bus2) is None, "应返回 None")
    finally:
        _flags_none = real_flags

    # ② 异常分类：任何 Python 异常都不许变成 service_lost
    real_is = globals()["_is_glib_error"]

    class _G(object):
        def __init__(self, msg):
            self.msg = msg

        def __str__(self):
            return self.msg

    globals()["_is_glib_error"] = lambda e: isinstance(e, _G)
    try:
        check("classify_typeerror_local",
              classify(TypeError("Expected a Gio.DBusCallFlags, but got int")) == "client_exc_local")
        check("classify_attribute_local", classify(AttributeError("x")) == "client_exc_local")
        check("classify_importerror_local", classify(ImportError("no gi")) == "client_exc_local")
        check("classify_non_glib_never_service",
              classify(RuntimeError("org.freedesktop.DBus.Error.ServiceUnknown")) == "client_exc_remote",
              "非 GLib 异常带 ServiceUnknown 也不许判 service_lost")
        check("classify_glib_service",
              classify(_G("GDBus.Error:org.freedesktop.DBus.Error.ServiceUnknown: x")) == "service_lost")
        check("classify_glib_unknown_method",
              classify(_G("GDBus.Error:org.freedesktop.DBus.Error.UnknownMethod: x")) == "unknown_method")
        check("classify_stale",
              classify(RuntimeError("AT-SPI: node is defunct")) == "stale_node")
        check("classify_dbus_other", classify(_G("GDBus.Error:org.freedesktop.DBus.Error.Failed: x")) == "dbus_other")
    finally:
        globals()["_is_glib_error"] = real_is

    # ③ 掉线按事件计
    st = Stats()
    lost = Lost()
    for _ in range(5):
        lost.hit(st)
    check("lost_episode_once", st.snap()["service_lost"] == 1, "service_lost=%d" % st.snap()["service_lost"])
    lost.ok()
    lost.hit(st)
    lost.hit(st)
    check("lost_second_episode", st.snap()["service_lost"] == 2, "service_lost=%d" % st.snap()["service_lost"])

    # ④ null path 计数（判据的核心取数，必须能区分 root 与真回退）
    items = [
        [(":1.1", "/org/a11y/atspi/accessible/root"), None, (":1.1", NULL_PATH), 0],
        [(":1.1", "/org/a11y/atspi/accessible/5"), None, (":1.1", "/org/a11y/atspi/accessible/root"), 1],
        [(":1.1", NULL_PATH), None, (":1.1", "/org/a11y/atspi/accessible/root"), 2],
        [(":1.1", "/org/a11y/atspi/accessible/7"), None, (":1.1", NULL_PATH), 3],
        ["bad-shape"],
    ]
    nrefs, nnull = count_refs(items)
    check("countrefs_nrefs", nrefs == 4, "nrefs=%d" % nrefs)
    check("countrefs_root_not_counted", nnull == 2, "nnull=%d（应 2：一条 own null + 一条 parent null）" % nnull)

    # ⑤ 线程死掉必须变成 CLIENT_EXC
    st = Stats()

    def _boom(s):
        raise TypeError("Expected a Gio.DBusCallFlags")
    _guarded(st, _boom, st)
    s = st.snap()
    check("thread_died_counted", s["threads_died"] == 1 and s["client_exc"] == 1,
          "threads_died=%d client_exc=%d" % (s["threads_died"], s["client_exc"]))
    check("thread_died_local", s["client_exc_local"] == 1, "local=%d" % s["client_exc_local"])

    # ⑥ v4 的核心：None 子节点计 STALE_NODE，不进 CLIENT_EXC（v3 的假红/假 4 就在这里）
    st = Stats()
    root = _FakeNode(children=[_FakeNode(children=[]), None])
    walk_tree(st, root, 12, time.time() + 30, Lost())
    s = st.snap()
    check("walk_none_child_stale", s["stale_node"] == 1,
          "stale_node=%d（应为 1）" % s["stale_node"])
    check("walk_none_child_not_client_exc", s["client_exc"] == 0 and s["errors"] == 0,
          "client_exc=%d errors=%d（None 不许记成客户端缺陷）" % (s["client_exc"], s["errors"]))
    check("walk_calls_counted", s["calls"] == 10,
          "calls=%d（root 3+1+2 枚举、真子节点 3+1、None 不再调 getChildCount）" % s["calls"])

    st = Stats()
    walk_tree(st, _FakeNode(state="none"), 12, time.time() + 30, Lost())
    s = st.snap()
    check("walk_state_none_stale", s["stale_node"] == 1 and s["client_exc"] == 0,
          "stale_node=%d client_exc=%d" % (s["stale_node"], s["client_exc"]))

    st = Stats()
    walk_tree(st, _FakeNode(state="raise"), 12, time.time() + 30, Lost())
    s = st.snap()
    check("walk_attr_error_still_client_exc", s["client_exc_local"] == 1 and s["stale_node"] == 0,
          "client_exc_local=%d stale_node=%d（真客户端缺陷仍须进 CLIENT_EXC）"
          % (s["client_exc_local"], s["stale_node"]))

    st = Stats()
    walk_tree(st, _FakeNode(children=[_FakeNode()]), 0, time.time() + 30, Lost())
    s = st.snap()
    check("walk_depth_respected", s["calls"] == 3 and s["stale_node"] == 0,
          "calls=%d（depth=0 不展开子节点）" % s["calls"])

    print("SELFTEST_CASES=%d FAILURES=%d" % (len(seen), len(fails)))
    print("SELFTEST=%s" % ("PASS" if not fails else "FAIL " + ",".join(fails)))
    return 0 if not fails else 1


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--secs", type=int, default=600)
    ap.add_argument("--out")
    ap.add_argument("--depth", type=int, default=12)
    ap.add_argument("--no-pyatspi", action="store_true")
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()
    if a.selftest:
        return selftest()
    if not a.out:
        print("USAGE=--secs <n> --out <dir> [--depth 12] [--no-pyatspi] | --selftest")
        return 2
    return run(a.secs, a.depth, a.out, use_pyatspi=not a.no_pyatspi)


if __name__ == "__main__":
    sys.exit(main())
