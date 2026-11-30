#!/usr/bin/env bash
# 一键重建：按《使用手册》B 段 7 步顺序跑完（① 派生树 → ② 原生件 → ③ 移植链 → ④ 打包
# → ⑤ 安装 → ⑥ 渲染桥 → ⑦ shim 部署），顺序不可换。
# 用法：
#   bash 40-build/rebuild-all.sh               # 全跑（先前置检查）
#   bash 40-build/rebuild-all.sh --check       # 只做前置检查，不构建
#   bash 40-build/rebuild-all.sh --dry-run     # 只打印每步将执行的命令
# 环境变量：
#   LDP_ROOT          仓库根（默认：本脚本所在目录的上一级）
#   LDP_DOTNET_ROOT   安装根（默认：$HOME/.local/share/ldp/dotnet）
#   LDP_LOGDIR        每步日志目录（默认：${TMPDIR:-/tmp}/ldp-rebuild-<pid>）
# 退出码：0 = 全部成功；1 = 前置检查不满足；n = 第 n 步失败（1..7，日志末 20 行已打印）。
set -euo pipefail

LDP_ROOT="${LDP_ROOT:-$(cd "$(dirname "$0")/.." && pwd)}"
DOTNET_ROOT_LDP="${LDP_DOTNET_ROOT:-$HOME/.local/share/ldp/dotnet}"
LOGDIR="${LDP_LOGDIR:-${TMPDIR:-/tmp}/ldp-rebuild-$$}"
TOTAL=7
DRY=0
CHECK=0

for a in "$@"; do
  case "$a" in
    --dry-run) DRY=1 ;;
    --check) CHECK=1 ;;
    -h|--help) sed -n '2,12p' "$0"; exit 0 ;;
    *) printf 'ERROR 未知参数：%s（只支持 --check / --dry-run / --help）\n' "$a" >&2; exit 1 ;;
  esac
done

dry() { [ "$DRY" -eq 1 ]; }
emit() { printf '  $ %s\n' "$*"; }
say() { printf '%s\n' "$*"; }

# ── 7 步（命令与顺序照《使用手册》3.2；一步内的多条命令按手册顺序串行） ─────────────
s1_apply() { # ① 派生树
  if dry; then emit "node 40-build/appliers/apply.mjs"; return 0; fi
  node 40-build/appliers/apply.mjs
}

s2_native() { # ② 原生件（5 个库；text-stack 的头文件不在库内，见前置检查的提示）
  local d
  for d in native-shim wic-dwrite text-stack zlib-native media-bridge; do
    if dry; then emit "make -C 40-build/$d"; continue; fi
    printf '  $ make -C 40-build/%s\n' "$d"
    make -C "40-build/$d"
  done
}

s3_port() { # ③ 移植链（必须带 --map，否则 ④ 拿不到产物）
  if dry; then emit "node 40-build/wpf-port/build-port.mjs --map"; return 0; fi
  node 40-build/wpf-port/build-port.mjs --map
}

s4_pack() { # ④ 打包（不联网；缺 A2 直接 LDP-E-PACK-205 退出）
  if dry; then emit "node 40-build/pack/build-pack.mjs"; return 0; fi
  node 40-build/pack/build-pack.mjs
}

s5_install() { # ⑤ 安装（先删整个框架目录再解包，所以必须排在 ⑥ 之前，K-003）
  if dry; then emit "node 40-build/pack/install-runtime.mjs --root \"$DOTNET_ROOT_LDP\""; return 0; fi
  node 40-build/pack/install-runtime.mjs --root "$DOTNET_ROOT_LDP"
}

s6_bridge() { # ⑥ 渲染桥（NativeAOT；必须排在 ⑤ 之后）
  if dry; then emit "node 40-build/milcore-bridge/build-bridge.mjs --install \"$DOTNET_ROOT_LDP\""; return 0; fi
  node 40-build/milcore-bridge/build-bridge.mjs --install "$DOTNET_ROOT_LDP"
}

s7_shims() { # ⑦ shim 部署（3 个 .so + 12 条软链；按 DOTNET_ROOT 推断 $FX）
  if dry; then emit "DOTNET_ROOT=\"$DOTNET_ROOT_LDP\" sh 40-build/install-shims.sh"; return 0; fi
  DOTNET_ROOT="$DOTNET_ROOT_LDP" sh 40-build/install-shims.sh
}

run_step() { # n 步名 函数
  local n="$1" name="$2" fn="$3" log rc
  printf '\n[%d/%d] %s\n' "$n" "$TOTAL" "$name"
  if dry; then "$fn" --dry; return 0; fi
  mkdir -p "$LOGDIR"
  log="$LOGDIR/step-$n.log"
  set +e
  ( set -e; "$fn" ) 2>&1 | tee "$log"
  rc=${PIPESTATUS[0]}
  set -e
  if [ "$rc" -ne 0 ]; then
    printf '\n[失败] 第 %d/%d 步「%s」rc=%d，最后 20 行：\n' "$n" "$TOTAL" "$name" "$rc" >&2
    tail -n 20 "$log" >&2
    printf '完整日志：%s\n' "$log" >&2
    exit "$n"
  fi
}

# ── 前置检查（--check 与正式构建都会先跑；--dry-run 不跑） ────────────────────────
PRE_BAD=0
pre_ok() { printf '  [ok]   %s\n' "$*"; }
pre_miss() { printf '  [缺]   %s\n' "$*" >&2; PRE_BAD=$((PRE_BAD + 1)); }
pre_info() { printf '  [info] %s\n' "$*"; }
need_cmd() {
  if command -v "$1" >/dev/null 2>&1; then pre_ok "命令 $1 → $(command -v "$1")"; else pre_miss "命令 $1 不在 PATH"; fi
}

