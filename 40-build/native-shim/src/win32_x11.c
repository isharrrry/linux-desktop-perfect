// WPF-on-Linux · M7b · X11 后端与事件翻译
//
// ── 职责边界 ──────────────────────────────────────────────────────────────
//   本文件是 shim 里**唯一**碰 Xlib 的地方。它负责两件事：
//     1. 把 Win32 的窗口生命周期映射到 X11（建/销/映射/移动/改标题/属性）；
//     2. 把 XEvent 翻译成 MSG（按键、指针、尺寸、曝光、关闭、销毁）。
//   消息**入队**这步不在这里做（在 win32_msg.c），这里只产出 MSG。
//
// ── 线程模型（重要，且是刻意的）──────────────────────────────────────────
//   Xlib 的连接对象不是线程安全的。本 shim 的规则：
//     · 「X 连接所有者线程」= 第一个调用 wpf_x11_ensure() 的线程。窗口创建、
//       XNextEvent、XFlush 只允许发生在它上面。
//     · 其它线程只能走 PostMessage（纯内存队列 + 写 self-pipe），不碰 X。
//   WPF 的一个 UI 线程 + 若干后台线程调用 Dispatcher.BeginInvoke 正是这个形状。
//   如果将来出现多 UI 线程，需要改成每线程一个 X 连接——已登记为限制。
//
// ── 无 X server 时 ────────────────────────────────────────────────────────
//   XOpenDisplay 失败 → wpf_x11_ensure() 返回 0，错误文案存 g_wpf.dpy_error。
//   所有需要 X 的 API 都据此返回明确的失败码（NULL / FALSE / 0），**不伪造**。
//   纯消息泵（PostMessage/GetMessage/SetTimer）在无 X 时仍然可用，这是刻意的：
//   Dispatcher 的队列调度不依赖窗口系统。

#define _GNU_SOURCE
#include "win32_internal.h"
#include "win32_gdi_dc.h"   // 【B-1 / locale 时序】wpf_text_locale_ensure()：XOpenIM 之前定 locale

#include <X11/Xatom.h>
#include <X11/Xutil.h>
#include <X11/cursorfont.h>
#include <stdio.h>
#include <stdarg.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

// ── Xlib 的线程安全：两道防线 ─────────────────────────────────────────────
// 【问题】Xlib/xcb 的连接对象**不是**线程安全的。本轮实测踩到（而且在
//   `dotnet test --logger console;verbosity=detailed` 下必现、默认 verbosity 下
//   偶现 —— 典型的数据竞争特征）：
//     [xcb] Unknown sequence number while processing queue
//     [xcb] Most likely this is a multi-threaded client and XInitThreads has not been called
//     dotnet: ../../src/xcb_io.c:278: poll_for_event: Assertion `!xcb_xlib_threads_sequence_lost' failed.
//   → 测试宿主**进程 abort**（不是用例失败）。
//   触发它的是真实的 WPF 行为：`HwndWrapper` 的**终结器**会在终结器线程上走
//   `Dispose` 路径，而 UI 线程同时在泵里调 XPending/XNextEvent；两个线程
//   共用同一个 Display。
//
// 【防线 1：XInitThreads】在 .so 被 dlopen 的那一刻就调用（constructor），
//   保证它早于本模块的任何 Xlib 调用、也早于 XOpenDisplay。XInitThreads 让
//   libX11 内部为每个 Display 加锁，这是 libX11 官方给出的多线程用法。
//   用 constructor 而**不是**放在 wpf_x11_ensure 里：后者可能晚于别的 Xlib
//   调用（例如测试进程先探测过 DISPLAY），而 man page 明确要求 XInitThreads
//   必须"在任何其它 Xlib 函数之前"调用。
//
// 【防线 2：自己的 xlock】即使 XInitThreads 因故没生效（返回 0），
//   本 shim 的所有 Xlib 调用也都串行化：`wpf_x11_ensure` 之后任何触碰 X 的
//   入口（建/销/映射/移动/标题/取属性/XPending/XNextEvent/XFlush）都必须
//   持 xlock。**只保护本 shim 自己的调用**——别的库用自己的连接，互不影响。
//   刻意与 g_wpf.lock 分开：xlock 是"短临界区、只包 Xlib"，g_wpf.lock 是状态锁，
//   两者混用会把"调用托管窗口过程"这段也圈进去（那是必须放锁的）。
static pthread_mutex_t g_xlock = PTHREAD_MUTEX_INITIALIZER;
#define XLOCK()   pthread_mutex_lock(&g_xlock)

// ── XIM（输入法）接入：D-014 的第一步 ───────────────────────────────────────
// 【为什么是 XIM 而不是 ibus】XIM 是 X11 自带的输入法协议（`Xlib` 里就有 XOpenIM/XCreateIC），
//   不需要 D-Bus daemon；ibus/ibus-xim 只是"实现 XIM 的服务器之一"。本 shim 先接 XIM 这条腿：
//   · `XOpenIM` 成功 ⇒ 说明**当前环境有输入法服务器**（没有时返回 NULL，如实记录）；
//   · 每个顶层窗口建立自己的 IC（输入上下文），焦点切换时 Set/UnsetICFocus；
//   · 事件泵对收到的每个 X 事件先过一遍 `XFilterEvent`（被 IM 消费的事件不再翻译成键盘消息）。
//   ⚠️ 还没做的一层：IC 的预编辑/提交回调 → `WM_IME_*` 消息（WPF 的 Ime 路径要这些消息）。
//   这一层依赖具体 IM 服务器的协议细节，见 70-operate 的 D-014。
#include "win32_imm.h"

// 【ACC-017 / K-079】IME commit 的字符由 IMM32 层投递（它知道当前绑定的 hwnd）
extern void wpf_imm_post_char(uint16_t ch);
extern void wpf_imm_bind_hwnd(void *hwnd);
// 【ACC-017 / K-091】IBus D-Bus 客户端（win32_ibus.c）—— 我们的正路，XIM 那条已证不通（K-087/K-089）
extern int  wpf_ibus_init(void);
extern int  wpf_ibus_available(void);
extern void wpf_ibus_pump(void);
extern int  wpf_ibus_process_key(unsigned int keyval, unsigned int keycode, unsigned int state, unsigned int *out_keyval);
extern int  wpf_ibus_is_composing(void);
static XIM  g_xim = NULL;
static int  g_xim_inited = 0;
static XIC  g_xic = NULL;          // 当前窗口的输入上下文（有 IM 服务器时才有）
static int  g_xic_created = 0;     // 统计：本进程建过几个 IC（判据读数用）
static Window g_xic_window = None;

static void wpf_xim_init_once(void)
{
    if (g_xim_inited) return;
    g_xim_inited = 1;
    if (!g_wpf.dpy) return;
    /* 【B-1 / locale 时序】**Xlib 的 locale 是进程全局的，`XOpenIM` 必须跑在 `setlocale` 之后**
       （否则 IM 按 "C" locale 协商编码，中文输入拿到的不是 UTF-8）。
       修前 text 面的 locale 兜底是惰性的（第一次建 fontset 时）⇒ 顺序不确定：
       若 `XOpenIM` 先跑，之后 fontset 才把 locale 改成 UTF-8，IM 会话已经建错了。
       这里显式先跑 `wpf_text_locale_ensure()`（只动 LC_CTYPE、只跑一次、幂等）。 */
    (void)wpf_text_locale_ensure();
    // 【ACC-017 / K-079】**必须把 XMODIFIERS 传进去**。
    //   传空串时 XNQueryInputStyle 只返回 2 个 style（PreeditNone/StatusNone + PreeditNothing/StatusNothing），
    //   传 "@im=ibus" 才看得到全部 6 个（含 PreeditCallbacks）。之前"ibus 不支持 callbacks"是观测假象。
    {
        const char *mods = getenv("XMODIFIERS");
        XSetLocaleModifiers(mods ? mods : "@im=ibus");
    }
    g_xim = XOpenIM(g_wpf.dpy, NULL, NULL, NULL);
    wpf_imm_set_available(g_xim != NULL);   // 【ACC-017】IMM32 层据此决定 ImmGetContext 返回 NULL 还是 HIMC
    if (getenv("WPF_LINUX_KEY_DIAG")) {
        fprintf(stderr, "[XIM] XOpenIM => %s（XMODIFIERS=%s）\n",
                g_xim ? "ok" : "NULL（无输入法服务器）",
                getenv("XMODIFIERS") ? getenv("XMODIFIERS") : "(unset)");
        fflush(stderr);
    }
}

// 【ACC-017 / K-079】从被 IME 消费的键事件里取出**已上屏**的字符串并投给窗口。
//   关键：`Xlib` **没有 commit 回调**（只有 PreeditStart/Done/Draw/Caret 四个 preedit 回调），
//   commit 串**只能**通过 `Xutf8LookupString`/`XmbLookupString` 在 `XFilterEvent` 之后拿到。
//   ⇒ 所以 `XFilterEvent` 返回 True 之后**不能直接 continue**，必须先来这里取一次。
static void wpf_xim_commit(XEvent *ev)
{
    if (g_xic == NULL || ev == NULL) return;
    char buf[256];
    KeySym ks = 0;
    Status st = 0;
    int n = Xutf8LookupString(g_xic, &ev->xkey, buf, sizeof(buf) - 1, &ks, &st);
    if (n <= 0) return;
    if (st != XLookupChars && st != XLookupBoth) return;   // 只有这两个状态携带 commit 串
    buf[n] = 0;
    // UTF-8 → UTF-16（手写解码，不依赖 locale/iconv），代理对分两次投 WM_CHAR
    const unsigned char *p = (const unsigned char *)buf;
    int posted = 0;
    while (*p) {
        uint32_t cp;
        if (*p < 0x80) { cp = *p++; }
        else if ((*p & 0xE0) == 0xC0) { if (!p[1]) break; cp = (uint32_t)(p[0] & 0x1F) << 6 | (p[1] & 0x3F); p += 2; }
        else if ((*p & 0xF0) == 0xE0) { if (!p[1] || !p[2]) break; cp = (uint32_t)(p[0] & 0x0F) << 12 | (uint32_t)(p[1] & 0x3F) << 6 | (p[2] & 0x3F); p += 3; }
        else if ((*p & 0xF8) == 0xF0) { if (!p[1] || !p[2] || !p[3]) break; cp = (uint32_t)(p[0] & 0x07) << 18 | (uint32_t)(p[1] & 0x3F) << 12 | (uint32_t)(p[2] & 0x3F) << 6 | (p[3] & 0x3F); p += 4; }
        else { p++; continue; }
        if (cp <= 0xFFFF) { wpf_imm_post_char((uint16_t)cp); posted++; }
        else { cp -= 0x10000; wpf_imm_post_char((uint16_t)(0xD800 + (cp >> 10))); wpf_imm_post_char((uint16_t)(0xDC00 + (cp & 0x3FF))); posted += 2; }
    }
    if (posted && getenv("WPF_LINUX_KEY_DIAG")) {
        fprintf(stderr, "[XIM] commit：%d 个码元（status=%d）\n", posted, (int)st);
        fflush(stderr);
    }
}

int wpf_xim_available(void) { wpf_xim_init_once(); return g_xim != NULL; }
int wpf_xim_ic_count(void) { return g_xic_created; }

// ── 【ACC-017 / D-014 第三层】XIM 预编辑回调 → IMM32 缓冲 → WM_IME_* ─────────────
//   为什么用 XIMPreeditCallbacks：当前 IC 原先选的是 XIMPreeditNothing，
//   那个样式下 IME **不把预编辑字符串交给我们**，所以永远拿不到预编辑。
//   要拿就必须选 XIMPreeditCallbacks 并注册四个回调。

// 把 XIMText 转成 UTF-16（WPF 的 ImmGetCompositionString 要 UTF-16）
static int wpf_xim_text_to_utf16(const XIMText *t, uint16_t *out, int cap)
{
    if (!t) return 0;
    int n = 0;
    if (t->encoding_is_wchar) {
        const wchar_t *w = t->string.wide_char;
        if (!w) return 0;
        for (int i = 0; i < (int)t->length && n < cap; ++i) {
            unsigned long cp = (unsigned long)w[i];        // Linux wchar_t 是 32 位（UCS-4）
            if (cp < 0x10000) out[n++] = (uint16_t)cp;
            else if (n + 1 < cap) {                        // 代理对
                cp -= 0x10000;
                out[n++] = (uint16_t)(0xD800 + (cp >> 10));
                out[n++] = (uint16_t)(0xDC00 + (cp & 0x3FF));
            }
        }
    } else {
        const unsigned char *m = (const unsigned char *)t->string.multi_byte;
        if (!m) return 0;
        int i = 0;
        while (i < (int)t->length && n < cap) {
            unsigned long cp = m[i];
            if (cp < 0x80) ++i;
            else if ((cp & 0xE0) == 0xC0 && i + 1 < (int)t->length) { cp = ((cp & 0x1F) << 6) | (m[i+1] & 0x3F); i += 2; }
            else if ((cp & 0xF0) == 0xE0 && i + 2 < (int)t->length) { cp = ((cp & 0x0F) << 12) | ((m[i+1] & 0x3F) << 6) | (m[i+2] & 0x3F); i += 3; }
            else if ((cp & 0xF8) == 0xF0 && i + 3 < (int)t->length) { cp = ((cp & 0x07) << 18) | ((m[i+1] & 0x3F) << 12) | ((m[i+2] & 0x3F) << 6) | (m[i+3] & 0x3F); i += 4; }
            else { ++i; continue; }
            if (cp < 0x10000) out[n++] = (uint16_t)cp;
            else if (n + 1 < cap) { cp -= 0x10000; out[n++] = (uint16_t)(0xD800 + (cp >> 10)); out[n++] = (uint16_t)(0xDC00 + (cp & 0x3FF)); }
        }
    }
    return n;
}

static void wpf_xim_preedit_start_cb(XIC ic, XPointer cd, XPointer calldata)
{ (void)ic; (void)cd; (void)calldata; wpf_imm_preedit_start(); }

static void wpf_xim_preedit_draw_cb(XIC ic, XPointer cd, XPointer calldata)
{
    (void)ic; (void)cd;
    const XIMText *t = (const XIMText *)calldata;
    uint16_t buf[1024];
    int n = wpf_xim_text_to_utf16(t, buf, 1024);
    wpf_imm_preedit_update(buf, n, n);      // 光标放末尾（够 WPF 画原位预编辑）
}

static void wpf_xim_preedit_done_cb(XIC ic, XPointer cd, XPointer calldata)
{
    (void)ic; (void)cd;
    // 标准 Xlib 里**没有** XNDoneCallback（只有 Start/Done/Draw 三个）。
    // 按 XIM 规范，提交的字符串是从 PreeditDone 的 call_data（XIMText*）带过来的：
    //   非空 ⇒ 这是一次"提交"（先把预编辑结束掉，再把文本交给 WPF）；
    //   空   ⇒ 只是预编辑结束（取消或切换）。
    const XIMText *t = (const XIMText *)calldata;
    wpf_imm_preedit_done();
    if (t) {
        uint16_t buf[1024];
        int n = wpf_xim_text_to_utf16(t, buf, 1024);
        if (n > 0) wpf_imm_commit(buf, n);
    }
}

// 给输入焦点窗口建 IC 并 SetICFocus（D-014 第二步）。
//   没有 IM 服务器时 g_xim == NULL ⇒ 整段 no-op（本机就是这种情况，判据读数如实）。
void wpf_xim_attach_ic(Window w)
{
    wpf_xim_init_once();
    if (g_xim == NULL || w == None) return;
    if (g_xic != NULL && g_xic_window == w) { XSetICFocus(g_xic); return; }
    if (g_xic != NULL) { XUnsetICFocus(g_xic); XDestroyIC(g_xic); g_xic = NULL; }
    XIMStyles *styles = NULL;
    char *imErr = XGetIMValues(g_xim, XNQueryInputStyle, &styles, NULL);
    if (imErr != NULL || styles == NULL) {
        if (getenv("WPF_LINUX_KEY_DIAG"))
            fprintf(stderr, "[XIM] XGetIMValues 失败 err=%s styles=%p\n", imErr ? imErr : "(null)", (void *)styles);
        if (getenv("WPF_LINUX_KEY_DIAG")) fflush(stderr);
        return;
    }
    if (getenv("WPF_LINUX_KEY_DIAG")) {
        fprintf(stderr, "[XIM] 支持 %d 种样式：", styles->count_styles);
        for (unsigned short i2 = 0; i2 < styles->count_styles && i2 < 12; ++i2)
            fprintf(stderr, " 0x%lx", (unsigned long)styles->supported_styles[i2]);
        fprintf(stderr, "\n"); fflush(stderr);
    }
    XIMStyle want = 0;
    // 【ACC-017 / K-080】**优先级反过来了：先要 XIMPreeditNothing，不再追求 callbacks。**
    //   理由（子代理实测）：
    //     1. Xlib **没有 commit 回调** —— 上屏字符串只能靠 `Xutf8LookupString` 在 `XFilterEvent` 之后取，
    //        与用哪个 preedit style **无关**。
    //     2. ibus 虽然**列出**了 `XIMPreeditCallbacks`(0x402/0x202)，但 **XCreateIC 建不出来**
    //        （原来那段代码就是在 0x402 上 NULL 之后**直接 return、没有降级** ⇒ `g_xic` 永远是 NULL
    //        ⇒ `XFilterEvent` 不生效 ⇒ commit 永远拿不到。这是 ACC-017 一直不通的真因）。
    //     3. 而 `XIMPreeditNothing`(0x408) 下 **ibus 自己画浮动候选窗**，用户照样看得见候选词。
    //   Wine 的 `winex11.drv/xim.c` 也是这个思路：要 callbacks 拿不到就 `input_style = input_style_fallback`。
    // 【ACC-017 / K-083】**改回优先 `XIMPreeditCallbacks`**。
    //   理由（K-082 实测）：`XIMPreeditNothing`(0x408) 下 ibus 的 XIM 前端**把原始键原样透传**
    //   （我们拿到的是 `n i h a o space`，不是「你好」）—— 它只在 callbacks 样式下才拦截按键做转换。
    //   之前 0x402 建不起来很可能是 **gdm 用户的 ibus 抢占** 导致的（K-081 已实测：清掉后
    //   `XOpenIM` 立刻从 NULL 变 ok），所以现在值得重试。
    int with_callbacks = 0;
    for (unsigned short i = 0; i < styles->count_styles; ++i) {
        if (styles->supported_styles[i] == (XIMPreeditCallbacks | XIMStatusNothing)) { want = styles->supported_styles[i]; with_callbacks = 1; break; }
    }
    if (want == 0) {   // 退一步：带 StatusCallbacks 的 callbacks
        for (unsigned short i = 0; i < styles->count_styles; ++i) {
            if (styles->supported_styles[i] & XIMPreeditCallbacks) { want = styles->supported_styles[i]; with_callbacks = 1; break; }
        }
    }
    if (want == 0) {   // 再退：PreeditNothing（透传原始键，但至少能跑）
        for (unsigned short i = 0; i < styles->count_styles; ++i) {
            if (styles->supported_styles[i] == (XIMPreeditNothing | XIMStatusNothing)) { want = styles->supported_styles[i]; break; }
        }
    }
    if (want == 0) {
        for (unsigned short i = 0; i < styles->count_styles; ++i) {
            if (styles->supported_styles[i] & XIMPreeditNothing) { want = styles->supported_styles[i]; break; }
        }
    }
    if (want == 0 && styles->count_styles > 0) want = styles->supported_styles[0];
    // 保存一份 style 列表：XCreateIC 失败时要逐个降级（见下方）
    int n_saved = 0;
    XIMStyle saved_styles[16];
    for (unsigned short i = 0; i < styles->count_styles && i < 16; ++i) {
        saved_styles[i] = styles->supported_styles[i];
        n_saved = (int)i + 1;
    }
    XFree(styles);
    if (want == 0) {
        if (getenv("WPF_LINUX_KEY_DIAG")) { fprintf(stderr, "[XIM] 无可用样式，放弃建 IC\n"); fflush(stderr); }
        return;
    }

    static XIMCallback s_cb_start, s_cb_draw, s_cb_done;
    s_cb_start.client_data = (XPointer)0; s_cb_start.callback = (XIMProc)wpf_xim_preedit_start_cb;
    s_cb_draw.client_data  = (XPointer)0; s_cb_draw.callback  = (XIMProc)wpf_xim_preedit_draw_cb;
    s_cb_done.client_data  = (XPointer)0; s_cb_done.callback  = (XIMProc)wpf_xim_preedit_done_cb;

    if (with_callbacks) {
        // 【ACC-017 实测】ibus 支持 0x402（XIMStatusNothing|XIMPreeditCallbacks），
        //   但带三个回调的 XCreateIC 返回 NULL。先只带 Start/Draw 两个试（Done 单独试），
        //   再退到"只登记样式、不注册回调"，以便区分"样式不可用"还是"回调参数有问题"。
        // ① 标准写法：callbacks 模式下**不给 XNFocusWindow**（实测给它会返回 NULL）
        g_xic = XCreateIC(g_xim, XNInputStyle, want,
                          XNClientWindow, w,
                          XNPreeditStartCallback, &s_cb_start,
                          XNPreeditDoneCallback,  &s_cb_done,
                          XNPreeditDrawCallback,  &s_cb_draw,
                          NULL);
        if (g_xic == NULL && getenv("WPF_LINUX_KEY_DIAG")) {
            fprintf(stderr, "[XIM] ①无 FocusWindow 失败，试 ②带 FocusWindow\n"); fflush(stderr);
        }
        if (g_xic == NULL) {
            // ② 带 XNFocusWindow
            g_xic = XCreateIC(g_xim, XNInputStyle, want,
                              XNClientWindow, w, XNFocusWindow, w,
                              XNPreeditStartCallback, &s_cb_start,
                              XNPreeditDrawCallback,  &s_cb_draw,
                              XNPreeditDoneCallback,  &s_cb_done,
                              NULL);
        }
        if (g_xic == NULL && getenv("WPF_LINUX_KEY_DIAG")) {
            fprintf(stderr, "[XIM] ②也失败，试 ③两个回调\n"); fflush(stderr);
        }
        if (g_xic == NULL) {
            // ③ 只注册 Start/Draw
            g_xic = XCreateIC(g_xim, XNInputStyle, want,
                              XNClientWindow, w,
                              XNPreeditStartCallback, &s_cb_start,
                              XNPreeditDrawCallback,  &s_cb_draw,
                              NULL);
        }
        if (g_xic == NULL) {
            g_xic = XCreateIC(g_xim, XNInputStyle, want, XNClientWindow, w, XNFocusWindow, w, NULL);
            if (g_xic != NULL && getenv("WPF_LINUX_KEY_DIAG")) {
                fprintf(stderr, "[XIM] 回退到无回调（callbacks 样式但拿不到预编辑）\n"); fflush(stderr);
            }
        }
    } else {
        g_xic = XCreateIC(g_xim, XNInputStyle, want, XNClientWindow, w, XNFocusWindow, w, NULL);
    }
    if (g_xic == NULL) {
        // 【ACC-017 / K-080】**必须降级重试**：原来这里直接 return ⇒ g_xic 永远 NULL ⇒ XFilterEvent 形同虚设。
        //   逐个 style 试一遍，第一个建得起来的就用它。
        if (getenv("WPF_LINUX_KEY_DIAG")) { fprintf(stderr, "[XIM] XCreateIC(want=0x%lx) 返回 NULL，开始逐个降级\n", (unsigned long)want); fflush(stderr); }
        for (unsigned short i = 0; i < n_saved && g_xic == NULL; ++i) {
            XIMStyle s2 = saved_styles[i];
            g_xic = XCreateIC(g_xim, XNInputStyle, s2, XNClientWindow, w, XNFocusWindow, w, NULL);
            if (g_xic != NULL) {
                want = s2;
                if (getenv("WPF_LINUX_KEY_DIAG")) { fprintf(stderr, "[XIM] 降级成功 style=0x%lx\n", (unsigned long)s2); fflush(stderr); }
            }
        }
    }
    if (g_xic == NULL) {
        if (getenv("WPF_LINUX_KEY_DIAG")) { fprintf(stderr, "[XIM] XCreateIC 全部样式均失败\n"); fflush(stderr); }
        return;
    }
    wpf_imm_bind_hwnd((void *)w);   // WM_IME_* 投到这个窗口
    g_xic_window = w;
    g_xic_created++;
    XSetICFocus(g_xic);
    if (getenv("WPF_LINUX_KEY_DIAG")) {
        fprintf(stderr, "[XIM] XCreateIC ok（第 %d 个）style=0x%lx window=0x%lx\n",
                g_xic_created, (unsigned long)want, (unsigned long)w);
        fflush(stderr);
    }
}

#define XUNLOCK() pthread_mutex_unlock(&g_xlock)

// ── [1400 诊断] Xlib 异步错误捕获 ────────────────────────────────────────────
// 【为什么必须有】`XCreateWindow` 等请求是**异步**的：X 协议先返回 void，真正的失败
//   由 X server 以 error event 形式回给客户端的错误处理器。所以建窗返回 0 时，
//   "为什么失败"（BadValue/BadMatch/BadWindow… + 请求号）**只存在于 X 错误处理器里**，
//   不进 errno/LastError ⇒ 只报 1400 等于什么都没说（T3 的 `Win32Exception(1400)` 现场）。
// 【约束】该处理器由**持有 XLOCK 的线程**在 Xlib 调用内部同步回调 ⇒ 这里**不加任何锁**
//   （`g_xlock` 非递归，重入即死锁；`g_wpf.x_error` 只在诊断路径写，竞争可接受且只影响文案）。
static int wpf_x_error_handler(Display *d, XErrorEvent *e)
{
    char text[128] = { 0 };
    (void)d;
    if (e) {
        XGetErrorText(d, e->error_code, text, (int)sizeof(text));
        snprintf(g_wpf.x_error, sizeof(g_wpf.x_error),
                 "error_code=%u(%s) request_code=%u minor_code=%u resource=0x%lx",
                 (unsigned)e->error_code, text[0] ? text : "?",
                 (unsigned)e->request_code, (unsigned)e->minor_code,
                 (unsigned long)e->resourceid);
    }
    return 0;   // 不终止进程（Xlib 会继续把错误当已处理）
}

static pthread_once_t g_xerr_once = PTHREAD_ONCE_INIT;
static void wpf_x_install_handler_once(void) { (void)XSetErrorHandler(wpf_x_error_handler); }

void wpf_x11_install_error_handler(void) { pthread_once(&g_xerr_once, wpf_x_install_handler_once); }

// [1400 诊断 · 牙齿] 不依赖 WPF 应用的**真 X 错误**触发路径：对一个坏 window id 发请求。
// 用法：`WPF_LINUX_WIN_DIAG=xerr`（进程起来第一次调 shim 即触发，随后 [WIN_DIAG] 会打出
//   捕获到的 `error_code/request_code/...`）。用途：证明"X 错误 → g_wpf.x_error → [WIN_DIAG]"
//   这条管线**真的通**，而不是只写了代码；把报告里的格式串改坏 ⇒ 这条必红。
void wpf_x11_diag_selftest_xerr(void)
{
    if (!wpf_x11_ensure()) {
        wpf_win_diag_report("selftest(xerr)：X 不可用 ⇒ 退化为 dpy_error 变体", "HwndWrapper[selftest]", (HWND)0, 1400);
        return;
    }
    XLOCK();
    XWindowAttributes attrs;
    (void)XGetWindowAttributes(g_wpf.dpy, (Window)0xDEADBEEF, &attrs);   // 必然 BadWindow
    XSync(g_wpf.dpy, False);                                            // 逼出异步错误 ⇒ 错误处理器写 x_error
    XUNLOCK();
    wpf_win_diag_report("selftest(xerr)：对坏 window id(0xdeadbeef) 发请求", "HwndWrapper[selftest]", (HWND)0, 1400);
}

__attribute__((constructor))
static void wpf_x11_init_threads(void)
{
    // 返回值 0 = 已经有人先调过/失败；两种情况都不影响防线 2。
    (void)XInitThreads();
    // [1400 诊断] 装错误处理器（在**任何** Xlib 调用之前；幂等）
    wpf_x11_install_error_handler();

    // ── 【防线 3：X 连接**只在加载期建一次**】（M7c 收尾轮补）──────────────────
    // 为什么必须提前到这里：`XOpenDisplay` 内部会 dlopen 一堆东西（locale/IM 模块、
    // xcb 相关），而 **glibc 的 dlopen 在多线程下不安全**。实测（本轮）：
    //   · 一旦 `GetDeviceCaps`/`GetDpiFor*` 也开始按需连 X，`dotnet test` 的测试宿主
    //     就会在**任意线程**上触发 XOpenDisplay，与 CoreCLR 自己的 dlopen 并发 ⇒
    //     `Inconsistency detected by ld.so: dl-open.c: 224 _dl_find_dso_for_object:
    //      Assertion 'ns == l->l_ns' failed!` ⇒ **宿主进程崩溃**（实测 6/6）。
    //   · 把这次唯一的 XOpenDisplay 挪到 .so 的构造期（此时应用线程还没起来），
    //     之后所有线程只是**复用**这条连接（受 xlock 保护）⇒ 不再有并发 dlopen。
    // 无 X 的环境**不受影响**：失败会被记进 g_wpf.x_failed，后续 wpf_x11_ensure()
    // 直接返回 0，shim 退回"纯消息泵"行为（M7b 的"无 X 优雅跳过"契约不变）。
    (void)wpf_x11_ensure();
}

