# 证据说明（50-verify/evidence）

本文件是本目录与 `50-verify/external/win-built/` 全部**入库图像**的登记处，也是**已移出界面截图**的读数登记处。
发布清理的口径：**界面截图与含第三方样本程序 UI 的截屏不进公开仓**；**纯像素判据产物**（几何可视化、单色掩膜、编解码真值样本）入库，并在这里登记「这是什么判据、怎么复现」。

## 0 例外：README 总览插图（1 件，经维护者批准）

`evidence/readme/contact-sheet.png`（2016×1046，278,327 B，sha256 `49b8d1be93e1c2f0d94f79f2f7c13b1628e4928cebc5f89da87bf2b4d916b284`）
是根 [README](../../README.md) 的总览插图。它**不符合 §1 的「无人眼可见界面」口径**（含窗口装饰、菜单文字、控件外观），
按 [脱敏与命名规则](../../00-admin/脱敏规则.md) C6「界面截图全部移出」的字面口径本应移出仓外；
**2026-12-01 经维护者批准作为唯一例外入库**，理由与边界：

- 图里只有**本仓自产样本**（`50-verify/samples/*`）在 Xvfb + openbox 下的真实运行结果，**不含任何第三方产品界面/客户应用 UI**；
- 不含真实产品名、不含私有绝对路径；`07` 格子的标题条是**同色系合成**（openbox 未装饰该窗口），原图另存仓外；
- 用途仅限 README 首屏示意，**不作为任何判据的证据**（没有判据读这个文件）；
- 生成方式与复跑见同目录《总览图说明》（[总览图说明](readme/README.md)）；图内 `WinFormsBasics` 的可见绘制缺陷未做修饰。

## 1 入库的纯判据产物

> 判定口径：图里没有产品界面外观（无控件外观、无菜单文字、无窗口装饰），只有几何矩形、单色像素或编解码样本数据。

### 1.1 几何布局可视化（`50-verify/evidence/app-s/layout-*`，7 件 PNG + 1 件 SVG）

由 AT-SPI 树读出的**控件几何**（`proof-uia-tree-geometry.json` 的 140 条矩形）重绘成彩色矩形图，
**不是界面截图**：不含任何控件外观与文字，颜色只为区分矩形。

| 文件 | 尺寸 | 唯一色数 | 字节 | 判据 |
|---|---:|---:|---:|---|
| `evidence/app-s/layout-tree.png` | 1200×1720 | 106 | 16139 | 非纯色 + 字节>10000 |
| `evidence/app-s/layout-menu.png` | 800×220 | 64001 | 179127 | 同上 |
| `evidence/app-s/layout-button.png` | 800×200 | 64001 | 178911 | 同上 |
| `evidence/app-s/layout-text.png` | 800×180 | 60001 | 167817 | 同上 |
| `evidence/app-s/layout-tab.png` | 800×80 | 25601 | 71420 | 同上 |
| `evidence/app-s/layout-itemspresenter.png` | 800×80 | 20001 | 56108 | 同上 |
| `evidence/app-s/layout-scroll.png` | 800×100 | 28001 | 78371 | 同上 |
| `evidence/app-s/layout-tree.svg` | 1200×1720 视口 | 矢量（矩形） | 22253 | 140 个 `<rect>` |

- **判据本体**：逐件读数落在 `50-verify/evidence/app-s/proof-layout-pngs.json`（`all_pass: true`：每件 `non_solid` 且 `bytes_over_10000`）。
- **怎么复现**（判据命令，不改文件）：
```bash
for f in 50-verify/evidence/app-s/layout-*.png; do identify -format '%f %wx%h %k色 %b\n' "$f"; done
node -e 'const j=require("./50-verify/evidence/app-s/proof-layout-pngs.json");console.log(j.all_pass, j.files.map(f=>f.file+":"+f.unique_colors))'
```
- **几何数据来源**：`50-verify/evidence/app-s/proof-uia-tree-geometry.json`（140 控件 / 10870 字节）。布局图是这份几何的**可视化**，不是抓屏。

### 1.2 单色掩膜（`50-verify/external/win-built/`，6 件）

整图**只有 1 种颜色**（同一底色，整屏无内容），只能证明「该窗口当次运行没有画出任何东西」，不含任何界面外观。

