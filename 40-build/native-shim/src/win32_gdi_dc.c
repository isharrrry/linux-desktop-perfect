// 【ACC-028 / K-144】真 HDC 基础设施 —— 见 win32_gdi_dc.h 的说明。
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <locale.h>      // 【SCR-07 / c1】setlocale：fontset 必须运行在 UTF-8 locale 下
#include <langinfo.h>    // 【SCR-07 / c1】nl_langinfo(CODESET)：判断当前 locale 是否 UTF-8
#include "win32_internal.h"
#include "win32_gdi_dc.h"

#ifndef FALSE
#define FALSE 0
#endif

// HDC：绑到某个窗口的 X11 Window + GC（K-144）
struct wpf_hdc {
    struct wpf_hdc *next;
    HWND        hwnd;           // 0 = 离屏（CreateCompatibleDC）
    Drawable    drawable;
    GC          gc;
    Pixmap      pixmap;         // 离屏时非 0
    int32_t     width, height;
    uint32_t    text_color;     // COLORREF 0x00BBGGRR
    uint32_t    bk_color;
    int32_t     bk_mode;        // 1=OPAQUE 2=TRANSPARENT
    HBRUSH      cur_brush;
    HPEN        cur_pen;
    HFONT       cur_font;
};

// GDI 对象（brush/pen）：只需记住颜色（最小实现够用）
typedef struct wpf_gdi_obj {
    struct wpf_gdi_obj *next;
    int      kind;      // 1=brush 2=pen 3=font
    uint32_t color;     // COLORREF
    int32_t  width;
    int      style;
} wpf_gdi_obj;

static wpf_hdc     *g_hdcs = NULL;
static wpf_gdi_obj *g_objs = NULL;

// ── 【SCR-07 / c1】Xlib 原生 fontset：UTF-8 文本绘制的落点 ────────────────────
// 现状问题：`XDrawString` 是 Xlib 的 **8-bit** 文本接口，只按 Latin-1 解释字节 ⇒
//   中文的 UTF-8 字节被逐字节当 Latin-1 画出来（"确定" → "ç¡®"）。
// 修法：用 `XCreateFontSet` 建一个覆盖 CJK 的 fontset，再用 `Xutf8DrawString` 画。
//   fontset **按 Display 惰性建一次、进程内复用**；拿不到就返回 NULL，
//   调用方退回 `XDrawString`（保留原行为，不崩、不静默丢字）。
//   本机实测（主代理探针）：base 用 `-*-*-medium-r-normal--*-*-*-*-*-*-*-*-*,*`、
//   locale 为 C.UTF-8 时，`Xutf8DrawString` 能正确渲染中文（字形来自
//   /usr/share/fonts/X11/misc 的 `-misc-fixed-*-ja-*-iso10646-1` 位图字体）。
//   Xft 不可用（无 dev 头/库），所以路线只能是 Xlib 原生 fontset。
#define WPF_FONTSET_BASE "-*-*-medium-r-normal--*-*-*-*-*-*-*-*-*,*"
static Display *g_fs_dpy   = NULL;   // fontset 所属 Display（换 Display 即作废）
static XFontSet g_fs       = NULL;   // NULL = 不可用
static int      g_fs_tried = 0;      // 已在 g_fs_dpy 上尝试过（失败不反复重试）
static int      g_locale_tried = 0;  // locale 兜底已跑过
static int      g_locale_ok    = 0;  // 1 = 当前 locale 的 CODESET 是 UTF-8

// COLORREF（0x00BBGGRR）→ X11 像素（0xRRGGBB）
uint32_t wpf_colorref_to_x(uint32_t c)
{
    if (c == 0xFFFFFFFFu) return 0x000000;      // CLR_INVALID → 黑
    return ((c & 0xFF) << 16) | (c & 0xFF00) | ((c >> 16) & 0xFF);
}

// UTF-16 → UTF-8（含代理对）。返回写入字节数。
int wpf_utf16_to_utf8(const uint16_t *s, int32_t len, char *out, int outsz)
{
    if (!s || !out || outsz <= 0) return 0;
    if (len < 0) { len = 0; while (s[len]) len++; }
    int n = 0;
    for (int32_t i = 0; i < len; ++i) {
        uint32_t cp = s[i];
        if (cp >= 0xD800 && cp <= 0xDBFF && i + 1 < len) {
            uint32_t lo = s[i + 1];
            if (lo >= 0xDC00 && lo <= 0xDFFF) { cp = 0x10000 + ((cp - 0xD800) << 10) + (lo - 0xDC00); ++i; }
        }
        int need = cp < 0x80 ? 1 : (cp < 0x800 ? 2 : (cp < 0x10000 ? 3 : 4));
        if (n + need >= outsz) break;
        if (need == 1) out[n++] = (char)cp;
        else if (need == 2) { out[n++] = (char)(0xC0 | (cp >> 6)); out[n++] = (char)(0x80 | (cp & 0x3F)); }
        else if (need == 3) { out[n++] = (char)(0xE0 | (cp >> 12)); out[n++] = (char)(0x80 | ((cp >> 6) & 0x3F)); out[n++] = (char)(0x80 | (cp & 0x3F)); }
        else { out[n++] = (char)(0xF0 | (cp >> 18)); out[n++] = (char)(0x80 | ((cp >> 12) & 0x3F)); out[n++] = (char)(0x80 | ((cp >> 6) & 0x3F)); out[n++] = (char)(0x80 | (cp & 0x3F)); }
    }
    out[n] = 0;
    return n;
}

// ── GDI 对象 ────────────────────────────────────────────────────────────────
wpf_gdi_obj *wpf_gdi_alloc(int kind, uint32_t color, int32_t width, int style)
{
    wpf_gdi_obj *o = (wpf_gdi_obj *)calloc(1, sizeof(*o));
    if (!o) return NULL;
    o->kind = kind; o->color = color; o->width = width; o->style = style;
    wpf_lock();
    o->next = g_objs; g_objs = o;
    wpf_unlock();
    return o;
}