static Atom a_xdnd_aware = None;
// XDND（D-011）用到的原子：拖入/位置/放下/离开 + 状态回复 + selection
static Atom a_xdnd_enter = None, a_xdnd_position = None, a_xdnd_drop = None;
static Atom a_xdnd_leave = None, a_xdnd_status = None, a_xdnd_selection = None;
static Atom a_xdnd_action_copy = None, a_xdnd_type_list = None;
static Atom a_xdnd_action = None;
static Window g_xdnd_source = None;
static Window g_xdnd_target = None;   // 接收窗口（Drop 时记下，SelectionNotify 用它定位）
static Time   g_xdnd_drop_time = 0;
static Atom   a_uri_list = None;
// ── HDROP 的自管表示（D-011 第三层）─────────────────────────────────────────────
// Windows 的 HDROP 是 GlobalAlloc 出来的 DROPFILES + 文件列表；本项目里它是**本 shim 自己
// 管理的对象**（应用只会把它交回给 DragQueryFile/DragFinish，不会自己解引用）。
typedef struct {
    uint32_t magic;
    int count;
    char **paths;
} ldp_hdrop;
#define HDROP_MAGIC_ 0x48445250u   /* 'HDRP' */

// XDND 诊断开关（与 WPF_LINUX_KEY_DIAG 同风格：只在明确开了才打日志）
#ifndef WM_DROPFILES
#define WM_DROPFILES 0x0233
#endif
#define XE_TRACE() (getenv("WPF_LINUX_XDND_DIAG") != NULL)   // 当前拖放源窗口（Enter 记下、Leave/Drop 清掉）
static Atom a_wm_protocols = 0;
static Atom a_wm_delete_window = 0;
static Atom a_net_wm_name = 0;
static Atom a_utf8_string = 0;
// ── 【波 58 · 屏幕适配】EWMH 的四个原子 ────────────────────────────────────────
//   _NET_WORKAREA：WM 报的"可用区"（有面板/任务栏时 < 屏幕）——顶层窗尺寸钳制的上限来源。
//   其余三个是随本次一起补的标准提示（见 wpf_x11_apply_wm_hints 的注释）。
static Atom a_net_workarea = 0;
/* 【`D-G147` · 修法 A】`_NET_CURRENT_DESKTOP`：`_NET_WORKAREA` 是 **4×N**（N=桌面数）
   ⇒ 必须按当前桌面选格，否则多桌面现场读到的是"第 0 个桌面"的工作区。 */
static Atom a_net_current_desktop = 0;
/* `wpf_x11_workarea` 记下的"本次来源"，由 `GetMonitorInfoW`／`SPI_GETWORKAREA` 共用
   （修前这两个出口各自从屏幕尺寸取值 ⇒ 与工作区是两个来源）。 */
static const char *g_wpf_workarea_src = "none";
static int g_wpf_workarea_prop_present = 0;
static int g_wpf_workarea_prop_n = 0;
static Atom a_net_wm_window_type = 0;
static Atom a_net_wm_window_type_normal = 0;
static Atom a_net_wm_pid = 0;
// ── 【波 59 · 窗口状态 / 自绘 chrome】新增的原子 ───────────────────────────────
//   `_NET_WM_STATE(_MAXIMIZED_*)`：最大化状态的**权威来源**（WM 自己也会读写它）；
//   `_NET_WM_MOVERESIZE`：把"这一次指针拖动"交给 WM —— 客户端自绘标题栏/边框的唯一正路
//     （见 `wpf_x11_moveresize` 的注释）；`_NET_SUPPORTING_WM_CHECK`：判断"有没有 EWMH WM"；
//   `_MOTIF_WM_HINTS`：**加不加窗框装饰**（见 `wpf_x11_set_decorations`）。
static Atom a_net_wm_state = 0;
static Atom a_net_wm_state_maximized_horz = 0;
static Atom a_net_wm_state_maximized_vert = 0;
static Atom a_net_wm_moveresize = 0;
static Atom a_net_moveresize_window = 0;
static Atom a_net_supporting_wm_check = 0;
/* 【PM-0106】`has_ewmh_wm` 的结果缓存：-1 = 未探测；0/1 = 上次结论。
   失效条件**唯一且简单**：**TTL 5 s**（到点重探）。刻意**不**订阅 root 的
   `PropertyChangeMask`——根事件洪泛，改动面大于收益（架构 09:19 口径）。
   5 s 是为了保住「死 WM 残留」的自愈能力（`wpf_wmcheck_stale_notice_once`），
   不退化成进程级永久缓存。`WPF_LINUX_FORCE_REPROBE=1` 可强制每次重探（诊断）。
   热路径（缓存命中）不取 XLOCK、不发任何等回复的 X 请求。 */
#define WPF_EWMH_CACHE_TTL_MS 5000u
static int      g_ewmh_wm_cached = -1;
static uint64_t g_ewmh_wm_cached_ms = 0;
static Atom a_motif_wm_hints = 0;

// ── 连接 ───────────────────────────────────────────────────────────────────
int wpf_x11_ensure(void)
{
    wpf_global_init();
    wpf_lock();
    if (g_wpf.dpy) { pthread_mutex_unlock(&g_wpf.lock); return 1; }
    if (g_wpf.x_failed) { pthread_mutex_unlock(&g_wpf.lock); return 0; }

    const char *name = getenv("WPF_LINUX_DISPLAY");
    if (!name || !*name) name = getenv("DISPLAY");
    XLOCK();
    Display *d = XOpenDisplay(name);
    XUNLOCK();
    if (!d) {
        snprintf(g_wpf.dpy_error, sizeof(g_wpf.dpy_error),
                 "XOpenDisplay(\"%s\") 失败：无 X server 或 DISPLAY 不可用。"
                 "窗口相关用例应被跳过（无 DISPLAY 的机器上属预期行为）。",
                 name ? name : "(null)");
        g_wpf.x_failed = 1;
        pthread_mutex_unlock(&g_wpf.lock);
        return 0;
    }
    g_wpf.dpy = d;
    g_wpf.screen = DefaultScreen(d);
    g_wpf.root = RootWindow(d, g_wpf.screen);
    g_wpf.xfd = ConnectionNumber(d);
    g_wpf.x_failed = 0;
    wpf_xim_init_once();   // D-014：有输入法服务器时建立 XIM 会话（无服务器时内部如实记 NULL）

    XLOCK();
    a_wm_protocols = XInternAtom(d, "WM_PROTOCOLS", False);
    a_wm_delete_window = XInternAtom(d, "WM_DELETE_WINDOW", False);
    a_net_wm_name = XInternAtom(d, "_NET_WM_NAME", False);
    a_utf8_string = XInternAtom(d, "UTF8_STRING", False);
    // 【波 58】工作区与标准提示用的原子（都在同一次 ensure 里 intern，之后每窗口复用）
    a_net_workarea = XInternAtom(d, "_NET_WORKAREA", False);
    a_net_current_desktop = XInternAtom(d, "_NET_CURRENT_DESKTOP", False);   // 【D-G147】选格用
    a_net_wm_window_type = XInternAtom(d, "_NET_WM_WINDOW_TYPE", False);
    a_net_wm_window_type_normal = XInternAtom(d, "_NET_WM_WINDOW_TYPE_NORMAL", False);
    a_net_wm_pid = XInternAtom(d, "_NET_WM_PID", False);
    // 【波 59】窗口状态 / 自绘 chrome 的原子
    a_net_wm_state = XInternAtom(d, "_NET_WM_STATE", False);
    a_net_wm_state_maximized_horz = XInternAtom(d, "_NET_WM_STATE_MAXIMIZED_HORZ", False);
    a_net_wm_state_maximized_vert = XInternAtom(d, "_NET_WM_STATE_MAXIMIZED_VERT", False);
    a_net_wm_moveresize = XInternAtom(d, "_NET_WM_MOVERESIZE", False);   // 支持列表里有，但实测无效（见 wpf_x11_moveresize_window 注释）
    a_net_moveresize_window = XInternAtom(d, "_NET_MOVERESIZE_WINDOW", False);
    a_net_supporting_wm_check = XInternAtom(d, "_NET_SUPPORTING_WM_CHECK", False);
    a_motif_wm_hints = XInternAtom(d, "_MOTIF_WM_HINTS", False);
    XUNLOCK();

    pthread_mutex_unlock(&g_wpf.lock);
    return 1;
}

void wpf_x11_flush(void)
{
    if (!g_wpf.dpy) return;
    XLOCK(); XFlush(g_wpf.dpy); XUNLOCK();
}

int wpf_x11_pending(void)
{
    if (!g_wpf.dpy) return 0;
    XLOCK();
    int n = XPending(g_wpf.dpy);
    XUNLOCK();
    return n;
}

// ── 键盘专项诊断（`WPF_LINUX_KEY_DIAG=1`，**缺省关、只读、有界**）─────────────────
// 【为什么需要它（2026-09-12，T3 的 textbox 现场）】
//   应用里 `[msg]` 只看到 1 条 `WM_SETFOCUS`、**0 条 WM_KEYDOWN / 0 条 WM_CHAR**；
//   而同一手法（`xdotool key --window <id> a`，XSendEvent）在单元用例里能打出两条。
//   ⇒ 必须把"X 事件有没有进到本进程 / 有没有被翻译 / 翻译后落到哪个窗口"变成**读数**，
//     否则只能在"注入 id 错 / 我们丢了事件 / 时机"之间猜。三行读数即那把尺子：
//       · `XEV`  行：泵里**收到的每一个** Key/Focus 事件（含 `send_event` 合成位、window id）
//       · `KEY`  行：翻译结果（keysym/keycode/state/vk/产了哪几条消息）
//       · `DROP` 行：**收到但没产出**的原因（窗口不在我们表里 / 组合键不产字符 / 释放…）
#define WPF_KEY_DIAG_MAX 400
static int wpf_key_diag_on(void)
{
    static int on = -1;
    if (on < 0) {
        const char *e = getenv("WPF_LINUX_KEY_DIAG");
        on = (e && *e && *e != '0') ? 1 : 0;
    }
    return on;
}
static void wpf_key_diag(const char *fmt, ...)
{
    if (!wpf_key_diag_on()) return;
    static int s_lines = 0;
    if (s_lines >= WPF_KEY_DIAG_MAX) return;
    s_lines++;
    va_list ap;
    va_start(ap, fmt);
    fputs("[KEY_DIAG] ", stderr);
    vfprintf(stderr, fmt, ap);
    fputc('\n', stderr);
    va_end(ap);
    fflush(stderr);
}
static const char *wpf_xevent_name(int type)
{
    switch (type) {
    case KeyPress:        return "KeyPress";
    case KeyRelease:      return "KeyRelease";
    case FocusIn:         return "FocusIn";
    case FocusOut:        return "FocusOut";
    case ButtonPress:     return "ButtonPress";
    case ButtonRelease:   return "ButtonRelease";
    case MotionNotify:    return "MotionNotify";
    case Expose:          return "Expose";
    case ConfigureNotify: return "ConfigureNotify";
    case MapNotify:       return "MapNotify";
    case UnmapNotify:     return "UnmapNotify";
    default:              return "other";
    }
}

// 把 X 输入焦点真的设到该窗口上（补丁 F2）。
// 【为什么必须补】Win32 的 `SetFocus` 语义包含"系统键盘输入焦点转到该窗口"；本 shim 之前
//   只改内部 `g_focus_window` 并派发 `WM_SETFOCUS`，**从没调过 `XSetInputFocus`**
//   ⇒ X server 侧焦点仍在别处（Xvfb 无 WM 时通常是 PointerRoot）。后果：
//   `xdotool key --window`（XSendEvent，不依赖焦点）与真键盘（XTEST，依赖焦点）两条路
//   只有前一条可能到我们；而 `FocusIn`（`WM_SETFOCUS` 的来源之一）只在"指针进入且焦点为
//   PointerRoot"时偶然产生 ⇒ 行为随鼠标位置漂移，不稳定。
// 【波 46 · D-G50 产品修复】X 对 `XSetInputFocus` 的**回送**必须按"自己请求的"识别并吃掉。
//   机制（读数见 KNOWN-DEFECTS `D-G50`）：`SetFocus()`（win32_core.c）**已经同步**派发过
//   WM_KILLFOCUS/WM_SETFOCUS，随后 X 才把 `XSetInputFocus` 的生效结果作为 FocusIn/FocusOut 回送；
//   若逐条再翻译一次，主窗口会收到**第二条 WM_SETFOCUS**。此刻 WPF 的键盘焦点已在**弹窗**
//   （另一个 HwndSource）里的元素上，而 `GetFocus()` 仍返回本窗口 ⇒ 撞上
//   `HwndKeyboardInputProvider.OnSetFocus`（与上游逐字相同）里的
//   `if (focus == thisSource.Handle) { ... Keyboard.ClearFocus(); }` ⇒ 焦点被清成 null ⇒
//   `ComboBox.OnIsKeyboardFocusWithinChanged` 的 `currentFocus == null` 分支 ⇒ `Close()`
//   ⇒ 现象"组合框下拉弹出几毫秒后被关掉"（HandyControl 与仓内 `nativecombo` 块同形）。
//   ⇒ 判据：**我们自己刚请求过的那个窗口，其回送一律吃掉**；回送到达前的中间态事件同属一批回送，
//      同样吃掉。**用户侧真实焦点变化**（没有未决请求时到达的事件）照旧逐条翻译 ⇒
//      真键盘注入与"焦点为 PointerRoot、指针进入窗口"那条路不变。
// 【波 46 · D-G50】物理按键的"已按下"位图：X 在**抓取(grab)激活**时会重放当前按住的按键，
//   同一个物理按下会再来一条 ButtonPress。Win32 语义下一次物理按下只有一条 WM_LBUTTONDOWN
//   ⇒ 重放必须丢弃，否则"按下即翻转"的控件会被翻两次（HandyControl 组合框下拉开了立刻又关）。

static HWND g_x_focus_want = NULL;
static int  g_x_focus_want_pending = 0;

/* ══ 【波 59 · E3】抓取重放去重（判据 `t203` §⑤ ／ `t204` §⑤ 的 **③′** 路线）══
   **③′ 为主**＝ 同 button ∧ 自首条 press 起**未见过同 button 的 release** ∧ **序关系**
        （`time` 不倒退：**不是**"时间戳相等"那条已被反证的判据）∧ 间隔 ≤ 界
        （`WPF_E3_REPLAY_DT_MS`，缺省 250；**逐条读数打印 `dt_ms=`**，界本身不是判据的一部分）。
   **② 限窗**＝ `g_x_e3_live_button` 仅在"首条 press 已交付且尚未 release"期间非 0。
   **① 仅作排除**＝ 本闸**只作用于客户区路径**（NC 按下在 `:1286` 已 `break`，不在射程内；
        本侧唯一显式抓取 `wpf_x11_pointer_grab()` 的用途＝NC 拖动 ⇒ 拖动中的 press 永不被本闸丢）。
   🔴 **不得以"丢弃真点击"换"下拉不被关"**：三条任一不满足 ⇒ **照常交付**并打 `e3=DELIVER(…)`。
   🔴 读数行**无条件**打印（`t196` §6 条款「读数类行禁静默阈值」）。
   🔴 与既有焦点回送修复**无关**（那族状态 `g_x_focus_want*` 一字未动）。 */
static int    g_x_e3_live_button = 0;      /* 0＝无按键按住；否则＝按住中的 button（② 与 ③ 共用一个变量） */
static unsigned long g_x_e3_live_time   = 0;   /* 首条 press 的 X `time`（序关系基准） */
static unsigned long g_x_e3_click_no    = 0;   /* 本次点击（press→release）序号 */
static unsigned long g_x_e3_press       = 0, g_x_e3_deliver = 0, g_x_e3_drop = 0, g_x_e3_cand = 0;
static unsigned long g_x_e3_replay_set  = 0, g_x_e3_drop_set = 0;   /* 位图：bit(button) */
static int    g_x_e3_dt_bound_declared  = -1;

static int wpf_e3_dedup_on(void)
{
    const char *e = getenv("WPF_E3_REPLAY_DEDUP");
    return !(e && *e && e[0] == '0');            /* 缺省**开**（产品修复）；`0` ＝ 关（反腿对照） */
}
static int wpf_e3_dt_bound_ms(void)
{
    const char *e = getenv("WPF_E3_REPLAY_DT_MS");
    int v = (e && *e) ? atoi(e) : 250;
    g_x_e3_dt_bound_declared = (e && *e) ? 1 : 0;
    if (v < 1) v = 1;
    return v;
}
/* 读数行（**无条件**）：把「本次点击内交付了几条 press」与「丢弃集合 ⊆ 重放集合」印成机器可验形态。 */
static void wpf_e3_note(const char *evname, int button, unsigned long h, unsigned long xtime,
                        int dt_ms, int cand, int dropped, const char *why)
{
    const unsigned long mask = 0xFFFFFFFFu;
    const int bound = wpf_e3_dt_bound_ms();      /* ⏪ 先取值再打印：`bound_declared` 在实参表里求值序不定（读数须确定） */
    const int bound_declared = g_x_e3_dt_bound_declared;
    fprintf(stderr, "[E3-REPLAY] ev=%s btn=%d win=0x%llx x_time=%lu click=%lu press=%lu deliver=%lu "
                    "drop=%lu cand=%lu replay_set=0x%lx drop_set=0x%lx subset_ok=%d dt_ms=%d "
                    "bound_ms=%d bound_declared=%d dedup=%s live_btn=%d e3=%s gran=single-click "
                    "via=client-path(motion+release-grab-out-of-range) noinfo=REPLAY-SOURCE,TOUCHPAD-SYNTH\n",
            evname, button, (unsigned long long)h, xtime, g_x_e3_click_no, g_x_e3_press, g_x_e3_deliver,
            g_x_e3_drop, g_x_e3_cand, g_x_e3_replay_set & mask, g_x_e3_drop_set & mask,
            ((g_x_e3_drop_set & ~g_x_e3_replay_set) == 0) ? 1 : 0, dt_ms,
            bound, bound_declared, wpf_e3_dedup_on() ? "on" : "off",
            g_x_e3_live_button, why);
    (void)cand; (void)dropped;
}

static void wpf_x11_focus_note_request(HWND hwnd)
{
    wpf_lock(); g_x_focus_want = hwnd; g_x_focus_want_pending = 1; pthread_mutex_unlock(&g_wpf.lock);
}

// 返回 1 = 本条焦点事件属于我们自己请求的回送（调用方吃掉、不翻译）
static int wpf_x11_focus_is_echo(HWND h, int is_focus_in)
{
    int echo = 0;
    wpf_lock();
    if (g_x_focus_want_pending) {
        if (is_focus_in && h == g_x_focus_want) { g_x_focus_want_pending = 0; g_x_focus_want = NULL; }
        echo = 1;
    }
    pthread_mutex_unlock(&g_wpf.lock);
    return echo;
}

// 【K-1512】把受焦窗口上溯到「root 的直接子窗口」（顶层）。
//   为什么：WPF 会在内部子窗口（如输入宿主）上调 SetFocus，而它自己的消息泵用
//   `GetMessageW(hWnd=顶层 HwndSource)` 取消息；X 焦点若落在子窗口，键事件就投给子窗口
//   ⇒ 主泵的 hwnd 过滤把它跳过 ⇒ `WM_CHAR` 永远派发不到 TextBox（ACC-010
//   `type_text` 回归的最后一跳：`[MSGFLOW] skip msg=0x0102 … 原因=hwndFilter`）。
//   归一化后焦点所在窗口与主泵一致，与 Win32 语义（焦点=线程内窗口，泵可取全线程消息）对齐。
static Window wpf_x11_top_level_xid(Window w)
{
    Window cur = w;
    for (int i = 0; i < 32; i++) {
        Window root_r = 0, parent_r = 0, *children = NULL;
        unsigned int n = 0;
        if (!XQueryTree(g_wpf.dpy, cur, &root_r, &parent_r, &children, &n)) break;
        if (children) XFree(children);
        if (!parent_r || parent_r == g_wpf.root || parent_r == root_r) break;
        cur = parent_r;
    }
    return cur;
}

void wpf_x11_set_input_focus(HWND hwnd)
{
    if (!hwnd) return;
    if (!wpf_x11_ensure()) { wpf_key_diag("SETFOCUS 跳过：X 不可用"); return; }
    XLOCK();
    XSetInputFocus(g_wpf.dpy, wpf_x11_top_level_xid((Window)(uintptr_t)hwnd), RevertToParent, CurrentTime);
    XFlush(g_wpf.dpy);
    XUNLOCK();
    { Window top = wpf_x11_top_level_xid((Window)(uintptr_t)hwnd); wpf_x11_focus_note_request((HWND)(uintptr_t)top); (void)top; }
    wpf_xim_attach_ic((Window)(uintptr_t)hwnd);   // D-014 第二步：焦点窗口的输入上下文
    // 【补丁 F8（D-008 最后一跳）】**激活语义**必须同步派发。
    //   修前本函数只做 X 侧的 XSetInputFocus，一个消息都不发；而 X 的 FocusIn 回送
    //   会被 `wpf_x11_focus_is_echo` 当"自己请求的回送"吃掉 ⇒ 窗口永远收不到激活通知。
    //   实测后果链：`Window.IsActive` 恒 false → `HwndMouseInputProvider` 不更新 MouseDevice
    //   按钮态 → 路由 MouseDown 里 `e.ButtonState=Released` → `TextEditor.OnMouseDown` 首行 return
    //   → 鼠标点 TextBox 永不聚焦（D-008）。
    //   Win32 顺序：WM_ACTIVATE(WA_ACTIVE) 先，WM_SETFOCUS 后；失活窗口补 WA_INACTIVE。
    {
        static HWND g_active_hwnd = NULL;
        if (g_active_hwnd != hwnd) {
            HWND prev = g_active_hwnd;
            g_active_hwnd = hwnd;
            if (prev) wpf_dispatch_to_window(prev, WM_ACTIVATE, 0 /*WA_INACTIVE*/, 0);
            wpf_dispatch_to_window(hwnd, WM_ACTIVATE, 1 /*WA_ACTIVE*/, 0);
            wpf_dispatch_to_window(hwnd, WM_SETFOCUS, 0, 0);
        }
    }
    wpf_key_diag("SETFOCUS → XSetInputFocus(window=0x%llx)",
                 (unsigned long long)(uintptr_t)hwnd);
}

// ── 窗口创建 ───────────────────────────────────────────────────────────────
// 事件掩码：把 WPF 输入栈真正会消费的事件全选上，多选不产生额外消息
// （翻译层只认下面 handle_event 里列出的类型）。
#define WPF_EVENT_MASK (ExposureMask | StructureNotifyMask | KeyPressMask |        \
                        KeyReleaseMask | ButtonPressMask | ButtonReleaseMask |    \
                        PointerMotionMask | EnterWindowMask | LeaveWindowMask |   \
                        FocusChangeMask | PropertyChangeMask | VisibilityChangeMask)

// 【波 46 仪器】建窗/映射两条腿的事件日志：判"弹窗到底有没有建、有没有 map"。
//   env `WPF_LINUX_CREATE_DIAG=1`；每进程 ≤ 40 行；**只打印**，不改任何行为。
//   （为什么必须有：用低频轮询 + `mapped` 终值判"是否发生过"会读错 —— 曾据此误判"弹窗不建窗"。）
static int wpf_create_diag_on(void)
{
    static int cached = -1;
    if (cached < 0) { const char *e = getenv("WPF_LINUX_CREATE_DIAG"); cached = (e && *e && *e != '0') ? 1 : 0; }
    return cached;
}
static void wpf_create_diag(const char *where, wpf_window *w, uint64_t xid)
{
    static int n = 0;
    if (!wpf_create_diag_on() || n++ >= 300) return;
    fprintf(stderr, "[CREATE_DIAG] %s xid=0x%llx atom=%u style=0x%llx ex=0x%llx xywh=%d,%d,%dx%d msgonly=%d mapped=%d\n",
            where, (unsigned long long)xid, (unsigned)(w ? w->class_atom : 0),
            (unsigned long long)(w ? w->style : 0), (unsigned long long)(w ? w->exstyle : 0),
            w ? w->x : -1, w ? w->y : -1, w ? w->width : -1, w ? w->height : -1,
            (w && w->is_message_only) ? 1 : 0, (w && w->mapped) ? 1 : 0);
    fflush(stderr);
}

// 【波 59 · B】非客户区"拖动/缩放"的状态（翻译层单线程，无需加锁）
//   `g_nc_*`：当前这次 NC 按下（窗口、命中码、按下点、按下时的客户区矩形、是否已真的开始动）
//   `g_nc_click_*`：上一次**完整的标题栏点击**（自己判双击用；Win32 的双击判定同样是
//   "同区域、间隔 ≤ 系统双击时间、位移 ≤ 4px"）
static HWND     g_nc_hwnd = NULL;
static int      g_nc_ht = HTCLIENT;
static int      g_nc_started = 0;
static int      g_nc_px = 0, g_nc_py = 0;
static int      g_nc_x = 0, g_nc_y = 0, g_nc_w = 0, g_nc_h = 0;
static uint64_t g_nc_click_ms = 0;
static int      g_nc_click_x = 0, g_nc_click_y = 0;

// 【波 59 仪器】非客户区命中/拖动那条腿的事件日志。env `WPF_LINUX_KEY_DIAG=1` 或
//   `WPF_LINUX_CREATE_DIAG=1`（两者都是"输入/窗口"侧的既有开关，复用免得再加旋钮）；
//   每进程 ≤ 60 行；**只打印**，不改行为。判据"拖自绘标题栏 ⇒ 原点变化"必须能区分
//   "没命中 caption"与"命中了但 WM 没搬窗"，没有这行读数就只能猜。
static void wpf_nc_diag(const char *fmt, ...)
{
    static int cached = -1, n = 0;
    if (cached < 0) {
        const char *a = getenv("WPF_LINUX_KEY_DIAG");
        const char *b = getenv("WPF_LINUX_CREATE_DIAG");
        int on = ((a && *a && *a != '0') || (b && *b && *b != '0')) ? 1 : 0;
        cached = on;
    }
    if (!cached || n++ >= 60) return;
    va_list ap;
    va_start(ap, fmt);
    fputs("[NC_DIAG] ", stderr);
    vfprintf(stderr, fmt, ap);
    fputc('\n', stderr);
    va_end(ap);
    fflush(stderr);
}

