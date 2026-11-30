#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""pm0106-accept.py v2 的离线判定器单测：不碰 X、不启停进程。

跑法：python3 /tmp/pm0106-parser-test.py
退出码：0 全过 / 1 有失败。
"""

import importlib.util
import json
import os
import sys
import tempfile
from pathlib import Path

P = Path("/home/links-dev/netTest/GitProj/linux-desktop-perfect/50-verify/perf/pm0106-accept.py")
spec = importlib.util.spec_from_file_location("acc", P)
acc = importlib.util.module_from_spec(spec)
spec.loader.exec_module(acc)

rows = []


def chk(name, cond, detail=""):
    rows.append((name, bool(cond)))
    print(("PASS " if cond else "FAIL ") + name + ((" | " + str(detail)) if detail else ""))


# 1) 正常一次真实探测：entry → exit dt=12
r = acc.parse_diag_text(
    "[XSYNC] entry tid=1 t0=100\n"
    "[XSYNC] exit found=1 xerr=0 prop_n=1 wm_win=0x1 dt=12ms\n")
chk("1_happy_dt", r["calls"] == 1 and r["max_ms"] == 12.0 and r["diag_unmatched"] == 0, r["max_ms"])

# 2a) 缓存命中（NodeJS 实际格式：entry 之后紧跟 cache hit，无 dt）
txt = ("[XSYNC] entry tid=1 t0=1\n"
       "[XSYNC] exit found=1 xerr=0 prop_n=1 wm_win=0x1 dt=8ms\n")
txt += ("[XSYNC] entry tid=1 t0=2\n"
        "[XSYNC] cache hit found=1（不取 XLOCK、不发 X 请求）\n") * 50
r = acc.parse_diag_text(txt)
chk("2a_cache_hit_paired", r["cache_hits"] == 50 and r["real_probes"] == 1
    and r["max_ms"] == 8.0 and r["diag_unmatched"] == 0,
    "hits=%d probes=%d max=%s unmatched=%d" % (r["cache_hits"], r["real_probes"],
                                               r["max_ms"], r["diag_unmatched"]))

# 2b) 健壮性：只有 cache hit、没有 entry 也不能判失配（缓存路径不发 X）
r = acc.parse_diag_text("[XSYNC] cache hit found=1\n")
chk("2b_cache_hit_bare", r["cache_hits"] == 1 and r["diag_unmatched"] == 0,
    "hits=%d unmatched=%d" % (r["cache_hits"], r["diag_unmatched"]))

# 3) 中间诊断行（GetProperty / GetAttrs）不能算成一次调用；出口 dt 为准
txt = ("[XSYNC] entry tid=1 t0=1\n"
       "[XSYNC] GetProperty rc=0 atom=present type=33 fmt=32 n=1 found=1 dt=5ms\n"
       "[XSYNC] GetAttrs st=1 tsync=3ms wm_win=0x1 xerr=0 d_attrs=2 d_sync=3 dt=9ms\n"
       "[XSYNC] exit found=1 xerr=0 prop_n=1 wm_win=0x1 dt=9ms\n")
r = acc.parse_diag_text(txt)
chk("3_mid_lines", r["calls"] == 1 and r["real_probes"] == 1 and r["max_ms"] == 9.0
    and r["xsync_lines"] == 4, "calls=%d max=%s lines=%d" % (r["calls"], r["max_ms"], r["xsync_lines"]))

# 4) 出口没有 dt：回退 d_attrs+d_sync，再回退 tsync
r = acc.parse_diag_text("[XSYNC] entry t0=1\n[XSYNC] exit found=1 d_attrs=2 d_sync=3\n")
chk("4a_fallback_split", r["max_ms"] == 5.0, r["max_ms"])
r = acc.parse_diag_text("[XSYNC] entry t0=1\n[XSYNC] exit found=1 tsync=7ms\n")
chk("4b_fallback_tsync", r["max_ms"] == 7.0, r["max_ms"])

# 5) 有出口没入口 = 失配（重入/截断），必须判不通过
r = acc.parse_diag_text("[XSYNC] exit found=1 dt=3ms\n")
chk("5_orphan", r["orphan_terminal"] == 1 and r["diag_unmatched"] == 1, r["diag_unmatched"])

# 6) 连续两次 entry 没有出口 = 重入失配
r = acc.parse_diag_text("[XSYNC] entry t0=1\n[XSYNC] entry t0=2\n[XSYNC] exit found=1 dt=4ms\n")
chk("6_reentrant", r["reentrant_entry"] == 1 and r["diag_unmatched"] == 1, r["diag_unmatched"])

# 7) 收尾时还有一次调用没回来：报 open_at_end，但不算失配（正常在途）
r = acc.parse_diag_text("[XSYNC] entry t0=1\n")
chk("7_open_at_end", r["open_at_end"] == 1 and r["diag_unmatched"] == 0, r["open_at_end"])

# 8) watchdog：任何一条都算阻塞证据；带 stall 值的取最大值
for text, want_ms in [
    ("[WATCHDOG] main-thread stall 3100ms\n", 3100.0),
    ("[WATCHDOG] main-thread stall=2500ms\n", 2500.0),
    ("[WATCHDOG] blocked 2100 ms\n", 2100.0),
    ("[WATCHDOG] fired without number\n", 0.0),  # 没数字也要判阻塞
]:
    r = acc.parse_diag_text(text)
    ok = r["watchdog_lines"] == 1 and r["watchdog_max_ms"] == want_ms
    chk("8_watchdog %s" % text.strip(), ok,
        "lines=%d max=%s" % (r["watchdog_lines"], r["watchdog_max_ms"]))

# 9) 应用日志 fail-fast 关键字
hits = acc.scan_keywords(
    "Unhandled exception. System.InvalidOperationException\n"
    "A callback was made on a garbage collected delegate of type "
    "'WindowsBase!MS.Win32.NativeMethods+WndProc::Invoke'.\n"
    "The application is terminating\n")
chk("9_failfast_keywords", len(hits) == 3 and "invalidoperationexception" not in hits
    and len(acc.scan_warnings(
        "System.InvalidOperationException: something\n")) == 1,
    json.dumps(hits, ensure_ascii=False))
chk("9b_clean_log", acc.scan_keywords("normal startup banner\n") == {}, "clean")

# 10) 只读启动偏移之后的新内容（append 日志不混旧记录；截断回退全量）
with tempfile.NamedTemporaryFile("wb", delete=False) as f:
    f.write(b"OLD-AAAA\n")
    path = f.name
try:
    size = os.path.getsize(path)
    with open(path, "wb") as f:
        f.write(b"NEW-x\n")
    txt, reset, _ = acc.read_from(path, size)
    chk("10a_offset_new_only", txt == "NEW-x\n" and reset is True, repr(txt))
    with open(path, "ab") as f:
        f.write(b"NEW-y\n")
    txt, reset, _ = acc.read_from(path, os.path.getsize(path) - 6)
    chk("10b_offset_tail", txt == "NEW-y\n" and reset is False, repr(txt))
    chk("10c_missing", acc.read_from("/nonexistent/x.log", 0)[0] is None, "None")
finally:
    os.unlink(path)

# 11) 空句柄被影子表「假装成功」（PM-0111 本轮 abort 的前置条件）
chk("11a_null_hwnd_nil",
    acc.scan_null_hwnd("[SETWNDLONG-SHADOW] hwnd=(nil) GWL_WNDPROC -> 0x7fff79053ee8 (影子表)\n") == 1)
chk("11b_null_hwnd_0x0",
    acc.scan_null_hwnd("[WNDPROC-SET] hwnd=0x0 -> 0x7fff79053ee8\n") == 1)
chk("11c_normal_hwnd",
    acc.scan_null_hwnd("[SETWNDLONG-SHADOW] hwnd=0x400041 GWL_WNDPROC -> 0x7fff\n") == 0)

# 12) 本轮真实 watchdog 行格式（NodeJS commit ff5783f）
r = acc.parse_diag_text("[WATCHDOG] stall=8532ms tid=126710958331712 api=GetMessageW\n")
chk("12_watchdog_real_format", r["watchdog_lines"] == 1 and r["watchdog_max_ms"] == 8532.0,
    "lines=%d max=%s" % (r["watchdog_lines"], r["watchdog_max_ms"]))

# 13) 本轮 abort 关键字：必须是「Operation is not valid…」或 HwndSubclass.SubclassWndProc
hits = acc.scan_keywords(
    "Unhandled exception. System.InvalidOperationException: Operation is not valid "
    "due to the current state of the object.\nThe application is terminating.\n")
chk("13_invalidoperation", hits.get("operation is not valid due to the current state") == 1
    and hits.get("application is terminating") == 1, json.dumps(hits, ensure_ascii=False))

# 16) K-1505 的 RepoProcess 老竞态：不能判红，只告警
_txt = ("System.InvalidOperationException: Cannot process request because the process "
        "(430600) has exited.\n   at SourceTree.Utils.RepoProcess.DetermineSuccess()\n")
chk("16_k1505_warn_only", acc.scan_keywords(_txt) == {}
    and acc.scan_warnings(_txt).get("invalidoperationexception") == 1,
    json.dumps(acc.scan_warnings(_txt), ensure_ascii=False))

# 17) SubclassWndProc 栈帧算 abort 证据
_h = acc.scan_keywords("   at MS.Win32.HwndSubclass.SubclassWndProc(IntPtr hwnd, ...)\n")
chk("17_subclass_stack", _h.get("hwndsubclass.subclasswndproc") == 1, json.dumps(_h))

# 14) 双副本检测（大肥鱼 2026-11-17 定：副本数≠1 ⇒ 读数作废）
one = ("7f00-7f01 r-xp 00000000 08:01 4757241 /home/x/libwpfwin32.so\n"
       "7f01-7f02 r--p 00010000 08:01 4757241 /home/x/libwpfwin32.so\n"
       "7f02-7f03 rw-p 00020000 08:01 4757241 /home/x/libwpfwin32.so\n")
r = acc.parse_maps_text(one)
chk("14a_single_copy", r["copies"] == 1 and r["segments"] == 3, json.dumps(r, ensure_ascii=False))
two = one + ("7f10-7f11 r-xp 00000000 08:01 6436310 /repo/40-build/native-shim/bin/libwpfwin32.so\n")
r = acc.parse_maps_text(two)
chk("14b_double_copy", r["copies"] == 2, json.dumps(r, ensure_ascii=False))
chk("14c_ignore_other_libs",
    acc.parse_maps_text("7f20-7f21 r-xp 00000000 08:01 99 /usr/lib/libc.so\n")["copies"] == 0, "0")

# 15) COR_E_INVALIDOPERATION 两种写法都要能抓到
hits = acc.scan_keywords("[DISPATCH] WM_GETOBJECT 返回 0xffffffff80131535\n")
chk("15a_hresult_ffff", hits.get("0xffffffff80131535") == 1, json.dumps(hits, ensure_ascii=False))
hits = acc.scan_keywords("[DISPATCH] ... 0x80131535 ...\n")
chk("15b_hresult_plain", hits.get("0x80131535") == 1, json.dumps(hits, ensure_ascii=False))

bad = [n for n, ok in rows if not ok]
print("\n%d/%d PASS" % (len(rows) - len(bad), len(rows)))
print("RESULT " + ("PASS" if not bad else "FAIL " + ", ".join(bad)))
sys.exit(0 if not bad else 1)
