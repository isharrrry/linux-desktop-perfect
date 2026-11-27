// ICO 解码（D-018 补充：客户图标链）—— .ico 容器 + 内嵌 PNG / BMP(DIB) 两种载荷。
//
// 【为什么需要】客户日志 132 次「图标资源加载失败」：
//   `pack://application:,,,/RTSimPlusAny;component/Resource/App/RTSimPlatform2_16px.ico`
//   → `BitmapImage` → `BitmapDecoder.SetupDecoderFromUriOrStream` → WIC `CreateDecoderFromStream`
//   → 本 shim 的 `wic_decode_any` 只认 PNG/BMP/GIF/TIFF/JPEG ⇒ ICO 落到 PNG 分支 ⇒ 签名不匹配
//   ⇒ E_INVALIDARG(0x80070057) ⇒ 托管侧 `HRESULT.Check` 抛 ArgumentException。
//   实测（修前）：`wic-dec-probe RTSimPlatform_16px.ico` = hr_fromfile -2147024809。
//
// 【格式】ICONDIR(6) + ICONDIRENTRY[count](每条 16 字节)；
//   载荷 = 整段 PNG，或 DIB（BITMAPINFOHEADER + 调色板(≤8bpp) + XOR 像素 + 1bpp AND 掩码）。
//   DIB 的 biHeight 是真实高度的 **2 倍**（XOR 与 AND 各占一半）。

#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "png_decode.h"

#define E_NOTIMPL_    0x80004001
#define E_INVALIDARG_ 0x80070057

static uint16_t ico_le16(const uint8_t *p) { return (uint16_t)(p[0] | (p[1] << 8)); }
static uint32_t ico_le32(const uint8_t *p)
{
    return (uint32_t)p[0] | ((uint32_t)p[1] << 8) | ((uint32_t)p[2] << 16) | ((uint32_t)p[3] << 24);
}

int ldp_is_ico(const uint8_t *data, size_t len)
{
    return len >= 6 + 16 && data[0] == 0 && data[1] == 0 && data[2] == 1 && data[3] == 0 &&
           ico_le16(data + 4) != 0;
}

