/* win32_idle_attr.c —— PM-0117「空闲不刷」归因打点（env WPF_IDLE_ATTR=1，默认关、只读）
 *
 * 回答「空闲时是谁在推动重绘」的**推送侧一半**：
 *   ① 谁 push 了 WM_PAINT（按站点标签）/ WM_TIMER（按 timer id）；
 *   ② X 事件侧每秒到底来了什么（空闲应当接近 0）。
 * 另一半（`X11Window.Present` 的返回地址、damage 尺寸、xcb 请求数）由系统与底层打点，
 * 两边都用同一秒窗口，按 ts 对齐即可判「空闲的 present 有没有对应的 push / X 事件」。
 *
 * 边界（写死在这里，防止后人误用）：
 *   · 只计数 + 每秒一行 stderr；不改渲染/上屏行为，不丢帧、不丢 damage、不限帧率。
 *   · env `WPF_IDLE_ATTR=1` 才开；关时每次 push 只多一次已缓存的 getenv 判断。
 *
 * 站点标签：push 发生在 X 泵线程与 UI 线程，用线程局部 tag 标「当前这次 push 是谁发的」，
 *           与 win32_msg.c 既有 `s_push_mods_valid`「盖戳只对紧随其后的入队有效」同形——
 *           入了队就清戳，防止陈旧标签把别人的 push 记到我头上。
 *
 * 离线 drill（不接 shim、不占 :10）：
 *   gcc -DWPF_IDLE_ATTR_SELFTEST_MAIN -O2 -o idle_attr_drill win32_idle_attr.c && ./idle_attr_drill
 *   必须能出红：喂 40 次 push 而数不到 ⇒ FAIL。
 */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <stdint.h>
#include <time.h>

/* ── 站点标签（顺序即下标；新增站点要同时加名字） ─────────────────────────── */
enum {
    IA_SITE_UNTAGGED = 0,
    IA_SITE_PAINT_FLUSH,     /* wpf_paint_flush：InvalidateRect/UpdateWindow 的合并投递 */
    IA_SITE_X11_EXPOSE,      /* X 泵：Expose(count==0) 直接 push */
    IA_SITE_X11_MAP,         /* X 泵：MapNotify 后补投 */
    IA_SITE_GDI_KICK,        /* UIA kick 补投（env WPF_LINUX_UIA_KICK_PAINT） */
    IA_SITE_COUNT
};
static const char *const IA_SITE_NAME[IA_SITE_COUNT] = {
    "untagged", "paint_flush", "x11_expose", "x11_mapnotify", "gdi_uia_kick"
};

#define IA_TIMER_SLOTS 8      /* WM_TIMER 按 timer id 前 8 个槽 */
#define IA_XEV_SLOTS   64     /* X 事件类型直方图 */

static int  g_ia_on = -1;                 /* -1 未探测；0 关；1 开 */
static __thread int t_ia_site = IA_SITE_UNTAGGED;

static unsigned g_ia_paint[IA_SITE_COUNT];
static unsigned g_ia_timers;
static unsigned g_ia_timer_id[IA_TIMER_SLOTS];
static unsigned g_ia_xev[IA_XEV_SLOTS];

static unsigned g_ia_last_paint[IA_SITE_COUNT];      /* 上次报表快照，用来打每秒增量 */
static unsigned g_ia_last_timers;
static unsigned g_ia_last_timer_id[IA_TIMER_SLOTS];
static unsigned g_ia_last_xev[IA_XEV_SLOTS];

static unsigned long long g_ia_last_ms;
static FILE *g_ia_out;                    /* 默认 stderr；drill 里换成 tmpfile */

static FILE *ia_out(void) { return g_ia_out ? g_ia_out : stderr; }

static unsigned long long ia_now_ms(void)
{
    struct timespec ts;
    if (clock_gettime(CLOCK_MONOTONIC, &ts) != 0) return 0;
    return (unsigned long long)ts.tv_sec * 1000ull + (unsigned long long)ts.tv_nsec / 1000000ull;
}

int wpf_idle_attr_enabled(void)
{
    if (g_ia_on < 0) {
        const char *e = getenv("WPF_IDLE_ATTR");
        g_ia_on = (e && *e == '1') ? 1 : 0;
    }
    return g_ia_on == 1;
}

/* 标记「紧接着这一次 push 的站点」；push 入队即清戳。 */
void wpf_idle_attr_tag(const char *site)
{
    int i;
    if (!wpf_idle_attr_enabled()) { t_ia_site = IA_SITE_UNTAGGED; return; }
    for (i = 1; i < IA_SITE_COUNT; ++i)
        if (site && strcmp(site, IA_SITE_NAME[i]) == 0) { t_ia_site = i; return; }
    t_ia_site = IA_SITE_UNTAGGED;
}