| 文件 | 尺寸 | 唯一色数 | 像素值 | 字节 |
|---|---:|---:|---|---:|
| `external/win-built/ProbeWpf/shot-2026-11-01T03-04-00-268Z.png` | 1280×1024 | 1 | srgb(48,80,160) | 328 |
| `external/win-built/extB/ExtB_InkMedia/shot-2026-11-01T03-04-47-195Z.png` | 1280×1024 | 1 | srgb(48,80,160) | 328 |
| `external/win-built/extB/ExtB_InkMedia/shot-2026-11-01T03-10-39-141Z.png` | 1280×1024 | 1 | srgb(48,80,160) | 328 |
| `external/win-built/extInk/PureInk/shot-before.png` | 1280×1024 | 1 | srgb(48,80,160) | 328 |
| `external/win-built/extInk/PureInk/shot-after.png` | 1280×1024 | 1 | srgb(48,80,160) | 328 |
| `external/win-built/extInk/PureInk2/shot.png` | 800×600 | 1 | srgb(48,80,160) | 229 |

- **判据**：`unique_colors == 1` ⇒ 「画面空白」这一条结论的**像素读数**（不是达标记号；这些图按定义**不能**证明界面渲染成功）。
- **怎么复现**：
```bash
for f in $(git ls-files '50-verify/external/win-built/*.png'); do
  identify -format '%f %wx%h %k色 %[pixel:p{0,0}]\n' "$f"
done
```

### 1.3 WIC 编解码真值样本（`40-build/wic-dwrite/testdata/`，7 件）

判据的**输入数据**（不是截图）：每种格式一个最小样本，用来断言解码后的尺寸/像素/格式。

| 文件 | 尺寸 | 唯一色数 | 字节 | 用途 |
|---|---:|---:|---:|---|
| `icc-srgb-6x5.png` | 6×5 | 1 | 463 | 内嵌 ICC（iCCP）真值：断言 `icc_len=588`、签名 `acsp` |
| `indexed-8x6.gif` | 8×6 | 2 | 810 | 调色板 GIF：断言 LZW 解码后 `8x6` |
| `rgb-7x5.png` | 7×5 | 2 | 87 | RGB PNG：断言 `GetSize=7x5`、中央像素对齐 PIL |
| `rgba-4x3.png` | 4×3 | 1 | 78 | RGBA PNG：断言 `px0=[0,255,0,128]`（BGRA） |
| `rgb-9x6.bmp` | 9×6 | 2 | 222 | BI_RGB 24bpp BMP：断言行序自下而上 + 4 字节对齐 |
| `rgba-5x4.bmp` | 5×4 | 1 | 134 | BI_RGB 32bpp BMP |
| `rgb-16x12.jpg` | 16×12 | 44 | 655 | JPEG 有损：断言中央像素差 33（容差 60） |

- **怎么复现**：`node 40-build/wic-dwrite/...` 侧探针与 `50-verify/image/` 的端到端读数；判据命令示例
```bash
identify -format '%f %wx%h %k色\n' 40-build/wic-dwrite/testdata/*
```

### 1.4 WIC 闭环元数据样本（`40-build/wpf-port/.../DirectWrite/{WicClosedLoop,WicWriteClosedLoop,wic-shim}/fixtures/`，7 件）

判据的**输入数据**：每件专测一个元数据通道（pHYs / JFIF / EXIF / iTXt），不是界面截图。

| 文件 | 尺寸 | 唯一色数 | 字节 | 用途 |
|---|---:|---:|---:|---|
| `WicClosedLoop/fixtures/dpi300-title.png` | 6×6 | 36 | 167 | pHYs=11811 px/m ⇒ `DpiX=DpiY=300` |
| `WicClosedLoop/fixtures/jfif150.jpg` | 最小 JFIF 标记件 | — | 22 | JFIF density 150 |
| `WicWriteClosedLoop/fixtures/dpi300-title.png` | 6×6 | 36 | 167 | 写闭环：写回 pHYs 后复读 300 |
| `WicWriteClosedLoop/fixtures/exif-make.jpg` | 8×8 | 64 | 496 | EXIF `Make` 标签读/写 |
| `WicWriteClosedLoop/fixtures/itxt-comment.png` | 6×6 | 36 | 210 | iTXt `Comment` chunk |
| `WicWriteClosedLoop/fixtures/jfif150.jpg` | 8×8 | 64 | 323 | JFIF density 150 复读 |
| `wic-shim/fixtures-jfif.jpg` | 8×8 | 64 | 323 | 帧探针的 JFIF 输入 |

- **怎么复现**：`40-build/wpf-port/src/Microsoft.DotNet.Wpf.Linux/src/DirectWrite/WicClosedLoop/Program.cs` 的 `CHECK3b` 断言（`dotnet build` 该工程并运行即复算）。

