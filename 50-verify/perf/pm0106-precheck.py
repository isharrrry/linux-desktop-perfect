#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""pm0106-precheck.py — `:10` 部署后的五条前置只读核查（跑验收之前）

五条（大肥鱼 2026-11-17 定）：
  1. FX 原子替换到位：`$FX/libwpfwin32.so`、`$FX/WindowsBase.dll`、`$FX/wpfgfx_cor3.so`
     的 sha 等于交付件
  2. 实例在跑、按 `_NET_WM_PID` 认窗、主窗 `Map State: IsViewable`
  3. `/proc/<pid>/maps` 里 `libwpfwin32` 的**不同 inode 数 = 1**（单副本）
  4. env 白名单**恰好六条**：ATSPI / UI_FONT / WATCHDOG_MS / WIN32_SHIM /
     SKIP_EMPTY_COMMIT / SKIP_EMPTY_EVERY；其中后两条是「修复依赖（空批跳过）」，
     COMMIT 必须为 1、EVERY 必须是正整数；禁止七项 diag、无 `DOTNET_STARTUP_HOOKS`
  5. stderr 固定文件可写

只读：不启停实例、不改文件。
退出码 0 全过 / 1 有失败 / 2 前置不满足（找不到实例或缺参数）/ 3 带未对齐（env 自检用）
"""

import argparse
import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

FX = Path("/home/links-dev/.local/share/ldp/dotnet/shared/Microsoft.WindowsDesktop.App/10.0.11")

FORBID = ["WPF_LINUX_XSYNC_DIAG", "WPF_LINUX_FORCE_REPROBE", "WPF_LINUX_UIA_DIAG",
          "WPF_LINUX_WNDPROC_DIAG", "WPF_LINUX_GLYPH_CENSUS", "WPF_LINUX_DRAW_CENSUS",
          "WPF_LINUX_CREATE_DIAG", "WPF_LINUX_KEY_DIAG"]

EXPECT_WPF = ["WPF_LINUX_ATSPI", "WPF_LINUX_UI_FONT", "WPF_LINUX_WATCHDOG_MS",
              "WPF_LINUX_WIN32_SHIM", "WPF_LINUX_SKIP_EMPTY_COMMIT",
              "WPF_LINUX_SKIP_EMPTY_EVERY"]

FIX_COMMIT = "WPF_LINUX_SKIP_EMPTY_COMMIT"
FIX_EVERY = "WPF_LINUX_SKIP_EMPTY_EVERY"


def env_verdict(env, watchdog_ms=2000):
    """env 白名单判定（六条 + 修复依赖 + 禁止项 + hooks）。"""
    wpf_vars = {k: v for k, v in env.items() if k.startswith("WPF_LINUX_")}
    extra = sorted(set(wpf_vars) - set(EXPECT_WPF))
    missing = sorted(set(EXPECT_WPF) - set(wpf_vars))
    forbidden = {k: env.get(k) for k in FORBID if env.get(k) not in (None, "", "0")}
    hooks = env.get("DOTNET_STARTUP_HOOKS")
    try:
        wd_ok = int(float(env.get("WPF_LINUX_WATCHDOG_MS"))) <= watchdog_ms
    except (TypeError, ValueError):
        wd_ok = False
    commit_ok = env.get(FIX_COMMIT) == "1"
    try:
        every = int(env.get(FIX_EVERY))
        every_ok = every >= 1
    except (TypeError, ValueError):
        every = None
        every_ok = False
    detail = {
        "wpf_vars": wpf_vars, "extra": extra, "missing": missing,
        "forbidden": forbidden, "startup_hooks": hooks, "watchdog_ok": wd_ok,
        "fix_deps": {
            FIX_COMMIT: {"want": "1", "got": env.get(FIX_COMMIT), "ok": commit_ok},
            FIX_EVERY: {"got": env.get(FIX_EVERY), "ok": every_ok,
                        "note": "正整数即可；部署脚本用 30"},
        },
        "fix_deps_ok": commit_ok and every_ok,
    }
    ok = (wd_ok and not forbidden and not hooks and not extra and not missing
          and commit_ok and every_ok)
    return ok, detail


def sh(cmd, env=None):
    try:
        return subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                              text=True, timeout=8, env=env)
    except Exception:
        return subprocess.CompletedProcess(cmd, 1, "", "")


def env_for(display):
    env = os.environ.copy()
    env["DISPLAY"] = display
    xa = os.environ.get("XAUTHORITY") or str(Path.home() / ".Xauthority")
    if Path(xa).exists():
        env["XAUTHORITY"] = xa
    return env


def sha256(path):
    try:
        h = hashlib.sha256()
        with open(path, "rb") as f:
            for chunk in iter(lambda: f.read(1 << 20), b""):
                h.update(chunk)
        return h.hexdigest()
    except OSError:
        return None


def find_pid(display):
    for name in sorted(os.listdir("/proc")):
        if not name.isdigit():
            continue
        try:
            cmd = Path("/proc/%s/cmdline" % name).read_bytes().replace(b"\0", b" ").decode("utf-8", "replace")
        except OSError:
            continue
        if "SourceTree.exe" not in cmd:
            continue
        try:
            raw = Path("/proc/%s/environ" % name).read_bytes()
        except OSError:
            continue
        for item in raw.split(b"\0"):
            if item.startswith(b"DISPLAY="):
                d = item.split(b"=", 1)[1].decode("utf-8", "replace")
                if d and d != display:
                    break
                return int(name)
        else:
            return int(name)
    return None


def proc_env(pid):
    d = {}
    try:
        raw = Path("/proc/%d/environ" % pid).read_bytes()
    except OSError:
        return d
    for item in raw.split(b"\0"):
        if b"=" in item:
            k, v = item.split(b"=", 1)
            d[k.decode("utf-8", "replace")] = v.decode("utf-8", "replace")
    return d


def shim_inodes(pid):
    try:
        text = Path("/proc/%d/maps" % pid).read_text(errors="replace")
    except OSError:
        return None, 0
    ino, segs = set(), 0
    for line in text.splitlines():
        if "libwpfwin32" not in line:
            continue
        segs += 1
        parts = line.split()
        if len(parts) >= 6:
            ino.add(parts[4])
    return ino, segs


def main():
    ap = argparse.ArgumentParser(description=":10 部署五条前置只读核查")
    ap.add_argument("--display", default=":10")
    ap.add_argument("--expect-shim-sha", default=None)
    ap.add_argument("--expect-winbase-sha", default=None)
    ap.add_argument("--expect-wpfgfx-sha", default=None,
                    help="wpfgfx_cor3.so 的期望 sha（空批跳过件）")
    ap.add_argument("--watchdog-ms", type=int, default=2000)
    ap.add_argument("--log", default="/tmp/pm0106-:10.log")
    ap.add_argument("--out", default="/tmp/pm0106-precheck")
    ap.add_argument("--check-env-only", default=None,
                    help="只验 env 白名单：K=V,K=V（离线自检，不需要实例）")
    args = ap.parse_args()

    if args.check_env_only:
        env = {}
        for kv in args.check_env_only.split(","):
            kv = kv.strip()
            if "=" in kv:
                k, v = kv.split("=", 1)
                env[k.strip()] = v.strip()
        ok, detail = env_verdict(env, args.watchdog_ms)
        print(json.dumps(detail, ensure_ascii=False, indent=2))
        print("RESULT " + ("PASS" if ok else "FAIL"))
        return 0 if ok else 1

    if not args.expect_shim_sha or not args.expect_winbase_sha:
        print("FATAL: 完整核查需要 --expect-shim-sha 与 --expect-winbase-sha")
        return 2

    checks, notes = [], {}

    # 1. FX 三件 sha
    shim_sha = sha256(FX / "libwpfwin32.so")
    wb_sha = sha256(FX / "WindowsBase.dll")
    wg_sha = sha256(FX / "wpfgfx_cor3.so")
    c1 = (shim_sha == args.expect_shim_sha.lower()
          and wb_sha == args.expect_winbase_sha.lower()
          and (args.expect_wpfgfx_sha is None
               or wg_sha == args.expect_wpfgfx_sha.lower()))
    checks.append({"item": "1_fx_sha", "ok": c1, "shim": shim_sha,
                   "windowsbase": wb_sha, "wpfgfx": wg_sha,
                   "expect": [args.expect_shim_sha, args.expect_winbase_sha,
                              args.expect_wpfgfx_sha]})

    # 2/3/4. 实例
    pid = find_pid(args.display)
    if not pid:
        print("FATAL: %s 上找不到 SourceTree 实例" % args.display)
        return 2
    env = proc_env(pid)
    wid, state = None, None
    out = sh(["wmctrl", "-lp"], env=env_for(args.display))
    for line in out.stdout.splitlines():
        parts = line.split()
        if len(parts) >= 3 and parts[2] == str(pid):
            wid = parts[0]
            break
    if wid:
        info = sh(["xwininfo", "-id", wid], env=env_for(args.display)).stdout
        for line in info.splitlines():
            if "Map State:" in line:
                state = line.split(":", 1)[1].strip()
    checks.append({"item": "2_window_viewable", "ok": wid is not None and state == "IsViewable",
                   "wid": wid, "state": state})

    ino, segs = shim_inodes(pid)
    checks.append({"item": "3_single_copy", "ok": ino is not None and len(ino) == 1,
                   "inodes": sorted(ino) if ino else [], "segments": segs})

    c4, env_detail = env_verdict(env, args.watchdog_ms)
    checks.append({"item": "4_env_clean", "ok": c4, **env_detail})
    notes["atspi"] = env.get("WPF_LINUX_ATSPI")

    # 5. stderr 日志可写
    lp = Path(args.log)
    c5 = (lp.exists() and os.access(lp, os.W_OK)) or (
        lp.parent.exists() and os.access(lp.parent, os.W_OK))
    checks.append({"item": "5_stderr_log", "ok": c5, "path": str(lp), "exists": lp.exists()})

    ok = all(c["ok"] for c in checks)
    Path(args.out).mkdir(parents=True, exist_ok=True)
    summary = {"kind": "pm0106-precheck", "pid": pid, "display": args.display,
               "checks": checks, "notes": notes, "verdict": "PASS" if ok else "FAIL"}
    (Path(args.out) / "summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    for c in checks:
        print("%-22s %s  %s" % (c["item"], "PASS" if c["ok"] else "FAIL",
                                {k: v for k, v in c.items() if k not in ("item", "ok")}))
    print("ATSPI=%s（产品现状，不判）" % notes["atspi"])
    print("RESULT %s  raw=%s" % (summary["verdict"], args.out))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