// 解一条 DIB 条目（p 指向该条目的载荷起点，avail 是该条目字节数）。
static int32_t ico_decode_dib(const uint8_t *p, size_t avail, ldp_png_image *out,
                              char *error, size_t cap)
{
    if (avail < 40) { snprintf(error, cap, "DIB 头不足"); return E_INVALIDARG_; }
    uint32_t hdr = ico_le32(p);
    if (hdr < 40 || hdr > avail) { snprintf(error, cap, "只支持 BITMAPINFOHEADER(hdr=%u)", hdr); return E_NOTIMPL_; }
    int32_t width = (int32_t)ico_le32(p + 4);
    int32_t height_raw = (int32_t)ico_le32(p + 8);
    uint16_t bpp = ico_le16(p + 12);
    uint32_t compression = ico_le32(p + 16);
    uint32_t clr_used = ico_le32(p + 28);
    if (width <= 0 || height_raw == 0) { snprintf(error, cap, "尺寸非法 %dx%d", width, height_raw); return E_INVALIDARG_; }
    if (compression != 0 && compression != 3) { snprintf(error, cap, "不支持的压缩 %u", compression); return E_NOTIMPL_; }
    if (bpp != 1 && bpp != 4 && bpp != 8 && bpp != 24 && bpp != 32) {
        snprintf(error, cap, "不支持的位深 %u", bpp); return E_NOTIMPL_;
    }

    int top_down = height_raw < 0;
    uint32_t h2 = (uint32_t)(top_down ? -height_raw : height_raw);
    /* ICO 的 DIB 高度 = 2×真实高度（下半是 AND 掩码）。奇数高度视为无掩码。 */
    uint32_t height = (h2 >= 2 && (h2 & 1u) == 0) ? h2 / 2 : h2;
    int has_mask = (h2 >= 2 && (h2 & 1u) == 0);

    uint32_t ncolors = (bpp <= 8) ? (clr_used ? clr_used : (1u << bpp)) : 0;
    size_t pal_bytes = (size_t)ncolors * 4;
    const uint8_t *pal = p + hdr;
    const uint8_t *xor_data = p + hdr + pal_bytes;
    size_t xstride = (((size_t)width * bpp + 31) / 32) * 4;      /* 每行 4 字节对齐 */
    size_t mstride = (((size_t)width + 31) / 32) * 4;
    size_t pix_bytes = xstride * height;
    size_t mask_off = (size_t)(xor_data - p) + pix_bytes;
    if ((size_t)(xor_data - p) > avail || pix_bytes > avail - (size_t)(xor_data - p)) {
        snprintf(error, cap, "像素数据越界"); return E_INVALIDARG_;
    }
    if (has_mask && (mask_off > avail || mstride * height > avail - mask_off)) {
        has_mask = 0;                                              /* 掩码缺失：按不透明处理 */
    }

    uint8_t *bgra = (uint8_t *)malloc((size_t)width * height * 4);
    if (!bgra) { snprintf(error, cap, "内存不足"); return E_NOTIMPL_; }

    int any_alpha = 0;
    for (uint32_t y = 0; y < height; ++y) {
        uint32_t sy = top_down ? y : (height - 1 - y);
        const uint8_t *row = xor_data + (size_t)sy * xstride;
        uint8_t *dst = bgra + (size_t)y * (size_t)width * 4;
        for (int32_t x = 0; x < width; ++x, dst += 4) {
            if (bpp == 32) {
                dst[0] = row[x * 4 + 0]; dst[1] = row[x * 4 + 1];
                dst[2] = row[x * 4 + 2]; dst[3] = row[x * 4 + 3];
                if (dst[3]) any_alpha = 1;
            } else if (bpp == 24) {
                dst[0] = row[x * 3 + 0]; dst[1] = row[x * 3 + 1];
                dst[2] = row[x * 3 + 2]; dst[3] = 255;
            } else {
                uint32_t byte_i = (uint32_t)x * bpp / 8;
                uint32_t bit = (uint32_t)x * bpp % 8;
                uint32_t idx = (row[byte_i] >> (8 - bpp - bit)) & ((1u << bpp) - 1);
                if (idx < ncolors) {
                    dst[0] = pal[idx * 4 + 0]; dst[1] = pal[idx * 4 + 1];
                    dst[2] = pal[idx * 4 + 2]; dst[3] = 255;
                } else {
                    dst[0] = dst[1] = dst[2] = 0; dst[3] = 255;
                }
            }
        }
    }

    /* 32bpp 且真有 alpha ⇒ 用 alpha；否则用 AND 掩码（bit=1 透明）。 */
    int use_alpha = (bpp == 32 && any_alpha);
    if (!use_alpha && has_mask) {
        for (uint32_t y = 0; y < height; ++y) {
            uint32_t sy = top_down ? y : (height - 1 - y);
            const uint8_t *mrow = p + mask_off + (size_t)sy * mstride;
            uint8_t *dst = bgra + (size_t)y * (size_t)width * 4;
            for (int32_t x = 0; x < width; ++x) {
                if (mrow[x >> 3] & (0x80u >> (x & 7))) dst[x * 4 + 3] = 0;
            }
        }
    }
    out->width = (uint32_t)width;
    out->height = height;
    out->has_alpha = use_alpha || has_mask;
    out->bgra = bgra;
    return 0;
}

int32_t ldp_ico_decode(const uint8_t *data, size_t len, ldp_png_image *out, char *error, size_t cap)
{
    if (!data || !out) return E_INVALIDARG_;
    memset(out, 0, sizeof(*out));
    if (!ldp_is_ico(data, len)) { snprintf(error, cap, "不是 ICO（签名不匹配）"); return E_INVALIDARG_; }
    uint16_t count = ico_le16(data + 4);
    int best = -1;
    uint32_t best_area = 0, best_bytes = 0, best_off = 0;
    for (uint16_t i = 0; i < count; ++i) {
        const uint8_t *e = data + 6 + (size_t)i * 16;
        if ((size_t)(e + 16 - data) > len) break;
        uint32_t w = e[0] ? e[0] : 256;              /* 0 表示 256 */
        uint32_t h = e[1] ? e[1] : 256;
        uint32_t bytes = ico_le32(e + 8);
        uint32_t off = ico_le32(e + 12);
        if (bytes == 0 || (size_t)off + bytes > len) continue;
        uint32_t area = w * h;
        if (area > best_area) { best_area = area; best = (int)i; best_bytes = bytes; best_off = off; }
    }
    if (best < 0) { snprintf(error, cap, "没有可用的图标条目"); return E_INVALIDARG_; }

    const uint8_t *p = data + best_off;
    if (best_bytes >= 8 && p[0] == 0x89 && p[1] == 'P' && p[2] == 'N' && p[3] == 'G') {
        return ldp_png_decode(p, best_bytes, out, error, cap);   /* Vista+ 的 256×256 PNG 条目 */
    }
    return ico_decode_dib(p, best_bytes, out, error, cap);
}