uint64_t wpf_x11_create_window(wpf_window *w, const char *title)
{
    if (!wpf_x11_ensure()) return 0;
    Display *d = g_wpf.dpy;

    int width = w->width > 0 ? w->width : 1;
    int height = w->height > 0 ? w->height : 1;
    unsigned long black = BlackPixel(d, g_wpf.screen);
    unsigned long white = WhitePixel(d, g_wpf.screen);

    // 【清算 / K-274】**子窗口必须挂在父窗口下，不能用 root。**
    //   原实现恒用 `g_wpf.root` 作 parent ⇒ WinForms 的每个控件窗口都成了"顶层窗口"：
    //     ① `wmctrl -l` 能列出它们（`_NET_CLIENT_LIST` 只含顶层）；
    //     ② **openbox 会接管并按 smart placement 重新定位** ⇒ 传入的 `(16,310)` 被丢，
    //        实测最终落在 `(490,536)`，且各控件"毫无规律"（K-271/K-272）。
    //   修法：`w->parent` 非空且**确实在窗口表里**时，用它作 parent
    //   （`w->hwnd` 就是 X11 Window，见 `wpf_window.hwnd` 的注释）。
    //   防御：父窗口不存在 / 是 message-only（不是真 X 窗口）时退回 root，
    //   否则 `XCreateSimpleWindow` 会因 BadWindow 失败。
    // 【K-1513】**带 owner 的顶层窗口（对话框）不能用 owner 作 X parent**：
    //   用 owner 作 parent ⇒ 对话框成了 owner 的 X 子窗口，被裁切在父窗客户区里
    //   （实测「选项」窗口被主窗口压住/截断）；正确语义是「独立顶层 + WM_TRANSIENT_FOR」，
    //   由 WM 负责置顶与跟随。只有 WS_CHILD 的控件窗口才真做 X 子窗口。
    Window parent_xid = g_wpf.root;
    Window owner_xid = 0;
    if (w->parent && !w->is_message_only) {
        wpf_window *pw = wpf_window_find(w->parent);
        if (pw && pw->hwnd) {
            if ((w->style & (int64_t)(int32_t)WS_CHILD) != 0) parent_xid = (Window)pw->hwnd;
            else owner_xid = (Window)pw->hwnd;
        }
    }
    /* 【cl-a perf-2 / Z 序】没有显式 owner 的顶层窗口（WPF `Window.ShowDialog` 默认
       Owner 为空）在 X11 上就是一个独立顶层窗口：主窗（最大化、且被反复激活）会把它
       压在下面，用户看到「点了没反应」。Win32 的语义是「新显示的窗口在活动窗口之上」，
       这里把**最近创建且当前 IsViewable 的顶层非 popup 窗口**当作隐式 owner，
       在 map 之前落 `WM_TRANSIENT_FOR`，WM 才会在 manage 那一刻就保持它在属主之上；
       显式 owner（真对话框）优先，不受影响。 */
    Window dyn_owner_xid = 0;
    if (!owner_xid && !w->is_message_only &&
        ((w->style & (int64_t)(int32_t)WS_CHILD) == 0) &&
        ((w->style & (int64_t)(int32_t)WS_POPUP) == 0)) {
        HWND cand[16]; int nc = 0;
        wpf_lock();
        /* 表是头插 ⇒ 从表头往后即「新→旧」；取第一个仍 Viewable 的即为最近显示的顶层窗。 */
        for (wpf_window *p = g_wpf.windows; p && nc < 16; p = p->next) {
            if (p == w || !p->hwnd || p->is_message_only || p->parent) continue;
            if ((p->style & (int64_t)(int32_t)WS_CHILD) != 0) continue;
            if ((p->style & (int64_t)(int32_t)WS_POPUP) != 0) continue;
            cand[nc++] = p->hwnd;
        }
        pthread_mutex_unlock(&g_wpf.lock);
        for (int i = 0; i < nc; i++) {
            XWindowAttributes pa;
            if (XGetWindowAttributes(d, (Window)(uintptr_t)cand[i], &pa) &&
                pa.map_state == IsViewable && !pa.override_redirect) {
                dyn_owner_xid = (Window)(uintptr_t)cand[i];
                break;
            }
        }
    }
    XLOCK();
    Window xid = XCreateSimpleWindow(d, parent_xid,
                                     w->x, w->y,
                                     (unsigned int)width, (unsigned int)height,
                                     0, black, white);
    /* 【K-1514】**WS_POPUP 顶层窗口必须 override_redirect**：
       否则被 xfwm4 等 WM 接管 → reparent 到 frame 并按 placement policy **居中**，
       WPF 算好的位置（PlacementTarget 下方）被丢掉（实测菜单 Popup 落在屏幕中心
       1423,929 而非 191,139）。Windows 语义下菜单/提示类 popup 也不受 WM 管理。
       条件排除带标题/可调边框的窗口（那类对话框需要 WM 装饰与 transient 语义）。 */
    if (((w->style & (int64_t)(int32_t)WS_POPUP) != 0) &&
        ((w->style & (int64_t)(int32_t)WS_CHILD) == 0) &&
        ((w->style & (int64_t)(int32_t)0x00C00000) == 0) &&   /* WS_CAPTION */
        ((w->style & (int64_t)(int32_t)0x00040000) == 0)) {    /* WS_THICKFRAME */
        XSetWindowAttributes ora;
        memset(&ora, 0, sizeof(ora));
        ora.override_redirect = True;
        XChangeWindowAttributes(d, xid, CWOverrideRedirect, &ora);
    }
    wpf_create_diag("CREATE", w, (uint64_t)xid);
    /* 【K-1527】**失败必须解锁再返回**：修前这条 `return 0` 从 `XLOCK()` 区（:891）直接退出，
       xlock 永不释放 ⇒ 之后任何取该锁的线程（`wpf_x11_map/destroy_window`、下一次建窗、
       事件泵里所有 X 入口）**永久阻塞**：建窗失败从「返回 NULL」退化成「进程卡死」。
       本函数在 `XLOCK()` 之后只有这一个提前 `return`（范围内的其它返回点都在锁外）。 */
    if (!xid) { XUNLOCK(); return 0; }
    /* 【K-1513】顶层窗口若有 owner，声明 transient 关系（WM 据此置顶/跟随；不裁切客户区）
       【cl-a perf-2】无显式 owner 的弹窗用上面推断的隐式 owner 落同一条提示。 */
    if (owner_xid || dyn_owner_xid)
        XSetTransientForHint(d, xid, owner_xid ? owner_xid : dyn_owner_xid);

    // XStoreName 写的是 WM_NAME/STRING（latin-1），xwininfo/xdotool 读的就是它；
    // _NET_WM_NAME/UTF8_STRING 是给现代工具链读非 ASCII 标题用的。两个都写。
    if (title && *title) XStoreName(d, xid, title);
    if (title && *title) {
        XChangeProperty(d, xid, a_net_wm_name, a_utf8_string, 8, PropModeReplace,
                        (const unsigned char *)title, (int)strlen(title));
    }

    XSelectInput(d, xid, WPF_EVENT_MASK);

    // WM_DELETE_WINDOW：没有它，点关闭时窗口管理器直接 XKillClient，
    // 上层收不到任何通知（M1 的 X11Window 出于同样理由注册了它）。
    if (a_wm_protocols && a_wm_delete_window) {
        Atom proto[1];
        proto[0] = a_wm_delete_window;
        XSetWMProtocols(d, xid, proto, 1);
    }

    // ── XDND 拖放接收（D-011 第一步）──────────────────────────────────────────
    // 【为什么是这一步】WPF 的 `AllowDrop`/`DragOver`/`Drop` 在 Windows 上走 OLE；
    //   Linux 上要换成 XDND 协议。第一步只需让窗口**声明自己可接收 XDND**：
    //   设 `XdndAware` 属性（类型 ATOM、值 5 = XDND 协议版本）。
    //   ⚠️ 还没做的一层：处理 `XdndEnter/Position/Drop/Leave` 并翻译成
    //   `WM_DROPFILES`（那才是"拖入后应用能收到事件"，见已知坑 D-011）。
    if (a_xdnd_aware == None) a_xdnd_aware = XInternAtom(d, "XdndAware", False);
    if (a_xdnd_enter == None) {
        a_xdnd_enter = XInternAtom(d, "XdndEnter", False);
        a_xdnd_position = XInternAtom(d, "XdndPosition", False);
        a_xdnd_drop = XInternAtom(d, "XdndDrop", False);
        a_xdnd_leave = XInternAtom(d, "XdndLeave", False);
        a_xdnd_status = XInternAtom(d, "XdndStatus", False);
        a_xdnd_selection = XInternAtom(d, "XdndSelection", False);
        a_xdnd_action_copy = XInternAtom(d, "XdndActionCopy", False);
        a_xdnd_type_list = XInternAtom(d, "XdndTypeList", False);
        a_xdnd_action = XInternAtom(d, "XdndAction", False);
    }
    if (a_xdnd_aware != None) {
        unsigned long xdnd_version = 5;
        XChangeProperty(d, xid, a_xdnd_aware, XA_ATOM, 32, PropModeReplace,
                        (const unsigned char *)&xdnd_version, 1);
    }

    XFlush(d);
    XUNLOCK();

    /* 【K-612】把新窗口注册到 AT-SPI 对象树（懒初始化 bus + 注册 D-Bus 路径）。
       【B-2 / 锁序】**必须在 `XUNLOCK()` 之后**：`wpf_atspi_register_window` →
       `atspi_window_is_subwindow` → `wpf_lock()`，而本文件 `wpf_x11_ensure` 的既有契约是
       `wpf_lock → XLOCK`（见文件头 xlock 的说明）。修前这里在 XLOCK 区内调它 ⇒ 逆序
       （`XLOCK → wpf_lock`），与其它站点构成潜在死锁环。注册本身不碰 X，挪出临界区即可。
       注意：`wpf_set_last_error(0)` 也必须留在注册**之后**（AT-SPI 的 Xlib/D-Bus 调用
       会弄脏 win32 的 last_error，见下面 K-629 的说明）——两者一起挪到 `XUNLOCK()` 之后。 */
    wpf_atspi_register_window((uint64_t)xid, title);
    /* 【K-629】**必须清 last_error**：AT-SPI 注册会调 Xlib/D-Bus，这些不维护 Win32
     *   的 `GetLastError`；WPF 在窗口创建后会读它，读到脏值就抛
     *   `Win32Exception(1400)`（"The application is terminating"）并崩溃。 */
    wpf_set_last_error(0);

    // 【ACC-017 / K-096】**把 IMM32 的投递目标绑到这个窗口**。
    //   之前只在 `wpf_xim_attach()`（XIM 路线）里绑，而 XIM 已被弃用（K-087）
    //   ⇒ `g_himc.hwnd` 一直是 NULL ⇒ `wpf_imm_post_char` 拿不到目标 ⇒
    //   K-094/K-095 里那些 `post_char U+4F60 -> hwnd=(nil)` 就是这个原因。
    //   绑最近创建的这个窗口：单窗口样本够用；多窗口时后创建的优先（与 Windows 的"当前活动窗口"近似）。
    wpf_imm_bind_hwnd((void *)(uintptr_t)xid);

    return (uint64_t)xid;
}

void wpf_x11_destroy_window(HWND hwnd)
{
    if (!g_wpf.dpy || !hwnd) return;
    wpf_create_diag("DESTROY", wpf_window_find(hwnd), (uint64_t)(uintptr_t)hwnd);
    // ⚠️ 这个函数**会从终结器线程被调到**（HwndWrapper 的终结器路径），
    //    所以它是 xlock 存在的主要理由之一。
    XLOCK();
    XDestroyWindow(g_wpf.dpy, (Window)(uintptr_t)hwnd);
    XFlush(g_wpf.dpy);
    XUNLOCK();
}

void wpf_x11_map(HWND hwnd, int map)
{
    if (!g_wpf.dpy || !hwnd) return;
    wpf_create_diag(map ? "MAP" : "UNMAP", wpf_window_find(hwnd), (uint64_t)(uintptr_t)hwnd);
    /* 【cl-a perf-2 / Z 序】顶层/弹窗 map 之后抬到同层栈顶（X11 等价物 XRaiseWindow）。
       修前新弹窗只在"创建顺序"上占优，主窗任何一次激活/重绘都会重新压到它上面；
       用户看到的就是"点了没反应"（模态窗 IsViewable 却在屏幕外看不见）。 */
    int raise_after_map = 0;
    if (map) {
        wpf_lock();
        wpf_window *rw = wpf_window_find(hwnd);
        raise_after_map = rw && !rw->is_message_only &&
                          ((rw->style & (int64_t)(int32_t)WS_CHILD) == 0) &&
                          ((rw->style & (int64_t)(int32_t)WS_POPUP) == 0);
        pthread_mutex_unlock(&g_wpf.lock);
    }
    // ── 【波 59 · C】"自绘 chrome"的窗口在**第一次 map 之前**声明"不要装饰" ─────────
    //   为什么必须在 map 之前：装饰是 WM 在 map 那一刻决定并"接管"的；虽然实测 xfwm4
    //   也能在 map 之后按 PropertyNotify 改（见 `wpf_x11_set_decorations` 的注释），
    //   但"map 前就写对"能避免"先出现一层窗框再消失"的闪烁，也不依赖后改这条路。
    //   判定见 `wpf_core_custom_chrome`（应用自报：`SetWindowPos(SWP_FRAMECHANGED)`）。
    if (map && wpf_core_custom_chrome(hwnd)) wpf_x11_set_decorations(hwnd, 0);
    XLOCK();
    // 【K-519 诊断】`xwininfo` 查不到 `xid` ⇒ 从**程序内部**用 `XQueryTree` 确认它是否在 root 的 children 里。
    if (getenv("WPF_LINUX_CREATE_DIAG")) {
        Window root_r = 0, parent_r = 0, *children = NULL;
        unsigned int nch = 0;
        if (XQueryTree(g_wpf.dpy, (Window)(uintptr_t)hwnd, &root_r, &parent_r, &children, &nch)) {
            fprintf(stderr, "[QT] hwnd=0x%llx root=0x%lx parent=0x%lx nchildren=%u  (g_wpf.root=0x%lx screen=%d)\n",
                    (unsigned long long)(uintptr_t)hwnd, (unsigned long)root_r, (unsigned long)parent_r, nch,
                    (unsigned long)g_wpf.root, g_wpf.screen);
            if (children) XFree(children);
        } else {
            fprintf(stderr, "[QT] hwnd=0x%llx XQueryTree FAILED（窗口不存在！）\n", (unsigned long long)(uintptr_t)hwnd);
        }
        fflush(stderr);
    }
    // 【K-522】清空错误缓冲，捕获 `XMapWindow` 的异步错误
    g_wpf.x_error[0] = 0;
    if (map) XMapWindow(g_wpf.dpy, (Window)(uintptr_t)hwnd);
    else     XUnmapWindow(g_wpf.dpy, (Window)(uintptr_t)hwnd);
    if (map && raise_after_map) XRaiseWindow(g_wpf.dpy, (Window)(uintptr_t)hwnd);  /* 【cl-a perf-2】 */
    XFlush(g_wpf.dpy);
    if (getenv("WPF_LINUX_CREATE_DIAG") && map) {
        XSync(g_wpf.dpy, False);
        if (g_wpf.x_error[0])
            fprintf(stderr, "[MAPERR] hwnd=0x%llx XMapWindow 被拒: %s\n",
                    (unsigned long long)(uintptr_t)hwnd, g_wpf.x_error);
        else
            fprintf(stderr, "[MAPERR] hwnd=0x%llx XMapWindow 无错误\n", (unsigned long long)(uintptr_t)hwnd);
        fflush(stderr);
    }
    // 【K-521 诊断】`XMapWindow` 之后 `XSync` + 读 `Map State`，确认是否真的 viewable。
    if (getenv("WPF_LINUX_CREATE_DIAG")) {
        XSync(g_wpf.dpy, False);
        XWindowAttributes wa;
        if (XGetWindowAttributes(g_wpf.dpy, (Window)(uintptr_t)hwnd, &wa)) {
            fprintf(stderr, "[MAPCHK] hwnd=0x%llx map_state=%d (%s) size=%dx%d map_installed=%d\n",
                    (unsigned long long)(uintptr_t)hwnd, wa.map_state,
                    wa.map_state == IsViewable ? "IsViewable" : (wa.map_state == IsUnmapped ? "IsUnmapped" : "IsUnviewable"),
                    wa.width, wa.height, wa.map_installed);
        } else {
            fprintf(stderr, "[MAPCHK] hwnd=0x%llx XGetWindowAttributes FAILED\n", (unsigned long long)(uintptr_t)hwnd);
        }
        fflush(stderr);
    }
    XUNLOCK();

    // ── 补丁 F2 第二处：**顶层可见窗口被 map 时把 X 输入焦点也给它** ──────────────
    //   为什么需要：Win32 语义里"窗口显示/激活"就包含键盘输入焦点（WPF 默认
    //   ShowActivated=true）；本 shim 之前只改内部 `g_focus_window`，X server 侧焦点
    //   一直在 PointerRoot ⇒ 只有"指针恰好进入窗口"时才偶然收到 FocusIn（= WM_SETFOCUS），
    //   真键盘（XTEST）则永远到不了我们。message-only 窗口不设（它不可见、不接收输入）。
    if (map) {
        wpf_lock();
        wpf_window *w = wpf_window_find(hwnd);
        int topmost = (w != NULL) && !(w->is_message_only);
        /* 【PM-0111】WS_EX_TRANSPARENT（tooltip 等点透 popup）不夺焦、且要设空输入区。 */
        int transparent = (w != NULL) && (((uint32_t)w->exstyle & 0x00000020u) != 0);
        /* 【cl-a perf-2】WS_EX_NOACTIVATE（WPF 的 Popup/ToolTip 全部带，见上游
           PresentationFramework `Popup.cs:3313`）在真 Win32 的 ShowWindow 下**不激活**。
           修前每个 tooltip popup 的 map 都调 `wpf_x11_set_input_focus` ⇒ 主窗收到
           WM_ACTIVATE(WA_INACTIVE)、popup 收到 WA_ACTIVE ⇒ 主窗失活 ⇒ tooltip 立即关闭
           ⇒ 下一次鼠标移动再建窗 —— 输入回调里的 Popup.CreateWindow/ShowWindow/DoPaint
           风暴（perf-1 栈）就是这条。这里按 Win32 语义跳过激活。 */
        int noactivate = (w != NULL) && (((uint32_t)w->exstyle & 0x08000000u) != 0);
        pthread_mutex_unlock(&g_wpf.lock);
        if (topmost && !transparent && !noactivate) wpf_x11_set_input_focus(hwnd);
        if (transparent) wpf_x11_set_input_transparent(hwnd, 1);
    }
}

/* 【PM-0111 · tooltip popup 不可见】把 Win32 的 `WS_EX_TRANSPARENT` 真正落到 X：
   transparent=1 ⇒ 空输入形状（点透，指针事件仍归下面的主窗，不再产生 LeaveNotify）；
   transparent=0 ⇒ 恢复整窗输入形状。X 的 ShapeInput 是唯一能让 override-redirect
   弹窗在**输入层**透明的机制；只存 exstyle 不落地时，popup 一盖住指针主窗就收到
   LeaveNotify ⇒ WPF 判鼠标离开 ⇒ tooltip 被立刻收起（PM-0111 实测链）。 */
void wpf_x11_set_input_transparent(HWND hwnd, int transparent)
{
    if (!hwnd) return;
    if (!wpf_x11_ensure()) return;
    XLOCK();
    XRectangle r;
    if (transparent) {
        r.x = 0; r.y = 0; r.width = 0; r.height = 0;
    } else {
        XWindowAttributes wa;
        if (!XGetWindowAttributes(g_wpf.dpy, (Window)(uintptr_t)hwnd, &wa)) { XUNLOCK(); return; }
        r.x = 0; r.y = 0;
        r.width = (unsigned short)(wa.width > 0 ? wa.width : 1);
        r.height = (unsigned short)(wa.height > 0 ? wa.height : 1);
    }
    XShapeCombineRectangles(g_wpf.dpy, (Window)(uintptr_t)hwnd, ShapeInput,
                            0, 0, &r, 1, ShapeSet, Unsorted);
    XFlush(g_wpf.dpy);
    XUNLOCK();
}

int wpf_x11_moveresize_window(HWND hwnd, int x, int y, int w, int h);  /* 定义在下方 */

void wpf_x11_move_resize(HWND hwnd, int x, int y, int w, int h)
{
    if (!g_wpf.dpy || !hwnd) return;
    Window win = (Window)(uintptr_t)hwnd;

    // 【清算 / K-227】**有 EWMH 窗口管理器时必须走 `_NET_MOVERESIZE_WINDOW`。**
    //   实测（ACC-009 的 `move` 步骤）：装 openbox 之后，裸 `XMoveWindow` **不生效** ——
    //   WM 连"无装饰"窗口也 reparent 到一个同尺寸 frame 里，裸移客户窗只会让内容在
    //   frame 内部滑动，视觉上"窗户没动"；而且 WM 会按自己记的位置把它摆回去。
    //   K-191 时之所以没暴露：**那时机器上根本没有 WM**（K-208/K-209 才发现）。
    //   ⇒ 复用已有的 `wpf_x11_moveresize_window`（它已经处理了 EWMH 与无 WM 的回退）。
    if (w > 0 && h > 0) {
        wpf_x11_moveresize_window(hwnd, x, y, w, h);
        return;
    }
    // 只移动、不改尺寸：用当前尺寸发给 WM（EWMH 的 flags 允许只改位置，
    // 但复用现有函数更简单，且它内部会按 WM 与否二选一）。
    int cw = 0, ch = 0;
    {
        wpf_lock();
        wpf_window *ww = wpf_window_find(hwnd);
        if (ww) { cw = ww->width; ch = ww->height; }
        pthread_mutex_unlock(&g_wpf.lock);
    }
    if (cw > 0 && ch > 0) {
        wpf_x11_moveresize_window(hwnd, x, y, cw, ch);
        return;
    }
    // 拿不到尺寸时才退回裸移（无 WM 的裸 Xvfb 上这是唯一可行的方式）
    XLOCK();
    XMoveWindow(g_wpf.dpy, win, x, y);
    XFlush(g_wpf.dpy);
    XUNLOCK();
}

void wpf_x11_set_title(HWND hwnd, const char *title)
{
    if (!g_wpf.dpy || !hwnd) return;
    Window win = (Window)(uintptr_t)hwnd;
    const char *t = title ? title : "";
    XLOCK();
    XStoreName(g_wpf.dpy, win, t);
    XChangeProperty(g_wpf.dpy, win, a_net_wm_name, a_utf8_string, 8, PropModeReplace,
                    (const unsigned char *)t, (int)strlen(t));
    XFlush(g_wpf.dpy);
    XUNLOCK();
    /* 【K-657】把标题同步到 AT-SPI node（修 frame 的 name 空串）。
       WPF 设窗口标题走的是本函数（`XStoreName`），不是 `SetWindowTextW`。
       **必须在 XUNLOCK 之后调**（`wpf_atspi_update_name` 会走 D-Bus，可能阻塞）。 */
    if (t && *t) wpf_atspi_update_name((uint64_t)(uintptr_t)hwnd, t);
}

void wpf_x11_query_title(HWND hwnd, char *buf, size_t cap)
{
    buf[0] = 0;
    if (!g_wpf.dpy || !hwnd) return;
    char *name = NULL;
    XLOCK();
    if (XFetchName(g_wpf.dpy, (Window)(uintptr_t)hwnd, &name) && name) {
        snprintf(buf, cap, "%s", name);
        XFree(name);
    }
    XUNLOCK();
}

void wpf_x11_query_geometry(HWND hwnd, int *x, int *y, int *w, int *h, int *mapped)
{
    if (x) *x = 0;
    if (y) *y = 0;
    if (w) *w = 0;
    if (h) *h = 0;
    if (mapped) *mapped = 0;
    if (!g_wpf.dpy || !hwnd) return;
    XWindowAttributes at;
    XLOCK();
    int ok = XGetWindowAttributes(g_wpf.dpy, (Window)(uintptr_t)hwnd, &at);
    XUNLOCK();
    if (!ok) return;
    // XGetWindowAttributes 的 x/y 是相对父窗口的（我们是 root 的子窗口）。
    if (x) *x = at.x;
    if (y) *y = at.y;
    if (w) *w = at.width;
    if (h) *h = at.height;
    if (mapped) *mapped = (at.map_state == IsViewable);
}

// ── 事件翻译 ───────────────────────────────────────────────────────────────
// keysym → Win32 VK。只覆盖 WPF 输入栈实际会区分的那批：ASCII 可见字符、
// 数字、功能键、方向键、编辑键、修饰键。未覆盖的 keysym 落 0（明确的“不认识”），
// 上层 HwndKeyboardInputProvider 对 VK=0 会走「不产生 System.Windows.Input.Key」
// 的分支——这是**可见的降级**，不伪造一个假按键。
// ── [D-K1] 按键状态落表（Win32 语义：bit7=按下、bit0=锁定态）────────────────────
// 【为什么在这里】X11 把修饰键状态放在**每个事件的 `state` 掩码**里（`ev.xkey.state`），
//   而托管侧是**事后**用 `GetKeyState(VK_SHIFT/VK_CONTROL/VK_MENU)` 问的（修法前那个函数恒返 0）。
//   ⇒ 必须由翻译层把"此刻哪些修饰键按下"落成一张表，`GetKeyState` 才有东西可读。
// 【同步策略（双路）】
//   ① `wpf_keystate_sync_modifiers()`：用事件自带的 `state` 掩码**覆盖式**同步 Ctrl/Shift/Alt/Lock/Win
//      —— 它天然免疫"漏掉某个 KeyPress/KeyRelease"（例如窗口获得焦点前就按住的键）。
//   ② `wpf_keystate_note_key()`：按 VK 记"这个键按下/抬起"，并处理锁定键的 toggle 位。
// 【已知简化（如实登记）】X11 mask 分不出左右（`ControlMask` 同时覆盖 L/R）⇒ 只落**通用 VK**
//   （`VK_SHIFT/VK_CONTROL/VK_MENU`，即 WPF 实际查询的那三个）；左右专有 VK（0xA0..0xA5）暂不区分。
#define WPF_VK_SHIFT     0x10
#define WPF_VK_CONTROL   0x11
#define WPF_VK_MENU      0x12
#define WPF_VK_CAPITAL   0x14
#define WPF_VK_LWIN      0x5B
#define WPF_VK_NUMLOCK   0x90

// 【波 19 的坑（实测，2026-09-14）】`keysym_to_vk()` 对修饰键返回的是**左右专有 VK**
//   （`XK_Control_L → 0xA2`、`Shift_L → 0xA0`、`Alt_L/Menu → 0xA4`、`Super_L → 0x5B`），
//   而 WPF 查的是**通用 VK**（`VK_SHIFT 0x10` / `VK_CONTROL 0x11` / `VK_MENU 0x12`）
//   ⇒ 只记专有位 = 通用位永远为 0（波 19 的读数：**按住时 0x0000、松开后 0x8000**，完全反相）。
//   ⇒ 必须**两侧一起记**。
static uint32_t wpf_vk_generic(uint32_t vk);   // 前置声明（定义在其后）

// [D-K1 · 波 20] 把"这个事件时刻"的修饰键算成一个 4 位掩码（1=Shift 2=Ctrl 4=Alt 8=Win）。
// 【为什么要逐消息算】实测（波 19/20）：一次 `xdotool key ctrl+a` 的 4 个 X 事件
//   （Ctrl↓、a↓、a↑、Ctrl↑）会在**同一次泵**里被整批抽干，而消息是**之后**才逐条派发的
//   ⇒ 派发时"实时表"早已被后面的 Ctrl↑ 清掉（这正是"按住读 0、松开读 0x8000"之外的第二个坑：
//   API 单独查是对的，但在**派发期**查就错了）。⇒ 必须把"事件时刻的状态"**随消息带走**。
// 【语义修正】X 的 `state` 是"事件处理前"的掩码：修饰键自己的 KeyPress 上不含自身、KeyRelease 上可能仍是旧值
//   ⇒ 这里按 `vk` 与 `is_up` 对**自身**那一位做一次修正（按下=置、抬起=清）。
uint32_t wpf_keystate_event_mods(uint32_t x_state, uint32_t vk, int is_up)
{
    uint32_t m = 0;
    if (x_state & ShiftMask)   m |= 0x1;
    if (x_state & ControlMask) m |= 0x2;
    if (x_state & Mod1Mask)    m |= 0x4;
    if (x_state & Mod4Mask)    m |= 0x8;
    uint32_t bit = 0;
    switch (wpf_vk_generic(vk)) {
    case WPF_VK_SHIFT:   bit = 0x1; break;
    case WPF_VK_CONTROL: bit = 0x2; break;
    case WPF_VK_MENU:    bit = 0x4; break;
    case WPF_VK_LWIN:    bit = 0x8; break;
    default: break;
    }
    if (bit) { if (is_up) m &= ~bit; else m |= bit; }
    return m;
}

static uint32_t wpf_vk_generic(uint32_t vk)
{
    switch (vk) {
    case 0xA0: case 0xA1: return WPF_VK_SHIFT;     // L/R Shift
    case 0xA2: case 0xA3: return WPF_VK_CONTROL;   // L/R Control
    case 0xA4: case 0xA5: return WPF_VK_MENU;      // Alt / Menu（XK_Menu 也映射到 0xA4）
    default:   return vk;
    }
}

void wpf_keystate_note_key(uint32_t vk, int is_up)
{
    if (vk == 0 || vk > 0xFF) return;
    wpf_lock();
    if (!is_up && (vk == WPF_VK_CAPITAL || vk == WPF_VK_NUMLOCK))
        g_wpf.key_state[vk] ^= 0x01;                 // 低位：锁定态在**按下沿**翻转（Win32 同义）
    // 专有位与通用位一起更新（通用位才是 WPF 读的那个）
    uint32_t g = wpf_vk_generic(vk);
    if (is_up) { g_wpf.key_state[vk] &= (uint8_t)~0x80; g_wpf.key_state[g] &= (uint8_t)~0x80; }
    else       { g_wpf.key_state[vk] |= 0x80;           g_wpf.key_state[g] |= 0x80; }
    pthread_mutex_unlock(&g_wpf.lock);
}

void wpf_keystate_sync_modifiers(uint32_t x_state)
{
    struct { uint32_t mask; uint32_t vk; } m[] = {
        { ShiftMask,   WPF_VK_SHIFT   },
        { ControlMask, WPF_VK_CONTROL },
        { Mod1Mask,    WPF_VK_MENU    },   // Alt
        { Mod4Mask,    WPF_VK_LWIN    },   // Super/Win
        { LockMask,    WPF_VK_CAPITAL },
        { Mod2Mask,    WPF_VK_NUMLOCK },
    };
    wpf_lock();
    for (size_t i = 0; i < sizeof(m) / sizeof(m[0]); ++i) {
        if (x_state & m[i].mask) g_wpf.key_state[m[i].vk] |= 0x80;
        else                     g_wpf.key_state[m[i].vk] &= (uint8_t)~0x80;
    }
    pthread_mutex_unlock(&g_wpf.lock);
}

