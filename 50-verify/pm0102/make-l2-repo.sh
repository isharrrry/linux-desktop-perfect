#!/usr/bin/env bash
# make-l2-repo.sh — 构造 L2 负载夹具（长 diff 连续滚动，验证 present 快路径的掩码与连续重绘）
#
# 用法：
#   bash make-l2-repo.sh                  # 默认建/重置到 /home/links-dev/stgit-l2
#   bash make-l2-repo.sh /path/to/repo    # 指定目录（会被 rm -rf 重建！）
#
# 产物（固定状态，可反复重建得到同一份 diff）：
#   src.txt    400 行，第 1 commit 的基线；其中 250 行被改（未暂存）⇒ diff ~500 行
#   staged.txt 120 行新增，已 git add       ⇒ diff --cached ~120 行
#   note.txt   未被 Git 跟踪的新文件（制造 ?? 行，可选）
# 设计与纪律：只在指定目录内重建，不碰 /tmp/stgit（团队共用测试仓）。
set -euo pipefail
REPO="${1:-/home/links-dev/stgit-l2}"
case "$REPO" in
  /tmp/stgit|/tmp/stgit*) echo "拒绝操作团队测试仓: $REPO" >&2; exit 2 ;;
esac
rm -rf "$REPO"
mkdir -p "$REPO"
cd "$REPO"
git init -q -b main
git config user.email "l2@local"
git config user.name "L2 Fixture"

python3 - "$REPO" <<'PY'
import sys, pathlib
root = pathlib.Path(sys.argv[1])
# 基线：400 行
base = []
for i in range(1, 401):
    base.append("line %03d: value=%d baseline-payload" % (i, i))
(root / "src.txt").write_text("\n".join(base) + "\n", encoding="utf-8")
PY

git add src.txt
GIT_AUTHOR_DATE="2026-11-18T00:00:00+08:00" \
GIT_COMMITTER_DATE="2026-11-18T00:00:00+08:00" \
  git commit -qm "L2 baseline: 400 lines"

python3 - "$REPO" <<'PY'
import sys, pathlib
root = pathlib.Path(sys.argv[1])
lines = (root / "src.txt").read_text(encoding="utf-8").splitlines()
out = []
for i, line in enumerate(lines, 1):
    # 前 250 行改成 CHANGED（连续大片改动，滚动时持续重绘）
    if i <= 250:
        out.append("line %03d: value=%d CHANGED-payload-%s" % (i, i, "x" * (i % 7)))
    else:
        out.append(line)
(root / "src.txt").write_text("\n".join(out) + "\n", encoding="utf-8")
# 已暂存的新文件：120 行
st = ["staged %03d: added-line-content" % i for i in range(1, 121)]
(root / "staged.txt").write_text("\n".join(st) + "\n", encoding="utf-8")
# 未跟踪文件
(root / "note.txt").write_text("untracked note for ?? row\n", encoding="utf-8")
PY

git add staged.txt
echo "== 夹具就绪: $REPO"
echo "== git log:"; git log --oneline
echo "== git status --short | head:"; git status --short | head -5
echo "== 未暂存 diff 行数: $(git diff | wc -l)  已暂存 diff 行数: $(git diff --cached | wc -l)"
echo "== diff --stat:"; git diff --stat; git diff --cached --stat