wpf_gdi_obj *wpf_gdi_of(HGDIOBJ o)
{
    if (!o) return NULL;
    // ① 精确匹配
    for (wpf_gdi_obj *p = g_objs; p; p = p->next)
        if (p == (wpf_gdi_obj *)o) return p;

    // 【ACC-028 / K-159】**同样的低 32 位兜底**。
    //   `HBRUSH`/`HPEN` 也是 `void*`，过托管边界时同样被 `(int)` 截断（K-158）。
    //   实测证据：修好 HDC 之后 `[GDI] FillRect` 的 `color` 仍是 0xffffff（默认值），
    //   说明 `wpf_gdi_of(br)` 返回 NULL ⇒ brush 没匹配上。
    //   安全约束：命中多于一个返回 NULL。
    {
        uint32_t lo = (uint32_t)(uintptr_t)o;
        wpf_gdi_obj *hit = NULL; int n = 0;
        for (wpf_gdi_obj *p = g_objs; p; p = p->next) {
            if ((uint32_t)(uintptr_t)p == lo) { hit = p; ++n; }
        }
        if (n == 1) return hit;
    }
    return NULL;
}

static void wpf_gdi_free(wpf_gdi_obj *target)
{
    wpf_gdi_obj **pp = &g_objs;
    while (*pp) { if (*pp == target) { *pp = target->next; free(target); return; } pp = &(*pp)->next; }
}

// ── HDC ────────────────────────────────────────────────────────────────────
static wpf_hdc *wpf_hdc_new(void)
{
    wpf_hdc *h = (wpf_hdc *)calloc(1, sizeof(*h));
    if (!h) return NULL;
    h->text_color = 0x000000;   // COLORREF 黑
    h->bk_color   = 0xFFFFFF;   // 白
    h->bk_mode    = 2;          // TRANSPARENT（WinForms 默认对文字如此更安全）
    wpf_lock();
    h->next = g_hdcs; g_hdcs = h;
    wpf_unlock();
    return h;
}

// 在 Display 上建 GC；失败返回 0
static int wpf_hdc_make_gc(wpf_hdc *h)
{
    if (!g_wpf.dpy || h->drawable == 0) return 0;
    h->gc = XCreateGC(g_wpf.dpy, h->drawable, 0, NULL);
    if (!h->gc) return 0;
    XSetForeground(g_wpf.dpy, h->gc, wpf_colorref_to_x(h->text_color));
    XSetBackground(g_wpf.dpy, h->gc, wpf_colorref_to_x(h->bk_color));
    // 字体：用 "fixed"（几乎必有）；失败就不设，XDrawString 用默认
    XFontStruct *fs = XLoadQueryFont(g_wpf.dpy, "fixed");
    if (fs) XSetFont(g_wpf.dpy, h->gc, fs->fid);
    return 1;
}

wpf_hdc *wpf_hdc_get(HWND hwnd)
{
    if (!hwnd) return NULL;
    wpf_lock();
    for (wpf_hdc *h = g_hdcs; h; h = h->next) {
        if (h->hwnd == hwnd && h->drawable != 0) { wpf_unlock(); return h; }
    }
    wpf_unlock();

    wpf_window *w = wpf_window_find(hwnd);
    // 【K-458 诊断】`BeginPaint` 拿到的 `dc` 是 `WPF_FAKE_DC`（0x1），说明这里返回了 NULL。
    //   区分两种可能：① 窗口没注册（`wpf_window_find` 返回 NULL）；② `wpf_hdc_new` 失败。
    if (getenv("LDP_WIC_TRACE")) {
        fprintf(stderr, "[HDC-GET] hwnd=%p window_find=%p\n", (void *)hwnd, (void *)w);
        fflush(stderr);
    }
    if (!w) return NULL;

    wpf_hdc *h = wpf_hdc_new();
    if (getenv("LDP_WIC_TRACE")) {
        fprintf(stderr, "[HDC-GET] hwnd=%p new_hdc=%p\n", (void *)hwnd, (void *)h);
        fflush(stderr);
    }
    if (!h) return NULL;
    h->hwnd = hwnd;
    h->drawable = (Drawable)(uintptr_t)hwnd;   // shim 里 HWND 就是 X11 Window
    h->width  = w->width;
    h->height = w->height;
    if (!wpf_hdc_make_gc(h)) {
        if (getenv("WPF_LINUX_KEY_DIAG")) { fprintf(stderr, "[GDI] wpf_hdc_get hwnd=%p 建 GC 失败\n", (void*)hwnd); fflush(stderr); }
        wpf_hdc_destroy(h); return NULL;
    }
    if (getenv("WPF_LINUX_KEY_DIAG")) {
        static int n = 0;
        if (n++ < 6) { fprintf(stderr, "[GDI] wpf_hdc_get hwnd=%p -> drawable=0x%lx gc=%p %dx%d\n",
            (void*)hwnd, (unsigned long)h->drawable, (void*)h->gc, h->width, h->height); fflush(stderr); }
    }
    return h;
}

wpf_hdc *wpf_hdc_compat(HDC src)
{
    wpf_hdc *s = wpf_hdc_of(src);
    int32_t w = s ? s->width : 1, hgt = s ? s->height : 1;
    // 【SCR-07 / c1】拆成两行：原同一行两条 if 触发 -Wmisleading-indentation（语义完全不变）
    if (w <= 0) w = 1;
    if (hgt <= 0) hgt = 1;
    if (!g_wpf.dpy) return NULL;

    wpf_hdc *h = wpf_hdc_new();
    if (!h) return NULL;
    h->hwnd = 0;
    h->pixmap = XCreatePixmap(g_wpf.dpy, g_wpf.root, (unsigned)w, (unsigned)hgt,
                              (unsigned)DefaultDepth(g_wpf.dpy, DefaultScreen(g_wpf.dpy)));
    if (!h->pixmap) { wpf_hdc_destroy(h); return NULL; }
    h->drawable = h->pixmap;
    h->width = w; h->height = hgt;
    if (s) { h->text_color = s->text_color; h->bk_color = s->bk_color; h->bk_mode = s->bk_mode; }
    if (!wpf_hdc_make_gc(h)) { wpf_hdc_destroy(h); return NULL; }
    return h;
}