// ── [D-K1 · 波 24 修法乙] 实时表采纳 **Win32 的消息队列语义** ──────────────────────
// 【为什么需要】波 24 读数（私有件，跨配置）：WPF 的修饰键读取**全部发生在 `DispatchMessageW` 之外**
//   （整批档 368 次 + 按事件泵档 132 次调用，`在dispatch中=是` = **0**）⇒ 它读到的只能是**实时表**；
//   而"整批抽干"会把实时表推到**最后一个 X 事件**的状态（Ctrl 已抬）⇒ `Ctrl+A` 不生效。
//   Win32 文档语义：`GetKeyState` 反映的是**消息队列状态**（与最近取出的消息一致），不是物理瞬时状态
//   ⇒ 取出**按键类消息**时，用这条消息自己带的 `mods` **覆盖**修饰键位。
// 【调用约定】**在持有 `g_wpf.lock` 的区间内**由 `wpf_queue_pop()` 调用（与 `wpf_keystate_note_pop_mods`
//   同一约定）⇒ **本函数不取锁**（`g_wpf.lock` 非递归，重复取会自锁）。
// 【覆盖哪些字节】通用位（WPF 实际查询的 `0x10/0x11/0x12`）**与左右专有位一起**写 —— 与
//   `wpf_keystate_note_key()` 的"两侧一起记"同一理由（波 19 的坑）。X 掩码分不出左右 ⇒
//   左右两位同置/同清，这是**已知简化**（与上方 :412-413 登记的口径一致）。
// 【不动什么】toggle 低位（CapsLock/NumLock）**一律不动**：Win32 里锁定态不是"消息队列的修饰键状态"，
//   它的语义是"按下沿翻转"（见 `wpf_keystate_note_key`），与队列无关。
// 【已知取舍（如实登记）】本 shim 的 `GetAsyncKeyState` 与 `GetKeyState` 同源 ⇒ 它也会跟着队列语义走；
//   真应用连续泵下两者的差别只出现在"消息积压期间"（主控 2026-09-14 裁定走乙）。
void wpf_keystate_apply_queue_mods(uint8_t mods)
{
    struct { uint8_t bit; uint32_t vk_generic, vk_l, vk_r; } m[] = {
        { 0x1, WPF_VK_SHIFT,   0xA0, 0xA1 },
        { 0x2, WPF_VK_CONTROL, 0xA2, 0xA3 },
        { 0x4, WPF_VK_MENU,    0xA4, 0xA5 },
        { 0x8, WPF_VK_LWIN,    0x5B, 0x5C },
        // 【D-008】bit4 = 左键按下（VK_LBUTTON）：鼠标消息也随消息携带"入队时刻"的按钮位，
        //   否则整批抽干后 GetKeyState 读到的是 Release 之后的状态。
        { 0x10, 0x01, 0x01, 0x01 },
    };
    for (size_t i = 0; i < sizeof(m) / sizeof(m[0]); ++i) {
        uint32_t vks[3] = { m[i].vk_generic, m[i].vk_l, m[i].vk_r };
        for (size_t j = 0; j < 3; ++j) {
            if (mods & m[i].bit) g_wpf.key_state[vks[j]] |= 0x80;
            else                 g_wpf.key_state[vks[j]] &= (uint8_t)~0x80;
        }
    }
}

// ── 【波 44 · D-G49】鼠标五键的"此刻是否按下" ────────────────────────────────────────────────
// 【为什么必须有】上游 `Win32MouseDevice.GetButtonStateFromSystem()`
//   （`PresentationCore/System/Windows/Input/Win32MouseDevice.cs:45,61`）判按钮状态的**唯一**来源是
//       `(GetKeyState(VK_LBUTTON) & 0x8000) != 0 ? Pressed : Released`
//   —— 它**不看消息**。而本 shim 的 `key_state[]` **只由键盘翻译层填写** ⇒ 五个鼠标 VK 恒为 0
//   ⇒ WPF 永远认为"左键没按下" ⇒ 上游 `ButtonBase.OnMouseLeftButtonDown` 里
//       `Focus();  if (e.ButtonState == MouseButtonState.Pressed) { CaptureMouse(); SetIsPressed(true); }`
//   判假（`Focus()` 在判据**之前** ⇒ 焦点照样拿到、激活永不发生）⇒ 真实第三方应用
//   （HandyControl demo）里**复选框不勾、下拉不开、滑块不动**，而导航选择/文本框焦点照常工作。
//   实测（波 43 后续）：`AE` 只有"焦点框"那一份；**长按 2.5 s、按住期间移指针都无差别** ⇒ 不是时序问题。
//
// 【取值口径】问 X 的**真实指针按键态**（`XQueryPointer` 的 mask）：与 Win32 `GetKeyState` 同义
//   （物理键态，而非"队列里那条消息"），且天然免疫"按下/抬起被并成一批"。
//   代价 = 一次本地 socket 往返；WPF 每个鼠标事件只问几次。
//   ⚠️ 映射：X 的 `Button2` = 中键、`Button3` = 右键（与 Win32 的 VK 顺序**不同**）；
//      `Button4/5` 在 X 上是滚轮，本处按"最接近的对应"给 `VK_XBUTTON1/2`（如实登记，不假装等义）。
short wpf_x11_mouse_keystate(int vk)
{
    if (!wpf_x11_ensure()) return 0;
    unsigned int mask = 0;
    XLOCK();
    {
        Window r = 0, c = 0;
        int rx = 0, ry = 0, wx = 0, wy = 0;
        unsigned int m = 0;
        if (XQueryPointer(g_wpf.dpy, DefaultRootWindow(g_wpf.dpy), &r, &c, &rx, &ry, &wx, &wy, &m))
            mask = m;
    }
    XUNLOCK();
    unsigned int bit = 0;
    switch (vk) {
        case 0x01: bit = Button1Mask; break;   // VK_LBUTTON
        case 0x02: bit = Button3Mask; break;   // VK_RBUTTON（X 的 Button3）
        case 0x04: bit = Button2Mask; break;   // VK_MBUTTON（X 的 Button2）
        case 0x05: bit = Button4Mask; break;   // VK_XBUTTON1（近似）
        case 0x06: bit = Button5Mask; break;   // VK_XBUTTON2（近似）
        default:   return 0;
    }
    return (short)((mask & bit) ? (short)0x8000 : 0);
}

static uint32_t keysym_to_vk(KeySym ks)
{
    if (ks >= 0x20 && ks <= 0x7E) {
        // ASCII 可见字符：大写字母的 VK 就是它的 ASCII 码；小写归一到大写。
        if (ks >= 'a' && ks <= 'z') return (uint32_t)(ks - 'a' + 'A');
        if (ks >= '0' && ks <= '9') return (uint32_t)ks;
        switch (ks) {
            case ' ':  return 0x20;
            case ';':  return 0xBA;  case '=': return 0xBB;  case ',': return 0xBC;
            case '-':  return 0xBD;  case '.': return 0xBE;  case '/': return 0xBF;
            case '`':  return 0xC0;  case '[': return 0xDB;  case '\\': return 0xDC;
            case ']':  return 0xDD;  case '\'': return 0xDE;
            default:   return (uint32_t)ks;   // A-Z 已在上面的分支处理
        }
    }
    switch (ks) {
        case XK_BackSpace: return 0x08;
        case XK_Tab:       return 0x09;
        case XK_Return:    return 0x0D;
        case XK_Pause:     return 0x13;
        case XK_Caps_Lock: return 0x14;
        case XK_Escape:    return 0x1B;
        case XK_space:     return 0x20;
        case XK_Prior:     return 0x21;   // PageUp
        case XK_Next:      return 0x22;   // PageDown
        case XK_End:       return 0x23;
        case XK_Home:      return 0x24;
        case XK_Left:      return 0x25;
        case XK_Up:        return 0x26;
        case XK_Right:     return 0x27;
        case XK_Down:      return 0x28;
        case XK_Print:     return 0x2C;
        case XK_Insert:    return 0x2D;
        case XK_Delete:    return 0x2E;
        case XK_Help:      return 0x2F;
        case XK_Num_Lock:  return 0x90;
        case XK_Scroll_Lock: return 0x91;
        case XK_Shift_L:   return 0xA0;
        case XK_Shift_R:   return 0xA1;
        case XK_Control_L: return 0xA2;
        case XK_Control_R: return 0xA3;
        case XK_Menu:      return 0xA4;
        case XK_Alt_L:     return 0xA4;
        case XK_Alt_R:     return 0xA5;
        case XK_Super_L:   return 0x5B;
        case XK_Super_R:   return 0x5C;
        default: break;
    }
    if (ks >= XK_F1 && ks <= XK_F24) return 0x70 + (uint32_t)(ks - XK_F1);
    if (ks >= XK_KP_0 && ks <= XK_KP_9) return 0x60 + (uint32_t)(ks - XK_KP_0);
    return 0;
}

// X11 的 state 位 → Win32 的 MK_* 位。
static WPARAM xstate_to_mk(unsigned state, unsigned button)
{
    WPARAM mk = 0;
    if (state & Button1Mask) mk |= 0x0001;
    if (state & Button3Mask) mk |= 0x0002;
    if (state & ShiftMask)   mk |= 0x0004;
    if (state & ControlMask) mk |= 0x0008;
    if (state & Button2Mask) mk |= 0x0010;
    // 当前正在按下/抬起的那颗按钮：X11 的 state **不含**本次事件的那颗
    // （ButtonPress 时它还没进 state，ButtonRelease 时它已经出去了），
    // 所以按事件类型手动补。
    if (button == Button1) mk |= 0x0001;
    if (button == Button3) mk |= 0x0002;
    if (button == Button2) mk |= 0x0010;
    return mk;
}

static void push(wpf_thread *t, HWND hwnd, uint32_t msg, WPARAM wp, LPARAM lp,
                 int px, int py)
{
    WPF_MSG m;
    memset(&m, 0, sizeof(m));
    m.hwnd = hwnd;
    m.message = msg;
    m.wParam = wp;
    m.lParam = lp;
    m.time = (uint32_t)wpf_now_ms();
    m.pt_x = px;
    m.pt_y = py;
    // 【Win32 语义：窗口消息只投给**创建该窗口的线程**】
    //   修前这里一律用"当前泵线程" `t`。后果（D-013 的现场）：InkCanvas 的墨迹线程在跑
    //   自己的 Dispatcher 时也会 pump X 事件，于是主窗口的 `WM_SIZE` 被投进**墨迹线程**的队列，
    //   派发时 `Window.WmSizeChanged → CompositionTarget.VerifyAPIReadOnly` 直接抛
    //   "The calling thread cannot access this object"。
    //   改成按 `wpf_window.owner_thread` 路由后，任何线程 pump 都只会给自己的窗口投消息。
    wpf_thread *target = t;
    void *owner_thr = NULL;
    {
        wpf_lock();
        wpf_window *w = wpf_window_find(hwnd);
        if (w && w->owner_thread) target = (wpf_thread *)w->owner_thread;
        owner_thr = w ? (void *)w->owner_thread : NULL;
        /* K-1227 已回退：投给 g_pump_thread 导致**启动即崩**（疑似该线程已退出 ⇒ 悬空指针）。
           修复需要线程存活检查（generation/refcount），见任务 tk_01M6SWX…  */

        pthread_mutex_unlock(&g_wpf.lock);
    }
    /* K-1226 已回退：把输入消息改投 pump 线程**实测无效**（按键前后 0B / 0 色变化），
       说明差异不在 target 选择，而在调用线程身份（FAKE_CLICK 在 GetMessageW 内调用）。 */
    /* K-1225：线程路由诊断（仅 WPF_LINUX_PUSH_DIAG=1 时打印，运行期零开销） */
    if (getenv("WPF_LINUX_PUSH_DIAG")) {
        extern const char *wpf_shim_thread_name(void);   /* 【PM-0135】线程名（win32_core.c 定义） */
        fprintf(stderr, "[PUSH] hwnd=0x%lx msg=0x%04x pump_tid=%lu pname=%s owner=%p target=%p\n",
                (unsigned long)hwnd, (unsigned)msg,
                (unsigned long)(uintptr_t)pthread_self(), wpf_shim_thread_name(),
                owner_thr, (void *)target);
        fflush(stderr);
    }
    if (getenv("WPF_LINUX_XDND_DIAG") && msg == 0x0233 /* WM_DROPFILES */) {
        fprintf(stderr, "[XDND-PUSH] WM_DROPFILES hwnd=0x%lx wp=0x%lx pump_thread=%p owner=%p -> target=%p\n",
                (unsigned long)hwnd, (unsigned long)wp, (void *)t, (void *)target, (void *)target);
        fflush(stderr);
    }
    wpf_queue_push(target, &m);
}

// 客户区坐标（X11 事件的 x/y 已经是相对事件窗口的客户区坐标，无需转换）。
static LPARAM xy_lparam(int x, int y)
{
    return (LPARAM)((((uint32_t)y & 0xFFFF) << 16) | ((uint32_t)x & 0xFFFF));
}

// ══════════════════════════════════════════════════════════════════════════
// 【W89A · `D-G81`】WM **单方面**改状态（`_NET_WM_STATE`）时的采纳
// ══════════════════════════════════════════════════════════════════════════
// 【缺陷现场】外部（`_NET_WM_STATE` ClientMessage）把窗口最大化 ⇒ 应用侧两条"还原"入口
//   全部失效（W77A 的成对读数：双击标题栏 3/3 失败、自带还原按钮 3/3 失败，终态恒带
//   `MAXIMIZED_*`），而**应用自发**的最大化两条都能还原。
// 【根因】本 shim 的窗口状态缓存（`w->maximized` 与 `w->style` 的 `WS_MAXIMIZE` 位）
//   **只在应用自己走 `ShowWindow`/`WM_SYSCOMMAND` 那条路时**才更新
//   （`wpf_core_window_state`，`win32_core.c:626`）⇒ WM 单方面改状态时缓存**不动**，
//   三个消费者因此全部判错：
//     ① `DefWindowProcW(WM_NCLBUTTONDBLCLK)`（`win32_core.c:1704-1712`）按 `w->maximized`
//        **取反** ⇒ 读到 0 ⇒ 双击"还原"变成**再最大化一次**；
//     ② `ConfigureNotify` 的 `WM_SIZE` wParam 取自 `w->maximized`（本文件 `:854-864`）
//        ⇒ 恒发 `SIZE_RESTORED` ⇒ 托管侧 `Window.WmSize`（上游 `Window.cs:4734`）把
//        `WindowState` 掰回 `Normal`；
//     ③ 托管侧"还原"命令（HC `Window.cs:299` 的 `WindowState = Normal`）**DP 根本没变**
//        ⇒ `OnWindowStateChanged` 不跑；即便跑，上游 `Window.cs:5188` 的
//        `if ((_Style & WS_MAXIMIZE) == WS_MAXIMIZE)` 也过不去（`_Style` → `GetWindowLong`
//        → 我们的 `w->style` 没有该位）⇒ **`ShowWindow(SW_RESTORE)` 永不发**。
// 【修法】把 X 侧的**权威**状态（EWMH：`_NET_WM_STATE` 里 `MAXIMIZED_HORZ|VERT` 同时在场）
//   在 `PropertyNotify` 上同步进窗口表，并**派发等价 `WM_SIZE`**（Win32 的 USER32 在状态
//   真的变化时也是这么发的）⇒ shim 自己那条腿与托管侧 `WindowState` 那条腿恢复一致。
//   **幂等**：与本表缓存相同 ⇒ 什么都不做（应用自发那条路会收到自己触发的 PropertyNotify，
//   绝不能重复派发 `WM_SIZE`）。
static int wpf_wstate_diag_on(void)
{
    static int on = -1;
    if (on < 0) {
        const char *e = getenv("WPF_LINUX_WINSTATE_DIAG");
        on = (e && *e && *e != '0') ? 1 : 0;
    }
    return on;
}

static void wpf_wstate_diag(const char *fmt, ...)
{
    if (!wpf_wstate_diag_on()) return;
    static int n = 0;
    if (n++ >= 400) return;
    va_list ap;
    va_start(ap, fmt);
    fputs("[WINSTATE_DIAG] ", stderr);
    vfprintf(stderr, fmt, ap);
    fputc('\n', stderr);
    va_end(ap);
    fflush(stderr);
}

// 读 `_NET_WM_STATE`，返回 1 = `MAXIMIZED_HORZ` **与** `MAXIMIZED_VERT` 同时在场。
// 口径：与 `wpf_x11_apply_wm_state()`（两个原子一起 ADD/REMOVE）、判据侧 `is_max()` 同一口径。
// `*found`：1 = 属性读到了（含"属性不存在"这种**确定**的"没最大化"）；0 = 没读到（X 错误 /
// 原子没 intern）⇒ 调用方**不许**把 0 当成"没最大化"（那就是把"我读不出来"当读数）。
// 自己取 `xlock`（调用方不许持锁）。
static int wpf_x11_query_maximized(Window win, int *found)
{
    int max = 0, got = 0;
    if (found) *found = 0;
    if (!g_wpf.dpy || !win) return 0;
    if (!a_net_wm_state || !a_net_wm_state_maximized_horz || !a_net_wm_state_maximized_vert)
        return 0;
    XLOCK();
    Atom type = 0;
    int fmt = 0;
    unsigned long n = 0, after = 0;
    unsigned char *prop = NULL;
    int rc = XGetWindowProperty(g_wpf.dpy, win, a_net_wm_state, 0, 64, False, XA_ATOM,
                                &type, &fmt, &n, &after, &prop);
    if (rc == Success) {
        got = 1;                    // Success ＋ prop==NULL ⇒ 属性确实不存在 ⇒ 没最大化
        if (prop && type == XA_ATOM && fmt == 32) {
            Atom *atoms = (Atom *)prop;
            int horz = 0, vert = 0;
            for (unsigned long i = 0; i < n; i++) {
                if (atoms[i] == a_net_wm_state_maximized_horz) horz = 1;
                if (atoms[i] == a_net_wm_state_maximized_vert) vert = 1;
            }
            max = (horz && vert) ? 1 : 0;
        }
    }
    if (prop) XFree(prop);
    XUNLOCK();
    if (found) *found = got;
    return max;
}

// 窗口表里的状态缓存（读数用；读不出窗口 ⇒ 返回 -1/-1）。
static void wpf_x11_peek_state(HWND h, int *maximized, int *style_max, int *iconified)
{
    if (maximized) *maximized = -1;
    if (style_max) *style_max = -1;
    if (iconified) *iconified = -1;
    wpf_lock();
    wpf_window *w = wpf_window_find(h);
    if (w) {
        if (maximized) *maximized = w->maximized;
        if (style_max) *style_max = ((w->style & (int64_t)(int32_t)WS_MAXIMIZE) != 0) ? 1 : 0;
        if (iconified) *iconified = w->iconified;
    }
    pthread_mutex_unlock(&g_wpf.lock);
}

// 是不是"顶层非 message-only 窗口"（＝真的有最大化语义的那种）——与 `wpf_core_is_toplevel`
// （`win32_core.c:585`）同一口径，但**只读窗口表**、不派发消息。
static int wpf_x11_is_toplevel(HWND h)
{
    int top = 0;
    wpf_lock();
    wpf_window *w = wpf_window_find(h);
    if (w) top = (!w->is_message_only && w->parent == NULL &&
                  ((w->style & (int64_t)(int32_t)WS_CHILD) == 0)) ? 1 : 0;
    pthread_mutex_unlock(&g_wpf.lock);
    return top;
}

// 把 X 侧的**权威**最大化状态采纳进窗口表。返回 1 = 表里的状态**真的变了**
// （调用方据此派发 `WM_SIZE`）。同时输出 `sizecode` 与"当前客户区几何"（给 `WM_SIZE` 的
// wParam/lParam 用）。**幂等**：状态没变 ⇒ 返回 0、一个字节都不改 ⇒ 应用自发那条路
// （我们发 `_NET_WM_STATE` ⇒ WM 写属性 ⇒ 我们收到事件）**不会**重复派发。
//
// 【为什么 `max_now == 0` 时**不碰** `iconified` / `WS_MINIMIZE`】`_NET_WM_STATE` 里除了
//   两个 `MAXIMIZED_*` 还有 `FOCUSED`/`HIDDEN` 等，任何一次聚焦变化都会发 `PropertyNotify`
//   ⇒ 若这里无条件清最小化位，就会把"应用自己按最小化按钮"那条路的状态抹掉
//   （那条路的语义在 `UnmapNotify`/`MapNotify` 里，本件**一个字节都不动**）。
static int wpf_x11_adopt_maximized(HWND h, int max_now, int *p_sizecode, int *p_w, int *p_h)
{
    int changed = 0, sizecode = WM_SIZECODE_RESTORED, ww = 0, hh = 0;
    wpf_lock();
    wpf_window *w = wpf_window_find(h);
    if (!w) { pthread_mutex_unlock(&g_wpf.lock); return 0; }
    if (max_now) {
        if (!w->maximized) {
            // 只在**进入**最大化时记还原矩形（与 `wpf_core_window_state` 同一口径）
            w->rc_x = w->x; w->rc_y = w->y; w->rc_w = w->width; w->rc_h = w->height;
            changed = 1;
        }
        w->maximized = 1;
        // ── 【只碰"最大化"那两个位，绝不碰最小化】──────────────────────────────────
        //   为什么（这是本车道的一次收窄）：`_NET_WM_STATE` 里"最大化"与"最小化"可以
        //   **同时存在**（xfwm4 最小化一个已最大化窗口时会保留 `MAXIMIZED_*` 并加上
        //   `HIDDEN`）⇒ 若这里顺手把 `iconified`/`WS_MINIMIZE` 清掉，就会**破坏应用自己
        //   按"最小化"按钮**那条路的状态。本件的缺陷面只有最大化 ⇒ 最小化那两位
        //   （以及 `UnmapNotify`/`MapNotify` 那条腿）**一个字节都不动**。
        //   （`WS_MAXIMIZE` 位则与 Windows 同形：最大化态窗口的样式里就是有它。）
        w->style |= (int64_t)(int32_t)WS_MAXIMIZE;
    } else {
        if (w->maximized) changed = 1;
        w->maximized = 0;
        w->style &= ~(int64_t)(int32_t)WS_MAXIMIZE;
    }
    sizecode = max_now ? WM_SIZECODE_MAXIMIZED : WM_SIZECODE_RESTORED;
    ww = w->width;
    hh = w->height;
    pthread_mutex_unlock(&g_wpf.lock);
    if (p_sizecode) *p_sizecode = sizecode;
    if (p_w) *p_w = ww;
    if (p_h) *p_h = hh;
    return changed;
}

// "把 X 侧状态采纳进表"的一站式入口：顶层窗口 ＋ 属性**确实读到**才动。
// 返回 1 = 状态变了（`*p_sizecode`/`*p_ww`/`*p_hh` 是给 `WM_SIZE` 用的值）。
static int wpf_x11_sync_window_state(HWND h, const char *where,
                                     int *p_sizecode, int *p_ww, int *p_hh)
{
    int found = 0, cm = -1, csm = -1, ci = -1;
    if (!wpf_x11_is_toplevel(h)) return 0;
    int mx = wpf_x11_query_maximized((Window)(uintptr_t)h, &found);
    wpf_x11_peek_state(h, &cm, &csm, &ci);
    wpf_wstate_diag("%s hwnd=0x%llx read_ok=%d x_maximized=%d | 缓存(读属性后) maximized=%d "
                    "style_WS_MAXIMIZE=%d iconified=%d",
                    where, (unsigned long long)(uintptr_t)h, found, mx, cm, csm, ci);
    if (!found) return 0;
    int changed = wpf_x11_adopt_maximized(h, mx, p_sizecode, p_ww, p_hh);
    if (changed) {
        wpf_x11_peek_state(h, &cm, &csm, &ci);
        wpf_wstate_diag("ADOPT(%s) hwnd=0x%llx x_maximized=%d ⇒ 缓存(采纳后) maximized=%d "
                        "style_WS_MAXIMIZE=%d；sizecode=%d %dx%d",
                        where, (unsigned long long)(uintptr_t)h, mx, cm, csm,
                        p_sizecode ? *p_sizecode : -1, p_ww ? *p_ww : -1, p_hh ? *p_hh : -1);
    }
    return changed;
}

// 指针抓取态（供 MotionNotify 自愈判断；定义必须在使用点之前）
static int g_x11_grabbed = 0;

// ── 【波 60】边缘缩放光标 + 边缘命中兜底 ─────────────────────────────────────
//   背景：WPF 的 `wpf_core_nc_hit_test` 对普通窗口常回 `HTCLIENT`（`ResizeMode`/`WindowChrome`
//   未覆盖的边缘），于是 shim 既不会进入 resize 分支，也不会给用户任何"可拖拽"的视觉反馈。
//   这里做两件事：① 自己按窗口几何判定边缘（5px 内）补 `HT*`；② motion 时切换 X 光标形状。
#define WPF_EDGE_PX 5

static int wpf_x11_edge_hit(HWND h, int x_root, int y_root)
{
    wpf_lock();
    wpf_window *wi = wpf_window_find(h);
    int x = wi ? wi->x : 0, y = wi ? wi->y : 0;
    int w = wi ? wi->width : 0, hh = wi ? wi->height : 0;
    int top = (wi && !wi->is_message_only && wi->parent == NULL) ? 1 : 0;
    pthread_mutex_unlock(&g_wpf.lock);
    if (!top || w <= 0 || hh <= 0) return HTCLIENT;
    int lx = x_root - x, ly = y_root - y;
    if (lx < 0 || ly < 0 || lx > w || ly > hh) return HTCLIENT;
    int L = lx < WPF_EDGE_PX, R = lx > w - WPF_EDGE_PX;
    int T = ly < WPF_EDGE_PX, B = ly > hh - WPF_EDGE_PX;
    if (T && L) return HTTOPLEFT;
    if (T && R) return HTTOPRIGHT;
    if (B && L) return HTBOTTOMLEFT;
    if (B && R) return HTBOTTOMRIGHT;
    if (L) return HTLEFT;
    if (R) return HTRIGHT;
    if (T) return HTTOP;
    if (B) return HTBOTTOM;
    return HTCLIENT;
}

static void wpf_x11_apply_edge_cursor(HWND h, int ht)
{
    Display *d = g_wpf.dpy;
    if (!d) return;
    static Cursor c_l = 0, c_r = 0, c_t = 0, c_b = 0, c_tl = 0, c_tr = 0, c_bl = 0, c_br = 0;
    static HWND last_h = 0;
    static int last_ht = -1;
    if (h == last_h && ht == last_ht) return;   // 高频 motion 去重
    last_h = h; last_ht = ht;
    XLOCK();
    if (!c_l) {
        c_l  = XCreateFontCursor(d, XC_left_side);
        c_r  = XCreateFontCursor(d, XC_right_side);
        c_t  = XCreateFontCursor(d, XC_top_side);
        c_b  = XCreateFontCursor(d, XC_bottom_side);
        c_tl = XCreateFontCursor(d, XC_top_left_corner);
        c_tr = XCreateFontCursor(d, XC_top_right_corner);
        c_bl = XCreateFontCursor(d, XC_bottom_left_corner);
        c_br = XCreateFontCursor(d, XC_bottom_right_corner);
    }
    Cursor c = None;
    switch (ht) {
        case HTLEFT: c = c_l; break;
        case HTRIGHT: c = c_r; break;
        case HTTOP: c = c_t; break;
        case HTBOTTOM: c = c_b; break;
        case HTTOPLEFT: c = c_tl; break;
        case HTTOPRIGHT: c = c_tr; break;
        case HTBOTTOMLEFT: c = c_bl; break;
        case HTBOTTOMRIGHT: c = c_br; break;
        default: break;
    }
    XDefineCursor(d, (Window)(uintptr_t)h, c);
    XUNLOCK();
    wpf_nc_diag("EDGE-CURSOR hwnd=0x%llx ht=%d", (unsigned long long)(uintptr_t)h, ht);
}