void wpf_idle_attr_clear(void) { t_ia_site = IA_SITE_UNTAGGED; }

/* 由 wpf_queue_push 调用（只关心 WM_PAINT / WM_TIMER）。 */
void wpf_idle_attr_note_push(unsigned msg, uintptr_t wparam)
{
    if (!wpf_idle_attr_enabled()) return;
    if (msg == 0x000F /* WM_PAINT */) {
        int s = t_ia_site;
        if (s < 0 || s >= IA_SITE_COUNT) s = IA_SITE_UNTAGGED;
        __atomic_add_fetch(&g_ia_paint[s], 1, __ATOMIC_RELAXED);
        t_ia_site = IA_SITE_UNTAGGED;
    } else if (msg == 0x0113 /* WM_TIMER */) {
        __atomic_add_fetch(&g_ia_timers, 1, __ATOMIC_RELAXED);
        if (wparam < IA_TIMER_SLOTS)
            __atomic_add_fetch(&g_ia_timer_id[(unsigned)wparam], 1, __ATOMIC_RELAXED);
        t_ia_site = IA_SITE_UNTAGGED;
    }
}

/* 由 X 泵调用：每条 XNextEvent 一次。 */
void wpf_idle_attr_note_xev(unsigned type)
{
    if (!wpf_idle_attr_enabled()) return;
    if (type < IA_XEV_SLOTS)
        __atomic_add_fetch(&g_ia_xev[type], 1, __ATOMIC_RELAXED);
}

/* 到点（≥1000 ms）就输出一秒增量；返回是否输出了。 */
int wpf_idle_attr_report_at(unsigned long long now_ms)
{
    int i, any;
    unsigned dt_paint[IA_SITE_COUNT], dt_timer_id[IA_TIMER_SLOTS], dt_xev[IA_XEV_SLOTS];
    unsigned dt_timers, paint_sum = 0, xev_sum = 0;
    unsigned long long dt_ms;
    FILE *f;

    if (!wpf_idle_attr_enabled()) return 0;
    if (g_ia_last_ms == 0) { g_ia_last_ms = now_ms; return 0; }
    if (now_ms < g_ia_last_ms + 1000ull) return 0;

    f = ia_out();
    dt_ms = now_ms - g_ia_last_ms;      /* 真实间隔：两次报表之间的毫秒数（不是常数 1000） */
    for (i = 0; i < IA_SITE_COUNT; ++i) {
        unsigned c = __atomic_load_n(&g_ia_paint[i], __ATOMIC_RELAXED);
        dt_paint[i] = c - g_ia_last_paint[i];
        g_ia_last_paint[i] = c;
        paint_sum += dt_paint[i];
    }
    {
        unsigned c = __atomic_load_n(&g_ia_timers, __ATOMIC_RELAXED);
        dt_timers = c - g_ia_last_timers;
        g_ia_last_timers = c;
    }
    for (i = 0; i < IA_TIMER_SLOTS; ++i) {
        unsigned c = __atomic_load_n(&g_ia_timer_id[i], __ATOMIC_RELAXED);
        dt_timer_id[i] = c - g_ia_last_timer_id[i];
        g_ia_last_timer_id[i] = c;
    }
    for (i = 0; i < IA_XEV_SLOTS; ++i) {
        unsigned c = __atomic_load_n(&g_ia_xev[i], __ATOMIC_RELAXED);
        dt_xev[i] = c - g_ia_last_xev[i];
        g_ia_last_xev[i] = c;
        xev_sum += dt_xev[i];
    }
    g_ia_last_ms = now_ms;

    fprintf(f, "[PUSHSTAT] ts=%llu win_ms=%llu paint=%u timers=%u sites=[",
            now_ms, dt_ms, paint_sum, dt_timers);
    any = 0;
    for (i = 0; i < IA_SITE_COUNT; ++i) {
        if (!dt_paint[i]) continue;
        fprintf(f, "%s%s:%u", any ? " " : "", IA_SITE_NAME[i], dt_paint[i]);
        any = 1;
    }
    fprintf(f, "%s]\n", any ? "" : "none");
    if (dt_timers) {
        any = 0;
        fprintf(f, "[PUSHSTAT] timers_by_id=[");
        for (i = 0; i < IA_TIMER_SLOTS; ++i) {
            if (!dt_timer_id[i]) continue;
            fprintf(f, "%s%d:%u", any ? " " : "", i, dt_timer_id[i]);
            any = 1;
        }
        fprintf(f, "]\n");
    }
    fprintf(f, "[XEVSTAT] ts=%llu total=%u ev=[", now_ms, xev_sum);
    any = 0;
    for (i = 0; i < IA_XEV_SLOTS; ++i) {
        if (!dt_xev[i]) continue;
        fprintf(f, "%s%d:%u", any ? " " : "", i, dt_xev[i]);
        any = 1;
    }
    fprintf(f, "%s]\n", any ? "" : "none");
    fflush(f);
    return 1;
}