wpf_hdc *wpf_hdc_of(HDC dc)
{
    if (!dc) return NULL;
    // ① 精确匹配（正常路径）
    for (wpf_hdc *h = g_hdcs; h; h = h->next)
        if (h == (wpf_hdc *)dc) return h;

    // 【ACC-028 / K-159】**兜底：按低 32 位再匹配一次**。
    //   依据（K-158 实测）：
    //     shim 的 GetDC 返回 0x55cdeb86b690，
    //     托管侧传给 FillRect 的却是 0xffffffffeb86b690 ——
    //   这是 `(int)` 截断 + 符号扩展，**低 32 位完全一致**。
    //   ⇒ 高 32 位已经丢了、找不回来；但低 32 位足以在链表里唯一定位。
    //   安全约束：**命中多于一个就返回 NULL**（宁可 no-op，也不要画错窗口）。
    {
        uint32_t lo = (uint32_t)(uintptr_t)dc;
        wpf_hdc *hit = NULL; int n = 0;
        for (wpf_hdc *h = g_hdcs; h; h = h->next) {
            if ((uint32_t)(uintptr_t)h == lo) { hit = h; ++n; }
        }
        if (n == 1) {
            if (getenv("WPF_LINUX_KEY_DIAG")) {
                static int logged = 0;
                if (logged++ < 6) {
                    fprintf(stderr, "[HDC] 低32位兜底命中 dc=%p -> %p\n", (void *)dc, (void *)hit);
                    fflush(stderr);
                }
            }
            return hit;
        }
        if (n > 1 && getenv("WPF_LINUX_KEY_DIAG")) {
            fprintf(stderr, "[HDC] 低32位歧义 dc=%p（命中 %d 个）-> 返回 NULL\n", (void *)dc, n);
            fflush(stderr);
        }
    }
    return NULL;
}

void wpf_hdc_release(wpf_hdc *h)
{
    if (!h || !g_wpf.dpy) return;
    XFlush(g_wpf.dpy);   // 关键：把绘制命令真正发出去
}

void wpf_hdc_destroy(wpf_hdc *h)
{
    if (!h) return;
    if (g_wpf.dpy && h->gc)      XFreeGC(g_wpf.dpy, h->gc);
    if (g_wpf.dpy && h->pixmap)  XFreePixmap(g_wpf.dpy, h->pixmap);
    wpf_lock();
    for (wpf_hdc **pp = &g_hdcs; *pp; pp = &(*pp)->next) {
        if (*pp == h) { *pp = h->next; break; }
    }
    wpf_unlock();
    free(h);
}

void wpf_hdc_destroy_all(void)
{
    wpf_lock();
    wpf_hdc *h = g_hdcs; g_hdcs = NULL;
    wpf_gdi_obj *o = g_objs; g_objs = NULL;
    wpf_unlock();
    while (h) { wpf_hdc *n = h->next;
        if (g_wpf.dpy && h->gc) XFreeGC(g_wpf.dpy, h->gc);
        if (g_wpf.dpy && h->pixmap) XFreePixmap(g_wpf.dpy, h->pixmap);
        free(h); h = n; }
    while (o) { wpf_gdi_obj *n = o->next; free(o); o = n; }
}

// ── 对外绘制封装（调用方只需 HDC）────────────────────────────────────────────
int wpf_draw_set_text_color(HDC dc, uint32_t c) { wpf_hdc *d = wpf_hdc_of(dc); if (!d) return 0; d->text_color = c; return 1; }
int wpf_draw_set_bk_color(HDC dc, uint32_t c)   { wpf_hdc *d = wpf_hdc_of(dc); if (!d) return 0; d->bk_color = c;   return 1; }
int wpf_draw_set_bk_mode(HDC dc, int m)         { wpf_hdc *d = wpf_hdc_of(dc); if (!d) return 0; d->bk_mode = m;    return 1; }
int wpf_draw_flush(HDC dc) { wpf_hdc *d = wpf_hdc_of(dc); if (!d) return 0; wpf_hdc_release(d); return 1; }

int wpf_draw_fill_rect(HDC dc, const WPF_RECT *rc, uint32_t colorref)
{
    wpf_hdc *d = wpf_hdc_of(dc);
    if (getenv("WPF_LINUX_KEY_DIAG")) {
        static int n = 0;
        if (n++ < 10) { fprintf(stderr, "[GDI] FillRect dc=%p hdc=%p rect=%s color=0x%06x\n",
            (void*)dc, (void*)d, rc ? "ok" : "null", colorref); fflush(stderr); }
    }
    if (!d || !rc || !g_wpf.dpy) return 0;
    int w = rc->right - rc->left, h = rc->bottom - rc->top;
    if (w <= 0 || h <= 0) return 0;
    XSetForeground(g_wpf.dpy, d->gc, wpf_colorref_to_x(colorref));
    XFillRectangle(g_wpf.dpy, d->drawable, d->gc, rc->left, rc->top, (unsigned)w, (unsigned)h);
    return 1;
}

int wpf_draw_frame_rect(HDC dc, const WPF_RECT *rc, uint32_t colorref)
{
    wpf_hdc *d = wpf_hdc_of(dc);
    if (!d || !rc || !g_wpf.dpy) return 0;
    int w = rc->right - rc->left, h = rc->bottom - rc->top;
    if (w <= 0 || h <= 0) return 0;
    XSetForeground(g_wpf.dpy, d->gc, wpf_colorref_to_x(colorref));
    XDrawRectangle(g_wpf.dpy, d->drawable, d->gc, rc->left, rc->top, (unsigned)(w - 1), (unsigned)(h - 1));
    return 1;
}

int wpf_draw_line(HDC dc, int32_t x1, int32_t y1, int32_t x2, int32_t y2, uint32_t colorref)
{
    wpf_hdc *d = wpf_hdc_of(dc);
    if (!d || !g_wpf.dpy) return 0;
    XSetForeground(g_wpf.dpy, d->gc, wpf_colorref_to_x(colorref));
    XDrawLine(g_wpf.dpy, d->drawable, d->gc, x1, y1, x2, y2);
    return 1;
}