int wpf_x11_pump_into_queue(wpf_thread *t)
{
    if (!g_wpf.dpy) return 0;
    Display *d = g_wpf.dpy;
    int produced = 0;

    // 【临时仪器】env `WPF_X11_PUMP_TRACE=1`：打印本函数被调用的次数与 XPending 结果。
    //   用来区分"泵根本没调这个函数"/"XPending 恒 0（事件没到本连接）"/"读到了但翻译层丢弃"。
    {
        static int cached = -1, calls = 0;
        if (cached < 0) {
            const char *e = getenv("WPF_X11_PUMP_TRACE");
            cached = (e && *e && *e != '0') ? 1 : 0;
        }
        if (cached && calls++ < 200) {
            XLOCK();
            int pend = XPending(d);
            XUNLOCK();
            fprintf(stderr, "[X11PUMP] call#%d pending=%d\n", calls, pend);
            fflush(stderr);
        }
    }

    // 【ACC-028 / K-141】把累积的 InvalidateRect 合并成一次 WM_PAINT（WinForms 全靠这条路）
    { extern void wpf_paint_flush(void); wpf_paint_flush(); }

    // 【ACC-017 / K-091】先把 ibus 的 CommitText 信号收掉（非阻塞，最多 4 条）。
    //   放在 XNextEvent 之前，保证"按键 → ibus 处理 → CommitText → WM_CHAR"能在同一轮里走完。
    wpf_ibus_pump();

    XLOCK();
    while (XPending(d)) {
        XEvent ev;
        XNextEvent(d, &ev);
        wpf_idle_attr_note_xev((unsigned)ev.type);   /* 【PM-0117b】X 事件侧直方图 */
        XUNLOCK();   // 翻译层只碰自有状态；放锁避免和终结器线程上的 XDestroyWindow 互等

        // 【D-014】输入法过滤器：被 IM 消费的键事件（预编辑期间的按键）不再翻译成 WM_KEYDOWN/WM_CHAR。
        //   没有输入法服务器时 g_xim == NULL，这一段是 no-op（行为与修前完全一致）。
        //   ⚠️ 必须放在**放锁之后**：XFilterEvent 是 Xlib 调用，且 `continue` 会跳回循环条件（那边要持锁）。
        // 【ACC-017 / K-105】**XIM 已停用** —— 它和 IBus D-Bus 路线抢键（K-104 实测）。
        //   `XFilterEvent` 对字母键返回 True ⇒ 事件被 `continue` 掉，根本到不了 `case KeyPress`，
        //   于是 `ProcessKeyEvent` 收不到真实键（`[XKEYS]` 里 `n/i/h/a/o` 一条都没有）。
        //   现在 IME 全走 IBus D-Bus（K-089~K-097），XIM 这条路只保留代码不启用：
        //   `WPF_LINUX_XIM=1` 时才开，默认关。
        if (g_xim != NULL && getenv("WPF_LINUX_XIM") != NULL) {
            XEvent filtered = ev;
            XLOCK();
            int consumed = XFilterEvent(&filtered, None);
            XUNLOCK();
            if (consumed) {
                // 【ACC-017 / K-079】**不能直接 continue**：IME 上屏的字符就在此刻由
                //   `Xutf8LookupString` 产生。先取出来投给窗口，再跳过键盘翻译。
                wpf_xim_commit(&filtered);
                XLOCK(); continue;
            }
        }

        // 【KEY_DIAG 第一格】"事件到底有没有进到本进程" —— 收到即打（含合成位）。
        //   若注入后这里**一条都没有** ⇒ 事件根本没到我们（注入 id 不是我们的窗口 /
        //   别的客户端持有那个窗口 / 注入被 server 丢掉），与"我们收到了又丢"必须分清。
        // 【诊断】把**每个** X 事件的 type 打出来（env 门控、默认关、有界）。
        //   为什么需要：实测"鼠标移动能到（WM_MOUSEMOVE）而按钮完全不到（BTN=0）"，
        //   而 xwininfo 证实窗口掩码含 ButtonPress/ButtonRelease、指针也在窗口上。
        //   ⇒ 必须看 X 事件循环里究竟收到了哪些 type（4=ButtonPress, 5=ButtonRelease, 6=MotionNotify）。
        {
            static int evn = 0;
            const char *evtr = getenv("WPF_X11_EV_TRACE");
            if (evtr && *evtr && *evtr != '0' && evn++ < 120) {
                fprintf(stderr, "[X11EV] #%d type=%d name=%s window=0x%llx detail=%d send=%d\n",
                        evn, ev.type, wpf_xevent_name(ev.type),
                        (unsigned long long)(uintptr_t)ev.xany.window,
                        (ev.type == ButtonPress || ev.type == ButtonRelease) ? ev.xbutton.button : 0,
                        ev.xany.send_event ? 1 : 0);
            }
        }
        if (ev.type == KeyPress || ev.type == KeyRelease || ev.type == FocusIn || ev.type == FocusOut) {
            wpf_key_diag("XEV %s window=0x%llx send_event=%d（1=XSendEvent 合成）",
                         wpf_xevent_name(ev.type),
                         (unsigned long long)(uintptr_t)ev.xany.window,
                         ev.xany.send_event ? 1 : 0);
        }

        switch (ev.type) {
        case Expose: {
            // 【PM-0116】X `Expose` 是 `WM_PAINT` 的第二条来源（绕过 `g_paint_pending`）。
            //   `xexpose` 自带 x/y/width/height ⇒ 直接记进脏区累加器，让 `BeginPaint`
            //   返回真实暴露矩形而不是整窗。每一条都记（count 只是同批剩余数）。
            {
                extern void wpf_dirty_note_expose(HWND, int32_t, int32_t, int32_t, int32_t);
                wpf_dirty_note_expose((HWND)(uintptr_t)ev.xexpose.window,
                                      ev.xexpose.x, ev.xexpose.y,
                                      (int32_t)ev.xexpose.width, (int32_t)ev.xexpose.height);
            }
            if (getenv("WPF_LINUX_DIRTY_DIAG")) {
                static int exn = 0;
                if (exn++ < 200) {
                    fprintf(stderr, "[EXPOSE] hwnd=0x%llx xywh=(%d,%d,%d,%d) count=%d\n",
                            (unsigned long long)(uintptr_t)ev.xexpose.window,
                            ev.xexpose.x, ev.xexpose.y,
                            ev.xexpose.width, ev.xexpose.height, ev.xexpose.count);
                    fflush(stderr);
                }
            }
            if (ev.xexpose.count == 0) {
                wpf_idle_attr_tag("x11_expose");   /* 【PM-0117b】站点：X Expose 直接 push */
                push(t, (HWND)(uintptr_t)ev.xexpose.window, WM_PAINT, 0, 0, 0, 0);
                wpf_idle_attr_clear();
                produced++;
            }
            break;
        }

        case ConfigureNotify: {
            HWND h = (HWND)(uintptr_t)ev.xconfigure.window;
            // ── 【波 59】`ConfigureNotify` 的 x/y 是**父窗口相对**坐标，不是屏幕坐标 ──────
            //   为什么必须翻译：WM 会把客户窗 reparent 进一个 frame（xfwm4 连**无装饰**的窗口
            //   也这么做）⇒ 窗口被移动/改尺寸后，`ev.xconfigure.x/y` 报的是"在 frame 里的位置"
            //   （恒为 0,0 附近），直接写进窗口表就把 `w->x/y`（结构体注释：客户区左上角在
            //   **root** 上的坐标）搞成 (0,0)：实测 `windowsize 1000 800` 之后表里矩形变成
            //   `0,0 1000x800`，而真实位置是 `+200+150`。
            //   后果不是"读数难看"，而是**托管侧的命中测试整条偏掉**：`WindowChromeWorker`
            //   用 `GetWindowRect()`（= 我们的表）算 `mousePosWindow = 屏幕点 − 窗口原点` ⇒
            //   原点错 200,150 ⇒ 标题栏那一点被算成 y=164 ⇒ `_HitTestNca` 判"客户区" ⇒
            //   **拖动/按钮全失效**（实测：同一点在未 resize 时 ht=2 HTCAPTION、被外部 resize
            //   之后变 ht=1 HTCLIENT）。⇒ 这里换成 root 坐标后再落表。
            // ── 【2026-12-01 坐标系统一】子窗口的 `ConfigureNotify.x/y` **就是**父客户区相对坐标 ──
            //   修前这里对**所有**窗口都做 `XTranslateCoordinates` 换成 root 绝对再落表，
            //   于是子控件被布局挪一次之后，表里就"父相对坐标 = 屏幕绝对坐标"两套混用：
            //   下一次 `SetWindowPos` 把绝对坐标当父相对发出去 ⇒ 控件在 X 上被重复平移
            //   （实测 SCR-07：TextBox 的 `Control.Location` 漂到 712,348 = 绝对 362,198 + 窗体原点 350,150）；
            //   同时 `GetWindowRect`/`ClientToScreen`/`PointToScreen` 各读出一套值 ⇒ 三套 API 互相矛盾。
            //   存储口径（唯一，见 `win32_internal.h` 的 `wpf_window.x` 注释）：**父客户区相对**；
            //   顶层窗的父就是 root ⇒ 那一支仍要翻译成 root 绝对（WM 会把客户窗 reparent 进 frame，
            //   `ev.xconfigure.x/y` 报的是"在 frame 里的位置"，恒为 0,0 附近）。
            int is_child = 0;
            wpf_lock();
            { wpf_window *wc_ = wpf_window_find(h); is_child = wpf_window_is_child(wc_); }
            pthread_mutex_unlock(&g_wpf.lock);
            int pos_ok = is_child ? 1 : 0;      /* 子窗的 x/y 本来就是父客户区相对 ⇒ 直接可信 */
            int cx_root = ev.xconfigure.x, cy_root = ev.xconfigure.y;
            if (!is_child && g_wpf.dpy) {
                Window child = 0; int tx = 0, ty = 0;
                XLOCK();
                if (XTranslateCoordinates(g_wpf.dpy, (Window)(uintptr_t)h, g_wpf.root, 0, 0, &tx, &ty, &child)) {
                    cx_root = tx; cy_root = ty;
                    pos_ok = 1;
                }
                XUNLOCK();
            }
            /* 【B-1】**翻译失败时不许把近似值落表**：修前 `cx_root/cy_root` 预置成
               `ev.xconfigure.x/y`（= 客户窗在 WM frame 里的位置，恒 0,0 附近），
               `XTranslateCoordinates` 失败也照样写进 `w->x/y` ⇒ 表里的 root 绝对坐标被
               悄悄改成 (0,0)（本段注释自己警告过的那件事）。失败 ⇒ 保留表里上一次的值，
               下面写表那一支据此跳过 x/y（宽高仍采纳：它与坐标系无关）。 */
            // ── 【波 59】WM_SIZE 的 wParam 必须反映**窗口状态**，不能恒为 SIZE_RESTORED ──
            //   为什么（这条是"能最大化但窗态立刻被自己改回普通"的根因）：
            //   上游 `Window.WmSize`（`Window.cs:4680-4740`）按 wParam 分派：收到
            //   `SIZE_RESTORED` 就把 `WindowState` 设回 `Normal` 并 fire `StateChanged`。
            //   修前这里恒发 0 ⇒ 一按最大化，WM 改完几何、我们回填窗口表时又把 WPF 的
            //   `WindowState` 掰回 Normal（应用侧的"还原/最大化"按钮图标与后续命令全错位）。
            //   ⇒ 用窗口表里的状态位把 0/1/2 如实送上去（Win32 的 USER32 也是这么发的）。
            // ── 【W89A · `D-G81`】先把 X 侧的权威状态采纳进表，**再**算 `WM_SIZE` 的 wParam ──
            //   为什么这一拍也要做（不只 `PropertyNotify`）：本件实测 xfwm4 的次序是
            //   "**先** `XConfigureWindow`、**后**写 `_NET_WM_STATE`"（读数：两行 `CONFIGURE
            //   1280x1000` 在 `PROPERTY … x_maximized=1` **之前**）⇒ 若只在属性事件上采纳，
            //   这一拍发出去的 `WM_SIZE` 仍然是 `SIZE_RESTORED`，托管侧那一瞬仍被判成"普通"。
            //   两处调**同一个幂等**函数 ⇒ 谁先到谁生效，后到的那次什么都不做。
            //   代价：每个 `ConfigureNotify` 多一次 `XGetWindowProperty` 往返（与隔壁
            //   `XTranslateCoordinates` 同量级；只对**顶层**窗口问）。
            //   ⚠️ 这里**只采纳、不自己派发** `WM_SIZE`：下面那段本来就要按（已更新的）
            //   状态位发一条正确的 `WM_SIZE` ⇒ 多派一条就是重复（本仓纪律：消息条数也是读数）。
            wpf_x11_sync_window_state(h, "CONFIGURE", NULL, NULL, NULL);
            int sizecode = WM_SIZECODE_RESTORED;
            wpf_lock();
            wpf_window *w = wpf_window_find(h);
            if (w) {
                if (pos_ok) { w->x = cx_root; w->y = cy_root; }
                else        { cx_root = w->x; cy_root = w->y; }  /* 翻译失败：不改表，WM_MOVE 用旧值 */
                w->width = ev.xconfigure.width;
                w->height = ev.xconfigure.height;
                w->border = ev.xconfigure.border_width;
                if (w->iconified)      sizecode = WM_SIZECODE_MINIMIZED;
                else if (w->maximized) sizecode = WM_SIZECODE_MAXIMIZED;
            }
            pthread_mutex_unlock(&g_wpf.lock);
            // 【W89A 仪器】`ConfigureNotify ⇒ WM_SIZE` 的 wParam **取自窗口表缓存** ⇒ 这一行
            //   是"缓存没跟上 ⇒ 托管侧被掰回 Normal"那条因果的现场读点（只打印）。
            wpf_wstate_diag("CONFIGURE hwnd=0x%llx %dx%d@+%d+%d ⇒ WM_SIZE sizecode=%d "
                            "(缓存 maximized=%d iconified=%d)",
                            (unsigned long long)(uintptr_t)h,
                            ev.xconfigure.width, ev.xconfigure.height, cx_root, cy_root, sizecode,
                            (w ? w->maximized : -1), (w ? w->iconified : -1));
            push(t, h, WM_SIZE, (WPARAM)sizecode,
                 (LPARAM)((((uint32_t)ev.xconfigure.height & 0xFFFF) << 16) |
                          ((uint32_t)ev.xconfigure.width & 0xFFFF)), 0, 0);
            push(t, h, WM_MOVE, 0,
                 (LPARAM)((((uint32_t)cy_root & 0xFFFF) << 16) |
                          ((uint32_t)cx_root & 0xFFFF)), 0, 0);
            produced += 2;
            break;
        }

        case UnmapNotify: {
            // ── 【波 59】"图标化"与"隐藏"在 X 侧都是 Unmap，但 Win32 语义完全不同 ────────
            //   最小化在 Win32 里**不发** `WM_SHOWWINDOW(FALSE)`（窗口仍算可见，只是
            //   `SIZE_MINIMIZED`）；xfwm4 的最小化就是 unmap ⇒ 若照旧发 WM_SHOWWINDOW(0)，
            //   上游 `Window._isVisible` 会变 false，之后"还原"路径里那句
            //   `if (_isVisible) ShowWindow(...)`（`Window.cs:5177`）整段被跳过 ⇒
            //   **最小化之后就还原不回来**。⇒ 图标化期间**吃掉** WM_SHOWWINDOW，
            //   改由 MapNotify 补 `WM_SIZE(SIZE_RESTORED)`（与 Win32 的还原读数同形）。
            HWND h = (HWND)(uintptr_t)ev.xunmap.window;
            wpf_lock();
            wpf_window *w = wpf_window_find(h);
            int iconified = w ? w->iconified : 0;
            pthread_mutex_unlock(&g_wpf.lock);
            if (!iconified) {
                push(t, h, WM_SHOWWINDOW, 0, 0, 0, 0);
                produced++;
            }
            break;
        }

        case MapNotify: {
            HWND h = (HWND)(uintptr_t)ev.xmap.window;
            wpf_lock();
            wpf_window *w = wpf_window_find(h);
            int was_iconified = w ? w->iconified : 0;
            int cx = w ? w->x : 0, cy = w ? w->y : 0, cw = w ? w->width : 0, ch = w ? w->height : 0;
            if (w && was_iconified) w->iconified = 0;      // 反图标化：回到"可见 + 普通状态"
            pthread_mutex_unlock(&g_wpf.lock);
            if (was_iconified) {
                push(t, h, WM_SIZE, (WPARAM)WM_SIZECODE_RESTORED,
                     (LPARAM)((((uint32_t)ch & 0xFFFF) << 16) | ((uint32_t)cw & 0xFFFF)), 0, 0);
                push(t, h, WM_MOVE, 0,
                     (LPARAM)((((uint32_t)(int16_t)cy) << 16) | ((uint32_t)(int16_t)cx & 0xFFFF)), 0, 0);
                produced += 2;
            } else {
                push(t, h, WM_SHOWWINDOW, 1, 0, 0, 0);
                produced++;
            }
            // ── 【波 60 · 工作区切换白屏】MapNotify 后补一条 `WM_PAINT` ────────────────
            //   现场：RDP 里 Ctrl+滚轮切工作区再切回，窗口 `IsViewable` 600x518 但截图 **1 色**，
            //   且 `windowmap` / `windowsize 601` 都救不回来，只能重启进程（重启后 726 色）。
            //   机制：切工作区时 WM 对窗口 `unmap`→`map`，X 侧合成表面（backing/XCBSurface）
            //   已丢；X 只保证"新暴露区域"发 `Expose`，被 unmap 过的整窗不保证补发。
            //   WPF 的渲染线程在 surface 丢失后不会自己重建，必须收到 `WM_PAINT`
            //   （`HwndTarget` 的脏区/重绘入口）才会重新提交一帧。
            //   Win32 的 USER32 在 `ShowWindow(SW_SHOW)` 之后同样会触发 WM_PAINT，语义对齐。
            //   【波 60 第二次】这里必须用**异步投递** `PostMessageW` 而不是 `push` 同步入队：
            //   实测 `push` 版在"首次 map"就会同步派发 WM_PAINT，撞上 WPF 启动期的渲染线程
            //   初始化 ⇒ 窗口 2304x1440 但截图 1 色（白屏），回滚即恢复 726 色。
            //   `PostMessageW` 走队列、由事件泵下一轮处理，避开启动重入。
            // 【PM-0116 v5】这条是**有意整窗重绘**（切工作区后 surface 已丢），不走 `g_paint_pending`。
            //   显式记一条整窗脏区 ⇒ `BeginPaint` 的读数落在 `fullnote=` 上，不再混进 `fallback=`。
            { extern void wpf_dirty_note_full(HWND); wpf_dirty_note_full(h); }
            wpf_idle_attr_tag("x11_mapnotify");   /* 【PM-0117b】站点：MapNotify 补投 */
            PostMessageW(h, WM_PAINT, 0, 0);
            wpf_idle_attr_clear();
            produced++;
            break;
        }

        case KeyPress:
        case KeyRelease: {
            HWND h = (HWND)(uintptr_t)ev.xkey.window;
            // 物理键 → VK 仍用**未按 Shift** 的 keysym（VK 描述"哪个键"，不是"哪个字符"）
            KeySym ks = XLookupKeysym(&ev.xkey, 0);
            // 【ACC-017 / K-102】**先看清事件本身**，别再猜 xdotool 的哪种模式。
            //   判据里 `ProcessKeyEvent(kv=0 kc=0)` 说明 keysym 和 keycode 都是 0，
            //   但手工测试时同一份 shim 是好的 ⇒ 必须把事件的原始字段打出来。
            if (getenv("WPF_LINUX_KEY_DIAG")) {
                static int kx = 0;
                if (kx++ < 40) {
                    fprintf(stderr, "[XKEYS] type=%d send_event=%d keycode=%u state=0x%x keysym=0x%lx window=0x%lx\n",
                            ev.type, ev.xany.send_event ? 1 : 0, ev.xkey.keycode, ev.xkey.state,
                            (unsigned long)ks, (unsigned long)ev.xkey.window);
                    fflush(stderr);
                }
            }
            // 【ACC-017 / K-091】**先问 ibus**：键要不要被输入法消费。
            //   只有在 KeyPress 且 ibus 已就绪时才问（KeyRelease 不参与 IME）。
            //   ibus 回 TRUE 表示它吃了这个键（正在组词），我们就不再翻译成 WM_KEYDOWN；
            //   它同时会通过 `CommitText` 信号把最终字符串送来（由 wpf_ibus_pump 收）。
            if (ev.type == KeyPress) {
                static int kb = 0;
                if (getenv("WPF_LINUX_KEY_DIAG") && kb++ < 30) {
                    fprintf(stderr, "[IBUS] KeyPress kv=0x%lx avail=%d\n", (unsigned long)ks, wpf_ibus_available());
                    fflush(stderr);
                }
            }
            // 【ACC-017 / K-097】**组词期间只拦"原始键投递"，但必须继续把键送给 ibus**。
            //   ⚠️ 第一版写成"composing 就直接 break"，结果连 `ProcessKeyEvent` 都跳过了
            //   ⇒ ibus 只收到第一个 `n`、后续 `i/h/a/o` 全断 ⇒ 组词失败、输入框空白（实测踩到）。
            //   正确做法：先无条件把键交给 ibus（它需要后续键来组词），
            //   只跳过后面那段"翻译成 WM_KEYDOWN/WM_CHAR"的逻辑。
            int composing_before = wpf_ibus_is_composing();
            if (ev.type == KeyPress && wpf_ibus_available()) {
                unsigned int kout = 0;
                if (wpf_ibus_process_key((unsigned int)ks, (unsigned int)ev.xkey.keycode,
                                         (unsigned int)ev.xkey.state, &kout)) {
                    produced++;   // 计入"被消费"，避免上层以为丢消息
                    break;
                }
            }
            /* 【PM-0121-A】组词态**不能整条丢 KeyPress**：
               旧实现在这里 `break` ⇒ 组词期间只有 KeyRelease 被翻译，`WM_KEYDOWN` 一条都到不了应用
               ⇒ 回车（提交键）、退格、方向键全部失效（实测：Return 只剩 `KEYUP`，`KEYDOWN` 消失）。
               Win32 语义：组词期间按键**照常投 WM_KEYDOWN/KEYUP**，只压掉 `WM_CHAR`
               （字符由 ibus 的 `CommitText` 负责，否则会重复插入）。 */
            int suppress_char = composing_before;
            /* 【PM-0125 去重】ibus 在场时，字符所有权归 ibus（CommitText）：按键路径只发 WM_KEYDOWN。
               背景：端口把 `_eatCharMessages` 修成「只吞紧邻一条」之后，按键路径与 CommitText
               两条都活 ⇒ 打 `xyz` 得到 `xyzxyz`。门控 `WPF_LINUX_IBUS_DEDUP=1`，且仅在 ibus 真在用
               时生效（`WPF_LINUX_IBUS=0` 的逃生档行为不变）；默认关 ⇒ 行为与修前一致。 */
            if (wpf_ibus_available() && getenv("WPF_LINUX_IBUS_DEDUP")) {
                /* 【PM-0125 v3】字符所有权按**键类**划分：
                     · 拉丁字母 —— 归 ibus：按键路径不发 `WM_CHAR`，字符由 `CommitText` 交付；
                     · 组词中的空格 —— 归 ibus（它是选候选/提交键，不能重复投递）；
                     · 其余（符号/数字等）—— **即使处在组词态也走按键路径**：
                       实测 `a-b@c` 里 `-`/`@` 既不进 preedit 也不进 CommitText（commit 只有 3 个字母），
                       压掉就只有丢字。 */
                int is_letter = ((ks >= 0x41 && ks <= 0x5A) || (ks >= 0x61 && ks <= 0x7A));
                int is_space = (ks == 0x20);
                /* 【PM-0125 v7】组词标志必须在**问完 ibus 之后**再读一次：v6 是在 `ProcessKeyEvent`
                   之前读的，而 ibus 的 preedit 是 D-Bus 异步信号，`:10` 上那一刻还没派发
                   ⇒ 读到上一拍的 `false`，整段 flush 被跳过（`a-b@c` → `a-@bc` 的成因）。 */
                extern void wpf_ibus_pump(void);
                extern int wpf_ibus_commit_seq(void);
                wpf_ibus_pump();                 /* 先派发已到达的 preedit/commit 信号 */
                int composing_now = wpf_ibus_is_composing();
                /* 【PM-0125 v7a】flush 只对**可打印的非字母键**（符号/数字/标点）触发。
                   功能键（Shift/Super/BackSpace/方向键/Return…）不该触发提交，否则每个 Shift
                   都白等 100ms —— 实测 `ks=0xffe3 / 0xff08` 全走了 flush、各等满 100ms。 */
                int printable = (ks >= 0x20 && ks <= 0x7e);
                if (is_letter)                                  suppress_char = 1;
                else if (is_space && (composing_now || composing_before)) suppress_char = 1;
                else if (!printable)                            suppress_char = 0;   /* 功能键：不打 flush */
                else {
                    /* 【PM-0125 v4】符号/数字在组词态到达：**先 flush 当前组词再插符号**，
                       否则符号会立即插入、字母等 Return 才提交 ⇒ `a-b@c` 变成 `-@abc`。
                       做法：把一条 Return 送给 ibus（引擎借它提交候选/原始串），
                       再泵一次信号把 CommitText 派发掉，然后本键走按键路径。 */
                    /* 【PM-0125 v7】v6 在 `:10` 仍 FAIL 的原因（实测 `a-b@c` → `a-@bc`）：
                       v6 在**问 ibus 之前**就读了 `composing_before`，而 ibus 的 preedit 是
                       D-Bus 异步信号，可能要到下一轮 pump 才派发 ⇒ `@` 到达时读到的还是上一拍的
                       false，整段 flush 被跳过；符号立即插入、`b` 之后才随 `bc` 一起提交（拆两次）。
                       v7 改成**问完再判**：本条键已经过同步的 `ProcessKeyEvent`，
                       先泵一轮把已到达的 preedit 信号派发掉，再读组词标志；判定组词后送 Return，
                       并等「提交真的到达 + 连续 3ms 无新提交」才放行符号 —— 只等一次 `CommitText`
                       不够（`:10` 会拆成多次），100ms 上限，超时按原行为放行并打诊断，绝不吞键。 */
                    if (composing_now || composing_before) {
                        int seq0 = wpf_ibus_commit_seq();
                        wpf_ibus_process_key(0xff0d /*Return*/, 36, 0, NULL);
                        int waited = 0, quiet = 0, got = 0, cap_ms = 100;
                        while (waited < cap_ms) {
                            wpf_ibus_pump();
                            int s = wpf_ibus_commit_seq();
                            /* 每来一次提交都重置安静窗：`:10` 上同一次 flush 可能拆成多次 CommitText */
                            if (s != seq0) { got = 1; seq0 = s; quiet = 0; }
                            else if (got && ++quiet >= 3) break;
                            usleep(1000);
                            ++waited;
                        }
                        if (getenv("WPF_LINUX_KEY_DIAG")) {
                            fprintf(stderr, "[IBUS] flush ks=0x%lx before=%d now=%d commit=%d wait_ms=%d\n",
                                    (unsigned long)ks, composing_before, composing_now, got, waited);
                            fflush(stderr);
                            if (!got) {
                                fprintf(stderr, "[IBUS] flush 未收到 CommitText：%dms 后放行符号\n", waited);
                                fflush(stderr);
                            }
                        }
                    }
                    suppress_char = 0;
                }
            }
            uint32_t vk = keysym_to_vk(ks);
            // 字符用 Xlib 按**当前修饰键**翻译的结果（补丁 F1）：
            //   旧版把未按 Shift 的 keysym 直接当字符 ⇒ `Shift+a` 也产小写 'a'（大写丢失）。
            char chbuf[8] = { 0 };
            KeySym ksChar = 0;
            int chn = XLookupString(&ev.xkey, chbuf, (int)sizeof(chbuf), &ksChar, NULL);
            // lParam：bit0-15 重复计数(1)、bit16-23 扫描码、bit24 扩展位、
            //         bit30 之前是否按下、bit31 转换位(1=释放)
            uint32_t repeat = 1;
            uint32_t scan = vk & 0xFF;
            int isUp = (ev.type == KeyRelease);
            LPARAM lp = (LPARAM)((repeat & 0xFFFF) | ((scan & 0xFF) << 16) |
                                 ((isUp ? 1u : 0u) << 31));
            BOOL altDown = (ev.xkey.state & Mod1Mask) != 0;
            BOOL ctrlDown = (ev.xkey.state & ControlMask) != 0;
            // [D-K1] 把修饰键掩码与本次按键落表 —— 这是 `GetKeyState` 的唯一数据来源。
            wpf_keystate_sync_modifiers(ev.xkey.state);
            wpf_keystate_note_key(vk, isUp);
            // [D-K1 · 波 20] 把"此刻"的修饰位盖到随后推入的消息上（KEYDOWN/KEYUP 与 WM_CHAR 都会带上）。
            wpf_keystate_set_push_mods(wpf_keystate_event_mods(ev.xkey.state, vk, isUp));
            uint32_t m = isUp ? (altDown ? WM_SYSKEYUP : WM_KEYUP)
                              : (altDown ? WM_SYSKEYDOWN : WM_KEYDOWN);
            push(t, h, m, (WPARAM)vk, lp, ev.xkey.x, ev.xkey.y);
            produced++;

            // ── WM_CHAR（补丁 F1：按 Win32 `TranslateMessage`/`ToUnicode` 的语义）──────
            //   Windows 上 WM_CHAR 的产生规则（实测口径）：
            //     · 只对**按下**产生；
            //     · **Ctrl+字母不产生**（所以 Ctrl+A 是"全选"，不是插入 'a'）——本 shim 旧版
            //       无条件产生 ⇒ T3 的 runner 第一步 `ctrl+a` 会**插一个字符**，行为错；
            //     · 字符按**修饰键**翻译（Shift/CapsLock/CapsLock+Shift），死键/组合键不产单字符
            //       ⇒ 用 `XLookupString` 而不是裸 keysym（旧版丢 Shift，见上）。
            const char *why = NULL;
            if (suppress_char)                              why = "组词中不产 WM_CHAR（字符由 ibus CommitText 投递）";
            else if (isUp)                                  why = "释放事件不产字符";
            else if (ctrlDown && !altDown)                  why = "Ctrl 组合不产字符（Win32 语义：Ctrl+A 应是全选）";
            else if (chn != 1)                              why = "XLookupString 未给出单字符（死键/组合/非打印键）";
            else if ((unsigned char)chbuf[0] < 0x20)        why = "控制字符（<0x20）不产 WM_CHAR";
            if (!why) {
                push(t, h, WM_CHAR, (WPARAM)(uint32_t)(unsigned char)chbuf[0], lp, ev.xkey.x, ev.xkey.y);
                produced++;
            }

            // 【KEY_DIAG 第二/三格】"收到且翻译了吗 / 没产字符的原因"
            wpf_lock();
            BOOL known = (wpf_window_find(h) != NULL);
            pthread_mutex_unlock(&g_wpf.lock);
            wpf_key_diag("KEY %s hwnd=0x%llx keycode=%u state=0x%x ks=0x%lx ksChar=0x%lx vk=0x%x 窗口在表里=%d → %s%s",
                         isUp ? "KeyRelease" : "KeyPress",
                         (unsigned long long)(uintptr_t)h, ev.xkey.keycode, ev.xkey.state,
                         (unsigned long)ks, (unsigned long)ksChar, vk, known ? 1 : 0,
                         isUp ? "WM_KEYUP" : (altDown ? "WM_SYSKEYDOWN" : "WM_KEYDOWN"),
                         why ? "" : " + WM_CHAR");
            if (why) wpf_key_diag("DROP WM_CHAR 原因：%s（keycode=%u state=0x%x）", why, ev.xkey.keycode, ev.xkey.state);
            wpf_keystate_set_push_mods(0);   // 后面的非按键事件不带修饰位
            if (!known) wpf_key_diag("警告：事件窗口 0x%llx 不在本 shim 的窗口表里 ⇒ 该消息派发时找不到窗口（会被 DefWindowProc 吃掉）",
                                     (unsigned long long)(uintptr_t)h);
            break;
        }

        case ButtonPress:
        case ButtonRelease: {
            HWND h = (HWND)(uintptr_t)ev.xbutton.window;
            int down = (ev.type == ButtonPress);
            unsigned b = ev.xbutton.button;
            // 【D-008 最后一跳】维护"消息时刻"的鼠标键态（Win32 `key_state` 布局：bit7 = 按下）。
            //   为什么不由 XQueryPointer 兜底就够：`GetKeyState(VK_LBUTTON)` 在 WM_LBUTTONDOWN
            //   派发期间被 WPF 的 `Win32MouseDevice.GetButtonStateFromSystem` 调用，而 XTest 合成的
            //   按钮态在那个往返里还读不到 ⇒ 恒 Released。改成"翻译时登记"才是 Win32 的队列语义。
            {
                int vk = (b == Button1) ? 0x01 : (b == Button3) ? 0x02 : (b == Button2) ? 0x04 : 0;
                if (vk) {
                    wpf_lock();
                    if (down) g_wpf.key_state[vk] |= 0x80;
                    else      g_wpf.key_state[vk] &= (uint8_t)~0x80;
                    // 诊断（有界，env 门控）：确认翻译层真的登记了鼠标键态。
                    //   `WPF_LINUX_KEYSTATE_TRACE=1` 时每进程打 12 行 —— D-008 的下一步要靠这条读数
                    //   （已确认：按下时表=0x80、释放时 0x00；但**整批抽干**后 WPF 才派发，
                    //    所以 GetKeyState 在 Preview MouseDown 里读到的已经是 0x00）。
                    {
                        static int ks_on = -1, ksn = 0;
                        if (ks_on < 0) { const char *e = getenv("WPF_LINUX_KEYSTATE_TRACE"); ks_on = (e && *e && *e != '0') ? 1 : 0; }
                        if (!ks_on) { /* 无 trace */ }
                        else if (ksn++ < 12) {
                            fprintf(stderr, "[MSK] vk=0x%x down=%d table=0x%02x\n", vk, down, g_wpf.key_state[vk]);
                            fflush(stderr);
                        }
                    }
                    pthread_mutex_unlock(&g_wpf.lock);
                }
            }
            WPARAM mk = xstate_to_mk(ev.xbutton.state, b);
            uint32_t m;
            if (b == Button4 || b == Button5 || b == 6 || b == 7) {
                // 滚轮：Button4/5 竖直、6/7 水平。WM_MOUSEWHEEL 的 lParam 是**屏幕**坐标。
                if (!down) break;   // 滚轮只发按下那次
                int delta = (b == Button4 || b == 6) ? 120 : -120;
                m = (b >= 6) ? WM_MOUSEHWHEEL : WM_MOUSEWHEEL;
                WPF_POINT scr = { ev.xbutton.x_root, ev.xbutton.y_root };
                push(t, h, m, (WPARAM)(((uint32_t)(int32_t)delta << 16) | (uint32_t)mk),
                     xy_lparam(scr.x, scr.y), ev.xbutton.x, ev.xbutton.y);
                produced++;
                break;
            }
            switch (b) {
                case Button1: m = down ? WM_LBUTTONDOWN : WM_LBUTTONUP; break;
                case Button2: m = down ? WM_MBUTTONDOWN : WM_MBUTTONUP; break;
                case Button3: m = down ? WM_RBUTTONDOWN : WM_RBUTTONUP; break;
                default:      m = down ? WM_XBUTTONDOWN : WM_XBUTTONUP; break;
            }
            // 【波 46 仪器】原始字段全打（判"抓取重放"的可靠签名）：env 走 WPF_LINUX_KEY_DIAG，有界。
            {
                static int bn = 0;
                if (bn++ < 60)
                    wpf_key_diag("BTN type=%s btn=%d win=0x%llx state=0x%x time=%lu send=%d subwin=0x%llx xy=%d,%d same_screen=%d",
                                 down ? "Press" : "Release", (int)b, (unsigned long long)(uintptr_t)h,
                                 (unsigned)ev.xbutton.state, (unsigned long)ev.xbutton.time,
                                 (int)ev.xbutton.send_event, (unsigned long long)ev.xbutton.subwindow,
                                 ev.xbutton.x, ev.xbutton.y, (int)ev.xbutton.same_screen);
            }

            // ══ 【波 59 · B】非客户区命中：先问 `WM_NCHITTEST`，再决定这条按下怎么走 ══
            // 【修前】这里**无条件**把 X 的 ButtonPress 翻成 `WM_LBUTTONDOWN` 打进客户区，
            //   而 `WM_NCHITTEST` 在整个 shim 里**从没被派发过**（全仓只有
            //   `win32_core.c` 的 `DefWindowProcW` 那个 `case`、`win32_internal.h` 的宏、
            //   `win32_msg.c` 的调试名表三处 ⇒ 与波 58 的 `WM_GETMINMAXINFO` 同型：**死码**）
            //   ⇒ `WindowChrome` 的自绘标题栏/缩放边框**永远收不到命中测试**。
            // 【Win32 的真实顺序】USER32 在把点击发给窗口前先发 `WM_NCHITTEST`：
            //   `HTCLIENT` ⇒ 发 `WM_LBUTTONDOWN`（本 shim 修前的行为，保持不变）；
            //   非客户区码（`HTCAPTION`/`HT*`）⇒ 只发 `WM_NCLBUTTONDOWN`，并在**默认处理**里
            //   由系统进入模态 move/size 循环。
            // 【本 shim 的落地】命中"算什么"由托管窗口过程回答（`WindowChromeWorker` /
            //   `Window.WmNcHitTest`）；"真去搬/缩"由**我们**按 motion 驱动（没有 USER32 的
            //   模态循环，而 EWMH `_NET_WM_MOVERESIZE` 在本装置上实测无效 —— 见
            //   `wpf_x11_moveresize_window` 的注释）。按下时**只登记**，不动窗口：
            //   ① 这样"双击标题栏"才收得到第二击（一旦按下就发 moveresize，xfwm4 会 grab 指针
            //      把第二击吃掉 —— 修前实测双击只打出 1 条 `[NC_DIAG] NC-PRESS`）；
            //   ② 也让"按在边框上但没拖"不会意外开始缩放。
            if (b == Button1 && down) {
                int ht = wpf_core_nc_hit_test(h, ev.xbutton.x_root, ev.xbutton.y_root);
                // 【波 60】WPF 回 HTCLIENT 时用本地边缘判定兜底（普通窗口的 ResizeMode 常未覆盖边缘）
                if (ht == HTCLIENT) {
                    int eht = wpf_x11_edge_hit(h, ev.xbutton.x_root, ev.xbutton.y_root);
                    if (eht != HTCLIENT) {
                        wpf_nc_diag("EDGE-FALLBACK hwnd=0x%llx WPF 回 HTCLIENT，本地边缘判定=%d",
                                    (unsigned long long)(uintptr_t)h, eht);
                        ht = eht;
                    }
                }
                {   // 【波 59 仪器】每一次按键都打"问到的命中码"（含 HTCLIENT）：
                    //   判据"拖不动"必须能区分"没问/问回客户区/问回非客户区但 WM 不搬"三种现场。
                    wpf_lock();
                    wpf_window *wi = wpf_window_find(h);
                    int wx = wi ? wi->x : -1, wy = wi ? wi->y : -1;
                    int ww = wi ? wi->width : -1, wh = wi ? wi->height : -1;
                    int top = (wi && !wi->is_message_only && wi->parent == NULL) ? 1 : 0;
                    pthread_mutex_unlock(&g_wpf.lock);
                    wpf_nc_diag("NC-HIT hwnd=0x%llx ht=%d root=%d,%d top=%d 表里矩形=%d,%d %dx%d",
                                (unsigned long long)(uintptr_t)h, ht, ev.xbutton.x_root, ev.xbutton.y_root,
                                top, wx, wy, ww, wh);
                }
                if (ht != HTCLIENT) {
                    uint64_t now = wpf_now_ms();
                    int dbl = 0;
                    if (ht == HTCAPTION && g_nc_click_ms &&
                        now - g_nc_click_ms <= 400 &&
                        abs(ev.xbutton.x_root - g_nc_click_x) <= 4 &&
                        abs(ev.xbutton.y_root - g_nc_click_y) <= 4) dbl = 1;
                    LPARAM scr = xy_lparam(ev.xbutton.x_root, ev.xbutton.y_root);
                    push(t, h, dbl ? WM_NCLBUTTONDBLCLK : WM_NCLBUTTONDOWN, (WPARAM)ht, scr,
                         ev.xbutton.x, ev.xbutton.y);
                    produced++;
                    g_nc_hwnd = h; g_nc_ht = ht; g_nc_started = 0;
                    g_nc_px = ev.xbutton.x_root; g_nc_py = ev.xbutton.y_root;
                    if (!dbl) {
                        // 记下按下时的客户区矩形（拖动/缩放的锚点）
                        wpf_lock();
                        wpf_window *w = wpf_window_find(h);
                        if (w) { g_nc_x = w->x; g_nc_y = w->y; g_nc_w = w->width; g_nc_h = w->height; }
                        pthread_mutex_unlock(&g_wpf.lock);
                        wpf_x11_pointer_grab(h, 1);   // 抓指针：拖出窗口也要继续收 motion
                        g_nc_click_ms = 0;            // 正在拖动 ⇒ 不作双击计数
                    } else {
                        g_nc_click_ms = 0;
                    }
                    if (ht == HTCAPTION && !dbl) { /* 抬起时才登记"一次点击" */ }
                    wpf_nc_diag("NC-PRESS hwnd=0x%llx ht=%d%s root=%d,%d start=%d,%d %dx%d",
                                (unsigned long long)(uintptr_t)h, ht, dbl ? " (DBLCLK)" : "",
                                ev.xbutton.x_root, ev.xbutton.y_root, g_nc_x, g_nc_y, g_nc_w, g_nc_h);
                    break;   // ⚠️ 非客户区按下**不进客户区**：不发 WM_LBUTTONDOWN
                }
            }
            if (b == Button1 && !down && g_nc_hwnd == h) {
                // 配对抬起（Win32：非客户区按下 ⇒ 抬起是 WM_NCLBUTTONUP）
                push(t, h, WM_NCLBUTTONUP, (WPARAM)g_nc_ht,
                     xy_lparam(ev.xbutton.x_root, ev.xbutton.y_root), ev.xbutton.x, ev.xbutton.y);
                produced++;
                wpf_x11_pointer_grab(h, 0);
                if (!g_nc_started && g_nc_ht == HTCAPTION) {
                    // 没拖动 ⇒ 这是一次"点击标题栏"：登记给双击判定用
                    g_nc_click_ms = wpf_now_ms();
                    g_nc_click_x = ev.xbutton.x_root;
                    g_nc_click_y = ev.xbutton.y_root;
                }
                wpf_nc_diag("NC-RELEASE hwnd=0x%llx ht=%d root=%d,%d 拖动过=%d",
                            (unsigned long long)(uintptr_t)h, g_nc_ht,
                            ev.xbutton.x_root, ev.xbutton.y_root, g_nc_started);
                g_nc_hwnd = NULL; g_nc_ht = HTCLIENT; g_nc_started = 0;
                break;
            }

            /* ⏪ 【波 59 · E3】客户区路径的**抓取重放去重闸**（三项合取 ③′＋②＋①；见文件头注释） */
            {
                const int is_btn123 = (b == Button1 || b == Button2 || b == Button3);
                if (is_btn123 && down) {
                    const int dt = (g_x_e3_live_button == (int)b)
                                 ? (int)(ev.xbutton.time - g_x_e3_live_time) : -1;
                    g_x_e3_press++;
                    if (g_x_e3_live_button == 0) {          /* 新点击：② 开窗（首条 press 即将交付） */
                        g_x_e3_click_no++;
                        g_x_e3_live_button = (int)b; g_x_e3_live_time = ev.xbutton.time;
                        g_x_e3_deliver++;
                        wpf_e3_note("press", (int)b, (unsigned long)(uintptr_t)h, ev.xbutton.time,
                                    dt, 0, 0, "DELIVER(first-press)");
                    } else if (g_x_e3_live_button == (int)b && dt >= 0 && dt <= wpf_e3_dt_bound_ms()) {
                        /* ③′ 命中：同 button ∧ 无中间 release ∧ 序关系（time 不倒退）∧ 间隔 ≤ 界 */
                        g_x_e3_cand++; g_x_e3_replay_set |= (1UL << (b & 31));
                        if (wpf_e3_dedup_on()) {
                            g_x_e3_drop++; g_x_e3_drop_set |= (1UL << (b & 31));
                            wpf_e3_note("press", (int)b, (unsigned long)(uintptr_t)h, ev.xbutton.time,
                                        dt, 1, 1, "DROP(replay:same-button+no-release+ordered)");
                            break;                          /* ← **不交付**：本条的 `produced` 不涨 */
                        }
                        g_x_e3_deliver++;
                        wpf_e3_note("press", (int)b, (unsigned long)(uintptr_t)h, ev.xbutton.time,
                                    dt, 1, 0, "DELIVER(replay-cand-but-dedup=off)");
                    } else {
                        /* ③′ 不成立（异 button／间隔过大／无活窗）⇒ **照常交付**并重置基准 */
                        g_x_e3_live_button = (int)b; g_x_e3_live_time = ev.xbutton.time;
                        g_x_e3_deliver++;
                        wpf_e3_note("press", (int)b, (unsigned long)(uintptr_t)h, ev.xbutton.time,
                                    dt, 0, 0, "DELIVER(other-button-or-dt-too-big)");
                    }
                } else if (is_btn123 && !down) {            /* 抬起：关窗（②的窗口在 release 处结束） */
                    if (g_x_e3_live_button == (int)b) g_x_e3_live_button = 0;
                    wpf_e3_note("release", (int)b, (unsigned long)(uintptr_t)h, ev.xbutton.time,
                                -1, 0, 0, "DELIVER(release)");
                }
            }
            // 【D-008】把"入队时刻的左键态"随消息带走（出队时由 apply_queue_mods 覆盖）
            wpf_keystate_set_push_mods(down ? 0x10 : 0);
            push(t, h, m, mk, xy_lparam(ev.xbutton.x, ev.xbutton.y),
                 ev.xbutton.x, ev.xbutton.y);
            wpf_keystate_set_push_mods(0);   // 后续非鼠标事件不继承
            produced++;
            break;
        }

        case MotionNotify: {
            HWND h = (HWND)(uintptr_t)ev.xmotion.window;
            // 【自愈】抓取只在"NC 按下后的拖动"期间有意义。若已经不在那次交互里（`g_nc_hwnd`
            //   已被清空），却仍处于抓取态，说明存在**残留抓取** ⇒ 主动释放，避免永久吃掉
            //   按钮事件（见 `wpf_x11_pointer_grab` 的注释：修前这正是"点不动"的现场）。
            if (g_nc_hwnd == NULL && g_x11_grabbed) {
                wpf_x11_pointer_grab(h, 0);
                g_x11_grabbed = 0;
                wpf_nc_diag("GRAB-SELFHEAL 残留抓取已释放 hwnd=0x%llx", (unsigned long long)(uintptr_t)h);
            }
            // ── 【波 59 · B】NC 拖动/缩放的**驱动**：按下之后由 motion 决定搬多少 ───────
            //   为什么不让 WM 代劳：EWMH `_NET_WM_MOVERESIZE` 在本装置的 xfwm4 上实测无效
            //   （外部工具在按住左键期间单独发它，窗口纹丝不动）⇒ 只能自己按帧算几何，
            //   每帧把目标客户区矩形交给 `_NET_MOVERESIZE_WINDOW`（WM 连 frame 一起摆）。
            //   3px 死区：避免"点一下标题栏"被判成拖动（Win32 的 move loop 也有死区）。
            if (g_nc_hwnd == h) {
                int dx = ev.xmotion.x_root - g_nc_px;
                int dy = ev.xmotion.y_root - g_nc_py;
                if (!g_nc_started && abs(dx) <= 3 && abs(dy) <= 3) break;   // 死区内：吞掉，不动
                g_nc_started = 1;
                int nx = g_nc_x, ny = g_nc_y, nw = g_nc_w, nh = g_nc_h;
                switch (g_nc_ht) {
                    case HTCAPTION:     nx = g_nc_x + dx; ny = g_nc_y + dy; break;
                    case HTLEFT:        nx = g_nc_x + dx; nw = g_nc_w - dx; break;
                    case HTRIGHT:       nw = g_nc_w + dx; break;
                    case HTTOP:         ny = g_nc_y + dy; nh = g_nc_h - dy; break;
                    case HTBOTTOM:      nh = g_nc_h + dy; break;
                    case HTTOPLEFT:     nx = g_nc_x + dx; nw = g_nc_w - dx;
                                        ny = g_nc_y + dy; nh = g_nc_h - dy; break;
                    case HTTOPRIGHT:    nw = g_nc_w + dx;
                                        ny = g_nc_y + dy; nh = g_nc_h - dy; break;
                    case HTBOTTOMLEFT:  nx = g_nc_x + dx; nw = g_nc_w - dx;
                                        nh = g_nc_h + dy; break;
                    case HTBOTTOMRIGHT: nw = g_nc_w + dx; nh = g_nc_h + dy; break;
                    default: break;
                }
                if (nw < 1) nw = 1;
                if (nh < 1) nh = 1;
                wpf_x11_moveresize_window(h, nx, ny, nw, nh);
                wpf_nc_diag("NC-DRAG hwnd=0x%llx ht=%d d=%+d,%+d → %dx%d@+%d+%d",
                            (unsigned long long)(uintptr_t)h, g_nc_ht, dx, dy, nw, nh, nx, ny);
                break;   // 拖动期间**不发** WM_MOUSEMOVE（Win32 的模态 move loop 同样不发）
            }
            // 【波 60】非拖动时的边缘光标：让用户看到"这里可以拖"
            wpf_x11_apply_edge_cursor(h, wpf_x11_edge_hit(h, ev.xmotion.x_root, ev.xmotion.y_root));
            WPARAM mk = xstate_to_mk(ev.xmotion.state, 0);
            push(t, h, WM_MOUSEMOVE, mk, xy_lparam(ev.xmotion.x, ev.xmotion.y),
                 ev.xmotion.x, ev.xmotion.y);
            produced++;
            break;
        }

        case EnterNotify:
            // 进入窗口 = 一次 MOVE，与 Windows 的 WM_MOUSEMOVE 语义一致。
            push(t, (HWND)(uintptr_t)ev.xcrossing.window, WM_MOUSEMOVE,
                 xstate_to_mk(ev.xcrossing.state, 0),
                 xy_lparam(ev.xcrossing.x, ev.xcrossing.y),
                 ev.xcrossing.x, ev.xcrossing.y);
            produced++;
            break;

        case LeaveNotify:
            /* 【PM-0111】只有 NotifyNormal 才是"指针真的离开"；Grab/Ungrab 引起的
               LeaveNotify 是抓取态切换的副作用，翻成 WM_MOUSELEAVE 会让 WPF 误判
               鼠标离开（tooltip 被立刻收起就是这条链）。 */
            if (ev.xcrossing.mode != NotifyNormal) break;
            push(t, (HWND)(uintptr_t)ev.xcrossing.window, WM_MOUSELEAVE, 0, 0,
                 ev.xcrossing.x, ev.xcrossing.y);
            produced++;
            break;

        case FocusIn: {
            HWND h = (HWND)(uintptr_t)ev.xfocus.window;
            if (wpf_x11_focus_is_echo(h, 1)) {
                wpf_key_diag("FOCUSIN window=0x%llx mode=%d detail=%d（自己 SetFocus 的回送 ⇒ 吃掉，消息已同步派发过）",
                             (unsigned long long)(uintptr_t)h, ev.xfocus.mode, ev.xfocus.detail);
                break;
            }
            wpf_lock(); g_focus_window = h; pthread_mutex_unlock(&g_wpf.lock);
            // 【补丁 F8（D-008 最后一跳）】`WM_ACTIVATE` 必须发 —— 修前本 shim 只有 WM_SETFOCUS。
            //   实测后果：WPF 的 `Window.IsActive` 恒 false（树读数 active=False）⇒
            //   `HwndMouseInputProvider` 不更新 MouseDevice 按钮态 ⇒ 路由 MouseDown 里
            //   `e.ButtonState = Released`（`TextEditor.OnMouseDown` 首行就 return）
            //   ⇒ 鼠标点进 TextBox 永远不聚焦。
            //   Win32 顺序：窗口获得激活时先 WM_ACTIVATE(WA_ACTIVE)，紧随 WM_SETFOCUS。
            push(t, h, WM_ACTIVATE, 1 /*WA_ACTIVE*/, 0, 0, 0);
            push(t, h, WM_SETFOCUS, 0, 0, 0, 0);
            produced += 2;
            // 【KEY_DIAG】焦点事件带 mode/detail：detail=NotifyPointer 说明"焦点其实是
            //   PointerRoot、靠指针进入偶然产生"（我们没调 XSetInputFocus 时的典型形态）。
            wpf_key_diag("FOCUSIN window=0x%llx mode=%d detail=%d（1=NotifyNormal 2=NotifyGrab 3=NotifyUngrab "
                         "4=NotifyWhileGrabbed 5=NotifyPointer 6=NotifyPointerRoot 7=NotifyDetailNone）",
                         (unsigned long long)(uintptr_t)h, ev.xfocus.mode, ev.xfocus.detail);
            break;
        }

        case FocusOut: {
            HWND h = (HWND)(uintptr_t)ev.xfocus.window;
            if (wpf_x11_focus_is_echo(h, 0)) {
                wpf_key_diag("FOCUSOUT window=0x%llx mode=%d detail=%d（自己 SetFocus 的回送 ⇒ 吃掉，消息已同步派发过）",
                             (unsigned long long)(uintptr_t)h, ev.xfocus.mode, ev.xfocus.detail);
                break;
            }
            wpf_lock(); if (g_focus_window == h) g_focus_window = NULL;
            pthread_mutex_unlock(&g_wpf.lock);
            push(t, h, WM_KILLFOCUS, 0, 0, 0, 0);
            produced++;
            wpf_key_diag("FOCUSOUT window=0x%llx mode=%d detail=%d",
                         (unsigned long long)(uintptr_t)h, ev.xfocus.mode, ev.xfocus.detail);
            break;
        }

        case ClientMessage:
            // WM_DELETE_WINDOW → WM_CLOSE（默认处理会 DestroyWindow）
            if (ev.xclient.message_type == a_wm_protocols &&
                (Atom)ev.xclient.data.l[0] == a_wm_delete_window) {
                push(t, (HWND)(uintptr_t)ev.xclient.window, WM_CLOSE, 0, 0, 0, 0);
                produced++;
                break;
            }
            // ── XDND 拖入（D-011 第二半）──────────────────────────────────────
            // 与 Windows 的对应关系：
            //   XdndEnter    → 记下来源窗口（真正的"拖入开始"）
            //   XdndPosition → 回 XdndStatus（accept），并给应用发 WM_DROPFILES? 不：
            //                  这一步只是"鼠标在窗口上移动"，Windows 上是 IDropTarget::DragOver
            //   XdndDrop     → 这才是"放下"：转成 WM_DROPFILES（带 HDROP）
            //   XdndLeave    → 拖出窗口
            // 【本轮做到哪】Enter/Position/Leave + XdndStatus 回复；Drop 的"取文件列表并构造 HDROP"
            //   需要异步 XConvertSelection（SelectionNotify 回调），放在下一轮。
            if (ev.xclient.message_type == a_xdnd_enter) {
                g_xdnd_source = (Window)ev.xclient.data.l[0];
                if (XE_TRACE()) fprintf(stderr, "[XDND] Enter source=0x%lx win=0x%lx\n",
                                        (unsigned long)g_xdnd_source, (unsigned long)ev.xclient.window);
                break;
            }
            if (ev.xclient.message_type == a_xdnd_position) {
                Window src = (Window)ev.xclient.data.l[0];
                long x = (ev.xclient.data.l[2] >> 16) & 0xFFFF;
                long y = ev.xclient.data.l[2] & 0xFFFF;
                // 回 XdndStatus：接受 + 不想要位置回传（X 坐标 0）
                XEvent st;
                memset(&st, 0, sizeof(st));
                st.xclient.type = ClientMessage;
                st.xclient.window = src;
                st.xclient.message_type = a_xdnd_status;
                st.xclient.format = 32;
                st.xclient.data.l[0] = (long)ev.xclient.window;   // target
                st.xclient.data.l[1] = 1;                          // accept
                st.xclient.data.l[2] = 0;                          // no rect
                st.xclient.data.l[3] = 0;
                st.xclient.data.l[4] = a_xdnd_action_copy;
                XSendEvent(d, src, False, NoEventMask, &st);
                if (XE_TRACE()) fprintf(stderr, "[XDND] Position (%ld,%ld) → 回 XdndStatus(accept)\n", x, y);
                break;
            }
            if (ev.xclient.message_type == a_xdnd_leave) {
                if (XE_TRACE()) fprintf(stderr, "[XDND] Leave source=0x%lx\n", (unsigned long)g_xdnd_source);
                g_xdnd_source = None;
                break;
            }
            if (ev.xclient.message_type == a_xdnd_drop) {
                // Drop：把 XdndSelection 的 `text/uri-list` 转过来。异步 —— 结果在 SelectionNotify 里。
                if (a_uri_list == None) a_uri_list = XInternAtom(d, "text/uri-list", False);
                g_xdnd_drop_time = (Time)ev.xclient.data.l[2];
                g_xdnd_target = (Window)ev.xclient.window;
                XConvertSelection(d, a_xdnd_selection, a_uri_list, a_uri_list,
                                  g_xdnd_target, g_xdnd_drop_time);
                if (XE_TRACE()) fprintf(stderr, "[XDND] Drop → XConvertSelection(text/uri-list)\n");
                g_xdnd_source = None;
                break;
            }
            break;

        case SelectionNotify: {
            // XDND 的 `text/uri-list` 回来了：解析 `file:///path` 行 → 构造 HDROP → WM_DROPFILES
            if (ev.xselection.property == a_uri_list && ev.xselection.selection == a_xdnd_selection) {
                Atom type; int fmt = 0; unsigned long n = 0, after = 0;
                unsigned char *data = NULL;
                if (XGetWindowProperty(d, ev.xselection.requestor, ev.xselection.property, 0, 65536,
                                       True, a_uri_list, &type, &fmt, &n, &after, &data) == Success && data) {
                    // 按行切，取 file:// 开头的（uri-list 允许注释行 `#`）
                    ldp_hdrop *h = (ldp_hdrop *)calloc(1, sizeof(ldp_hdrop));
                    if (h) {
                        h->magic = HDROP_MAGIC_;
                        char *saveptr = NULL;
                        for (char *line = strtok_r((char *)data, "\r\n", &saveptr); line;
                             line = strtok_r(NULL, "\r\n", &saveptr)) {
                            if (line[0] == '#' || strncmp(line, "file://", 7) != 0) continue;
                            const char *path = line + 7;
                            char **np = (char **)realloc(h->paths, sizeof(char *) * (h->count + 1));
                            if (!np) break;
                            h->paths = np;
                            h->paths[h->count] = strdup(path);
                            if (h->paths[h->count]) h->count++;
                        }
                    }
                    XFree(data);
                    if (h && h->count > 0) {
                        // wParam = HDROP；WPF 侧收到 WM_DROPFILES 后会调 DragQueryFile 取路径
                        push(t, (HWND)(uintptr_t)ev.xselection.requestor, WM_DROPFILES,
                             (WPARAM)(uintptr_t)h, 0, 0, 0);
                        produced++;
                        if (XE_TRACE()) fprintf(stderr, "[XDND] SelectionNotify → HDROP(%d 个路径) → WM_DROPFILES\n", h->count);
                    } else {
                        if (XE_TRACE()) fprintf(stderr, "[XDND] SelectionNotify：uri-list 里没有文件路径\n");
                        if (h) { free(h->paths); free(h); }
                    }
                }
            }
            break;
        }

        case DestroyNotify: {
            HWND h = (HWND)(uintptr_t)ev.xdestroywindow.window;
            // 我们自己调的 XDestroyWindow 也会走这里——此时窗口表里已经没了，
            // 再发一遍 WM_NCDESTROY 会造成双重 Dispose。用表存在性做闸门。
            wpf_lock();
            int known = wpf_window_find(h) != NULL;
            pthread_mutex_unlock(&g_wpf.lock);
            if (known) {
                push(t, h, WM_DESTROY, 0, 0, 0, 0);
                push(t, h, WM_NCDESTROY, 0, 0, 0, 0);
                produced += 2;
            }
            break;
        }

        case PropertyNotify:
            // ── 【W89A · `D-G81`】WM **单方面**改 `_NET_WM_STATE` 的那一拍 ─────────────
            //   【为什么它必须被处理】EWMH 里 `_NET_WM_STATE` 是窗口状态的**权威来源**，而
            //   WM 改它时**不经过**任何 Win32 入口（不是 `ShowWindow`、不是 `WM_SYSCOMMAND`）
            //   ⇒ 本 shim 的窗口表缓存不会动（根因见 `wpf_x11_query_maximized` 上方的注释）。
            //   `PropertyChangeMask` 早在建窗时就订阅了（`:419`）⇒ 事件**本来就会到**；
            //   这里只是把以前那条 `default:`（"对 WPF 输入/生命周期没有语义 ⇒ 丢弃"）
            //   改成"**采纳**"。
            //   ⚠️ **第一步只做诊断**（这一步不改行为）：先把"属性到底读到什么 / 缓存当时
            //   是什么"变成读数，再落地同步 —— 否则"修没修好"和"仪器看不看得见"分不开。
            //   ✅ 第二版起：**采纳**（同一站式入口；幂等，属性那条路先到就在这里派发 `WM_SIZE`）。
            if (ev.xproperty.atom == a_net_wm_state &&
                ev.xproperty.state == PropertyNewValue) {
                HWND h = (HWND)(uintptr_t)ev.xproperty.window;
                int sc = 0, ww = 0, hh = 0;
                if (wpf_x11_sync_window_state(h, "PROPERTY", &sc, &ww, &hh)) {
                    // ── 【波 52 · W114A · `D-G98` 同族并案】`WM_SIZE` 的 lParam 用**现场几何** ──
                    //   为什么（W112A §6.5 次选）：`wpf_x11_sync_window_state` 交回的 `ww/hh`
                    //   是 `wpf_x11_adopt_maximized` 从**窗口表缓存**里读的 `w->width/height` ——
                    //   而"属性事件"与"配置事件"的处理次序**取决于泵的顺序**，属性先被处理时
                    //   缓存里还是**上一刻**的矩形 ⇒ 托管侧会拿"陈旧尺寸"当"此刻尺寸"。
                    //   隔壁 `CONFIGURE` 支已经在用**事件自带**的 `ev.xconfigure` 几何；这里是
                    //   **同一个语义**（把 X 侧的权威值告诉托管侧）⇒ 一并改成现场读。
                    //   `PropertyNotify` **不带**几何 ⇒ 用 `wpf_x11_query_geometry`（一次
                    //   `XGetWindowAttributes`，只在"状态真的变了"这一拍 + 只对顶层窗口）。
                    //   取不到（窗口刚销毁）⇒ **回落**采纳值（不许拿 0 当"好读数"）。
                    int lx = 0, ly = 0, lw = 0, lh = 0, lmap = 0;
                    wpf_x11_query_geometry(h, &lx, &ly, &lw, &lh, &lmap);
                    if (lw > 0 && lh > 0 && (lw != ww || lh != hh)) {
                        wpf_wstate_diag("PROPERTY_WMSIZE 现场几何覆盖 缓存=%dx%d ⇒ 现场=%dx%d@+%d+%d",
                                        ww, hh, lw, lh, lx, ly);
                        ww = lw; hh = lh;
                    }
                    push(t, h, WM_SIZE, (WPARAM)sc,
                         (LPARAM)((((uint32_t)hh & 0xFFFF) << 16) | ((uint32_t)ww & 0xFFFF)), 0, 0);
                    produced++;
                    wpf_wstate_diag("⇒ 从 PROPERTY 派发 WM_SIZE sizecode=%d %dx%d", sc, ww, hh);
                }
            }
            break;

        case SelectionRequest:
            // 【MOD-63 剪贴板】别的客户端来要 CLIPBOARD 的内容：把本地数据写进它给的 property
            //   并回 SelectionNotify。修前这里和 default 一样直接丢弃 ⇒ 本进程拥有的剪贴板
            //   对其它客户端永远"空"，跨进程复制粘贴必然失败。
            wpf_clip_on_selection_request(&ev.xselectionrequest);
            break;

        default:
            // VisibilityNotify 等对 WPF 输入与窗口生命周期没有语义 → 丢弃。不产生假消息。
            break;
        }
        XLOCK();
    }
    XUNLOCK();
    return produced;
}

