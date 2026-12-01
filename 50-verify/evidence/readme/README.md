# 总览图说明：7 个样本的窗口（`contact-sheet.png`）

`contact-sheet.png` 是仓根 [README](../../../README.md) 的唯一一张总览插图，也是本目录唯一的图像文件：七格对应本仓 7 个派生样本各跑一次的窗口，`01`–`06` 是 WPF 样本，`07` 是 WinForms 样本。

**它不是判据产物**，不参与任何 ACC 判定；判据与读数仍在 `50-verify/读数/` 与 [#证据说明](../README.md)。

同目录另有 `social-preview.png`（1200×630）：它是 `04-WpfControlGallery-decorated.png` 居中铺在 `#f0f0f0` 上的 1:1 社交预览图，**只用于在 GitHub 仓设置里上传**（Settings → General → Social preview → Upload image），不参与 README 正文、不参与判据。

## 1 七格是什么

| 格 | 样本（`50-verify/samples/`） | 启动参数 | 装饰后尺寸 |
|---|---|---|---:|
| `01` | `WpfFirstWindow` | `--scr SCR-01` | 1002×696 |
| `02` | `WpfTextDemo` | `--scr SCR-02` | 1023×779 |
| `03` | `WpfImageGallery` | `--scr SCR-03` | 940×758 |
| `04` | `WpfControlGallery` | `--scr SCR-04` | 1069×883 |
| `05` | `WpfPrintDoc` | `--scr SCR-05` | 940×821 |
| `06` | `WpfMediaInk` | `--scr SCR-06` | 940×821 |
| `07` | `WinFormsBasics` | `--scr SCR-07` | 900×724（标题条合成，见 §3） |

**全图读数**：2016×1046 / 278,327 B / sha256 `49b8d1be93e1c2f0d94f79f2f7c13b1628e4928cebc5f89da87bf2b4d916b284`。

## 2 怎么生成（可复跑）

链路：`Xvfb + openbox` 起显示与窗口管理器 → 逐样本按 `--scr SCR-01` 到 `--scr SCR-07` 真跑 → `xwd` 截 **openbox frame**（带标题条的窗口）→ `montage` 4×2 合成。

```bash
# 0) 前置：运行时（含 shim / wpfgfx）与 7 个样本已构建
#    node 40-build/pack/install-runtime.mjs
#    node 50-verify/build/build-sample.mjs
repo=<repo>
dotnet_root=${LDP_DOTNET_ROOT:-$HOME/.local/share/ldp/dotnet}
out=/tmp/ldp-contact-sheet && mkdir -p "$out"

# 1) 显示与 WM：装饰与 EWMH 记账都靠 openbox；裸 Xvfb 没有标题条
export DISPLAY=:97
Xvfb :97 -screen 0 1600x1000x24 -ac & xvfb_pid=$!
sleep 1; openbox & wm_pid=$!
sleep 1
. "$dotnet_root/env.sh"          # DOTNET_ROOT / shim 路径 / DOTNET_ReadyToRun=0
export DISPLAY=:97

# 2) 逐样本：起进程 → 等 IsViewable → 再等 1.2 s 让首帧画完 → xwd 截 frame / 客户区 / 整屏
for spec in 01:WpfFirstWindow:SCR-01 02:WpfTextDemo:SCR-02 03:WpfImageGallery:SCR-03 \
            04:WpfControlGallery:SCR-04 05:WpfPrintDoc:SCR-05 06:WpfMediaInk:SCR-06 \
            07:WinFormsBasics:SCR-07; do
  n=${spec%%:*}; rest=${spec#*:}; s=${rest%%:*}; scr=${rest##*:}
  ( cd "$repo/50-verify/samples/$s/bin/Release/net10.0" \
    && exec "$dotnet_root/dotnet" "$s.dll" --scr "$scr" ) >"$out/$n.log" 2>&1 & app_pid=$!
  wid=""
  for i in $(seq 1 120); do
    wid=$(wmctrl -l | awk -v t="$s [$scr]" 'index($0,t){print $1; exit}')
    [ -n "$wid" ] && xwininfo -id "$wid" 2>/dev/null | grep -q IsViewable && break
    sleep 0.25
  done
  [ -n "$wid" ] || { echo "没等到窗口：$s [$scr]" >&2; kill "$app_pid" 2>/dev/null; continue; }
  sleep 1.2
  frame=$(xwininfo -id "$wid" -children | awk '/Parent window id:/{print $4}')
  [ -n "$frame" ] || frame=$wid
  xwd -id "$frame" -silent > "$out/$n-decorated.xwd" \
    && convert "$out/$n-decorated.xwd" "$out/$n-$s-decorated.png"
  xwd -id "$wid" -silent > "$out/$n-window.xwd" \
    && convert "$out/$n-window.xwd" "$out/$n-$s-window.png"
  xwd -root -silent > "$out/$n-screen.xwd" \
    && convert "$out/$n-screen.xwd" "$out/$n-$s-screen.png"
  kill "$app_pid" 2>/dev/null; wait "$app_pid" 2>/dev/null
done

# 3) 合成：4×2、每格 480 宽、12 px 间距、#f7f7f7 底、格下黑字文件名
cd "$out" && montage -label '%f' -tile 4x2 -geometry 480x480+12+12 \
  -background '#f7f7f7' -fill black -pointsize 12 0*-decorated.png contact-sheet.png

kill "$wm_pid" "$xvfb_pid" 2>/dev/null
```

- 复现读数（2026-12-01 本机复跑）：`01` 的 `-decorated.png` 与发布件逐像素一致（`compare -metric AE` = `0`）；把七张已合成的 `-decorated.png`（`07` 含合成标题条）按上面 `montage` 命令重拼，与发布图**逐字节一致**（`cmp` 无输出，sha256 同 `49b8d1be…`）。
- 从零复跑时 `07` 截到的是 900×700、**没有标题条**的窗口（见 §3）：第 7 格的标题条不在上面的脚本里生成，本节脚本只保证 `01`–`06` 与 `07` 的客户区可复现。
- `xwd` 必须打在 **openbox frame** 上：父窗口 id 用 `xwininfo -id <客户区 id> -children` 的 `Parent window id` 取；打在客户区 id 上只能得到没有标题条的窗口。
- `07` 这一格不要省 `sleep 1.2`：WinForms 的首帧在窗口 map 之后才画完，立刻截会截到未画完的窗。

## 3 `07` 的标题条是合成的

本次环境里 openbox **没有**给 `WinFormsBasics` 加装饰：它的 frame 与客户区同为 900×700（`xwininfo -id <frame>` 读数），直接 `xwd` 截 frame 得不到标题条。为了让第 7 格与其他六格版式一致，`07` 的标题条按 openbox 灰阶**合成**（只有居中的标题文字，没有 `01`–`06` 那种窗口图标与最小化 / 最大化 / 关闭按钮）；未加装饰的原图另存仓外（`07-WinFormsBasics-undecorated.png`），不进本仓。

## 4 如实口径：图里是什么、不是什么

- 七格都是**真实运行**的样本输出：进程真起了、窗口真 map 了、像素由本仓 shim / MIL 桥画出；不是设计稿，也不是拼贴示意。
- `07` 的像素**没有修饰**：WinForms 样本仍有可见绘制缺陷——菜单行被 `确定` 按钮压住裁切、`msaa=off` 首字母缺笔。缺陷留在图里，不靠挑帧掩盖。
- 缺陷登记：[《已知坑与降级清单》](../../../70-operate/已知坑清单.md) 本批 K-1519~K-1530 里，`K-1519` 是 SCR-07 期望表订正、`K-1520` 是 WinForms 控件几何统一，均已订正 / 已修；**上面两条像素缺陷尚无独立 K 号**，如实写在这里，不假称已修。
- 本图不是 `50-verify/evidence/README.md` §1 的判据产物（那类图要求「无控件外观、无菜单文字、无窗口装饰」），也不是 §2 已移出的第三方应用界面截图：它由本仓自产样本生成，作为 README 插图放在证据目录便于同仓查阅。该文件的图像登记表尚未收录本图（本次改动范围不含它），需要维护者补登。

## 5 复算命令

```bash
cd <repo>/50-verify/evidence/readme
identify -format '%f %wx%h %b\n' contact-sheet.png
sha256sum contact-sheet.png
```

期望：`2016x1046`、`278327B`、`49b8d1be93e1c2f0d94f79f2f7c13b1628e4928cebc5f89da87bf2b4d916b284`。