// ── 【K-1530】把 GDI+ 侧的**轴对齐 clip** 投影到 shim 的 HDC ──────────────────
//   为什么要这一层：托管侧 `System.Drawing.Graphics.GetHdc*` 在绑了 X11 drawable 时
//   换回的是**本 .so 的 HDC**（`WpfLinuxWin32_HdcForDrawable`）。此时 GDI 绘制
//   （`TextRenderer`/`ControlPaint`）走本 .so 的 X 连接与 GC，而 libgdiplus 的
//   `Graphics` 自己的 clip 只作用于 GDI+ 绘制 ⇒ 两者混用时 GDI 侧会**画到 clip 外**。
//   SDC 侧（`Graphics.cs`）在交出 shim HDC 前把 `Graphics.Clip` 的**轴对齐包围盒**
//   （`GdipGetClipBounds`；非恒等 `Transform` 时先把四角经世界变换映射再取包围盒）
//   投影过来，`ReleaseHdc*`/`Dispose` 时清掉。
//   契约（SDC 侧 `WpfWin32Bridge` 按同一签名 P/Invoke）：
//     · `w`/`h` <= 0 ⇒ **清空 clip**（等价 `XSetClipMask(None)`；空矩形就是"没有裁剪"，
//       这是托管侧"空 clip = 恢复无裁剪"的约定）；
//     · 矩形按 **drawable 坐标**解释（与 `wpf_draw_fill_rect` 等的入参同一坐标系）；
//     · `XRectangle` 分量是 16 位 ⇒ 先按 int64 夹紧到 [-32768, 32767]（真实窗口 < 32k px
//       不会触发；触发时按 X 能表达的最大范围放行），夹完为空同样退化为清空；
//     · 不是本 shim 的 HDC / 无 GC ⇒ 返回 0（如实失败，调用方静默降级，不抛）；
//     · clip 落在 **GC** 上 ⇒ 对本 HDC 之后所有 `wpf_draw_*`/`BitBlt` 生效，直到 Clear。
//   ⚠️ **非恒等 `Transform` 是包围盒近似**（不是精确仿射）：SDC 侧把 `ClipBounds` 的四角
//     经当前世界变换矩阵映射到设备坐标后取**轴对齐包围盒**（floor/ceil 向外取整）再下传
//     ⇒ 旋转/错切时可能多画包围盒四角外的一圈，但**不会少画**；GDI 侧的线条/文字本身仍
//     不带几何变换。SDC 侧在 `LDP_SDC_HDC_DIAG=1` 时打印 `transform 近似` 一行。
static void wpf_hdc_clip_diag(const char *what, const wpf_hdc *d,
                              int x, int y, int w, int h)
{
    if (!getenv("LDP_SDC_HDC_DIAG")) return;
    static int n = 0;
    if (n++ >= 40) return;                     // 限流：绘制热路径上每次 GetHdc 一行就够
    fprintf(stderr, "[GDI/K-1530] clip %s hdc=%p drawable=0x%lx rect=(%d,%d %dx%d)\n",
            what, (const void *)d, (unsigned long)d->drawable, x, y, w, h);
    fflush(stderr);
}

int WpfLinuxWin32_SetHdcClipRect(HDC dc, int32_t x, int32_t y, int32_t w, int32_t h)
{
    wpf_hdc *d = wpf_hdc_of(dc);
    if (!d || !d->gc || !g_wpf.dpy) return 0;
    if (w <= 0 || h <= 0) {
        XSetClipMask(g_wpf.dpy, d->gc, None);
        wpf_hdc_clip_diag("CLEAR(空矩形)", d, 0, 0, 0, 0);
        return 1;
    }
    int64_t x0 = x, y0 = y, x1 = (int64_t)x + w, y1 = (int64_t)y + h;
    if (x0 < -32768) x0 = -32768;
    if (y0 < -32768) y0 = -32768;
    if (x1 >  32767) x1 =  32767;
    if (y1 >  32767) y1 =  32767;
    if (x1 <= x0 || y1 <= y0) {
        XSetClipMask(g_wpf.dpy, d->gc, None);
        wpf_hdc_clip_diag("CLEAR(超 16 位范围)", d, x, y, w, h);
        return 1;
    }
    XRectangle r;
    r.x = (short)x0;
    r.y = (short)y0;
    r.width  = (unsigned short)(x1 - x0);
    r.height = (unsigned short)(y1 - y0);
    XSetClipRectangles(g_wpf.dpy, d->gc, 0, 0, &r, 1, Unsorted);
    wpf_hdc_clip_diag("SET", d, r.x, r.y, (int)r.width, (int)r.height);
    return 1;
}

int WpfLinuxWin32_ClearHdcClip(HDC dc)
{
    wpf_hdc *d = wpf_hdc_of(dc);
    if (!d || !d->gc || !g_wpf.dpy) return 0;
    XSetClipMask(g_wpf.dpy, d->gc, None);
    wpf_hdc_clip_diag("CLEAR", d, 0, 0, 0, 0);
    return 1;
}

// ── 【SCR-07 / c1】fontset 与 locale ─────────────────────────────────────────
// 为什么必须自己兜底 locale（主代理 Xvfb 探针实测）：
//   · 进程 locale 是 `C` 时，`XmbTextEscapement` 返回 0、`Xutf8DrawString` **一个像素都不画**；
//   · `C.UTF-8` 时 missing_charsets=0、中文正常；`zh_CN.UTF-8` 时 missing_charsets=1（缺 GBK-0）
//     但仍能画出中文。
//   ⇒ 光建 fontset 不够，必须先保证 locale 的 CODESET 是 UTF-8，否则结果是「静默不画」，
//     比 mojibake 更难查。这里 `setlocale(LC_ALL,"")` 尊重环境，不是 UTF-8 就依次回退
//     `C.UTF-8` → `zh_CN.UTF-8`（本机 `locale -a` 两条都有）。
static int wpf_text_codeset_is_utf8(const char *cs)
{
    if (!cs) return 0;
    char b[32];
    size_t i = 0;
    for (; cs[i] && i + 1 < sizeof(b); ++i) {
        char c = cs[i];
        if (c >= 'A' && c <= 'Z') c = (char)(c - 'A' + 'a');
        b[i] = c;
    }
    b[i] = '\0';
    // glibc：C.UTF-8 / zh_CN.UTF-8 都报 "UTF-8"；容忍 "utf8" 写法
    return strcmp(b, "utf-8") == 0 || strcmp(b, "utf8") == 0;
}