// ══════════════════════════════════════════════════════════════════════════
//  屏幕度量：真实 DPI / 位深 / 像素尺寸（M7c 收尾轮 · DPI 面修复的数据源）
// ══════════════════════════════════════════════════════════════════════════
// 【为什么必须有它】实测（主控的 ctypes 探针 + 本组复现）：
//     GetDeviceCaps(dc, LOGPIXELSX) == 0      ← 这条直接导致 DpiScale=(0,0)
//   而 `UIElement.EnsureDpiScale()`（PresentationCore/System/Windows/UIElement.cs:1128）
//   正是这么算的：
//     dpiX = GetDeviceCaps(GetDC(desktopWnd), LOGPIXELSX);
//     _dpiScaleX = dpiX / DpiUtil.DefaultPixelsPerInch(96);      ⇒ 0/96 = 0
//   于是 `TextSource.PixelsPerDip == 0` ⇒
//     `TextFormatterImp.RoundDipForDisplayMode(v, 0) = Math.Round(v*0)/0 = NaN`
//   ⇒ `CheckFastPathNominalGlyphs` 主循环条件恒 false ⇒ 回 false ⇒ `SimpleRun.Create`
//     返回 null ⇒ `SimpleTextLine.Create` 返回 null ⇒ 回落 LineServices。
//
// 【真值从哪来】X server 自己报的"像素尺寸 + 物理毫米"就能算出 DPI：
//     dpi = pixels * 25.4 / millimeters
//   本机 Xvfb :99 实测 `xdpyinfo`：1280x1024 pixels (325x260 mm) ⇒ **100x100 dpi**。
//   **不是我们编的 96**：96 只在 server 没给可用毫米值（很多虚拟/无 EDID 环境给 0）
//   或算出来的值离谱时才作为**回退**。这与 Windows 上"显示器报 100dpi 就按 100 算"
//   是同一条口径 —— 所以 WPF 在这台 Xvfb 上会按 1.0417 缩放，那是**真话**。
void wpf_x11_screen_metrics(wpf_screen_metrics *out)
{
    memset(out, 0, sizeof(*out));

    // 算一次就缓存：这些入口（GetDeviceCaps / GetDpiFor*）会被高频调用
    // （WPF 的 DpiScale 缓存初始化、SystemParameters、AbiLayout 诊断…），
    // 每次都去问 X server 属于没必要的往返。X 的屏幕度量在进程生命周期内不变。
    static pthread_mutex_t cache_lock = PTHREAD_MUTEX_INITIALIZER;
    static int cached = 0;
    static wpf_screen_metrics cache;

    pthread_mutex_lock(&cache_lock);
    if (cached) { *out = cache; pthread_mutex_unlock(&cache_lock); return; }
    pthread_mutex_unlock(&cache_lock);

    // 【X 连不上也必须给 96，不能给 0】主控复验发现：不带 DISPLAY 时
    // `GetDpiForSystem`/`GetDeviceCaps(LOGPIXELSX)` 仍然返回 0 —— 而 **0 正是
    // 当初把 `DpiScale` 算成 (0,0) 的那个坏值**。没有显示设备时"96 dpi"是
    // 一个**自洽的默认**（Win32 的 `GetDpiForSystem` 在无显示器场景也返回 96），
    // 而 0 会让下游除法/放大率全部退化。所以这里**先把回退值填好**，再尝试问 X。
    out->dpi_x = WPF_DEFAULT_SCREEN_DPI;
    out->dpi_y = WPF_DEFAULT_SCREEN_DPI;

    if (!wpf_x11_ensure()) {
        pthread_mutex_lock(&cache_lock);          // 无 X：缓存"96 回退"，别每次都试连接
        cache = *out; cached = 1;
        pthread_mutex_unlock(&cache_lock);
        return;
    }

    Display *d = g_wpf.dpy;
    int s = g_wpf.screen;
    if (!d) return;

    XLOCK();
    int w   = DisplayWidth(d, s);
    int h   = DisplayHeight(d, s);
    int wmm = DisplayWidthMM(d, s);
    int hmm = DisplayHeightMM(d, s);
    int depth = DefaultDepth(d, s);
    XUNLOCK();

    out->pixels_wide = w;
    out->pixels_high = h;
    out->depth       = depth > 0 ? depth : 0;

    // 毫米值必须"像真的"才算：<=0（未知）、或换算出的 DPI 落在 [48,480] 之外都视为不可信。
    // 上界 480 是 Win32 侧的历史约定（超高 DPI 监视器上限量级），下界 48 挡掉"mm 填了个位数"
    // 这类垃圾值；两侧都不满足就用 96 回退。
    if (wmm > 0 && w > 0) {
        int v = (int)((double)w * 25.4 / (double)wmm + 0.5);
        if (v >= 48 && v <= 480) out->dpi_x = v;      // 毫米值离谱 ⇒ 保留上面的 96 回退
    }
    if (hmm > 0 && h > 0) {
        int v = (int)((double)h * 25.4 / (double)hmm + 0.5);
        if (v >= 48 && v <= 480) out->dpi_y = v;
    }

    pthread_mutex_lock(&cache_lock);
    cache = *out;
    cached = 1;
    pthread_mutex_unlock(&cache_lock);
}