void wpf_idle_attr_tick(void) { (void)wpf_idle_attr_report_at(ia_now_ms()); }

/* ── 离线 drill：独立编译，合成样本，必须能出红 ───────────────────────────── */
#ifdef WPF_IDLE_ATTR_SELFTEST_MAIN
static void ia_reset(void)
{
    memset(g_ia_paint, 0, sizeof g_ia_paint);
    memset(g_ia_timer_id, 0, sizeof g_ia_timer_id);
    memset(g_ia_xev, 0, sizeof g_ia_xev);
    memset(g_ia_last_paint, 0, sizeof g_ia_last_paint);
    memset(g_ia_last_timer_id, 0, sizeof g_ia_last_timer_id);
    memset(g_ia_last_xev, 0, sizeof g_ia_last_xev);
    g_ia_timers = 0;
    g_ia_last_timers = 0;
    g_ia_last_ms = 0;
    t_ia_site = IA_SITE_UNTAGGED;
}

static int ia_assert(const char *buf, const char *needle, int present, const char *name)
{
    int ok = (strstr(buf, needle) != NULL) == (present != 0);
    printf("CASE %-18s expect=%-18s present=%d -> %s\n", name, needle, present, ok ? "OK" : "BAD");
    return ok;
}

int main(void)
{
    int ok = 1, i;
    unsigned long long t0 = 500000ull;
    char buf[8192];
    size_t got;
    FILE *f;

    g_ia_on = 1;                       /* 跳过 getenv，直接开 */

    /* 红样例：40 次 paint_flush push —— 必须点名站点，数不到就 FAIL */
    ia_reset();
    f = tmpfile(); g_ia_out = f;
    (void)wpf_idle_attr_report_at(t0);
    for (i = 0; i < 40; ++i) {
        wpf_idle_attr_tag("paint_flush");
        wpf_idle_attr_note_push(0x000F, 0);
    }
    (void)wpf_idle_attr_report_at(t0 + 1000);
    g_ia_out = NULL;
    rewind(f); got = fread(buf, 1, sizeof buf - 1, f); buf[got] = 0; fclose(f);
    ok &= ia_assert(buf, "paint=40", 1, "RED_40_PAINT");
    ok &= ia_assert(buf, "paint_flush:40", 1, "RED_SITE_NAMED");
    ok &= ia_assert(buf, "untagged", 0, "RED_NO_UNTAGGED");

    /* 混样：3 x11_expose + 1 paint_flush + 2 个 timer + 4 条 X Expose(12) */
    ia_reset();
    f = tmpfile(); g_ia_out = f;
    (void)wpf_idle_attr_report_at(t0);
    for (i = 0; i < 3; ++i) { wpf_idle_attr_tag("x11_expose"); wpf_idle_attr_note_push(0x000F, 0); }
    wpf_idle_attr_tag("paint_flush"); wpf_idle_attr_note_push(0x000F, 0);
    wpf_idle_attr_note_push(0x0113, 1);
    wpf_idle_attr_note_push(0x0113, 1);
    for (i = 0; i < 4; ++i) wpf_idle_attr_note_xev(12);
    (void)wpf_idle_attr_report_at(t0 + 1000);
    g_ia_out = NULL;
    rewind(f); got = fread(buf, 1, sizeof buf - 1, f); buf[got] = 0; fclose(f);
    ok &= ia_assert(buf, "paint=4", 1, "MIX_PAINT4");
    ok &= ia_assert(buf, "x11_expose:3", 1, "MIX_EXPOSE3");
    ok &= ia_assert(buf, "timers=2", 1, "MIX_TIMERS2");
    ok &= ia_assert(buf, "timers_by_id=[1:2]", 1, "MIX_TIMER_ID1");
    ok &= ia_assert(buf, "12:4", 1, "MIX_XEV12");

    /* 绿样例：一秒内 0 push —— 必须报 paint=0 且站点 none */
    ia_reset();
    f = tmpfile(); g_ia_out = f;
    (void)wpf_idle_attr_report_at(t0);
    (void)wpf_idle_attr_report_at(t0 + 1000);
    g_ia_out = NULL;
    rewind(f); got = fread(buf, 1, sizeof buf - 1, f); buf[got] = 0; fclose(f);
    ok &= ia_assert(buf, "paint=0", 1, "GREEN_PAINT0");
    ok &= ia_assert(buf, "sites=[none]", 1, "GREEN_NO_SITE");
    ok &= ia_assert(buf, "ev=[none]", 1, "GREEN_NO_XEV");

    printf("SELFTEST=%s\n", ok ? "PASS" : "FAIL");
    return ok ? 0 : 1;
}
#endif
