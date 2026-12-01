#!/usr/bin/env bash
# 发行版发布：建 release（若不存在）+ 上传附件（幂等，已存在则跳过）
#
# 用法：
#   GITEE_TOKEN=<私人令牌>  bash 60-deliver/publish-release.sh [<owner/repo>]
#   GITHUB_TOKEN=<令牌>    bash 60-deliver/publish-release.sh --github [<owner/repo>]
#
# 前置：tag 已推送（git push origin v<版本>）；产物在 60-deliver/dist/（make-deb.sh 生成）。
# 令牌：Gitee「设置 → 私人令牌」勾选 projects；GitHub 令牌需 repo 权限。
#       **脚本只从环境变量取令牌，不读、不写、不回显**；不要写进仓内文件或命令行历史。
# 口径：版本号取自 Directory.Build.props 的 <Version>，tag = v<版本>；
#       正文取自 CHANGELOG.md 对应版本段；prerelease=true；附件为
#       dist/*<版本>*.deb 与 dist/SHA256SUMS。
set -euo pipefail

CHANNEL=gitee
if [ "${1:-}" = "--github" ]; then CHANNEL=github; shift; fi

if [ "$CHANNEL" = github ]; then
  : "${GITHUB_TOKEN:?需要 GITHUB_TOKEN（GitHub 令牌，repo 权限）}"
  REPO_SLUG=${1:-isharrrry/linux-desktop-perfect}
else
  : "${GITEE_TOKEN:?需要 GITEE_TOKEN（Gitee 私人令牌，勾选 projects）}"
  REPO_SLUG=${1:-the50w/linux-desktop-perfect}
fi

ROOT=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)
DIST="$ROOT/60-deliver/dist"
VERSION=$(sed -n 's:.*<Version>\(.*\)</Version>.*:\1:p' "$ROOT/Directory.Build.props" | head -1)
TAG="v$VERSION"
[ -n "$VERSION" ] || { echo "读不到 Directory.Build.props 的 <Version>" >&2; exit 1; }
[ -d "$DIST" ] || { echo "缺产物目录：$DIST（先跑 bash 60-deliver/make-deb.sh）" >&2; exit 1; }

json_field() { node -e '
let s = ""; process.stdin.on("data", d => s += d).on("end", () => {
  try { const j = JSON.parse(s); const p = process.argv[1].split(".");
        let v = j; for (const k of p) v = v == null ? v : v[k];
        console.log(v == null ? "" : (typeof v === "string" ? v : JSON.stringify(v)));
  } catch { console.log(""); }
});' "$1"; }

body_file=$(mktemp); trap 'rm -f "$body_file"' EXIT
awk -v v="## $VERSION" 'index($0, v) == 1 { f = 1; next } f && /^## / { exit } f' "$ROOT/CHANGELOG.md" > "$body_file"
TITLE="$TAG — WindowsDesktop on Linux 替代运行时（preview）"

existing=""
if [ "$CHANNEL" = github ]; then
  AUTH=(-H "Authorization: Bearer $GITHUB_TOKEN" -H "Accept: application/vnd.github+json")
  release=$(curl -sS "${AUTH[@]}" "https://api.github.com/repos/$REPO_SLUG/releases/tags/$TAG")
  id=$(printf '%s' "$release" | json_field id)
  if [ -z "$id" ]; then
    id=$(node -e '
const fs=require("node:fs");
const body=fs.readFileSync(process.argv[1],"utf8");
process.stdout.write(JSON.stringify({tag_name:process.argv[2],target_commitish:"main",name:process.argv[3],body,prerelease:true}));' "$body_file" "$TAG" "$TITLE" \
      | curl -sS "${AUTH[@]}" -X POST "https://api.github.com/repos/$REPO_SLUG/releases" -d @- | json_field id)
    [ -n "$id" ] || { echo "建 GitHub release 失败" >&2; exit 1; }
    echo "已建 GitHub release id=$id tag=$TAG"
  else
    echo "GitHub release 已存在 id=$id tag=$TAG（只补附件）"
  fi
  existing=$(curl -sS "${AUTH[@]}" "https://api.github.com/repos/$REPO_SLUG/releases/$id" | json_field assets | node -e '
let s="";process.stdin.on("data",d=>s+=d).on("end",()=>{try{console.log(JSON.parse(s).map(a=>a.name).join("\n"))}catch{console.log("")}})')
else
  release=$(curl -sS "https://gitee.com/api/v5/repos/$REPO_SLUG/releases/tags/$TAG")
  id=$(printf '%s' "$release" | json_field id)
  if [ -z "$id" ]; then
    resp=$(curl -sS -X POST "https://gitee.com/api/v5/repos/$REPO_SLUG/releases" \
      --data-urlencode "access_token=$GITEE_TOKEN" \
      --data-urlencode "tag_name=$TAG" \
      --data-urlencode "name=$TITLE" \
      --data-urlencode "body@$body_file" \
      --data-urlencode "target_commitish=main" \
      --data-urlencode "prerelease=true")
    id=$(printf '%s' "$resp" | json_field id)
    [ -n "$id" ] || { echo "建 Gitee release 失败：$resp" >&2; exit 1; }
    echo "已建 Gitee release id=$id tag=$TAG"
  else
    echo "Gitee release 已存在 id=$id tag=$TAG（只补附件）"
  fi
  existing=$(curl -sS "https://gitee.com/api/v5/repos/$REPO_SLUG/releases/$id" | json_field assets | node -e '
let s="";process.stdin.on("data",d=>s+=d).on("end",()=>{try{console.log(JSON.parse(s).map(a=>a.name).join("\n"))}catch{console.log("")}})')
fi

shopt -s nullglob
assets=("$DIST"/*"$VERSION"*.deb "$DIST/SHA256SUMS")
for f in "${assets[@]}"; do
  [ -f "$f" ] || continue
  name=$(basename "$f")
  if printf '%s\n' "$existing" | grep -qxF "$name"; then
    echo "跳过（已存在）：$name"
    continue
  fi
  if [ "$CHANNEL" = github ]; then
    resp=$(curl -sS "${AUTH[@]}" -X POST \
      "https://uploads.github.com/repos/$REPO_SLUG/releases/$id/assets?name=$name" \
      -H "Content-Type: application/octet-stream" --data-binary "@$f")
  else
    resp=$(curl -sS -X POST "https://gitee.com/api/v5/repos/$REPO_SLUG/releases/$id/attach_files" \
      -F "access_token=$GITEE_TOKEN" -F "file=@$f")
  fi
  printf '%s' "$resp" | grep -q "\"name\":\"$name\"" \
    && echo "已上传：$name（$(stat -c%s "$f") B）" \
    || { echo "上传失败：$name → $resp" >&2; exit 1; }
done

case "$CHANNEL" in
  github) echo "完成：https://github.com/$REPO_SLUG/releases/tag/$TAG" ;;
  gitee)  echo "完成：https://gitee.com/$REPO_SLUG/releases/tag/$TAG" ;;
esac
