// 【ACC-028 / K-144】真 HDC —— 见 win32_gdi_dc.c 的说明。
// 对外**只用不透明指针** + 绘制函数，避免调用方 include `win32_internal.h`
//（`win32_abi.h` 与 `win32_internal.h` 对 `DefWindowProcW` 的声明不同，同时包含会冲突）。
#ifndef WPF_GDI_DC_H
#define WPF_GDI_DC_H

#include "win32_abi.h"

typedef struct wpf_hdc wpf_hdc;        // 不透明：定义在 .c 里

wpf_hdc *wpf_hdc_get(HWND hwnd);       // 拿/建窗口 HDC；失败 NULL
wpf_hdc *wpf_hdc_compat(HDC src);      // 离屏 HDC
wpf_hdc *wpf_hdc_of(HDC dc);           // HDC → 结构；不是我们的返回 NULL
void     wpf_hdc_release(wpf_hdc *h);  // XFlush（不清缓存）
void     wpf_hdc_destroy(wpf_hdc *h);
void     wpf_hdc_destroy_all(void);

// ── 绘制（都接受 HDC，内部转结构；不是我们的 HDC 就静默 no-op）────────────────
int      wpf_draw_fill_rect(HDC dc, const WPF_RECT *rc, uint32_t colorref);
int      wpf_draw_frame_rect(HDC dc, const WPF_RECT *rc, uint32_t colorref);
int      wpf_draw_line(HDC dc, int32_t x1, int32_t y1, int32_t x2, int32_t y2, uint32_t colorref);
int      wpf_draw_text(HDC dc, int32_t x, int32_t y, const uint16_t *s, int32_t len);
int      wpf_draw_text_bg(HDC dc, const WPF_RECT *rc);   // OPAQUE 背景填充
int      wpf_draw_set_text_color(HDC dc, uint32_t colorref);   // 返回 1=成功
int      wpf_draw_set_bk_color(HDC dc, uint32_t colorref);
int      wpf_draw_set_bk_mode(HDC dc, int mode);
int      wpf_draw_flush(HDC dc);
int      wpf_draw_select_object(HDC dc, HGDIOBJ obj, int kind);   // 1=brush 2=pen 3=font
int      wpf_gdi_kind(HGDIOBJ o);

// ── 【K-1530】GDI+ 侧轴对齐 clip → shim HDC 的投影（实现/契约见 win32_gdi_dc.c）─────
//   `WpfLinuxWin32_SetHdcClipRect(hdc, x, y, w, h)`：w/h <= 0 = 清空 clip（空矩形约定）；
//   `WpfLinuxWin32_ClearHdcClip(hdc)`：恢复无裁剪（`ReleaseHdc*`/`Dispose` 时调用）。
//   非本 shim 的 HDC 返回 0（调用方静默降级）；非恒等 Transform 由 SDC 传**四角映射后的
//   轴对齐包围盒**（近似：可能多画一圈，不会少画；不是精确仿射）。
int      WpfLinuxWin32_SetHdcClipRect(HDC dc, int32_t x, int32_t y, int32_t w, int32_t h);
int      WpfLinuxWin32_ClearHdcClip(HDC dc);

uint32_t wpf_colorref_to_x(uint32_t colorref);                 // 0x00BBGGRR → 0xRRGGBB
int      wpf_utf16_to_utf8(const uint16_t *s, int32_t len, char *out, int outsz);

// ── 【SCR-07 / c2】T3：Xlib fontset 的**唯一**持有者 + 由它派生的真文本度量 ──────────
//   为什么访问器放在这里：`win32_gdi_text.c`（GDI 度量面）必须和 `win32_gdi_dc.c`
//   （绘制面）用**同一个** fontset —— 否则「量出来的宽度」与「画出来的位置」不一致，
//   `DT_CENTER` 会按一个宽度算位置、按另一个宽度落笔（本轮 T3 要消掉的正是这个）。
//   ⇒ 这里只暴露访问器，**不**允许在任何别处再 `XCreateFontSet` 第二个 fontset。
//   返回 `void *` 而不是 `XFontSet`：本头文件只包含 `win32_abi.h`（不引 Xlib 头），
//   调用方只需要把它原样传回给 `wpf_text_measure_utf8` 之类，不需要它的内部类型。
void *wpf_text_fontset(void);                            // NULL = 不可用（调用方退常数）
// 量一段 **UTF-8** 文本（不含结尾 0）：成功返回 1 并写
//   `*w`=整体逻辑宽、`*h`=整体逻辑高、`*ascent`=该串**自己的**基线以上高度
//   （三者都直接来自 `Xutf8TextExtents` 的 logical 矩形 ⇒ 与 `Xutf8DrawString` 落笔严格同源）。
// 任一 out 指针可为 NULL。fontset 不可用 / 空串返回 0（**不写** out，调用方保留退化常数）。
int   wpf_text_measure_utf8(const char *s, int n, int *w, int *h, int *ascent);
// 量「字体级」度量（fontset 的逻辑范围，见实现注释）：
//   `height`=行高、`ascent`=基线以上、`descent`=基线以下、
//   `ave_w`=平均字符宽（fontset 只给 max 逻辑宽，等宽字体下二者相等，见注释）、
//   `max_w`=最大字符宽。成功返回 1；不可用返回 0。
int   wpf_text_font_metrics(int *height, int *ascent, int *descent, int *ave_w, int *max_w);
// 【B-1】UTF-8 字节序列校验（1 = 合法）。**绘制面与度量面共用同一份**：
//   `wpf_draw_text` 用它决定是否走 `Xutf8DrawString`（非法就退 8-bit），
//   `wpf_text_measure_utf8` 用它决定是否走 `Xutf8TextExtents`（非法就按"量不到"退化）。
//   修前它只是 `win32_gdi_dc.c` 里的 static ⇒ 度量入口没有守卫，非法字节
//   （`wpf_utf16_to_utf8` 对未配对代理项写出的 3 字节序列）会直接进 Xlib（未定义行为）。
int   wpf_utf8_valid(const char *s, int n);
// 【B-1 / locale 时序】把 `LC_CTYPE` 兜底到 UTF-8 locale（只跑一次，幂等）。
//   为什么要在 `win32_x11.c` 的 `XOpenIM` **之前**调：Xlib 的 locale 是进程全局的，
//   `XOpenIM` 按当时 locale 协商编码；修前该兜底在 fontset 首次使用时才惰性跑
//   ⇒ `XOpenIM` 可能先于它 ⇒ IM 以 "C" locale 建立。暴露本函数让 XIM 初始化先把顺序定死。
//   返回 1 = 当前 CODESET 是 UTF-8。**只动 `LC_CTYPE`**（见实现里为什么不是 LC_ALL）。
int   wpf_text_locale_ensure(void);

// GDI 对象（brush/pen）—— 只需记住颜色
typedef struct wpf_gdi_obj_opaque wpf_gdi_obj_opaque;
HGDIOBJ  wpf_gdi_new_brush(uint32_t colorref);
HGDIOBJ  wpf_gdi_new_pen(uint32_t colorref, int32_t width, int style);
uint32_t wpf_gdi_color(HGDIOBJ o, uint32_t dflt);

#endif