// 由环境（LANG/LC_*）决定 locale；不是 UTF-8 就回退到本机确定存在的两个 UTF-8 locale。
// 只跑一次（进程内结果稳定）。返回 1 = 当前 CODESET 是 UTF-8。
// ── 为什么只动 `LC_CTYPE`（修前是 `LC_ALL`）──────────────────────────────────
//   `setlocale(LC_ALL, …)` 是**进程全局副作用**：它同时改 `LC_NUMERIC`（小数点）、
//   `LC_TIME`（日期格式）、`LC_COLLATE`（排序）…… ⇒ `printf("%f")`/`strtod`/
//   `strcoll` 从这一刻起按新的 locale 解释。本函数的**唯一**目的只是让 Xlib 的
//   fontset 拿到 UTF-8 的 `CODESET`（属 `LC_CTYPE`），没有理由顺带改数字/时间格式。
//   ⇒ 只 `setlocale(LC_CTYPE, …)`；`nl_langinfo(CODESET)` 正是 CTYPE 类的查询，
//   语义不变。`XOpenIM` 的时序见 `wpf_text_locale_ensure` 的头文件声明与
//   `win32_x11.c:wpf_xim_init_once()` 的调用点（先本函数、后 `XOpenIM`）。
int wpf_text_locale_ensure(void)
{
    int ok;
    wpf_lock();
    if (!g_locale_tried) {
        static const char *const fallback[] = { "C.UTF-8", "zh_CN.UTF-8" };
        setlocale(LC_CTYPE, "");
        ok = wpf_text_codeset_is_utf8(nl_langinfo(CODESET));
        for (int i = 0; !ok && i < (int)(sizeof(fallback) / sizeof(fallback[0])); ++i) {
            if (!setlocale(LC_CTYPE, fallback[i])) continue;
            ok = wpf_text_codeset_is_utf8(nl_langinfo(CODESET));
        }
        g_locale_ok = ok;
        g_locale_tried = 1;
        if (getenv("WPF_LINUX_FONT_DIAG") || getenv("WPF_LINUX_KEY_DIAG")) {
            fprintf(stderr, "[FONT] setlocale(LC_CTYPE) -> locale=%s codeset=%s utf8=%d\n",
                    setlocale(LC_CTYPE, NULL), nl_langinfo(CODESET), ok);
            fflush(stderr);
        }
    }
    ok = g_locale_ok;
    wpf_unlock();
    return ok;
}

// 惰性建 fontset：按 Display 建一次，进程内复用；失败返回 NULL（调用方退化到 XDrawString）。
// 【SCR-07 / c2 · T3】对外暴露**同一个** fontset（头文件里声明为 `void *`）。
//   度量面（`win32_gdi_text.c`）与绘制面必须共用它：`Xutf8DrawString` 落笔用的是这个
//   fontset 的字形集合，`Xutf8TextExtents` 量的也必须是它，两者才严格一致。
void *wpf_text_fontset(void)
{
    XFontSet fs;
    if (!g_wpf.dpy) return NULL;
    if (!wpf_text_locale_ensure()) return NULL;   // locale 非 UTF-8 ⇒ 画不出来，别建

    wpf_lock();
    if (g_fs_dpy != g_wpf.dpy) {                   // 换 Display（进程内实际不会发生）
        g_fs = NULL; g_fs_tried = 0; g_fs_dpy = g_wpf.dpy;
    }
    if (!g_fs && !g_fs_tried) {
        char **missing = NULL;
        int    nmissing = 0;
        char  *def = NULL;
        g_fs_tried = 1;
        // "@im=none"：只要字体，不要输入法（否则 Xlib 会去连 IM、在无 IM 的 Xvfb 上噪声/失败）
        XSetLocaleModifiers("@im=none");
        g_fs = XCreateFontSet(g_wpf.dpy, WPF_FONTSET_BASE, &missing, &nmissing, &def);
        if (missing) XFreeStringList(missing);     // 缺字符集（如 zh_CN 缺 GBK-0）不致命：仍能画
        if (getenv("WPF_LINUX_FONT_DIAG") || getenv("WPF_LINUX_KEY_DIAG")) {
            fprintf(stderr, "[FONT] XCreateFontSet -> %s missing=%d\n",
                    g_fs ? "ok" : "FAILED（退化 XDrawString）", nmissing);
            fflush(stderr);
        }
    }
    fs = g_fs;
    wpf_unlock();
    return (void *)fs;    // 头文件里是不透明 `void *`（见 win32_gdi_dc.h 的说明）
}

// ── 【SCR-07 / c2 · T3】真文本度量：由**同一个** fontset 派生 ──────────────────────
//   为什么是"派生"而不是新建：fontset 是"服务器端字形集合"的句柄，服务器并不会把
//   `XExtentsOfFontSet` 之外的逐字形度量交给我们（Xlib 原生路线没有 FreeType/Xft 的
//   `XftTextExtents`）。所以：
//     · **整串宽度**用 `Xutf8TextExtents`（与 `Xutf8DrawString` 同一套度量 ⇒ 严格一致）；
//     · **行高/上升/下降/字符宽**用 `XExtentsOfFontSet` 的 `max_logical_extent`
//       （一个 fontset 只有"最大逻辑范围"这一个整体度量，这正是它给得出的东西）；
//     · `ave_w` 取 `max_logical_extent.width`：本机 fontset 命中的是等宽位图字体
//       （`-misc-fixed-*-ja-*-iso10646-1`），等宽下"平均宽"就是"字符格宽"。
//       ⚠️ 诚实登记：**非**等宽 fontset 下 `tmAveCharWidth` 会偏大（那是 max 宽）。
int wpf_text_measure_utf8(const char *s, int n, int *w, int *h, int *ascent)
{
    XFontSet fs = (XFontSet)wpf_text_fontset();
    if (!fs || !s || n <= 0) return 0;
    /* 【B-1】与绘制路径同一道 UTF-8 守卫：修前度量入口没有，非法字节直接进
       `Xutf8TextExtents`（未定义行为）。非法 ⇒ 返回 0，调用方保留自己的退化常数
       （与 `wpf_draw_text` 退回 8-bit 是同一口径：不拿未定义的度量去做布局）。 */
    if (!wpf_utf8_valid(s, n)) return 0;
    XRectangle ink, log;
    memset(&ink, 0, sizeof(ink));
    memset(&log, 0, sizeof(log));
    // 返回值 = 整体逻辑宽度（Xlib 文档：Xmb/Xwc/Xutf8TextExtents 的返回值就是它）
    int adv = Xutf8TextExtents(fs, s, n, &ink, &log);
    if (adv <= 0) adv = (int)log.width;
    if (w) *w = adv;
    if (h) *h = (int)log.height;
    // 单行逻辑矩形：左上角相对基线的偏移是 (x, y)，y 为负 ⇒ 上升 = -y
    if (ascent) *ascent = (int)(-log.y);
    return 1;
}

