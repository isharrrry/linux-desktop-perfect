#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""PM-0271 补丁三 上窗前置：锁序静态门（质量，2026-11-22）

两个维度，缺一不算过（大肥鱼 18:0x 定的两道门之一）：
  D1 裸 path：把 `X->path` / `g_nodes[i].path` 这种**字段地址**直接交给 libdbus
     （atspi_append_ref / DBUS_TYPE_OBJECT_PATH 追加）。即使检查过 path[0] 也不行——
     append 之后 libdbus 才读整串，中间被 clear 的 memset 清空照样 abort。这是补丁一没堵住的口子。
  D2 锁内加锁：持有 `g_nodes_lock` 时调用（**含传递调用**）会再取 `g_nodes_lock` 的函数。
     `g_nodes_lock` 是非递归 mutex ⇒ 自锁，AT-SPI 从此不应答。这是补丁二的自死锁。

用法：
  pm0271-lockgate.py <file.c> [<file2.c> ...]    判一个（组）源码
  pm0271-lockgate.py --selftest                  自测：必须能判红
退出：0 无违规（PASS）；1 有违规（FAIL）；2 用法/自测失败
"""
import argparse
import re
import sys

KEYWORDS = {
    "if", "for", "while", "switch", "return", "sizeof", "else", "do", "case",
    "defined", "DBUS_TYPE_OBJECT_PATH", "NULL", "true", "false",
}
LOCK = "g_nodes_lock"
LOCK_TAKE = re.compile(r"pthread_mutex_lock\s*\(\s*&" + LOCK + r"\s*\)")
LOCK_GIVE = re.compile(r"pthread_mutex_unlock\s*\(\s*&" + LOCK + r"\s*\)")
SIG = re.compile(r"^(?:static\s+)?(?:[A-Za-z_][\w\s\*]*?)\b([A-Za-z_]\w*)\s*\([^;]*\)\s*$")
CALL = re.compile(r"\b([A-Za-z_]\w*)\s*\(")
# D1：把字段地址直接交给 libdbus
APPEND = re.compile(r"\batspi_append_ref\s*\(")
BARE_PATH = re.compile(r"(->\s*path\b|\]\s*\.\s*path\b)")
OBJECT_PATH = re.compile(r"DBUS_TYPE_OBJECT_PATH")


def strip_comment(line):
    i = line.find("//")
    if i >= 0:
        line = line[:i]
    return line


def strip_comments(lines):
    """整文件剥注释（含 /* */ 跨行）：注释里的函数名绝不能被当成调用。

    例：register_control 的注释里写了 `wpf_atspi_set_text_value()`，
    不剥块注释就会被误报成「持锁调加锁函数」。
    """
    out, in_block = [], False
    for line in lines:
        buf, i, in_str, quote = [], 0, False, ""
        while i < len(line):
            ch = line[i]
            if in_block:
                j = line.find("*/", i)
                if j < 0:
                    i = len(line)
                else:
                    in_block = False
                    i = j + 2
                    buf.append(" ")
                continue
            if in_str:
                buf.append(ch)
                if ch == "\\" and i + 1 < len(line):
                    buf.append(line[i + 1])
                    i += 2
                    continue
                if ch == quote:
                    in_str = False
                i += 1
                continue
            if ch in "\"'":
                in_str, quote = True, ch
                buf.append(ch)
                i += 1
                continue
            if line.startswith("/*", i):
                in_block = True
                i += 2
                continue
            if line.startswith("//", i):
                break
            buf.append(ch)
            i += 1
        out.append("".join(buf))
    return out


SIG_START = re.compile(r"^(?:static\s+|extern\s+)?(?:[A-Za-z_][\w\s\*]*?)\b([A-Za-z_]\w*)\s*\(")


def parse_functions(lines):
    """返回 [(name, sig_line_no, body_start_no, body_end_no)]（1 基行号）。

    函数定义一律从行首（无缩进）开始；签名可能跨行（如
    `int wpf_atspi_set_value(uint64_t hwnd, int ctl_id,` 折到下一行），
    所以先按括号配平把签名攒完整，再看下一个非空行是不是 `{`。缩进行一律当语句/调用。
    """
    funcs = []
    i, n = 0, len(lines)
    while i < n:
        raw = lines[i]
        if not raw or raw[0] in " \t#{}" or strip_comment(raw).rstrip().endswith(";"):
            i += 1
            continue
        code = strip_comment(raw).rstrip()
        m = SIG_START.match(code)
        if not m:
            i += 1
            continue
        name = m.group(1)
        # 攒签名：括号配平后，sig 应停在 ')'
        sig, k, depth = code, i, code.count("(") - code.count(")")
        while depth > 0 and k + 1 < n:
            k += 1
            t = strip_comment(lines[k]).rstrip()
            sig += " " + t
            depth += t.count("(") - t.count(")")
        if depth != 0 or not sig.rstrip().endswith(")"):
            i += 1
            continue
        j = k + 1
        while j < n and not strip_comment(lines[j]).strip():
            j += 1
        if j >= n or not strip_comment(lines[j]).strip().startswith("{"):
            i += 1
            continue
        d, k2 = 0, j
        while k2 < n:
            d += strip_comment(lines[k2]).count("{") - strip_comment(lines[k2]).count("}")
            if d <= 0:
                break
            k2 += 1
        if k2 >= n:
            break
        funcs.append((name, i + 1, j + 1, k2 + 1))
        i = k2 + 1
    return funcs


def callees(body, known):
    out = []
    for ln, text in body:
        for m in CALL.finditer(strip_comment(text)):
            f = m.group(1)
            if f in known:
                out.append((f, ln))
    return out


def analyze(paths):
    lines, owners = [], []          # owners[i] -> (file, lineno)
    for p in paths:
        with open(p, encoding="utf-8", errors="replace") as fh:
            for k, ln in enumerate(fh.read().splitlines(), 1):
                lines.append(ln)
                owners.append((p, k))
    funcs = parse_functions(strip_comments(lines))
    if not funcs:
        return None
    known = {f[0] for f in funcs}
    info = {}
    clean = strip_comments(lines)
    for name, s, b, e in funcs:
        body = [(owners[i - 1][1], clean[i - 1]) for i in range(b + 1, e)]  # (lineno, text)
        info[name] = {"start": s, "body": body, "calls": callees(body, known),
                      "takes": any(LOCK_TAKE.search(strip_comment(t)) for _, t in body)}
    # 传递闭包：may_take(fn)
    may = {k: v["takes"] for k, v in info.items()}
    changed = True
    while changed:
        changed = False
        for k, v in info.items():
            if may[k]:
                continue
            if any(may.get(c, False) for c, _ in v["calls"] if c != k):
                may[k] = True
                changed = True

    def chain(fn, seen=None):
        """找一个 fn -> ... -> 持锁函数 的最短链，用于证据。"""
        seen = seen or set()
        if fn in seen:
            return None
        seen = seen | {fn}
        for c, ln in info[fn]["calls"]:
            if c == fn:
                continue
            if info[c]["takes"]:
                return [(c, ln, info[c]["start"])]
            sub = chain(c, seen)
            if sub:
                return [(c, ln, info[c]["start"])] + sub
        return None

    d1, d2 = [], []
    for name, v in info.items():
        depth = 0
        blk = 0          # 函数体内花括号深度
        lock_blk = 0     # 取锁时所在层
        for ln, text in v["body"]:
            code = strip_comment(text)
            blk += code.count("{") - code.count("}")
            if LOCK_TAKE.search(code):
                depth += 1
                lock_blk = blk
                if depth > 1:
                    d2.append((name, ln, ["<%s 在本函数内二次加锁>" % name]))
                continue
            if LOCK_GIVE.search(code):
                # 只认「同一层、且不带 return」的 unlock 才是真正释放；
                # `if (!n) { unlock; return 0; }` 这类提前退出不影响后续路径仍持锁。
                if "return" not in code and blk == lock_blk:
                    depth = max(0, depth - 1)
                continue
            if depth >= 1:
                for c, cln in [(c, l) for c, l in v["calls"] if l == ln]:
                    if c == name:
                        continue
                    if info[c]["takes"] or may.get(c, False):
                        d2.append((name, ln, chain(name) or [(c, cln, info[c]["start"])]))
            if APPEND.search(code) or OBJECT_PATH.search(code):
                # 取该行 append 的实参：把函数名后的参数串取出
                seg = code[code.find("(") + 1:]
                if BARE_PATH.search(seg) and "snprintf" not in code:
                    d1.append((name, ln, code.strip()[:110]))
    return dict(info=info, may=may, d1=d1, d2=d2,
                lock_sites=[(n, ln) for n, v in info.items() for ln, t in v["body"]
                            if LOCK_TAKE.search(strip_comment(t))],
                funcs=len(info))


def sites(paths):
    """打印锁序清单：每个持锁函数 + 锁区间内调用的函数（含是否可能加锁）。"""
    r = analyze(paths)
    if r is None:
        print("VERDICT=LOCKGATE_UNASSERTABLE")
        print("EXIT=2")
        return 2
    print("LOCK_SITES=%d" % len(r["lock_sites"]))
    for fn, v in r["info"].items():
        if not v["takes"]:
            continue
        print("SITE %s start=%d" % (fn, v["start"]))
        depth = 0
        for ln, text in v["body"]:
            code = strip_comment(text)
            if LOCK_TAKE.search(code):
                depth += 1
                print("  LOCK  %s:%d depth=%d" % (fn, ln, depth))
                continue
            if LOCK_GIVE.search(code):
                print("  UNLK  %s:%d depth=%d" % (fn, ln, depth))
                depth = max(0, depth - 1)
                continue
            if depth >= 1:
                for c, cln in v["calls"]:
                    if cln == ln and c != fn:
                        print("  CALL  %s:%d %s() may_take_lock=%s"
                              % (fn, ln, c, "YES" if r["may"].get(c) else "no"))
    print("EXIT=0")
    return 0


def report(paths, want_prefix=""):
    r = analyze(paths)
    if r is None:
        print("VERDICT=LOCKGATE_UNASSERTABLE")
        print("REASON=没有解析出任何函数（源码格式不支持）")
        print("EXIT=2")
        return 2
    print("%sFUNCS_PARSED=%d" % (want_prefix, r["funcs"]))
    print("%sLOCK_SITES=%d  LOCK_TAKERS=%s"
          % (want_prefix, len(r["lock_sites"]),
             ",".join(sorted(k for k, v in r["info"].items() if v["takes"])) or "-"))
    print("%sD1_BARE_PATH=%d" % (want_prefix, len(r["d1"])))
    print("%sD2_LOCK_IN_LOCK=%d" % (want_prefix, len(r["d2"])))
    for fn, ln, code in r["d1"][:12]:
        print("%sD1 %s:%d %s" % (want_prefix, fn, ln, code))
    for fn, ln, ch in r["d2"][:12]:
        print("%sD2 %s:%d -> %s" % (want_prefix, fn, ln,
                                    " -> ".join("%s:%d" % (c, l) for c, l, _ in ch)))
    bad = len(r["d1"]) + len(r["d2"])
    print("%sVERDICT=%s" % (want_prefix, "LOCKGATE_PASS" if bad == 0 else "LOCKGATE_FAIL"))
    print("%sEXIT=%d" % (want_prefix, 0 if bad == 0 else 1))
    return 0 if bad == 0 else 1


CLEAN = """
static void atspi_safe_path(const wpf_atspi_node *n, char *out, size_t cap)
{
    pthread_mutex_lock(&g_nodes_lock);
    snprintf(out, cap, "%s", n->path);
    pthread_mutex_unlock(&g_nodes_lock);
}
static void emit_one(const wpf_atspi_node *n)
{
    char buf[128];
    atspi_safe_path(n, buf, sizeof buf);
    atspi_append_ref(&it, g_bus_name, buf);
}
"""

COMPOSED = """
static void atspi_safe_path(const wpf_atspi_node *n, char *out, size_t cap)
{
    pthread_mutex_lock(&g_nodes_lock);
    snprintf(out, cap, "%s", n->path);
    pthread_mutex_unlock(&g_nodes_lock);
}
/* 调用方已持锁：只许走 _locked 版 */
static void atspi_safe_path_locked(const wpf_atspi_node *n, char *out, size_t cap)
{
    snprintf(out, cap, "%s", n->path);
}
static void emit_one(const wpf_atspi_node *n)
{
    char buf[128];
    atspi_safe_path_locked(n, buf, sizeof buf);
    atspi_append_ref(&it, g_bus_name, buf);
}
"""

BARE = """
static void emit_one(const wpf_atspi_node *n)
{
    atspi_append_ref(&it, g_bus_name, n->path);
}
"""

DIRECT_RELOCK = """
static void f(const wpf_atspi_node *n)
{
    pthread_mutex_lock(&g_nodes_lock);
    pthread_mutex_lock(&g_nodes_lock);
    pthread_mutex_unlock(&g_nodes_lock);
    pthread_mutex_unlock(&g_nodes_lock);
}
"""

TRANSITIVE = """
static void atspi_safe_path(const wpf_atspi_node *n, char *out, size_t cap)
{
    pthread_mutex_lock(&g_nodes_lock);
    snprintf(out, cap, "%s", n->path);
    pthread_mutex_unlock(&g_nodes_lock);
}
static void atspi_emit_add_accessible(const wpf_atspi_node *n)
{
    char buf[128];
    atspi_safe_path(n, buf, sizeof buf);
    atspi_append_ref(&it, g_bus_name, buf);
}
static void atspi_note_ifaces(const wpf_atspi_node *n)
{
    atspi_emit_add_accessible(n);
}
static void wpf_atspi_set_text_value(int i, const char *t)
{
    pthread_mutex_lock(&g_nodes_lock);
    g_nodes[i].has_text = 1;
    atspi_note_ifaces(&g_nodes[i]);
    pthread_mutex_unlock(&g_nodes_lock);
}
"""


COMMENTED = """
static void wpf_atspi_set_text_value(int i)
{
    pthread_mutex_lock(&g_nodes_lock);
    pthread_mutex_unlock(&g_nodes_lock);
}
static void g(int i)
{
    pthread_mutex_lock(&g_nodes_lock);
    /* 托管侧随后用 wpf_atspi_set_text_value() 覆盖成真值（编辑框内容等） */
    g_nodes[i].has_text = 1;
    pthread_mutex_unlock(&g_nodes_lock);
}
"""


def selftest(root):
    import os
    os.makedirs(root, exist_ok=True)
    cases = [
        ("clean_no_violation", CLEAN, 0, 0),
        ("locked_variant_clean", COMPOSED, 0, 0),
        ("bare_path_d1", BARE, 1, 0),
        ("direct_relock_d2", DIRECT_RELOCK, 0, 1),
        ("transitive_relock_d2", TRANSITIVE, 0, 1),
        ("comment_not_code", COMMENTED, 0, 0),
    ]
    fails = []
    for name, src, want_d1, want_d2 in cases:
        p = os.path.join(root, name + ".c")
        with open(p, "w", encoding="utf-8") as fh:
            fh.write(src)
        r = analyze([p])
        d1, d2 = len(r["d1"]), len(r["d2"])
        ok = (d1 == want_d1 and d2 == want_d2)
        print("SELFTEST_CASE=%s want=d1:%d/d2:%d got=d1:%d/d2:%d %s"
              % (name, want_d1, want_d2, d1, d2, "OK" if ok else "MISMATCH"))
        if not ok:
            print("   D1=%r D2=%r" % (r["d1"][:3], r["d2"][:3]))
            fails.append(name)
    print("SELFTEST_CASES=%d FAILURES=%d" % (len(cases), len(fails)))
    print("SELFTEST=%s" % ("PASS" if not fails else "FAIL " + ",".join(fails)))
    return 0 if not fails else 1


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("files", nargs="*")
    ap.add_argument("--selftest", action="store_true")
    ap.add_argument("--selftest-dir", default="/tmp/lockgate-selftest")
    ap.add_argument("--prefix", default="")
    ap.add_argument("--sites", action="store_true")
    a = ap.parse_args()
    if a.selftest:
        return selftest(a.selftest_dir)
    if a.sites:
        if not a.files:
            print("USAGE=pm0271-lockgate.py --sites <file.c> ...")
            print("EXIT=2")
            return 2
        return sites(a.files)
    if not a.files:
        print("USAGE=pm0271-lockgate.py <file.c> ... | --selftest")
        print("VERDICT=LOCKGATE_UNASSERTABLE")
        print("EXIT=2")
        return 2
    return report(a.files, a.prefix)


if __name__ == "__main__":
    sys.exit(main())
