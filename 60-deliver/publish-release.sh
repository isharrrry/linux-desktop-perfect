#!/usr/bin/env bash
# Gitee 发行版发布：建 release（若不存在）+ 上传附件（幂等，已存在则跳过）
#
# 用法：
#   GITEE_TOKEN=<私人令牌> bash 60-deliver/publish-release.sh [<owner/repo>]
#
# 前置：tag 已推送（git push origin <tag>）；产物在 60-deliver/dist/（make-deb.sh 生成）。
# 令牌：Gitee「设置 → 私人令牌」，勾选 projects。**本脚本不读、不写、不回显令牌内容**，
#       只从环境变量取一次；不要把令牌写进任何仓内文件或命令行历史。
# 口径：版本号取自 Directory.Build.props 的 <Version>，tag = v<版本>；
#       正文取自 CHANGELOG.md 对应版本段；prerelease=true。
set -euo pipefail

: "${GITEE_TOKEN:?需要 GITEE_TOKEN（Gitee 私人令牌，勾选 projects）}"

ROOT=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)
REPO_SLUG=${1:-the50w/linux-desktop-perfect}
DIST="$ROOT/60-deliver/dist"
VERSION=$(sed -n 's:.*<Version>\(.*\)</Version>.*:\1:p' "$ROOT/Directory.Build.props" | head -1)
TAG="v$VERSION"
API="https://gitee.com/api/v5/repos/$REPO_SLUG"

[ -n "$VERSION" ] || { echo "读不到 Directory.Build.props 的 <Version>" >&2; exit 1; }
[ -d "$DIST" ] || { echo "缺产物目录：$DIST（先跑 bash 60-deliver/make-deb.sh）" >&2; exit 1; }

release=$(curl -sS "$API/releases/tags/$TAG")
id=$(printf '%s' "$release" | node -e '
let s = ""; process.stdin.on("data", d => s += d).on("end", () => {
  try { const j = JSON.parse(s); console.log(j.id || ""); } catch { console.log(""); }
});')

if [ -z "$id" ]; then
  body_file=$(mktemp); trap 'rm -f "$body_file"' EXIT
  awk -v v="## $VERSION" 'index($0, v) == 1 { f = 1; next } f && /^## / { exit } f' "$ROOT/CHANGELOG.md" > "$body_file"
  resp=$(curl -sS -X POST "$API/releases" \
    --data-urlencode "access_token=$GITEE_TOKEN" \
    --data-urlencode "tag_name=$TAG" \
    --data-urlencode "name=$(printf '%s — WindowsDesktop on Linux 替代运行时（preview）' "$TAG")" \
    --data-urlencode "body@$body_file" \
    --data-urlencode "target_commitish=main" \
    --data-urlencode "prerelease=true")
  id=$(printf '%s' "$resp" | node -e '
let s = ""; process.stdin.on("data", d => s += d).on("end", () => {
  try { const j = JSON.parse(s); console.log(j.id || ""); } catch { console.log(""); }
});')
  [ -n "$id" ] || { echo "建 release 失败：$resp" >&2; exit 1; }
  echo "已建 release id=$id tag=$TAG"
else
  echo "release 已存在 id=$id tag=$TAG（只补附件）"
fi

existing=$(curl -sS "$API/releases/$id" | node -e '
let s = ""; process.stdin.on("data", d => s += d).on("end", () => {
  try { const j = JSON.parse(s); console.log((j.assets || []).map(a => a.name).join("\n")); } catch { console.log(""); }
});')

shopt -s nullglob
assets=("$DIST"/*"$VERSION"*.deb "$DIST/SHA256SUMS")
for f in "${assets[@]}"; do
  [ -f "$f" ] || continue
  name=$(basename "$f")
  if printf '%s\n' "$existing" | grep -qxF "$name"; then
    echo "跳过（已存在）：$name"
    continue
  fi
  resp=$(curl -sS -X POST "$API/releases/$id/attach_files" -F "access_token=$GITEE_TOKEN" -F "file=@$f")
  printf '%s' "$resp" | grep -q "\"name\":\"$name\"" \
    && echo "已上传：$name（$(stat -c%s "$f") B）" \
    || { echo "上传失败：$name → $resp" >&2; exit 1; }
done

echo "完成：https://gitee.com/$REPO_SLUG/releases/tag/$TAG"