### 1.5 框架资源位图（`40-build/system-drawing-common/src/Resources/System/Drawing/`，2 件 + 上游同源 2 件）

`DefaultComponent.bmp`（16×16 / 163 色 / 824 字节）与 `Printing/PrintDocument.bmp`（16×16 / 100 色 / 824 字节）是
**公开 MIT 上游库（`system-drawing-common`）自带的 `ToolboxBitmap` 资源**：被 `System.Drawing.Common.csproj` 以
`EmbeddedResource` 引入、由 `ToolboxBitmapAttribute.cs` 断言必须存在——是**构建输入**，不是本产品外观。
`40-build/upstream/**` 下另有 2 件同名同 sha 的只读上游快照副本（上游目录只读，未动）。

- **怎么复现**：`grep -n 'EmbeddedResource' 40-build/system-drawing-common/src/System.Drawing.Common.csproj`；构建该工程即校验资源存在。

- 说明：`40-build/**` 下的图像一律是**构建输入或判据真值**，不随产品外观分发；本仓图像保留清单到此为止（其余全部移出，见 §2）。

## 2 已移出的界面截图（读数登记）

**为什么移出**：这些是产品界面截图或第三方样本程序的窗口截屏，含控件外观/菜单文字/窗口装饰，不适合随公开仓分发。
**去向**：移到仓外归档目录，**保持原相对路径**（归档根的绝对路径由发布流程给出，本仓不写私有路径）；取回时按原路径放回即可恢复。
**读数怎么用**：下表每个文件的 `sha8`（sha256 前 8 位）+ 字节 + 尺寸 + 唯一色数足以复核「同一张图、同一读数」，
文档正文中出现的「NNNNB / NN 色」若与下表不同，差异来自**客户区裁剪**（正文常写客户区，本表写全图）。

### 2.1 产品界面截图 —— `50-verify/evidence/app-s/`（52 件）