// ══════════════════════════════════════════════════════════════════════════
//  【波 58】顶层窗"装得下"：工作区读数 + 尺寸上限 + 标准 X 提示
// ══════════════════════════════════════════════════════════════════════════
//
// ── 缺陷现场（用户实测 + 本车道复现，`_NET_WM_STATE` 逐字）─────────────────────
//   屏幕 800×600（`Xvfb 800x600x24` + `xfwm4`），应用窗口本身请求客户区 800×600：
//       `_NET_WM_STATE = _NET_WM_STATE_MAXIMIZED_HORZ, _NET_WM_STATE_MAXIMIZED_VERT, FOCUSED`
//       客户区被 WM 改成 800×576 @ 0,24；`_NET_FRAME_EXTENTS = 0,0,24,0`；
//       帧的标题栏子窗在 `+0+-5`（**上边 5 px 被切掉**）⇒ 关闭/最大化按钮点不到；
//       `xdotool windowsize 740 510` / `windowmove 12 20` 全无效（最大化态不许改）。
//   1280×1024 屏上同一份件：`_NET_WM_STATE` 只有 FOCUSED、800×600 @ 245,241、改尺寸生效。
//
// ── 机制（两极化已定：这不是 WPF 的错，是"客户区 + WM 装饰 > 屏幕"的后果）────────
//   X11 的装饰由 WM 加在客户区**外面**：客户区 800 宽 ⇒ 帧 800+2×frameX；
//   xfwm4 判定"帧装不进屏幕"就把它**最大化**（而不是裁掉或缩小）。本机实测阈值
//   （`xctl` 对照件，见报告 §5）：
//       MAXIMIZED_HORZ ⟺ 客户区宽 ≥ 屏宽 − 10   （frameX=5/侧）
//       MAXIMIZED_VERT ⟺ 客户区高 ≥ 屏高 − 34   （标题栏 29 + 底框 5）
//   ⇒ 请求尺寸必须比"屏幕 − 装饰"**再小一点**，否则等于主动要求 WM 最大化。
//
// ── 取舍得说清（这不是"替用户改小窗"）──────────────────────────────────────────
//   Windows 上没有这个问题：装饰由 USER32 画，窗口比屏幕大只会**超出屏幕**（可拖动找回）。
//   Linux 上"超出屏幕"这个状态**不存在** —— WM 必须给装饰腾地方，它的两种做法是
//   "最大化"（我们遇到的）或"裁掉装饰"（更糟）。所以在这里钳尺寸的**目的不是**把用户
//   要的 800×600 改成 784×560，而是**别让 WM 认为这窗装不下**：钳制只在
//   "工作区装不下 + 装饰余量" 时发生，且**只缩不放**；装得下时一个像素都不动
//   （1280×1024 屏上 800×600 窗的读数与修前逐字节相同，见报告 §2 C 格）。
//   代价（如实登记）：小屏上应用的**客户区**会比它请求的小（该拿 `WM_SIZE` 自适应），
//   而 `Window.Width/Height` 属性仍是应用设的值 —— 这与 Windows 上"WM 改了窗口大小"
//   同一形态（WPF 的布局跟的是客户区，不跟 `Width` 属性）。
//
// ── 装饰余量为什么是常数、为什么可覆盖 ─────────────────────────────────────────
//   帧尺寸由 **WM** 决定（xfwm4 5/29、metacity 各有各的），而"建窗时"还没有帧可问
//   （WM 是 map 时才 reparent 的）⇒ 只能用一个**保守常数**：本机 xfwm4 实测需要
//   >10/>34，这里取 16/40（给更宽的边框与更高的标题栏留余量）。
//   换了 WM/主题可用 `WPF_LINUX_DECOR_W` / `WPF_LINUX_DECOR_H` 覆盖（不改代码）。
#define WPF_DECOR_RESERVE_W_DEFAULT 16
#define WPF_DECOR_RESERVE_H_DEFAULT 40

static int wpf_decor_reserve(const char *env, int dflt)
{
    const char *e = getenv(env);
    if (!e || !*e) return dflt;
    int v = atoi(e);
    return v > 0 ? v : dflt;      // 0/负/垃圾值 ⇒ 用默认（不静默变成"不限制"）
}

// ── 工作区（EWMH `_NET_WORKAREA` 第一格）───────────────────────────────────────
// 【为什么不用屏幕尺寸】有面板/任务栏的桌面上，屏幕底部那条不属于可用区
//   （`_NET_WORKAREA` = WM 报的真值）。没有 WM 或 WM 不报该属性时**退化为屏幕尺寸**
//   —— 那是"没有 WM 会加装饰"的现场，本来就装得下。
void wpf_x11_workarea(int *x, int *y, int *w, int *h)
{
    if (x) *x = 0;
    if (y) *y = 0;
    if (w) *w = 0;
    if (h) *h = 0;
    /* ── 【`D-G147` · 修法 A】来源必须在**返回之前**记下来，供 `GetMonitorInfoW` 与
       `SPI_GETWORKAREA` 用 —— 修前这两个出口**各自**从 `DisplayWidth/Height` 取值，
       与工作区是**两个来源** ⇒ 面板/任务栏在场时报的是整块显示器（缺陷本体）。 */
    g_wpf_workarea_src = "none";
    g_wpf_workarea_prop_present = 0;
    g_wpf_workarea_prop_n = 0;
    if (!wpf_x11_ensure()) {
        g_wpf_workarea_src = "no-x";        // 调用方各自兜底（并各自声明）
        return;
    }

    int sx = 0, sy = 0, sw = 0, sh = 0;
    int present = 0, an = 0, cur = 0, have_cur = 0;
    XLOCK();
    int dw = DisplayWidth(g_wpf.dpy, g_wpf.screen);
    int dh = DisplayHeight(g_wpf.dpy, g_wpf.screen);
    Atom type = 0;
    int fmt = 0;
    unsigned long n = 0, left = 0;
    unsigned char *data = NULL;
    /* 看点 1：先把**整个**属性读回来（旧版只读 4 格 ⇒ `n` 恒被截成 4，
       "多桌面"与"畸形"两件事都看不见 ⇒ 判据无法取证）。 */
    if (a_net_workarea &&
        XGetWindowProperty(g_wpf.dpy, g_wpf.root, a_net_workarea, 0, 64, False, XA_CARDINAL,
                           &type, &fmt, &n, &left, &data) == Success &&
        data && fmt == 32) {
        present = 1;
        an = (int)n;
        /* 看点 2：`_NET_CURRENT_DESKTOP` 选格（属性是 4×N；取错桌面 ⇒ 多桌面现场取到别人的工作区）。 */
        if (a_net_current_desktop) {
            Atom ct = 0; int cf = 0; unsigned long cn = 0, cl = 0; unsigned char *cd = NULL;
            if (XGetWindowProperty(g_wpf.dpy, g_wpf.root, a_net_current_desktop, 0, 1, False,
                                   XA_CARDINAL, &ct, &cf, &cn, &cl, &cd) == Success &&
                cd && cf == 32 && cn >= 1) { cur = (int)*(long *)cd; have_cur = 1; }
            if (cd) XFree(cd);
        }
        if (n >= 4 && fmt == 32) {
            long *v = (long *)data;
            long vx = 0, vy = 0, vw = 0, vh = 0;
            if (have_cur && cur >= 0 && ((unsigned long)cur * 4 + 3) < n) {
                vx = v[cur * 4 + 0]; vy = v[cur * 4 + 1]; vw = v[cur * 4 + 2]; vh = v[cur * 4 + 3];
            } else {
                vx = v[0]; vy = v[1]; vw = v[2]; vh = v[3];
            }
            if (vw > 0 && vh > 0) {
                sx = (int)vx; sy = (int)vy; sw = (int)vw; sh = (int)vh;
                g_wpf_workarea_src = "net-workarea";
            } else {
                g_wpf_workarea_src = "fallback-malformed";   // 值是垃圾（宽/高 <= 0）⇒ 不当成合法工作区
            }
        } else {
            g_wpf_workarea_src = "fallback-malformed";       // n<4 / format!=32 ⇒ 不当成合法工作区
        }
    } else {
        g_wpf_workarea_src = "fallback-screen";              // 无 WM / WM 不报 ⇒ **显式声明的**回退
    }
    if (data) XFree(data);
    XUNLOCK();

    g_wpf_workarea_prop_present = present;
    g_wpf_workarea_prop_n = an;
    if (!(sw > 0 && sh > 0)) {                                // 回退支（含畸形）
        if (dw > 0 && dh > 0) { sx = 0; sy = 0; sw = dw; sh = dh; }
        else { sx = 0; sy = 0; sw = 1280; sh = 1024; }        // 与 GetSystemMetrics 的兜底口径一致
    }
    if (x) *x = sx;
    if (y) *y = sy;
    if (w) *w = sw;
    if (h) *h = sh;
}

/* ── 【`D-G147` · 修法 A】工作区**来源**的查询口（声明载体）───────────────────────
   为什么要有这个口：修前 `GetMonitorInfoW` 与 `SPI_GETWORKAREA` 各自从屏幕尺寸算，
   "工作区 == 显示器"这件事**没有任何**可观察记录 ⇒ 判据只能靠推断。
   现在每次取工作区都记下来源（`net-workarea`／`fallback-screen`／`fallback-malformed`／
   `no-x`），并可由 `wpf_x11_workarea_declare()` **逐趟上屏**。
   ⚠️ 这是**纯查询**，不改任何几何 ⇒ 零射程（不碰 `pc`/`pf`/`hbtextline`）。 */
const char *wpf_x11_workarea_src(void) { return g_wpf_workarea_src; }
int wpf_x11_workarea_prop(int *n_out) { if (n_out) *n_out = g_wpf_workarea_prop_n; return g_wpf_workarea_prop_present; }

/* 把"这一次工作区是从哪来的"打一行到 stderr —— **不许静默恒等**的唯一兑现方式。
   开关：`WPF_LINUX_G147_DECL=1`（默认**开**：这是判据的取证口，不是调试噪音；
   若判定为噪音可用 `=0` 关掉，但**关掉即失去声明** ⇒ 判据按 criteria.md §2③ 判 `FAIL`）。 */
void wpf_x11_workarea_declare(const char *who, const WPF_RECT *mon, int mon_present,
                              int l, int t, int r, int b)
{
    static int on = -1;
    if (on < 0) { const char *e = getenv("WPF_LINUX_G147_DECL"); on = (!e || !*e || strcmp(e, "0") != 0) ? 1 : 0; }
    if (!on) return;
    /* 节流：同一 `who` 只在**内容变化**时上屏（`SystemParameters.WorkArea` 每进程只问一次，
       但窗口过程可能每帧问 ⇒ 不做节流会淹掉日志）。被抑制的次数**照样上屏**（"报 0 ≠ 不存在"）。 */
    static char last[8][512]; static int nlast = 0; static unsigned long suppressed = 0;
    char cur[512];   /* 必须装得下整行（2048 太长但 512 足够；见 W182A 实测：192 会撕掉换行）*/
    snprintf(cur, sizeof cur, "%s mon=%d,%d,%d,%d work=%d,%d,%d,%d prop_present=%d prop_n=%d",
             who ? who : "?", mon ? mon->left : 0, mon ? mon->top : 0,
             mon ? mon->right : 0, mon ? mon->bottom : 0, l, t, r, b,
             g_wpf_workarea_prop_present, g_wpf_workarea_prop_n);
    for (int i = 0; i < nlast; i++) if (!strcmp(last[i], cur)) { suppressed++; return; }
    if (nlast < 8) snprintf(last[nlast++], sizeof last[0], "%s", cur);
    fprintf(stderr, "[G147_WORKAREA] source=%s %s", g_wpf_workarea_src, cur);
    if (suppressed) fprintf(stderr, " suppressed_since_last=%lu", suppressed);
    fputs("\n", stderr);
    suppressed = 0;
    (void)mon_present;
}

// ── 客户区尺寸上限 = 工作区 − 装饰余量 ─────────────────────────────────────────
// 返回 0,0 表示"不限制"（无 X）⇒ 调用方**不许**据此把窗口钳成 0（见 clamp_toplevel_extent）。
void wpf_x11_client_size_limit(int *max_w, int *max_h)
{
    if (max_w) *max_w = 0;
    if (max_h) *max_h = 0;
    int wx = 0, wy = 0, ww = 0, wh = 0;
    wpf_x11_workarea(&wx, &wy, &ww, &wh);
    if (ww <= 0 || wh <= 0) return;                     // 无 X
    int mw = ww - wpf_decor_reserve("WPF_LINUX_DECOR_W", WPF_DECOR_RESERVE_W_DEFAULT);
    int mh = wh - wpf_decor_reserve("WPF_LINUX_DECOR_H", WPF_DECOR_RESERVE_H_DEFAULT);
    if (mw < 1) mw = 1;
    if (mh < 1) mh = 1;
    if (max_w) *max_w = mw;
    if (max_h) *max_h = mh;
    (void)wx; (void)wy;
}

// ── 屏幕尺寸（**不是**工作区）──────────────────────────────────────────────────
// 【为什么与 workarea 分开】`WM_GETMINMAXINFO` 的 `ptMaxTrackSize` 在 Windows 上取
//   `SM_CXMAXTRACK/SM_CYMAXTRACK`（≈"最大化的窗口尺寸 + 边框"），**不是**工作区；用它当
//   "没有应用侧约束时的默认上限"比"工作区 − 装饰余量"更接近 Win32 语义（波 59 · A 修法）。
void wpf_x11_screen_size(int *sw, int *sh)
{
    if (sw) *sw = 0;
    if (sh) *sh = 0;
    if (!wpf_x11_ensure()) return;
    XLOCK();
    int w = DisplayWidth(g_wpf.dpy, g_wpf.screen);
    int h = DisplayHeight(g_wpf.dpy, g_wpf.screen);
    XUNLOCK();
    if (sw) *sw = w;
    if (sh) *sh = h;
}

// ── "有没有 EWMH 窗口管理器"（决定最大化/移动缩放走 WM 还是自己来）───────────────
// 【TASK-0109 · 语义升级（**修法 M1**）】判据从"`_NET_SUPPORTING_WM_CHECK` **属性在不在**"
//   改成"**属性在 ∧ 那个检查窗此刻真的在树里**"。
//
// 【为什么必须升级 —— 缺陷本体】WM **死了但属性残留在 root 上**（实测：`xprop -root`
//   仍解析出 `window id # 0x…`，而 `xwininfo -id` 报 `No such window`；`wm-awaited.sh`
//   回 `FAIL c1=yes c2=no`）⇒ 旧谓词**恒真** ⇒ 下游两条路径**都**走 EWMH 分支
//   （`XSendEvent` 给 root，**没有任何客户端在听**）而**不走它们各自早就写好的
//   "没有 EWMH WM"退化支** ⇒
//     · `wpf_x11_moveresize_window()`（拖动/程序改几何）⇒ **静默丢一次移动**；
//     · `wpf_core_window_state()`（最大/还原，`win32_core.c:653` 那个调用点）
//       ⇒ 发完消息就 `return` 去等 `ConfigureNotify`，而**永远等不到** ⇒ 静默失效。
//   两处的共同症状：**窗纹丝不动 ∧ 无任何失败行**（= 判据里的"红／静默丢"）。
//   ⇒ **残留属性不是 WM**，所以"属性在"这一半必须补上"窗还在"。
//
// 【为什么不看 `XSendEvent` 的返回值（实测排除）】对 root 发
//   `SubstructureRedirectMask|SubstructureNotifyMask` 时，返回值在 **活 WM／死 WM／无 WM
//   三相都 = 1**（9/9）—— X 只报"事件发出去了"，**不报有没有客户端收** ⇒ 那条方向不可行。
// 【为什么不看 `_NET_SUPPORTED` 非空（实测排除）】WM 死后它照样在（实测 `n=78`）⇒ 同样会被骗。
//
// 【判活必须自带错误处理器】四个候选 liveness API 在"已销毁窗"上、**不装处理器时全部
//   `exit(1)`**（Xlib 默认处理器把进程带走）—— 那比原缺陷更糟。⇒ 本函数**临时**装一个
//   只记账的处理器 ＋ `XSync` 逼出异步错 ＋ **换回原来那个**。
//   ⚠️ 本 shim 在 `.so` 构造期已经装了**非致命**的 `wpf_x_error_handler`（`:86`/`:112`）
//    ⇒ 这一层是**双保险**；仍然自带，是为了不把判据建在"别人的全局状态恰好装好了"上。
//   ⚠️ 处理器是**进程级**的，而别的线程可能同时产生与本判定无关的错 ⇒ 处理里**按
//    `resourceid` 过滤**（只认"我们问的那个窗"身上的错），否则活 WM 下会被别人的错
//    误判成"WM 死了" ⇒ 走兜底 = **回归**。
// 【不许按错误码过滤】同一语义"窗没了"，`XGetWindowAttributes`/`XGetWindowProperty`/
//   `XQueryTree` 报 `BadWindow(3)`，而 `XGetGeometry` 报 `9 (BadDrawable)` ⇒ 只认
//   `BadWindow` 会漏。这里**只认"那次请求有没有失败"**（返回值 ∨ 有没有错），不认错误码。
//
// 【代价（如实登记）】谓词每次调用多**一次 X 往返**（`XGetWindowAttributes` ＋ `XSync`）。
//   本机实测（1280x1024 本地 display）：整条 `moveresize` 调用 14–171 µs（见报告 §③）。
//   刻意**不做缓存**：缓存活性的任何一个 ms 级窗口都会把本缺陷"按时间窗重新打开"。
static unsigned long g_wmcheck_res = 0;   // 只记这个资源身上的错（见处理器里的过滤）
static int           g_wmcheck_err = 0;

static int wpf_wmcheck_err_handler(Display *d, XErrorEvent *e)
{
    (void)d;
    if (e && (((unsigned long)e->resourceid & 0xffffffffUL) == g_wmcheck_res))
        g_wmcheck_err = (int)e->error_code;   // 两侧都掩到 32 位（见上面的符号扩展）
    return 0;                             // 不终止进程
}

// `M3`：**失败要大声**。残留属性是**异常条件**（健康运行下不出现：活 WM ⇒ 窗在；
//   无 WM ⇒ 属性不在）⇒ **无条件**打**一次**（每进程一条，不刷屏；不打进诊断开关，
//   否则"大声"就变成了"要设了 env 才大声"）。
static void wpf_wmcheck_stale_notice_once(unsigned long wm_win, int xerr)
{
    static int done = 0;
    if (done) return;
    done = 1;
    fprintf(stderr,
            "[WMCHECK_STALE] `_NET_SUPPORTING_WM_CHECK` 仍残留在 root 上，但那个检查窗"
            "**已不在树里**(wm_win=0x%lx xerr=%d) ⇒ 视为**没有 EWMH WM**，"
            "改走无 WM 兜底路径（移动缩放走 XMoveResizeWindow；最大/还原按工作区自算）。\n",
            wm_win, xerr);
    fflush(stderr);
}