preflight() {
  local f n lock_ver tree_ver mm
  printf '前置检查（不构建）\n'
  printf '  仓库根：%s\n' "$LDP_ROOT"
  printf '  安装根：%s\n' "$DOTNET_ROOT_LDP"
  need_cmd node
  need_cmd dotnet
  need_cmd make
  need_cmd gcc
  need_cmd unzip
  need_cmd sh

  # 七步入口（少一个就不是「一键」，尽早报）
  for f in 40-build/appliers/apply.mjs 40-build/pack/build-pack.mjs \
           40-build/pack/install-runtime.mjs 40-build/wpf-port/build-port.mjs \
           40-build/milcore-bridge/build-bridge.mjs 40-build/install-shims.sh 40-build/global.json; do
    if [ -f "$f" ]; then pre_ok "入口 $f"; else pre_miss "缺入口 $f"; fi
  done

  # 上游快照（① 的输入；快照空会一路错到编译阶段）
  if [ -d 40-build/upstream/wpf ]; then
    n=$(find 40-build/upstream/wpf -name '*.cs' | wc -l)
    if [ "$n" -gt 1000 ]; then
      pre_ok "上游快照 40-build/upstream/wpf：$n 个 .cs（手册期望 ≈4538）"
    else
      pre_miss "上游快照 40-build/upstream/wpf 只有 $n 个 .cs（快照没取全）"
    fi
  else
    pre_miss "缺上游快照目录 40-build/upstream/wpf"
  fi

  # SDK 锁：派生树 global.json 必须与 40-build/global.json 的 sdk 段一致（① 负责归一）
  lock_ver=''
  if command -v node >/dev/null 2>&1 && [ -f 40-build/global.json ]; then
    lock_ver=$(node -p "require('./40-build/global.json').sdk.version" 2>/dev/null || true)
  fi
  if [ -n "$lock_ver" ]; then pre_ok "本仓 SDK 锁：$lock_ver（40-build/global.json）"; else pre_miss "读不到 40-build/global.json 的 sdk.version"; fi
  if [ -f 40-build/build/wpf/global.json ] && [ -n "$lock_ver" ]; then
    tree_ver=$(node -p "require('./40-build/build/wpf/global.json').sdk.version" 2>/dev/null || true)
    if [ "$tree_ver" = "$lock_ver" ]; then
      pre_ok "派生树 SDK 锁一致：$tree_ver"
    else
      pre_miss "派生树 SDK 锁 $tree_ver ≠ 本仓 $lock_ver（修法：node 40-build/appliers/apply.mjs）"
    fi
  else
    pre_info "派生树未生成：① 会生成并按 $lock_ver 归一 SDK 锁"
  fi

  # 本机 dotnet：rollForward=latestFeature 只在同 major.minor 内前滚
  if command -v dotnet >/dev/null 2>&1; then
    if dotnet --version >/dev/null 2>&1; then
      pre_ok "dotnet --version：$(dotnet --version)"
      if [ -n "$lock_ver" ]; then
        mm="${lock_ver%.*}"
        if dotnet --list-sdks 2>/dev/null | grep -qE "^${mm//./\\.}\."; then
          pre_ok "已安装 SDK 覆盖 $mm.x"
        else
          pre_miss "没有 $mm.x 的 SDK（锁定 $lock_ver，latestFeature 只在同 major.minor 内前滚）"
        fi
      fi
    else
      pre_miss "dotnet --version 失败"
    fi
  fi

  # 非致命的信息项
  if compgen -G '40-build/pack/out/*.nupkg' >/dev/null; then
    pre_info "本地 feed 已有 $(compgen -G '40-build/pack/out/*.nupkg' | wc -l) 个 nupkg（④ 会重建）"
  else
    pre_info "本地 feed 为空（40-build/pack/out）——④ build-pack 负责产出"
  fi
  if [ -d 40-build/lock/headers/include ]; then
    pre_info "text-stack 头文件已就位（40-build/lock/headers/include）"
  else
    pre_info "text-stack 头文件未取：② 之前先跑 make -C 40-build/text-stack headers"
  fi

  if [ "$PRE_BAD" -gt 0 ]; then
    printf '前置检查：%d 项不满足（rc=1）\n' "$PRE_BAD" >&2
    return 1
  fi
  printf '前置检查：全部满足\n'
  return 0
}

# ── 入口 ───────────────────────────────────────────────────────────────────────
cd "$LDP_ROOT"

if [ "$CHECK" -eq 1 ]; then
  if preflight; then exit 0; else exit 1; fi
fi

say "一键重建：$TOTAL 步（顺序不可换；手册 3.2）"
say "仓库根：$LDP_ROOT"
say "安装根：$DOTNET_ROOT_LDP"
if dry; then say "模式：--dry-run（只打印命令，不执行）"; else preflight || exit 1; fi

run_step 1 "① 派生树（apply）" s1_apply
run_step 2 "② 原生件（5 个 make）" s2_native
run_step 3 "③ 移植链（build-port --map）" s3_port
run_step 4 "④ 打包（build-pack）" s4_pack
run_step 5 "⑤ 安装（install-runtime）" s5_install
run_step 6 "⑥ 渲染桥（build-bridge --install）" s6_bridge
run_step 7 "⑦ shim 部署（install-shims.sh）" s7_shims

say ""
if dry; then
  say "（--dry-run：以上 $TOTAL 步一条都没执行）"
else
  say "全部 $TOTAL 步完成。自检：node 40-build/pack/install-runtime.mjs --check；sh 40-build/install-shims.sh --check；node 40-build/milcore-bridge/build-bridge.mjs --check"
fi
