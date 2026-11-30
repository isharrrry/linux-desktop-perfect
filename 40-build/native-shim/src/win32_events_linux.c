// WPF-on-Linux · cl-a 性能-16 · 内核事件对象的真实现
//
// 背景（修前）：本 shim 把 CreateEventW 做成恒 NULL、SetEvent/ResetEvent 做成
// 恒失败、DuplicateHandle 做成恒失败。cl-a 的 WriteableBitmap 提交 CopyForward
// 命令前要 DuplicateHandle(自己的 _copyCompletedEvent)，失败就抛
// Win32Exception(50)，且此前的 Reset 已让下一次 AcquireBackBuffer 永久等待。
//
// 本文件把这一面做成**有真实语义**的对象：
//   CreateEventW  → 真正的可等待事件（manual/auto reset 两种语义）
//   SetEvent      → 置位并唤醒**所有** shim 侧等待者；若是托管代理事件，
//                   同步回调注册进来的托管函数，由它唤醒 .NET WaitHandle
//   ResetEvent    → 复位
//   WaitForSingleObject（在 win32_kernel32.c 里转调）→ 真的等，超时真的超时
//   DuplicateHandle → 复制事件句柄（同一事件 refs+1）；对**非本表句柄**
//                   （.NET 的 SafeWaitHandle 值，不是 fd）建"托管代理事件"，
//                   返回可传给 SetEvent 的令牌
//   CloseHandle   → 减引用，归零回收
//
// 【为什么 .NET 句柄要代理，而不是直接 dup fd】
//   .NET 10 的 WaitHandle 句柄是 WaitSubsystem 的**索引**（实测 0xdc/0xe4…），
//   fcntl(F_GETFD) = EBADF，/proc/self/fd 下不存在 ⇒ 不是 fd。且 milcore 是
//   NativeAOT 独立运行时，句柄表不与 CoreCLR 共享。唯一可行的唤醒路径是
//   同一进程内反向回调 CoreCLR：PresentationCore 的 CopyForwardBridge 在模块
//   初始化时把回调注册进来（WpfShim_RegisterCopyCompletedCallback）。
//   见 40-build/wpf-port/.../PresentationCore/CopyForwardBridge.Linux.cs。

#define _GNU_SOURCE
#include "win32_internal.h"

#include <errno.h>
#include <pthread.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <unistd.h>

// ── 句柄编码：0x7E000000 | slot（避开 NULL/伪句柄/指针）────────────────────
#define WPF_EVENT_TAG     0x7Eu
#define WPF_EVENT_SLOTS   128

#define WPF_WAIT_OBJECT_0 0u
#define WPF_WAIT_TIMEOUT  258u
#define WPF_INFINITE      0xFFFFFFFFu

typedef void (*wpf_copy_completed_fn)(uint64_t managed_handle);

typedef struct wpf_event_s {
    int used;
    int manual;          // 1 = manual-reset, 0 = auto-reset
    int signaled;
    int refs;
    int managed;         // 1 = 托管 WaitHandle 的代理（无本进程语义，只回调）
    uint64_t managed_handle;
    pthread_mutex_t mu;
    pthread_cond_t cv;
} wpf_event_t;

static wpf_event_t g_events[WPF_EVENT_SLOTS];
static pthread_mutex_t g_events_mu = PTHREAD_MUTEX_INITIALIZER;
static wpf_copy_completed_fn g_copy_completed_cb;

static int event_index(HANDLE h)
{
    uintptr_t v = (uintptr_t)h;
    if ((v >> 24) != (uintptr_t)WPF_EVENT_TAG) return -1;
    unsigned idx = (unsigned)(v & 0xFFFFFFu);
    if (idx >= WPF_EVENT_SLOTS) return -1;
    return (int)idx;
}

static HANDLE event_handle(int idx)
{
    return (HANDLE)(uintptr_t)(((uintptr_t)WPF_EVENT_TAG << 24) | (unsigned)idx);
}

// 分配一个槽位；managed=1 时为代理事件。调用方持有 g_events_mu 之外。
static HANDLE event_alloc(int manual, int initial, int managed, uint64_t managed_handle)
{
    HANDLE h = NULL;
    pthread_mutex_lock(&g_events_mu);
    for (int i = 0; i < WPF_EVENT_SLOTS; i++) {
        if (g_events[i].used) continue;
        wpf_event_t *e = &g_events[i];
        memset(e, 0, sizeof(*e));
        pthread_mutex_init(&e->mu, NULL);
        pthread_cond_init(&e->cv, NULL);
        e->used = 1;
        e->manual = manual;
        e->signaled = initial;
        e->refs = 1;
        e->managed = managed;
        e->managed_handle = managed_handle;
        h = event_handle(i);
        break;
    }
    pthread_mutex_unlock(&g_events_mu);
    if (!h) wpf_set_last_error(8 /* ERROR_NOT_ENOUGH_MEMORY */);
    return h;
}

// ── CreateEventW/A（[真实现] 可等待事件）────────────────────────────────────
HANDLE CreateEventW(void *sa, BOOL manual, BOOL initial, const uint16_t *name)
{
    (void)sa; (void)name;    // 命名事件：无跨进程语义，按匿名处理
    return event_alloc(manual ? 1 : 0, initial ? 1 : 0, 0, 0);
}
HANDLE CreateEventA(void *sa, BOOL manual, BOOL initial, const char *name)
{
    (void)name;
    return CreateEventW(sa, manual, initial, NULL);
}
HANDLE CreateEvent(void *sa, BOOL m, BOOL i, const char *n)
{
    return CreateEventA(sa, m, i, n);
}

