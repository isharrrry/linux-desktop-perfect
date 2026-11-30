#!/usr/bin/env python3
# mk_enum_readonly.py —— 生成只读枚举器 qa-enum-only.py，并让表脚本可用 QA_ENUM 切换
# 只读枚举器 = 原 a11y_drive.py 在 A 阶段结束后立即写出报告并退出（不跑 B/C/D/E，不注入）
import pathlib
import sys

D = pathlib.Path("/home/links-dev/netTest/GitProj/linux-desktop-perfect/50-verify/pm0109")
src = D / "a11y_drive.py"
dst = D / "qa-enum-only.py"
s = src.read_text(encoding="utf-8")

anchor = '        log("[A] 有 action 的节点：%d" % len(A["action_nodes"]))'
if anchor not in s:
    print("ANCHOR_MISSING")
    sys.exit(1)
inject = anchor + """
        # 【质量只读副本】A 阶段结束即出报告退出：不进入 B/C/D/E，不做任何 DoAction 注入
        Path(a.out).write_text(json.dumps(REPORT, ensure_ascii=False, indent=2), encoding="utf-8")
        log("[A] 只读枚举完成，已退出（未注入）")
        return 0"""
if "【质量只读副本】" not in s:
    s = s.replace(anchor, inject, 1)
dst.write_text(s, encoding="utf-8")
print("WROTE %s" % dst)

# 表脚本支持 QA_ENUM 切换（默认仍用 a11y_drive.py，不改变原行为）
t = D / "qa-stage4-table.sh"
ts = t.read_text(encoding="utf-8")
old = 'python3 "$R/50-verify/pm0109/a11y_drive.py"'
new = 'python3 "$R/50-verify/pm0109/${QA_ENUM:-a11y_drive.py}"'
if old in ts:
    t.write_text(ts.replace(old, new, 1), encoding="utf-8")
    print("PATCHED_TABLE QA_ENUM")
else:
    print("TABLE_ALREADY_OR_ANCHOR_MISSING")