int wpf_text_font_metrics(int *height, int *ascent, int *descent, int *ave_w, int *max_w)
{
    XFontSet fs = (XFontSet)wpf_text_fontset();
    if (!fs) return 0;
    XFontSetExtents *fe = XExtentsOfFontSet(fs);
    if (!fe) return 0;
    int hgt = (int)fe->max_logical_extent.height;
    if (hgt <= 0) return 0;
    // max_logical_extent.y 是"相对基线的上边界"（负值）⇒ 上升 = -y
    int asc = (int)(-fe->max_logical_extent.y);
    if (asc < 0) asc = 0;
    if (asc > hgt) asc = hgt;
    if (height)  *height  = hgt;
    if (ascent)  *ascent  = asc;
    if (descent) *descent = hgt - asc;
    if (ave_w)   *ave_w   = (int)fe->max_logical_extent.width;
    if (max_w)   *max_w   = (int)fe->max_logical_extent.width;
    return 1;
}

// UTF-8 字节序列自检：**绘制面与度量面共用**（声明见 win32_gdi_dc.h，【B-1】提为公共）。
// 为什么需要：`wpf_utf16_to_utf8` 遇到未配对代理项时会写出 3 字节的「代理区编码」，
// 那不是合法 UTF-8，交给 `Xutf8DrawString`/`Xutf8TextExtents` 属未定义行为
// ⇒ 绘制面退回 8-bit 路径，度量面按"量不到"退化（两边口径一致）。
int wpf_utf8_valid(const char *s, int n)
{
    int i = 0;
    while (i < n) {
        unsigned char c = (unsigned char)s[i];
        int need;
        uint32_t cp;
        if (c < 0x80) { ++i; continue; }
        else if ((c & 0xE0) == 0xC0) { need = 1; cp = c & 0x1Fu; }
        else if ((c & 0xF0) == 0xE0) { need = 2; cp = c & 0x0Fu; }
        else if ((c & 0xF8) == 0xF0) { need = 3; cp = c & 0x07u; }
        else return 0;
        if (i + need >= n) return 0;                         // 尾部截断
        for (int k = 1; k <= need; ++k) {
            unsigned char cc = (unsigned char)s[i + k];
            if ((cc & 0xC0) != 0x80) return 0;
            cp = (cp << 6) | (uint32_t)(cc & 0x3F);
        }
        if ((need == 1 && cp < 0x80u) || (need == 2 && cp < 0x800u) ||
            (need == 3 && cp < 0x10000u)) return 0;          // 过长编码
        if (cp > 0x10FFFFu || (cp >= 0xD800u && cp <= 0xDFFFu)) return 0;   // 越界/代理区
        i += need + 1;
    }
    return 1;
}

int wpf_draw_text(HDC dc, int32_t x, int32_t y, const uint16_t *s, int32_t len)
{
    wpf_hdc *d = wpf_hdc_of(dc);
    if (!d || !s || !g_wpf.dpy) return 0;
    char buf[1024];
    // 截断语义（已核 `wpf_utf16_to_utf8`）：它**整码点原子写入**（`if (n + need >= outsz) break;`
    // 在写之前判），所以 1024 字节缓冲只会截在完整序列边界，不会切在多字节中间 ⇒ 这里无需再收边。
    int n = wpf_utf16_to_utf8(s, len, buf, (int)sizeof(buf));
    if (n <= 0) return 0;
    // 【SCR-07 / c3】诊断（env `WPF_LINUX_TEXT_DIAG=1`）：把真正交给 X 的 UTF-8 串打出来。
    //   这是「文件」被画过的直接证据（入口是 `DrawTextW`/`TextOutW`，落点是本函数）。
    if (getenv("WPF_LINUX_TEXT_DIAG")) {
        static int tr = 0;
        if (tr++ < 200) {
            fprintf(stderr, "[WPF_DRAW_TEXT] hdc=%p x=%d y=%d len16=%d text=\"%.*s\"\n",
                    (void *)dc, (int)x, (int)y, (int)len, n, buf);
            fflush(stderr);
        }
    }
    XSetForeground(g_wpf.dpy, d->gc, wpf_colorref_to_x(d->text_color));
    if (d->bk_mode == 1) XSetBackground(g_wpf.dpy, d->gc, wpf_colorref_to_x(d->bk_color));
    // 优先 UTF-8 路径；fontset 不可用 / 字节非法时保留原 8-bit 退化路径（文本色与 bk_mode 语义不变）。
    XFontSet fs = (XFontSet)wpf_text_fontset();
    if (fs && wpf_utf8_valid(buf, n)) {
        Xutf8DrawString(g_wpf.dpy, d->drawable, fs, d->gc, x, y, buf, n);
        return 1;
    }
    XDrawString(g_wpf.dpy, d->drawable, d->gc, x, y, buf, n);
    return 1;
}

int wpf_draw_select_object(HDC dc, HGDIOBJ obj, int kind)
{
    wpf_hdc *d = wpf_hdc_of(dc);
    if (!d) return 0;
    if (kind == 1)      d->cur_brush = (HBRUSH)obj;
    else if (kind == 2) d->cur_pen   = (HPEN)obj;
    else if (kind == 3) d->cur_font  = (HFONT)obj;
    return 1;
}

int wpf_gdi_kind(HGDIOBJ o) { wpf_gdi_obj *p = wpf_gdi_of(o); return p ? p->kind : 0; }

int wpf_draw_text_bg(HDC dc, const WPF_RECT *rc)
{
    wpf_hdc *d = wpf_hdc_of(dc);
    if (!d || !rc || d->bk_mode != 1) return 0;   // 只有 OPAQUE 才填
    return wpf_draw_fill_rect(dc, rc, d->bk_color);
}

