#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""pm0111-diagfix-verify.py 鈥?楠?`WPF_LINUX_UIA_DIAG` 绾棩蹇楀寲 + 褰卞瓙琛ㄦ嫆 NULL锛堝ぇ鑲ラ奔 2026-11-17锛?
涓夋潯鍒ゆ嵁锛堝繀椤绘湁鍙娴嬭瘉鎹紝涓嶆帴鍙椼€岀悊璁轰笂鏀瑰ソ浜嗐€嶏級锛?  A. **NULL 涓嶈惤鍦?*锛氭棩蹇楅噷 `[SETWNDLONG-SHADOW] ... hwnd=(nil)` 璁℃暟 = 0
  B. **鍛婅杩樺湪**锛歚[SHADOW-NULL]` 琛岃鏁?鈮?1锛堝悓涓€瀹炰緥閲岃嚦灏戣Е鍙戣繃涓€娆★級
  C. **杩涚▼涓嶅穿**锛氳瀵熺獥鍙ｅ唴杩涚▼瀛樻椿锛屼笖鏃犲穿婧冨叧閿瓧锛堝惈 SynchronizationLockException /
     "write lock is being released without being held" / Dispatcher 寮傚父 / terminating / core dumped锛?  D.锛堢洿鎺ヨ瘉鎹紝鏈熸湜鏈夛級`[SHADOW-TABLE] entries=N null_slots=0` 鈥斺€?鏈夊垯瑕佹眰 null_slots=0锛?     娌℃湁鍒?A/B/C 杩囦篃鍙 NEED-EVIDENCE锛屼笉鍒?PASS锛堜笉鑳藉彧鍦ㄤ唬鐮佷笂璇?琛ㄩ噷娌?NULL"锛夈€?
鐢ㄦ硶锛?  # 闄勫姞鍒颁竴涓凡缁忓甫 UIA_DIAG=1 璧风殑瀹炰緥锛堝彧璇伙紝涓嶅惎鍋滐級
  python3 pm0111-diagfix-verify.py --pid 12345 --log /tmp/uia-diag-fixed.log --seconds 30 --out <dir>
  # 鍙В鏋愮幇鎴愭棩蹇楋紙绂荤嚎鑷锛?  python3 pm0111-diagfix-verify.py --parse-only /tmp/uia-diag-fixed.log

閫€鍑虹爜锛? PASS / 1 FAIL / 2 鍓嶇疆涓嶆弧瓒?/ 3 NEED-EVIDENCE銆?"""

import argparse
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

LOG_OFF = 0

RE_NIL_SHADOW_WRITE = re.compile(r"\[SETWNDLONG-SHADOW\][^\n]*?hwnd=(?:\(nil\)|0x0)(?![0-9a-fA-F])")
RE_SHADOW_NULL_WARN = re.compile(r"\[SHADOW-NULL\]")
RE_SHADOW_TABLE = re.compile(r"\[SHADOW-TABLE\][^\n]*?null_slots=(\d+)")

# 鑷村懡锛氬嚭鐜板嵆鍒ゅ穿婧?澶辫触
FATAL_KEYWORDS = [
    "synchronizationlockexception",
    "write lock is being released without being held",
    "read lock is being released without being held",
    "application is terminating",
    "operation is not valid due to the current state",
    "a callback was made on a garbage collected delegate",
    "unhandled exception",
    "core dumped",
    "sigabrt",
    "system.windows.threading.exception",
]
# 鍛婅锛氳褰曚笉鍒ょ孩锛圥M-0111/0113 鐨勭嫭绔嬮摼锛夈€傚ぇ鑲ラ奔 2026-11-17锛?# 鍙湁涓?terminating / Operation is not valid / 杩涚▼姝诲悓鐜版墠绠?FAIL锛堥偅涓夋潯鍦?FATAL 閲岋級銆?WARN_KEYWORDS = ["0x80131535", "0xffffffff80131535"]


def sh(cmd, timeout=8, env=None):
    try:
        return subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                              text=True, timeout=timeout, env=env)
    except Exception:
        return subprocess.CompletedProcess(cmd, 1, "", "")


def env_for(display):
    env = os.environ.copy()
    if display:
        env["DISPLAY"] = display
    xa = os.environ.get("XAUTHORITY") or str(Path.home() / ".Xauthority")
    if Path(xa).exists():
        env["XAUTHORITY"] = xa
    return env


def window_state(display, pid, wait_s):
    """鎸?_NET_WM_PID 璁ょ獥锛坸dotool --pid锛夛紝杩斿洖涓荤獥鏄惁 IsViewable銆?
    澶ц偉楸?2026-11-17锛氭病鏈?viewable 绐楃殑閭ｇ粍璁?INVALID锛屼笉缁夸笉绾€佷笉杩涚粨璁恒€?    """
    env = env_for(display)
    t0 = time.time()
    last = {"wid": None, "state": None}
    while time.time() - t0 < max(0, wait_s):
        out = sh(["xdotool", "search", "--pid", str(pid)], env=env)
        for tok in out.stdout.split():
            if not tok.isdigit():
                continue
            info = sh(["xwininfo", "-id", tok], env=env).stdout
            state = None
            for line in info.splitlines():
                if "Map State:" in line:
                    state = line.split(":", 1)[1].strip()
            last = {"wid": int(tok), "state": state}
            if state == "IsViewable":
                return last
        time.sleep(0.5)
    return last


def env_of(pid):
    env = {}
    try:
        raw = Path("/proc/%s/environ" % pid).read_bytes()
    except OSError:
        return env
    for item in raw.split(b"\0"):
        if b"=" in item:
            k, v = item.split(b"=", 1)
            env[k.decode("utf-8", "replace")] = v.decode("utf-8", "replace")
    return env


def read_new(path, offset):
    if not path:
        return "", 0
    try:
        size = Path(path).stat().st_size
    except OSError:
        return "", offset
    try:
        with open(path, "rb") as f:
            reset = size < offset
            f.seek(0 if reset else offset)
            data = f.read()
    except OSError:
        return "", offset
    return data.decode("utf-8", "replace"), size


def alive(pid):
    """瀛樻椿 = /proc 瀛樺湪涓斾笉鏄兊灏革紙Z锛夈€傚穿婧冨悗鍙兘鐣欏兊灏革紝蹇呴』鎺掗櫎銆?""
    try:
        st = Path("/proc/%d/stat" % pid).read_text(errors="replace")
    except OSError:
        return False
    try:
        state = st[st.rindex(")") + 2]
    except (ValueError, IndexError):
        return False
    return state != "Z"


def parse(text):
    low = (text or "").lower()
    table = [int(x) for x in RE_SHADOW_TABLE.findall(text or "")]
    return {
        "nil_shadow_writes": len(RE_NIL_SHADOW_WRITE.findall(text or "")),
        "shadow_null_warns": len(RE_SHADOW_NULL_WARN.findall(text or "")),
        "shadow_table_null_slots": (table[-1] if table else None),
        "shadow_table_lines": len(table),
        "fatal_keywords": {kw: low.count(kw) for kw in FATAL_KEYWORDS if low.count(kw)},
        "warn_keywords": {kw: low.count(kw) for kw in WARN_KEYWORDS if low.count(kw)},
    }


def verify_case(label, pid, log, seconds, alive_end=None, off=None,
                display=None, window_wait=0, no_window_check=False):
    """璺戜竴缁勭粍鍚堬細璁ょ獥锛堝繀椤?IsViewable锛夆啋 鏍稿 env 鈫?瑙傚療瀛樻椿 鈫?瑙ｆ瀽鏃ュ織銆?""
    expect = {
        "uia_only": (True, False),
        "uia_wnd": (True, True),
        "no_diag": (False, False),
    }.get(label)
    env = env_of(pid)
    uia = env.get("WPF_LINUX_UIA_DIAG") in ("1", "true", "yes")
    wnd = env.get("WPF_LINUX_WNDPROC_DIAG") in ("1", "true", "yes")
    env_ok = None if expect is None else (uia == expect[0] and wnd == expect[1])
    if off is None:
        try:
            off = Path(log).stat().st_size
        except OSError:
            off = 0
    if alive_end is None:
        alive_end = True
        t0 = time.time()
        while time.time() - t0 < seconds:
            if not alive(pid):
                alive_end = False
                break
            time.sleep(0.5)
    text, _ = read_new(log, off)
    r = parse(text)
    fails = []
    if env_ok is False:
        fails.append("env_mismatch")
    if not alive_end:
        fails.append("process_died")
    if r["fatal_keywords"]:
        fails.append("fatal_keywords")
    if uia or wnd:  # 甯?diag 鐨勭粍鍚堣楠?NULL 鎷掓敹
        if r["nil_shadow_writes"] != 0:
            fails.append("null_landed")
        if r["shadow_table_null_slots"] not in (None, 0):
            fails.append("table_has_null_slot")
    need = (uia or wnd) and r["shadow_table_null_slots"] is None
    win = {"wid": None, "state": None, "checked": not no_window_check}
    if not no_window_check:
        win = window_state(display, pid, window_wait)
        win["checked"] = True
    viewable = (not win["checked"]) or win["state"] == "IsViewable"
    if fails:
        verdict = "FAIL"
    elif not viewable:
        verdict = "INVALID"
    elif need:
        verdict = "NEED-EVIDENCE"
    else:
        verdict = "PASS"
    return {"label": label, "pid": pid, "log": log, "env": {"uia": uia, "wnd": wnd},
            "env_ok": env_ok, "alive_at_end": alive_end, "readings": r,
            "window": win, "viewable": viewable,
            "shadow_null_warning_observed": r["shadow_null_warns"] >= 1,
            "warn_keywords": r["warn_keywords"],
            "fails": fails, "verdict": verdict}


def main():
    ap = argparse.ArgumentParser(description="PM-0111 diag 淇楠屾敹锛堢函鏃ュ織 + NULL 鎷掓敹 + 涓嶅穿锛?)
    ap.add_argument("--pid", default="auto")
    ap.add_argument("--log", required=False)
    ap.add_argument("--seconds", type=float, default=30.0)
    ap.add_argument("--out", default=None)
    ap.add_argument("--parse-only", default=None)
    ap.add_argument("--case", action="append", default=[],
                    help="鐭╅樀妯″紡锛歭abel|pid|log锛坙abel = uia_only / uia_wnd / no_diag锛夛紝鍙噸澶?)
    ap.add_argument("--label", default=None,
                    help="鍗曞疄渚嬫ā寮忕殑缁勫悎鏍囩锛歶ia_only / uia_wnd / no_diag锛堜笉缁欏垯鎸?env 鎺ㄦ柇锛?)
    ap.add_argument("--display", default=None,
                    help="璁ょ獥鐢?display锛堢煩闃靛繀椤荤粰锛屽 :408锛?)
    ap.add_argument("--window-wait", type=float, default=40.0,
                    help="绛変富绐?IsViewable 鐨勭鏁帮紱绛変笉鍒拌 INVALID")
    ap.add_argument("--no-window-check", action="store_true",
                    help="璺宠繃璁ょ獥锛堜粎鐢ㄤ簬鍒ゅ畾鍣ㄨ嚜妫€鐨勫悎鎴愯繘绋嬶級")
    args = ap.parse_args()

    if args.parse_only:
        text = Path(args.parse_only).read_text(encoding="utf-8", errors="replace")
        r = parse(text)
        print(json.dumps(r, ensure_ascii=False))
        base_ok = (r["nil_shadow_writes"] == 0 and not r["fatal_keywords"])
        ok = base_ok and r["shadow_table_null_slots"] == 0
        need = base_ok and r["shadow_table_null_slots"] is None
        verdict = "PASS" if ok else ("NEED-EVIDENCE" if need else "FAIL")
        print("RESULT " + verdict)
        return 0 if ok else (3 if need else 1)

    if args.case:
        cases, offs = [], {}
        for spec in args.case:
            parts = spec.split("|")
            if len(parts) != 3:
                print("FATAL: --case 闇€瑕?label|pid|log: %s" % spec)
                return 2
            label, pid_s, log = parts[0], int(parts[1]), parts[2]
            if not alive(pid_s):
                print("FATAL: %s 鐨?pid=%d 涓嶅瓨娲? % (label, pid_s))
                return 2
            cases.append((label, pid_s, log))
            try:
                offs[pid_s] = Path(log).stat().st_size
            except OSError:
                offs[pid_s] = 0
        t0 = time.time()
        alive_map = {pid: True for _, pid, _ in cases}
        while time.time() - t0 < args.seconds:
            for _, pid, _ in cases:
                if alive_map[pid] and not alive(pid):
                    alive_map[pid] = False
            if not any(alive_map.values()):
                break
            time.sleep(0.5)
        results = [verify_case(lb, pid, lg, args.seconds, alive_end=alive_map[pid],
                               off=offs[pid], display=args.display,
                               window_wait=args.window_wait,
                               no_window_check=args.no_window_check)
                   for lb, pid, lg in cases]
        fails = [r for r in results if r["verdict"] == "FAIL"]
        invalid = [r for r in results if r["verdict"] == "INVALID"]
        need = [r for r in results if r["verdict"] == "NEED-EVIDENCE"]
        verdict = ("FAIL" if fails else "INVALID" if invalid
                   else "NEED-EVIDENCE" if need else "PASS")
        from datetime import datetime
        out = Path(args.out) if args.out else Path(
            "/tmp/pm0111-diagfix-matrix-%s" % datetime.now().strftime("%H%M%S"))
        out.mkdir(parents=True, exist_ok=True)
        (out / "summary.json").write_text(
            json.dumps({"kind": "pm0111-diagfix-matrix", "cases": results, "verdict": verdict},
                       ensure_ascii=False, indent=2), encoding="utf-8")
        for r in results:
            print("%-9s pid=%s env=uia:%s/wnd:%s win=%s/%s alive=%s verdict=%s fails=%s" % (
                r["label"], r["pid"], r["env"]["uia"], r["env"]["wnd"],
                r["window"]["wid"], r["window"]["state"],
                r["alive_at_end"], r["verdict"], r["fails"]))
        print("RESULT %s  raw=%s" % (verdict, out))
        return 0 if verdict == "PASS" else (
            1 if verdict == "FAIL" else 3 if verdict == "NEED-EVIDENCE" else 4)

    pid = args.pid
    if pid == "auto":
        for name in sorted(Path("/proc").iterdir(), key=lambda p: p.name):
            if not name.name.isdigit():
                continue
            try:
                cmd = (name / "cmdline").read_bytes().replace(b"\0", b" ").decode("utf-8", "replace")
            except OSError:
                continue
            if "SourceTree.exe" in cmd:
                pid = int(name.name)
                break
    if not pid or not alive(int(pid)):
        # 杩涚▼宸茬粡姝讳簡锛氫粛鐒跺幓瑙ｆ瀽鏃ュ織锛岀粰鍑哄穿婧冨師鍥狅紙璐熶緥瀵圭収蹇呴』鏈夌孩鏈夊洜锛?        text = ""
        if args.log:
            try:
                text = Path(args.log).read_text(encoding="utf-8", errors="replace")
            except OSError:
                text = ""
        if text:
            r = parse(text)
            print(json.dumps({"pid": pid, "alive": False, "readings": r},
                             ensure_ascii=False))
            print("RESULT FAIL  (杩涚▼宸蹭笉鍦紝鎸夋棩蹇楀垽)")
            return 1
        print("FATAL: 鎵句笉鍒版椿鐫€鐨勫疄渚?)
        return 2

    env = env_of(int(pid))
    label = args.label
    if not label:
        uia = env.get("WPF_LINUX_UIA_DIAG") in ("1", "true", "yes")
        wnd = env.get("WPF_LINUX_WNDPROC_DIAG") in ("1", "true", "yes")
        label = "uia_only" if (uia and not wnd) else ("uia_wnd" if uia else "no_diag")
    r = verify_case(label, int(pid), args.log or "", args.seconds,
                    display=args.display, window_wait=args.window_wait,
                    no_window_check=args.no_window_check)

    from datetime import datetime
    out = Path(args.out) if args.out else Path(
        "/tmp/pm0111-diagfix-%s" % datetime.now().strftime("%H%M%S"))
    out.mkdir(parents=True, exist_ok=True)
    summary = dict(r)
    summary.update({"kind": "pm0111-diagfix-verify", "seconds": args.seconds})
    (out / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2),
                                      encoding="utf-8")
    print(json.dumps({"label": label, "env": r["env"], "alive": r["alive_at_end"],
                      "window": r["window"], "readings": r["readings"],
                      "warn_keywords": r["warn_keywords"], "fails": r["fails"]},
                     ensure_ascii=False))
    print("RESULT %s  raw=%s" % (r["verdict"], out))
    return 0 if r["verdict"] == "PASS" else (
        1 if r["verdict"] == "FAIL" else 3 if r["verdict"] == "NEED-EVIDENCE" else 4)


if __name__ == "__main__":
    sys.exit(main())