| 原相对路径（相对 50-verify） | 尺寸 | 唯一色数 | 字节 | sha8 |
|---|---:|---:|---:|---|
| `evidence/app-s/st-11-local-repo-page-25813.png` | 625×525 | 775 | 25813 | `00b6d390` |
| `evidence/app-s/st-12-add-repository-page-34565.png` | 625×525 | 616 | 34565 | `aa518c4a` |
| `evidence/app-s/st-13-typed-path-33382.png` | 625×525 | 625 | 33382 | `74d72ddc` |
| `evidence/app-s/st-14-path-validated-36340.png` | 625×525 | 651 | 36340 | `16124013` |
| `evidence/app-s/st-15-validated-reproducible-36340.png` | 625×525 | 651 | 36340 | `ef9c1f4e` |
| `evidence/app-s/st-16-repo-validated-32837.png` | 625×525 | 659 | 32837 | `b36edc9c` |
| `evidence/app-s/st-17-repo-added-32837.png` | 625×525 | 659 | 32837 | `84e72a7b` |
| `evidence/app-s/st-18-repo-list-22693.png` | 625×525 | 683 | 22693 | `2ca7fadc` |
| `evidence/app-s/st-19-repo-selected-24574.png` | 625×525 | 885 | 24574 | `b7d57040` |
| `evidence/app-s/st-20-main-window-9172.png` | 625×540 | 292 | 9172 | `8fd194f5` |
| `evidence/app-s/st-21-repo-tab-20725.png` | 625×540 | 558 | 20725 | `56c99be4` |
| `evidence/app-s/st-22-menu-open-19833.png` | 625×540 | 569 | 19833 | `01030fac` |
| `evidence/app-s/st-23-addbookmark-dialog-15847.png` | 729×313 | 351 | 15847 | `21b31bfa` |
| `evidence/app-s/st-24-repo-details-12393.png` | 365×521 | 335 | 12393 | `acfc51f9` |
| `evidence/app-s/st-25-toggle-19153.png` | 625×540 | 526 | 19153 | `b71634ae` |
| `evidence/app-s/st-26-repo-tab-commits-37801.png` | 625×540 | 818 | 37801 | `2354a8c3` |
| `evidence/app-s/st-27-repo-commits-34955.png` | 625×540 | 784 | 34955 | `5ddbe52b` |
| `evidence/app-s/st-28-menu-and-commits-36186.png` | 625×540 | 847 | 36186 | `1b93761c` |
| `evidence/app-s/st-29-invoke-20900.png` | 625×540 | 566 | 20900 | `1dc02b8d` |
| `evidence/app-s/st-30-big-window-47080.png` | 1080×760 | 843 | 47080 | `1b4814d5` |
| `evidence/app-s/st-31-menu-real-36292.png` | 625×540 | 812 | 36292 | `1c97cd7f` |
| `evidence/app-s/st-32-toggle-button-21254.png` | 625×540 | 554 | 21254 | `d39ade3b` |
| `evidence/app-s/st-33-dialog-38074.png` | 960×675 | 834 | 38074 | `121d068f` |
| `evidence/app-s/st-33-dialog-window-2094.png` | 271×87 | 201 | 2094 | `9df6d926` |
| `evidence/app-s/st-34-dialog-live-29474.png` | 729×541 | 465 | 24854 | `b6d6c882` |
| `evidence/app-s/st-34-dialog-window-15847.png` | 729×313 | 351 | 15847 | `e18feac9` |
| `evidence/app-s/st-35-repodetails-27500.png` | 625×521 | 413 | 27500 | `4cc4562b` |
| `evidence/app-s/st-35-repodetails-window-12393.png` | 365×521 | 335 | 12393 | `81a46162` |
| `evidence/app-s/st-36-repo-opened-tabs1-48570.png` | 1100×900 | 956 | 48570 | `c7f7c186` |
| `evidence/app-s/st-37-filestatus-empty-42624.png` | 1100×900 | 828 | 42624 | `7d5829d0` |
| `evidence/app-s/st-38-atspi0-normal-228310.png` | 1100×900 | 2077 | 228310 | `2bda0418` |
| `evidence/app-s/st-39-launcher-ok-121788.png` | 1000×800 | 1665 | 121788 | `0dd74936` |
| `evidence/app-s/st-40-history-view-56578.png` | 1150×880 | 973 | 56578 | `ab06c567` |
| `evidence/app-s/st-41-profile-rdp-37792.png` | 1000×800 | 828 | 37792 | `2941c93b` |
| `evidence/app-s/st-42-resized-54697.png` | 1280×900 | 968 | 54697 | `8a5028b9` |
| `evidence/app-s/st-43-toolbar-noicons-5819.png` | 1100×40 | 314 | 5819 | `a19508ca` |
| `evidence/app-s/st-44-decode-ok-render-no-49544.png` | 1280×900 | 847 | 49544 | `188991e5` |
| `evidence/app-s/st-45-main-render-21921.png` | 600×518 | 647 | 21921 | `183542cb` |
| `evidence/app-s/st-46-menu-popup-2675.png` | 220×84 | 202 | 2675 | `a3d94faa` |
| `evidence/app-s/st-47-menu-proof-26130.png` | 600×518 | 595 | 26130 | `a0103822` |
| `evidence/app-s/st-48-main-668colors-21978.png` | 600×518 | 668 | 21978 | `75d484db` |
| `evidence/app-s/st-49-repo-menu-3355.png` | 260×240 | 10 | 3355 | `97ca76e7` |
| `evidence/app-s/st-50-popup-225x89-2792.png` | 225×89 | 214 | 2792 | `fd491e43` |
| `evidence/app-s/st-51-history-45142.png` | 600×518 | 824 | 45142 | `cfe2c2fd` |
| `evidence/app-s/st-52-history-824colors.png` | 600×518 | 824 | 45142 | `417c1525` |
| `evidence/app-s/st-53-diff-empty-824colors.png` | 600×518 | 824 | 45244 | `4ad1d8fa` |
| `evidence/app-s/st-54-diff-793colors-51259.png` | 600×518 | 793 | 51259 | `d1ec2cfe` |
| `evidence/app-s/st-55-diff-selected-794colors.png` | 600×518 | 794 | 49956 | `90555018` |
| `evidence/app-s/st-56-main-883colors-24423.png` | 600×518 | 883 | 24423 | `ac03cf04` |
| `evidence/app-s/st-57-menu-161colors.png` | 93×75 | 161 | 1982 | `b2e7c70f` |
| `evidence/app-s/st-58-postcommit-600x518.png` | 600×518 | 644 | 43688 | `9b8ab67e` |
| `evidence/app-s/st-59-main-878colors-24015.png` | 600×518 | 878 | 24015 | `d901cf9c` |

### 2.2 第三方样本程序窗口截屏 —— `50-verify/external/win-built/`（26 件）