// 【ACC-028 / K-146】给托管侧（自编 System.Drawing.Common）的查询入口：
//   `Graphics.FromHdc(hdc)` 拿到的是我们 shim 的真 HDC（绑 X11 Window+GC），
//   但 libgdiplus 的 `GdipCreateFromHDC` **不认识它** ⇒ 要转成 `FromXDrawable(drawable, display)`。
//   本函数返回该 HDC 绑定的 **X11 Drawable**，不是我们的 HDC 就返回 0。
//   【SCR-07 / c3】**离屏 DC 也要返回 drawable（Pixmap）**：
//     旧实现只返回 `d->hwnd`，而 `CreateCompatibleDC` 造的离屏 DC 的 hwnd 恒为 0
//     ⇒ 托管侧判定"不是 shim 的 HDC" ⇒ 落到 `GdipCreateFromHDC(离屏DC指针)` ⇒
//     libgdiplus 把那个 malloc 指针当 X11 XID 调 `XGetGeometry` ⇒ **原生 SIGSEGV**
//     （实测：`Graphics.FromHdcInternal(0x55555584f270)` 之后
//      `#0 XGetGeometry (libX11) / #1 GdipCreateFromHDC (libgdiplus)`）。
//     离屏 DC 的 drawable 就是它的 Pixmap（`wpf_hdc_compat` 里创建），
//     `GdipCreateFromXDrawable_linux` 对 Pixmap/Window 都接受（探针 status=0）。
void *wpf_hdc_hwnd(void *hdc)
{
    wpf_hdc *d = wpf_hdc_of((HDC)hdc);
    if (d) return (void *)(uintptr_t)(d->drawable ? d->drawable : d->pixmap);
    /* 【ACC-028 / SCR-07】**屏幕 DC 的哨兵句柄必须映射到 root，不能返回 0。**
       `GetDC(NULL)`（= 整个屏幕/桌面的 DC）在 `win32_misc.c` 里返回哨兵 `0x0001`
       （语义："这个后端没有真的 GDI 屏幕 DC"）。这个哨兵**不在** g_hdcs 表里 ⇒ 旧实现
       返回 NULL ⇒ 托管侧 `System.Drawing.Common.Graphics.FromHdc` 判定"不是 shim 的
       HDC" ⇒ 落到 `GdipCreateFromHDC(0x1)` ⇒ libgdiplus 把 0x1 当 `GpGraphics*` 解引用
       ⇒ **原生 SIGSEGV**（实测：WinFormsBasics 在 map 后约 1 s 崩在这条路上，
       `[SDC] FromHdc hdc=0x1 hwndOfShim=0x0` 之后进程消失，窗口随之销毁 ⇒ 抓帧必失败）。
       Win32 语义里屏幕 DC 画到的就是桌面 ⇒ 这里把它映射成 **root 窗口**：
       托管侧于是走 `FromHwnd(root)` ⇒ `GdipCreateFromXDrawable(root)`，安全且有语义。
       ⚠️ 只认哨兵值 0x1（见 `WPF_FAKE_DC`），其它非法 HDC 仍然返回 0（如实失败）。 */
    if ((uintptr_t)hdc == 1 && g_wpf.dpy && g_wpf.root)
        return (void *)(uintptr_t)g_wpf.root;
    return NULL;
}

// 【SCR-07 / c3】给托管侧 `System.Drawing.Common` 的**反向映射**入口：
//   按 X11 Drawable（Window 或 Pixmap）取一个 shim HDC（没有就建一个只服务该 drawable 的）。
//   用途：`Graphics` 在 Unix 上包的是 libgdiplus 的 `GpGraphics*`，它自己的 HDC 就是
//   那个指针（`GdipGetDC` 返回同一个地址）——交给 shim 的 GDI 入口（`DrawTextW`/`FillRect`）
//   是认不出来的。托管侧因此在本函数上把 drawable 换回真 HDC：
//     `Graphics.GetHdcContext()` / `GetHdcCtx()` / `GetHdc()` ⇒ 本函数。
//   这样 `TextRenderer`、`ControlPaint` 等"GDI 撒在 GDI+ Graphics 上"的路径才落得到
//   同一个 X11 surface（菜单项文字就是这条路径）。
//   安全：只按精确 drawable 匹配已有 HDC；新建的 HDC 只含 drawable+GC，不绑定窗口尺寸语义。
void *WpfLinuxWin32_HdcForDrawable(void *drawable)
{
    Drawable dr = (Drawable)(uintptr_t)drawable;
    if (!dr || !g_wpf.dpy) return NULL;
    /* 【B-1】find-or-create 必须在**同一个**临界区：修前先 `wpf_unlock()` 再
       `wpf_hdc_new()` ⇒ 两个线程同时进来会各建一份指向同一 drawable 的 HDC
       （`g_hdcs` 里两份、GC 两份，销毁/复用不唯一；命中哪一份看线程时序）。
       `wpf_hdc_new()` 内部取的是同一把可重入锁 ⇒ 持锁调用安全。 */
    wpf_lock();
    for (wpf_hdc *h = g_hdcs; h; h = h->next) {
        if (h->drawable == dr) { wpf_unlock(); return h; }
    }
    wpf_hdc *h = wpf_hdc_new();
    if (!h) { wpf_unlock(); return NULL; }
    h->drawable = dr;
    Window root; int x = 0, y = 0; unsigned w = 0, hh = 0, bw = 0, depth = 0;
    if (!XGetGeometry(g_wpf.dpy, dr, &root, &x, &y, &w, &hh, &bw, &depth)) {
        /* 【B-1】修前：失败仍返回 HDC 且 w/h 留在 0（调用方按 0x0 画 ⇒ 静默丢内容）。
           如实失败：把刚建的表项/GC 销毁干净再返回 NULL（不返回半残对象）。 */
        if (getenv("WPF_LINUX_KEY_DIAG"))
            fprintf(stderr, "[GDI] HdcForDrawable: XGetGeometry(0x%lx) 失败 -> NULL\n",
                    (unsigned long)dr);
        wpf_hdc_destroy(h);
        wpf_unlock();
        return NULL;
    }
    h->width = (int32_t)w; h->height = (int32_t)hh;
    if (!wpf_hdc_make_gc(h)) { wpf_hdc_destroy(h); wpf_unlock(); return NULL; }
    wpf_unlock();
    return h;
}

// 同理：返回该 HDC 的 X11 Drawable（离屏 DC 时是 Pixmap）
void *wpf_hdc_drawable(void *hdc)
{
    wpf_hdc *d = wpf_hdc_of((HDC)hdc);
    return d ? (void *)(uintptr_t)d->drawable : NULL;
}

HGDIOBJ wpf_gdi_new_brush(uint32_t colorref) { return (HGDIOBJ)wpf_gdi_alloc(1, colorref, 0, 0); }
HGDIOBJ wpf_gdi_new_pen(uint32_t colorref, int32_t width, int style) { return (HGDIOBJ)wpf_gdi_alloc(2, colorref, width, style); }
uint32_t wpf_gdi_color(HGDIOBJ o, uint32_t dflt) { wpf_gdi_obj *p = wpf_gdi_of(o); return p ? p->color : dflt; }

