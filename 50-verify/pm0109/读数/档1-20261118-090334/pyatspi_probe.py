
import sys, json
out = {"import": False, "apps": [], "error": None}
try:
    import pyatspi
    out["import"] = True
except Exception as e:
    out["error"] = "IMPORT_FAIL %s: %s" % (type(e).__name__, e)
    print(json.dumps(out)); sys.exit(0)
try:
    d = pyatspi.Registry.getDesktop(0)
    out["desktop_children"] = d.childCount
    for i in range(d.childCount):
        try:
            app = d.getChildAtIndex(i)
            nm = app.name
            cc = app.childCount
        except Exception as e:
            out["apps"].append({"i": i, "err": "%s: %s" % (type(e).__name__, str(e)[:80])})
            continue
        rec = {"i": i, "name": nm, "childCount": cc}
        if cc and cc > 0:
            kids = []
            for j in range(min(cc, 8)):
                try:
                    c = app.getChildAtIndex(j)
                    kids.append({"role": c.getRoleName(), "name": c.name,
                                 "nActions": getattr(c, "nActions", None)})
                except Exception as e:
                    kids.append({"err": "%s: %s" % (type(e).__name__, str(e)[:60])})
            rec["kids"] = kids
        out["apps"].append(rec)
except Exception as e:
    out["error"] = "SCAN_FAIL %s: %s" % (type(e).__name__, e)
print(json.dumps(out, ensure_ascii=False))