int wpf_x11_has_ewmh_wm(void)
{
    if (!wpf_x11_ensure()) return 0;
    /* 【PM-0106 诊断】`WPF_LINUX_XSYNC_DIAG=1` ⇒ 入口/出口各一行，外加每次同步
       X 往返的返回码与耗时。用途：区分「卡在函数里」和「只是慢」——卡住时日志
       会停在 entry，能看到最后完成到哪一步；默认关（不设环境变量时只有一次
       getenv），不改语义。 */
    const int xdiag = getenv("WPF_LINUX_XSYNC_DIAG") != NULL;
    const uint64_t t0 = xdiag ? wpf_now_ms() : 0;
    if (xdiag)
        fprintf(stderr, "[XSYNC] entry tid=%lu t0=%llu\n",
                (unsigned long)pthread_self(), (unsigned long long)t0);
    /* 【PM-0106】热路径：TTL 内缓存命中 ⇒ 不取 XLOCK、不发等回复的 X 请求。 */
    {
        const uint64_t now_c = wpf_now_ms();
        if (g_ewmh_wm_cached >= 0
            && !getenv("WPF_LINUX_FORCE_REPROBE")
            && (now_c - g_ewmh_wm_cached_ms) < (uint64_t)WPF_EWMH_CACHE_TTL_MS) {
            if (xdiag)
                fprintf(stderr, "[XSYNC] cache hit found=%d age=%llums（不取 XLOCK、不发 X 请求）\n",
                        g_ewmh_wm_cached, (unsigned long long)(now_c - g_ewmh_wm_cached_ms));
            return g_ewmh_wm_cached;
        }
    }
    int found = 0, xerr = 0;
    unsigned long wm_win = 0, prop_n = 0;
    XLOCK();
    Atom type = 0; int fmt = 0;
    unsigned long n = 0, left = 0;
    unsigned char *data = NULL;
    int prop_rc = -1;
    if (a_net_supporting_wm_check) {
        prop_rc = (int)XGetWindowProperty(g_wpf.dpy, g_wpf.root, a_net_supporting_wm_check,
                                          0, 1, False, XA_WINDOW,
                                          &type, &fmt, &n, &left, &data);
        if (prop_rc == Success && data && n >= 1 && fmt == 32) {
            // format=32 ⇒ 一个 `long` 元素；`Window` 就是 `XID` —— **必须掩到 32 位**：
            // Xlib 把 32 位属性值放进 `long` 时**会做符号扩展**（实测：写 `0xdeadbeef`
            // 读回 `0xffffffffdeadbeef`），不掩的话下面按 `resourceid` 过滤会失配。
            wm_win = ((unsigned long)(*(Window *)data)) & 0xffffffffUL;
            prop_n = n;
            found = 1;
        }
    }
    if (xdiag)
        fprintf(stderr, "[XSYNC] GetProperty rc=%d atom=%s type=%lu fmt=%d n=%lu found=%d dt=%llums\n",
                prop_rc, a_net_supporting_wm_check ? "present" : "absent",
                (unsigned long)type, fmt, n, found,
                (unsigned long long)(wpf_now_ms() - t0));
    if (data) XFree(data);

    if (found && (wm_win == 0 || wm_win == (unsigned long)g_wpf.root)) {
        // EWMH 规定 WM 把自己的**检查窗**（它自己建的窗）id 写进 root 的属性；
        // 指向 `0x0` 或 **root 自己**都不是 WM ⇒ 直接判否（对抗格 `L4`）。
        found = 0;
    } else if (found) {
        /* 属性在 ⇒ 还要问"**那个窗此刻在不在树里**"（这才是本修法补上的那一问） */
        XErrorHandler old = XSetErrorHandler(wpf_wmcheck_err_handler);
        g_wmcheck_res = wm_win & 0xffffffffUL; g_wmcheck_err = 0;
        XWindowAttributes attrs;
        const uint64_t t_attrs0 = xdiag ? wpf_now_ms() : 0;
        int st = (int)XGetWindowAttributes(g_wpf.dpy, (Window)wm_win, &attrs);
        const uint64_t t_attrs1 = xdiag ? wpf_now_ms() : 0;
        XSync(g_wpf.dpy, False);            // 逼出异步错（此刻临时处理器还装着）
        const uint64_t t_sync1 = xdiag ? wpf_now_ms() : 0;
        XSetErrorHandler(old);              // **换回**（全局状态必须复原）
        xerr = g_wmcheck_err;
        g_wmcheck_res = 0; g_wmcheck_err = 0;
        if (st == 0 || xerr != 0) found = 0;
        if (xdiag)
            fprintf(stderr,
                    "[XSYNC] GetAttrs st=%d d_attrs=%llums d_sync=%llums wm_win=0x%lx xerr=%d dt=%llums\n",
                    st, (unsigned long long)(t_attrs1 - t_attrs0),
                    (unsigned long long)(t_sync1 - t_attrs1),
                    wm_win, xerr, (unsigned long long)(t_sync1 - t0));
    }
    XUNLOCK();

    if (!found && wm_win != 0)
        wpf_wmcheck_stale_notice_once(wm_win, xerr);
    // 每次都报一行（`W130A` §10-C：此前"走了哪一支"在产品里**没有可读打点**）
    if (wpf_wstate_diag_on())
        wpf_wstate_diag("WMCHECK atom=%s prop_n=%lu wm_win=0x%lx xerr=%d ⇒ has_ewmh_wm=%d",
                        a_net_supporting_wm_check ? "present" : "absent",
                        prop_n, wm_win, xerr, found);
    if (xdiag)
        fprintf(stderr, "[XSYNC] exit found=%d xerr=%d prop_n=%lu wm_win=0x%lx dt=%llums（写缓存）\n",
                found, xerr, prop_n, wm_win, (unsigned long long)(wpf_now_ms() - t0));
    g_ewmh_wm_cached = found;
    g_ewmh_wm_cached_ms = wpf_now_ms();
    return found;
}

// ── 窗口装饰：`_MOTIF_WM_HINTS` ───────────────────────────────────────────────
// 【为什么用 Motif hints 而不是 EWMH】EWMH 没有"不要装饰"这条；MWM hints 是事实标准
//   （GTK/Qt 的客户端自绘标题栏都靠它），xfwm4 支持。
// 【两个实测坑（都在报告 §1/§4 有读数）】
//   ① **属性类型必须是 `_MOTIF_WM_HINTS` 这个 atom 本身**。xfwm4 的 `getMotifHints()` 用
//      `XGetWindowProperty(dpy, w, xatom, 0, 5, FALSE, xatom /*req_type*/, …)`：类型不匹配时
//      X 协议规定"什么都不返回"（nitems=0）⇒ WM **静默忽略**。实测：用
//      `xprop -f _MOTIF_WM_HINTS 32c -set …`（类型 = CARDINAL）写了以后窗框**纹丝不动**；
//      换成类型 = atom 之后**同一时刻**窗框立刻消失（frame 810x634 → 800x600）。
//   ② 它**可以**在 map 之后改：xfwm4 监听 PropertyNotify 并当场重算装饰 ⇒ 不必 unmap/map。
// 【取舍】`decorated=1` 时**删掉**该属性（回到 WM 默认），而不是写 flags=0 ——
//   "没声明"与"声明要装饰"在别的 WM 上语义不完全一样，删掉最保守。
void wpf_x11_set_decorations(HWND hwnd, int decorated)
{
    if (!hwnd) return;
    if (!wpf_x11_ensure()) return;
    Window win = (Window)(uintptr_t)hwnd;
    XLOCK();
    if (!decorated) {
        if (a_motif_wm_hints) {
            // MWM_HINTS_DECORATIONS = 2；decorations = 0 ⇒ 不要标题栏/边框
            unsigned long v[5] = { 2UL, 0UL, 0UL, 0UL, 0UL };
            XChangeProperty(g_wpf.dpy, win, a_motif_wm_hints, a_motif_wm_hints, 32,
                            PropModeReplace, (const unsigned char *)v, 5);
        }
    } else {
        XDeleteProperty(g_wpf.dpy, win, a_motif_wm_hints);
    }
    XFlush(g_wpf.dpy);
    XUNLOCK();
}

// ── EWMH 最大化 / 还原：`_NET_WM_STATE` 的 ADD/REMOVE + MAXIMIZED_HORZ|VERT ──────
// 【为什么必须走 WM 而不是自己 `XMoveResizeWindow` 到屏幕大小】
//   · 有装饰时"客户区多大才算最大化"由 WM 按装饰/面板/工作区算（`_NET_WORKAREA`）；
//   · 最大化是个**状态**：xfwm4 会把它写进 `_NET_WM_STATE`、参与"双击标题栏还原"、
//     贴边/层叠/快捷键切换…自己改几何只是画了个形状，状态还是"普通"。
//   · `_NET_WM_STATE` 也正好是判据里可直接 `xprop` 读到的字段。
void wpf_x11_apply_wm_state(HWND hwnd, int maximize)
{
    if (!hwnd) return;
    if (!wpf_x11_ensure()) return;
    if (!a_net_wm_state) return;
    XLOCK();
    XEvent e;
    memset(&e, 0, sizeof(e));
    e.xclient.type = ClientMessage;
    e.xclient.window = (Window)(uintptr_t)hwnd;
    e.xclient.message_type = a_net_wm_state;
    e.xclient.format = 32;
    e.xclient.data.l[0] = maximize ? 1 : 0;   // 1 = _NET_WM_STATE_ADD, 0 = _NET_WM_STATE_REMOVE
    e.xclient.data.l[1] = (long)a_net_wm_state_maximized_horz;
    e.xclient.data.l[2] = (long)a_net_wm_state_maximized_vert;
    e.xclient.data.l[3] = 1;                  // source indication: 1 = 普通应用
    e.xclient.data.l[4] = 0;
    XSendEvent(g_wpf.dpy, g_wpf.root, False,
               SubstructureRedirectMask | SubstructureNotifyMask, &e);
    XFlush(g_wpf.dpy);
    XUNLOCK();
    // 【W89A 仪器】"**我们自己**请求改状态"的那一拍（与"WM 单方面改"配对读；
    //   应用自发那条路上这两行会前后出现 ⇒ 幂等性可直接看出来）。只打印。
    {
        int cm = -1, csm = -1, ci = -1;
        wpf_x11_peek_state(hwnd, &cm, &csm, &ci);
        wpf_wstate_diag("APPLY_WM_STATE hwnd=0x%llx maximize=%d（我们发的 _NET_WM_STATE %s）"
                        " | 缓存(发送后) maximized=%d style_WS_MAXIMIZE=%d",
                        (unsigned long long)(uintptr_t)hwnd, maximize,
                        maximize ? "ADD" : "REMOVE", cm, csm);
        (void)ci;
    }
}

// ── 最小化（图标化）──────────────────────────────────────────────────────────
void wpf_x11_iconify(HWND hwnd)
{
    if (!hwnd) return;
    if (!wpf_x11_ensure()) return;
    XLOCK();
    XIconifyWindow(g_wpf.dpy, (Window)(uintptr_t)hwnd, g_wpf.screen);
    XFlush(g_wpf.dpy);
    XUNLOCK();
}

// ── 把"这一次指针拖动"落成真几何：`_NET_MOVERESIZE_WINDOW` ─────────────────────
// 【为什么是这条消息，而不是 `_NET_WM_MOVERESIZE`（**实测否定**）】
//   Windows 上"按住标题栏拖动"由 USER32 在 `WM_NCLBUTTONDOWN` 的默认处理里进入**模态
//   move/size 循环**完成。X11 的表面对应物是 EWMH `_NET_WM_MOVERESIZE`（"把这个拖动交给
//   WM"）—— 它在 xfwm4 的 `_NET_SUPPORTED` 里**确实有**，但本装置上**实测无效**：
//     · 按住左键 + 指针移动期间，从外部工具把 `_NET_WM_MOVERESIZE(MOVE, dir=8)` 发给 root，
//       窗口原点**一动不动**（`[NC_DIAG]` 也证明我们确实发过这条）；
//     · 同一装置同一时刻把 `_NET_MOVERESIZE_WINDOW` 发出去，窗口**立刻**变成 900x700@+400+300。
//   ⇒ 拖动只能由**我们自己**按 motion 事件驱动，每一帧把目标几何交给 WM。
// 【为什么走 WM 而不是裸 `XMoveResizeWindow`】xfwm4 连"无装饰"的窗口也 reparent 到一个
//   同尺寸的 frame 里（实测 `xwininfo -children` 的 parent 恒非 root）⇒ 裸移客户窗只会让
//   内容在 frame 内部滑动，视觉上"窗户没动"。
// 【没有 EWMH WM 时】退回裸 `XMoveResizeWindow`（Xvfb 裸跑也能拖，只是没有 WM 的贴边行为）。
int wpf_x11_moveresize_window(HWND hwnd, int x, int y, int w, int h)
{
    if (!hwnd) return 0;
    if (!wpf_x11_ensure()) return 0;
    if (w <= 0 || h <= 0) return 0;
    Window win = (Window)(uintptr_t)hwnd;
    int use_wm = wpf_x11_has_ewmh_wm();     // 自己取锁（下面 XLOCK 是另一把锁，顺序：xlock 在外）
    // ── 【2026-12-01 坐标系统一】子窗口**不受 WM 管理**：`_NET_MOVERESIZE_WINDOW` 只对
    //   顶层客户窗有效。修前子窗也被判成"被 reparent 的顶层"（因为 `parent != root`）而走 EWMH，
    //   实测（Xvfb + openbox，:41）：`SetWindowPos(child, 40,50,80,30)` 之后 shim 表已变成
    //   `40,50 80x30`，但 **X 侧子窗一动不动**（`xwininfo` 仍是 `75x23+12+12` / 绝对 +362+170）
    //   ⇒ 表与 X 不一致 ⇒ `PointToScreen` 与 `xwininfo` 永远对不上（坐标系统一的判据之一）。
    //   ⇒ 子窗一律走裸 `XMoveResizeWindow`（X11 的子窗几何本来就是父相对，直接写就是对的）。
    {
        int is_child = 0;
        wpf_lock();
        { wpf_window *wc_ = wpf_window_find(hwnd); is_child = wpf_window_is_child(wc_); }
        pthread_mutex_unlock(&g_wpf.lock);
        if (is_child) use_wm = 0;
    }
    XLOCK();
    // 【TASK-0109 仪器】分支在这里定下来 —— 下面**照旧**二选一，语义一字未改；
    //   新增的只有"我走了哪一支"的产品自报（`W130A` §10-C 的缺口）。
    int branch_ewmh = (use_wm && a_net_moveresize_window) ? 1 : 0;
    // 【K-1499】Popup / 菜单 / 提示框这类窗口**不受 WM 管理**：WM 会静默忽略发给它的
    //   `_NET_MOVERESIZE_WINDOW` ⇒ 尺寸停在 1x1（WPF 已算出 220.17x84、HWND 仍是 1x1
    //   的实测现象）。实测判据两条，命中任一就走裸 `XMoveResizeWindow`：
    //     ① `override_redirect`（经典 Popup）；
    //     ② **parent == root**（没有被 WM reparent 到 frame）—— app-s 的菜单 Popup
    //        是非 override-redirect 但 parent 就是 root（实测 `Override Redirect State: no`
    //        + `Parent window id: 0x520 (the root window)`），只判 ① 会漏掉它。
    //   普通顶层窗口被 WM reparent 时 parent != root，仍走上面对 WM 的消息路径。
    int direct_geometry = 0;
    if (branch_ewmh) {
        XWindowAttributes wa;
        if (XGetWindowAttributes(g_wpf.dpy, win, &wa) && wa.override_redirect) direct_geometry = 1;
        if (!direct_geometry) {
            Window rr = 0, pr = 0, *kids = NULL;
            unsigned int nkids = 0;
            if (XQueryTree(g_wpf.dpy, win, &rr, &pr, &kids, &nkids)) {
                if (kids) XFree(kids);
                if (pr && g_wpf.root && pr == g_wpf.root) direct_geometry = 1;
            }
        }
    }
    if (branch_ewmh && !direct_geometry) {
        XEvent e;
        memset(&e, 0, sizeof(e));
        e.xclient.type = ClientMessage;
        e.xclient.window = win;
        e.xclient.message_type = a_net_moveresize_window;
        e.xclient.format = 32;
        // flags：bit8=x bit9=y bit10=w bit11=h 有效；低 8 位 = gravity（10 = StaticGravity）
        e.xclient.data.l[0] = (1L << 8) | (1L << 9) | (1L << 10) | (1L << 11) | 10L;
        e.xclient.data.l[1] = x;
        e.xclient.data.l[2] = y;
        e.xclient.data.l[3] = w;
        e.xclient.data.l[4] = h;
        XSendEvent(g_wpf.dpy, g_wpf.root, False,
                   SubstructureRedirectMask | SubstructureNotifyMask, &e);
    } else {
        XMoveResizeWindow(g_wpf.dpy, win, x, y, (unsigned)w, (unsigned)h);
    }
    XFlush(g_wpf.dpy);
    XUNLOCK();
    // 【TASK-0109 仪器】`site=moveresize` 分支自报：死 WM 残留时**必须是** `branch=fallback`
    //   （旧版恒走 `ewmh` ⇒ 判据侧只能靠外部推断，见 `W130A` §5 ★）。
    wpf_wstate_diag("MOVERESIZE hwnd=0x%llx site=moveresize branch=%s has_wm=%d direct=%d "
                    "req=%d,%d,%dx%d",
                    (unsigned long long)(uintptr_t)hwnd,
                    branch_ewmh ? (direct_geometry ? "direct" : "ewmh") : "fallback",
                    use_wm, direct_geometry, x, y, w, h);
    return 1;
}

// ── NC 拖动期间的指针抓取 ─────────────────────────────────────────────────────
// 【为什么必须抓】不抓的话指针一旦移出窗口，X 就把 motion 送给别的窗口 ⇒ 拖动循环收不到
//   后续位移（表现：拖两下就断）。抓取期间事件仍送给**同一个客户窗**（就是我们）⇒ 托管侧
//   照常收到 WM_MOUSEMOVE/按键消息，语义不变。
// 【诊断】探测"是否有人持有指针抓取"：尝试抓一次并立即释放，返回 XGrabPointer 的原始返回码
//   （0=GrabSuccess、1=AlreadyGrabbed、2=GrabInvalidTime、3=GrabNotViewable、4=GrabFrozen）。
int wpf_x11_grab_probe(HWND hwnd)
{
    if (!wpf_x11_ensure()) return -1;
    int r;
    XLOCK();
    {
        Window w = hwnd ? (Window)(uintptr_t)hwnd : DefaultRootWindow(g_wpf.dpy);
        r = XGrabPointer(g_wpf.dpy, w, False,
                         PointerMotionMask | ButtonPressMask | ButtonReleaseMask,
                         GrabModeAsync, GrabModeAsync, None, None, CurrentTime);
        if (r == GrabSuccess) XUngrabPointer(g_wpf.dpy, CurrentTime);
        XFlush(g_wpf.dpy);
    }
    XUNLOCK();
    return r;
}

void wpf_x11_pointer_grab(HWND hwnd, int grab)
{
    if (!wpf_x11_ensure()) return;
    XLOCK();
    if (grab)
        // ⚠️ 【必修】掩码必须含 `ButtonPressMask`：抓取生效期间 X 只会把**掩码内**的事件发给
        //   抓取窗口，掩码外的一律丢弃。修前用 `PointerMotionMask | ButtonReleaseMask` ⇒
        //   实测（用户真实桌面 + 本机 Xvfb 一致）出现"`MotionNotify` 能到、`ButtonPress` 一条都收不到"，
        //   表现就是**点不动任何东西**（列表/菜单全无反应）。而且该抓取只在配对的 NC release 才释放，
        //   一旦不配对就**永久**吃掉所有按钮事件 —— 这正是用户报告的"鼠标点击不响应"。
        //   补上 ButtonPressMask 后，即使处于抓取态，按钮按下也照常送达。
    {
        XGrabPointer(g_wpf.dpy, (Window)(uintptr_t)hwnd, False,
                     PointerMotionMask | ButtonPressMask | ButtonReleaseMask,
                     GrabModeAsync, GrabModeAsync, None, None, CurrentTime);
        g_x11_grabbed = 1;
    }
    else
    {
        XUngrabPointer(g_wpf.dpy, CurrentTime);
        g_x11_grabbed = 0;
    }
    XFlush(g_wpf.dpy);
    XUNLOCK();
}

// ── 标准 X 提示（本 shim 以前一条都不设）──────────────────────────────────────
// 【修前现场】`xprop -id <客户窗>` 只有 WM_NAME/_NET_WM_NAME/WM_PROTOCOLS，
//   **缺** `WM_NORMAL_HINTS`／`WM_HINTS`／`WM_CLASS`／`_NET_WM_WINDOW_TYPE`。
// 【为什么每条都要设】
//   · `WM_NORMAL_HINTS(PMinSize|PMaxSize)`：WM 侧唯一的尺寸约束来源；语义来自
//     `WM_GETMINMAXINFO`（调用方把窗口过程回填后的值传进来），**不是**我们凭空编的值。
//   · `WM_CLASS`：WM 的 per-window 规则/图标匹配靠它（没有它 xfwm4 只能按标题匹配）。
//     这里用 `RegisterClassEx` 注册的类名（WPF 的 `HwndWrapper[...]`），
//     res_name 与 res_class 同值 —— 本工程没有独立的"应用名"这一路信息，不编造。
//   · `WM_HINTS(InputHint=True)`：ICCCM 的"本窗口要键盘输入焦点"，与
//     `wpf_x11_set_input_focus` 的语义一致（F2 补丁）。
//   · `_NET_WM_WINDOW_TYPE=NORMAL` + `_NET_WM_PID`：EWMH 的标准身份提示；
//     NORMAL 是"普通顶层窗"（也是 WM 的缺省假设，写出来让规则能匹配）。
// 【调用时机】必须在**第一次 map 之前**（WM 是 map 时才读提示去决定装饰与尺寸）⇒
//   调用点在建窗路径里、`XMapWindow` 之前（见 win32_core.c 的 create_window_utf8）。
//
// ── 【波 59 · A 修法】`PMaxSize` 不再是"钳制后的尺寸" ──────────────────────────
// 【波 58 的错在哪】波 58 把 `PMaxSize` 写成了 `工作区 − 装饰余量`（= 同一个钳制上限）⇒
//   在 1280x1024 屏上 `xdotool windowsize 1280 1024` 被 WM 钳成 **1264x984**（实测
//   `_NET_WM_STATE` 只有 FOCUSED 但客户区停在 1264x984），在 800x600 屏上更把窗口
//   永久钉在 784x566 —— **"装得下"这件事只该管初始尺寸，不该变成"最大尺寸"**。
// 【现在的口径】`max_w/max_h` = **应用自己在 `WM_GETMINMAXINFO` 里给的 `ptMaxTrackSize`**：
//   · 应用**没改**（等于我们按屏幕尺寸填的默认值）⇒ `max_w/max_h` 传 0 ⇒ **不发 `PMaxSize`**
//     （"拿不到就不发"，绝不用钳制值顶替）；
//   · 应用**真的声明了**（`MaxWidth/MaxHeight` 等）⇒ 发它给的值（不再是我们的钳制上限）。
//   钳制逻辑本身**不变**：`clamp_toplevel_extent` 仍然只作用于建窗/改尺寸那一刻的尺寸。
void wpf_x11_apply_wm_hints(HWND hwnd, const char *cls,
                            int min_w, int min_h, int max_w, int max_h)
{
    if (!hwnd) return;
    if (!wpf_x11_ensure()) return;
    Window win = (Window)(uintptr_t)hwnd;

    XLOCK();
    // ① WM_NORMAL_HINTS：min ≤ max 是 X 的硬要求（server 不检查，WM 会失配）⇒ 这里兜住。
    XSizeHints sh;
    memset(&sh, 0, sizeof(sh));
    sh.min_width  = min_w >= 1 ? min_w : 1;
    sh.min_height = min_h >= 1 ? min_h : 1;
    sh.flags = PMinSize;
    if (max_w > 0 && max_h > 0) {            // 应用真的声明了上限才发 PMaxSize
        sh.flags |= PMaxSize;
        sh.max_width  = (max_w >= sh.min_width)  ? max_w  : sh.min_width;
        sh.max_height = (max_h >= sh.min_height) ? max_h  : sh.min_height;
    }
    XSetWMNormalHints(g_wpf.dpy, win, &sh);

    // ② WM_CLASS（两个字段同值：我们没有独立的 instance 名）
    if (cls && *cls) {
        XClassHint ch;
        ch.res_name = (char *)cls;
        ch.res_class = (char *)cls;
        XSetClassHint(g_wpf.dpy, win, &ch);
    }

    // ③ WM_HINTS：InputHint
    XWMHints wmh;
    memset(&wmh, 0, sizeof(wmh));
    wmh.flags = InputHint;
    wmh.input = True;
    XSetWMHints(g_wpf.dpy, win, &wmh);

    // ④ EWMH：_NET_WM_WINDOW_TYPE=NORMAL / _NET_WM_PID
    if (a_net_wm_window_type && a_net_wm_window_type_normal)
        XChangeProperty(g_wpf.dpy, win, a_net_wm_window_type, XA_ATOM, 32, PropModeReplace,
                        (const unsigned char *)&a_net_wm_window_type_normal, 1);
    if (a_net_wm_pid) {
        long pid = (long)getpid();
        XChangeProperty(g_wpf.dpy, win, a_net_wm_pid, XA_CARDINAL, 32, PropModeReplace,
                        (const unsigned char *)&pid, 1);
    }
    XFlush(g_wpf.dpy);
    XUNLOCK();
}

// ── DWM 合成探测（MOD-24 的 DwmProbe）──────────────────────────────────────
// 口径：X11 的合成器由 `_NET_WM_CM_S<screen>` 这个 selection 的**所有者**表示（EWMH）。
//   有所有者 ⇒ 合成器在跑 ⇒ `DwmIsCompositionEnabled` 返回 TRUE（WPF 走合成路径）；
//   没有 ⇒ FALSE（直接上屏）。这与「Linux 上没有 DWM 玻璃」不矛盾：合成与否是**会话属性**，
//   不是"有没有 DWM"。ACC-026 的两极就是这条 selection 的有/无。
int wpf_x11_compositor_present(void)
{
    if (!wpf_x11_ensure()) return 0;
    Display *dpy = g_wpf.dpy;
    if (!dpy) return 0;
    Atom a = XInternAtom(dpy, "_NET_WM_CM_S0", False);
    if (a == None) return 0;
    return XGetSelectionOwner(dpy, a) != None ? 1 : 0;
}

// ── DragQueryFile / DragQueryPoint / DragFinish（D-011 第三层）──────────────────
// HDROP 是本 shim 自管的对象（见 ldp_hdrop）；WPF 收到 `WM_DROPFILES` 后通过这些入口取路径。
// 语义与 Win32 一致：iFile = 0xFFFFFFFF 时返回**文件个数**。
uint32_t DragQueryFileA(void *hDrop, uint32_t iFile, char *lpszFile, uint32_t cch)
{
    ldp_hdrop *h = (ldp_hdrop *)hDrop;
    if (!h || h->magic != HDROP_MAGIC_) return 0;
    if (iFile == 0xFFFFFFFFu) return (uint32_t)h->count;
    if (iFile >= (uint32_t)h->count) return 0;
    uint32_t len = (uint32_t)strlen(h->paths[iFile]);
    if (!lpszFile || cch == 0) return len;         // 只问长度
    uint32_t n = len < cch - 1 ? len : cch - 1;
    memcpy(lpszFile, h->paths[iFile], n);
    lpszFile[n] = 0;
    return n;
}

uint32_t DragQueryFileW(void *hDrop, uint32_t iFile, uint16_t *lpszFile, uint32_t cch)
{
    ldp_hdrop *h = (ldp_hdrop *)hDrop;
    if (!h || h->magic != HDROP_MAGIC_) return 0;
    if (iFile == 0xFFFFFFFFu) return (uint32_t)h->count;
    if (iFile >= (uint32_t)h->count) return 0;
    const char *src = h->paths[iFile];
    uint32_t len = (uint32_t)strlen(src);
    if (!lpszFile || cch == 0) return len;
    uint32_t n = len < cch - 1 ? len : cch - 1;
    for (uint32_t i = 0; i < n; ++i) lpszFile[i] = (uint16_t)(unsigned char)src[i];
    lpszFile[n] = 0;
    return n;
}

uint32_t DragQueryFile(void *hDrop, uint32_t iFile, char *lpszFile, uint32_t cch)
{
    return DragQueryFileA(hDrop, iFile, lpszFile, cch);
}

int DragQueryPoint(void *hDrop, void *pt)
{
    (void)hDrop;
    if (pt) { ((int32_t *)pt)[0] = 0; ((int32_t *)pt)[1] = 0; }
    return 1;
}

void DragFinish(void *hDrop)
{
    ldp_hdrop *h = (ldp_hdrop *)hDrop;
    if (!h || h->magic != HDROP_MAGIC_) return;
    for (int i = 0; i < h->count; ++i) free(h->paths[i]);
    free(h->paths);
    h->magic = 0;
    free(h);
}