// ── SetEvent（[真实现] 置位 + 唤醒等待者 + 托管回调）────────────────────────
BOOL SetEvent(HANDLE h)
{
    int i = event_index(h);
    if (i < 0) { wpf_set_last_error(6 /* ERROR_INVALID_HANDLE */); return 0; }

    wpf_event_t *e = &g_events[i];
    int managed;
    uint64_t mh;
    pthread_mutex_lock(&e->mu);
    if (!e->used) { pthread_mutex_unlock(&e->mu); wpf_set_last_error(6); return 0; }
    e->signaled = 1;
    pthread_cond_broadcast(&e->cv);
    managed = e->managed;
    mh = e->managed_handle;
    pthread_mutex_unlock(&e->mu);

    // 托管代理：同步回调 CoreCLR 侧，真正置位 .NET WaitHandle。
    // 放在事件锁外，避免回调里再次进入本表时死锁。
    if (managed && g_copy_completed_cb) g_copy_completed_cb(mh);
    return 1;
}

BOOL ResetEvent(HANDLE h)
{
    int i = event_index(h);
    if (i < 0) { wpf_set_last_error(6); return 0; }
    wpf_event_t *e = &g_events[i];
    pthread_mutex_lock(&e->mu);
    if (!e->used) { pthread_mutex_unlock(&e->mu); wpf_set_last_error(6); return 0; }
    e->signaled = 0;
    pthread_mutex_unlock(&e->mu);
    return 1;
}

// ── WaitForSingleObject 的内部入口（win32_kernel32.c 转调）──────────────────
// 返回 1 表示"是本表句柄，结果已写入 *out"；0 表示不是本表句柄，交回原逻辑。
int WpfEventTryWait(HANDLE h, DWORD ms, DWORD *out)
{
    int i = event_index(h);
    if (i < 0) return 0;

    wpf_event_t *e = &g_events[i];
    pthread_mutex_lock(&e->mu);
    if (!e->used) { pthread_mutex_unlock(&e->mu); *out = WPF_WAIT_TIMEOUT; return 1; }

    struct timespec deadline;
    clock_gettime(CLOCK_REALTIME, &deadline);
    if (ms != WPF_INFINITE) {
        deadline.tv_sec += ms / 1000u;
        deadline.tv_nsec += (long)(ms % 1000u) * 1000000L;
        if (deadline.tv_nsec >= 1000000000L) { deadline.tv_sec++; deadline.tv_nsec -= 1000000000L; }
    }

    while (!e->signaled) {
        if (ms == 0) { pthread_mutex_unlock(&e->mu); *out = WPF_WAIT_TIMEOUT; return 1; }
        if (ms == WPF_INFINITE) {
            pthread_cond_wait(&e->cv, &e->mu);
        } else {
            int rc = pthread_cond_timedwait(&e->cv, &e->mu, &deadline);
            if (rc == ETIMEDOUT && !e->signaled) {
                pthread_mutex_unlock(&e->mu);
                *out = WPF_WAIT_TIMEOUT;
                return 1;
            }
        }
    }

    if (!e->manual) e->signaled = 0;   // auto-reset：唤醒一个并复位
    pthread_mutex_unlock(&e->mu);
    *out = WPF_WAIT_OBJECT_0;
    return 1;
}

// ── DuplicateHandle（[真实现]：事件复制 / 托管句柄代理）────────────────────
BOOL DuplicateHandle(HANDLE src, HANDLE sh, HANDLE dst, HANDLE *out, DWORD access,
                     BOOL inherit, DWORD options)
{
    (void)src; (void)dst; (void)access; (void)inherit; (void)options;
    if (!out) { wpf_set_last_error(87 /* ERROR_INVALID_PARAMETER */); return 0; }

    int i = event_index(sh);
    if (i >= 0) {
        // 本表事件：同一对象 refs+1（Windows 语义等价：两个句柄指向同一事件）
        pthread_mutex_lock(&g_events_mu);
        if (g_events[i].used) {
            g_events[i].refs++;
            pthread_mutex_unlock(&g_events_mu);
            *out = sh;
            return 1;
        }
        pthread_mutex_unlock(&g_events_mu);
        wpf_set_last_error(6);
        return 0;
    }

    // 非本表句柄 = .NET SafeWaitHandle 的 WaitSubsystem 索引（不是 fd）。
    // 建代理；SetEvent(代理) 时回调托管侧，由它 Set 原事件。
    HANDLE proxy = event_alloc(1, 0, 1, (uint64_t)(uintptr_t)sh);
    if (!proxy) { *out = NULL; return 0; }
    *out = proxy;
    return 1;
}

// ── CloseHandle（[真实现]：本表事件减引用回收；其它句柄保持原宽容语义）────
BOOL CloseHandle(HANDLE h)
{
    int i = event_index(h);
    if (i < 0) return 1;   // 与修前一致：非本 shim 句柄的关闭不报错

    pthread_mutex_lock(&g_events_mu);
    wpf_event_t *e = &g_events[i];
    if (e->used) {
        e->refs--;
        if (e->refs <= 0) {
            e->used = 0;
            pthread_cond_destroy(&e->cv);
            pthread_mutex_destroy(&e->mu);
        }
    }
    pthread_mutex_unlock(&g_events_mu);
    return 1;
}

// ── 托管回调注册（PresentationCore.CopyForwardBridge 模块初始化时调用）──────
void *WpfShim_RegisterCopyCompletedCallback(void *fn)
{
    g_copy_completed_cb = (wpf_copy_completed_fn)fn;
    return (void *)1;
}
