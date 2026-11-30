#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""把真实 [XSYNC] 日志喂给 pm0106-accept.py 的判定器，打印结构化读数。

用途：部署前先证明「判定器能读 NodeJS 真实输出」，不是只认合成串。
用法：python3 pm0106-parse-log.py <log> [<log> ...]
退出码：0 全部可解析且无失配/watchdog；1 有失配或 watchdog；2 读不到文件。
"""

import importlib.util
import json
import sys
from pathlib import Path

ACC = Path("/home/links-dev/netTest/GitProj/linux-desktop-perfect/50-verify/perf/pm0106-accept.py")
spec = importlib.util.spec_from_file_location("acc", ACC)
acc = importlib.util.module_from_spec(spec)
spec.loader.exec_module(acc)

bad = 0
for p in sys.argv[1:]:
    path = Path(p)
    if not path.exists():
        print("MISSING %s" % p)
        bad = 2
        continue
    text = path.read_text(encoding="utf-8", errors="replace")
    d = acc.parse_diag_text(text)
    kw = acc.scan_keywords(text)
    out = {
        "log": str(path),
        "calls": d["calls"], "real_probes": d["real_probes"], "cache_hits": d["cache_hits"],
        "durations_ms": d["durations_ms"], "max_ms": round(d["max_ms"], 1),
        "unmatched": d["diag_unmatched"], "orphan_terminal": d["orphan_terminal"],
        "reentrant_entry": d["reentrant_entry"], "open_at_end": d["open_at_end"],
        "watchdog_lines": d["watchdog_lines"], "watchdog_max_ms": d["watchdog_max_ms"],
        "cache_hit_ages_ms": d["cache_hit_ages_ms"],
        "failfast_keywords": kw,
    }
    print(json.dumps(out, ensure_ascii=False))
    if d["diag_unmatched"] or d["watchdog_lines"]:
        bad = 1
print("RESULT " + ("PASS" if bad == 0 else "FAIL"))
sys.exit(bad)