// ── 【清算 / K-201】`BitBlt` —— 用 X11 的 `XCopyArea` 真实现 ────────────────────
//   `BitBlt(HDC hdcDest, int x, int y, int w, int h, HDC hdcSrc, int x1, int y1, DWORD rop)`
//   我们的 HDC 背后就是 X11 `Window`/`Pixmap` + `GC`（K-144）⇒ 直接 `XCopyArea`。
//   只支持 `SRCCOPY`(0x00CC0020) 与其等价 ROP；其它 ROP 返回 FALSE（不猜）。
BOOL BitBlt(HDC hdcDest, int32_t x, int32_t y, int32_t w, int32_t h,
            HDC hdcSrc, int32_t x1, int32_t y1, uint32_t rop)
{
    /* 【K-914】诊断：`BitBlt` 是否被调用（WPF 软件渲染的输出路径） */
    if (getenv("WPF_LINUX_BITBLT_DIAG")) {
        static int n = 0;
        if (n++ < 40)
            fprintf(stderr, "[BITBLT] dst=%p src=%p %dx%d at %d,%d rop=0x%x\n",
                    (void *)hdcDest, (void *)hdcSrc, w, h, x, y, rop);
        fflush(stderr);
    }
    wpf_hdc *d = wpf_hdc_of(hdcDest);
    wpf_hdc *s = wpf_hdc_of(hdcSrc);
    if (!d || !s || w <= 0 || h <= 0) return 0;
    if (rop != 0x00CC0020u) return 0;   // 只做 SRCCOPY
    Drawable src = s->drawable ? s->drawable : s->pixmap;
    Drawable dst = d->drawable ? d->drawable : d->pixmap;
    if (!src || !dst) return 0;
    if (g_wpf.dpy) {
        XCopyArea(g_wpf.dpy, src, dst, d->gc, x1, y1, (unsigned)w, (unsigned)h, x, y);
        XFlush(g_wpf.dpy);
        return 1;
    }
    return 0;
}

// ── 【清算 / K-202】`GdipCreateHICONFromBitmap` —— 如实降级，但**必须导出** ─────
//   它是 GDI+ 的函数（`gdiplus.dll`），签名 `GpStatus GdipCreateHICONFromBitmap(GpBitmap*, HICON*)`。
//   **为什么不做真实现**：参数 `GpBitmap*` 是 **libgdiplus 的内部结构**（不是 Win32 的 HBITMAP），
//   它的像素数据布局没有公开文档；而 HICON 在 Linux 上也没有对应物（图标是窗口管理器的事）。
//   ⇒ 要把 bitmap 像素取出来需要 `GdipGetImageWidth/Height` + `GdipBitmapLockBits`
//     （这两个 libgdiplus 都有），再做一张 X11 `Pixmap` —— **技术上可行，但收益极低**：
//     本仓没有任何调用方（`grep` 上游无引用），且 WPF 的图标走 `BitmapFrame`/`IconBitmapDecoder`，
//     不走这条 GDI+ 路径。
//   **⇒ 折中：导出 + 返回 `GdiplusNotImplemented(1)`**，
//     这满足「不可实现路径必须返回明确错误码」的硬约束，也不会让调用方崩。
//   如果将来真需要：`GdipGetImageWidth` + `GdipBitmapLockBits` 取像素 → `XCreatePixmap` +
//   `XPutImage` → 把 Pixmap 当 HICON 返回（本 shim 的 HICON 约定本来就是 X11 Pixmap）。
int32_t GdipCreateHICONFromBitmap(void *bitmap, void **hIcon)
{
    (void)bitmap;
    if (hIcon) *hIcon = NULL;
    return 1;   // GdiplusNotImplemented
}

// ── 【K-339】`WpfLinuxWin32_DrawImage` —— 把一块 BGRA 像素贴到 DC 上 ───────────
//   用途：`BufferedGraphics.RenderInternal` 的实现（K-330/K-338）。
//   WinForms 的双缓冲把内容画到成员的 `Bitmap`（`membmp`）里，最后一步要"贴到屏幕"。
//   原实现（Unix 后端）是 `throw new NotImplementedException()`（K-330），
//   而 Windows 版走 `BitBlt`。**本函数就是那个缺失的"贴图"动作**。
//
//   为什么不用逐像素 `SetPixelV`：640×460 = 29 万次 P/Invoke，太慢。
//   这里用 `XCreateImage` + `XPutImage` **一次**把整块贴上去。
//
//   参数：
//     dc     目标 DC（`0x1` 这种伪句柄也行 —— `wpf_hdc_of` 会解析，与 `FillRect` 一致）
//     x,y    目标左上角
//     w,h    图像尺寸
//     bgra   像素数据，**每像素 4 字节，顺序 B,G,R,A**（与 `Format32bppArgb` 在
//            小端机上的内存布局一致）
//     stride 行字节数（可 > w*4，支持 padding）
//   返回 1 成功，0 失败。
int WpfLinuxWin32_DrawImage(HDC dc, int32_t x, int32_t y, int32_t w, int32_t h,
                            const void *bgra, int32_t stride)
{
    wpf_hdc *d = wpf_hdc_of(dc);
    if (!d || !bgra || !g_wpf.dpy || w <= 0 || h <= 0 || stride < w * 4) return 0;
    if (!d->drawable) return 0;

    // XCreateImage 要求数据生命周期覆盖 XPutImage；这里**不复制**（直接引用），
    // 调用方保证在 XPutImage 返回前不释放（`LockBits` 的 finally 在之后才 Unlock）。
    // `wpf_global` 里没有 visual/depth 字段（K-340），从 screen 取默认值。
    Visual *visual = DefaultVisual(g_wpf.dpy, g_wpf.screen);
    int depth = DefaultDepth(g_wpf.dpy, g_wpf.screen);
    XImage *img = XCreateImage(g_wpf.dpy, visual, (unsigned)depth, ZPixmap,
                               0, (char *)bgra, (unsigned)w, (unsigned)h,
                               32, (int)stride);
    if (!img) return 0;

    XPutImage(g_wpf.dpy, d->drawable, d->gc, img, 0, 0, x, y, (unsigned)w, (unsigned)h);
    // XCreateImage 不拥有 data（data 是我们传进去的），但会分配 XImage 结构本身。
    // 用 `img->data = NULL` 再 XDestroyImage，避免它 free 掉调用方的缓冲区。
    img->data = NULL;
    XDestroyImage(img);
    return 1;
}