| 原相对路径（相对 50-verify） | 尺寸 | 唯一色数 | 字节 | sha8 |
|---|---:|---:|---:|---|
| `external/win-built/ProbeWpf/shot-2026-11-01T03-04-23-520Z.png` | 1280×1024 | 888 | 13246 | `151951cd` |
| `external/win-built/ProbeWpf/shot-2026-11-01T06-02-21-151Z.png` | 1280×1024 | 888 | 13246 | `151951cd` |
| `external/win-built/extA/ExtA_Input/extA-input-after.png` | 800×600 | 844 | 10036 | `89137d14` |
| `external/win-built/extA/ExtA_Input/extA-input-before.png` | 800×600 | 833 | 8823 | `180b6ba7` |
| `external/win-built/extA/ExtA_Input/shot-2026-11-01T03-11-22-002Z.png` | 1280×1024 | 822 | 12299 | `fb6c6fad` |
| `external/win-built/extA/ExtA_WinForms/extA-winforms-after.png` | 800×600 | 4 | 951 | `585fdcbf` |
| `external/win-built/extA/ExtA_WinForms/extA-winforms-before.png` | 800×600 | 4 | 951 | `08a5d4b1` |
| `external/win-built/extA/ExtA_WinForms/shot-2026-11-01T03-04-16-510Z.png` | 1280×1024 | 4 | 2328 | `6f08d251` |
| `external/win-built/extA/ExtA_WinForms/shot-2026-11-01T03-04-44-918Z.png` | 1280×1024 | 4 | 2328 | `6f08d251` |
| `external/win-built/extA/ExtA_WinForms/shot-2026-11-01T03-04-57-209Z.png` | 1280×1024 | 4 | 2328 | `6f08d251` |
| `external/win-built/extA/ExtA_WinForms/shot-2026-11-01T03-11-34-023Z.png` | 1280×1024 | 4 | 1550 | `e58bc715` |
| `external/win-built/extA/evidence/pm36-winforms-items.png` | 800×600 | 4 | 993 | `af505cd3` |
| `external/win-built/extB/ExtB_InkMedia_InkOnly/shot-2026-11-01T03-06-44-515Z.png` | 1280×1024 | 903 | 12837 | `b1add68c` |
| `external/win-built/extB/ExtB_Print/shot-2026-11-01T03-05-21-387Z.png` | 1280×1024 | 775 | 12511 | `96b85b3b` |
| `external/win-built/extB/ExtB_Print/shot-2026-11-01T03-10-31-031Z.png` | 1280×1024 | 775 | 12511 | `96b85b3b` |
| `external/win-built/extC/ExtC_BindStyle/evidence-anim-frame1.png` | 160×60 | 176 | 1365 | `f1c271f3` |
| `external/win-built/extC/ExtC_BindStyle/evidence-anim-frame2.png` | 160×60 | 176 | 1365 | `74c6624a` |
| `external/win-built/extC/ExtC_BindStyle/evidence-anim-frame3.png` | 160×60 | 176 | 1365 | `8af9aa98` |
| `external/win-built/extC/ExtC_BindStyle/evidence-anim-frame4.png` | 160×60 | 176 | 1365 | `696f1ffe` |
| `external/win-built/extC/ExtC_BindStyle/evidence-bound.png` | 1280×1024 | 1162 | 15870 | `530826d1` |
| `external/win-built/extC/ExtC_BindStyle/shot-2026-11-01T03-04-51-054Z.png` | 1280×1024 | 1152 | 14912 | `4fd9c698` |
| `external/win-built/extC/ExtC_Dpi/evidence-dpi100.png` | 1280×1024 | 874 | 25735 | `897cefb1` |
| `external/win-built/extC/ExtC_Dpi/evidence-dpi144.png` | 1280×1024 | 1053 | 32807 | `44bdf02c` |
| `external/win-built/extC/ExtC_Dpi/shot-2026-11-01T03-07-31-085Z.png` | 1280×1024 | 874 | 25735 | `897cefb1` |
| `external/win-built/extFce/shot.png` | 800×600 | 4 | 859 | `9fb5b909` |
| `external/win-built/extInk/evidence/pm34-ink-working.png` | 800×600 | 704 | 6913 | `f42239ff` |

### 2.3 读数复算命令（取回原文件后，在仓根执行）

```bash
# 尺寸 / 唯一色数 / 字节
identify -format '%f %wx%h %k色 %b\n' <原相对路径>.png
# sha8（与上表核对）
sha256sum <原相对路径>.png | cut -c1-8
```

### 2.4 与移出图配套的机读记录（仍在库）

`50-verify/evidence/app-s/proof-*.json` 与 `50-verify/external/win-built/*/verify-*.json` 是**读数记录**（尺寸/颜色/像素/裁定），
其中 `file` / `shot` / `screenshot` 字段存的是**原相对路径**——按 §2 的归档根解析，不是仓内路径。
这些记录本身不含图像数据，予以保留；需要看图时按「归档根 + 原相对路径」取件。
