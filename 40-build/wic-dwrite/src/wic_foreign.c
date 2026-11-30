// wic_foreign.c —— 外来源登记 + IWICBitmap::Lock / IWICBitmapLock::GetDataPointer/GetStride
//
// 【cl-a 性能-14/15】Arrange 每趟抛 InvalidCastException(hr=0x80004002 E_NOINTERFACE) 的根因：
//   生产 libwpfwic.so 把 IWICBitmap_Lock_Proxy 实现成统一 E_NOINTERFACE 桩（wic_ext.c:81），
//   且不导出 WicShim_RegisterForeignSource。WpfGfx 已把 SKElement 的 WriteableBitmap 后缓冲
//   （MIL 句柄）登记为 WIC 外来源并借出像素（MilNative.Offscreen.cs:312-330），但生产 shim
//   没有接收面 ⇒ `new WriteableBitmap(Pbgra32)` 的 TryLock 在 Lock 这一步恒失败。
//
// 【本文件的语义（对齐 T2 权威 shim wpf-port/.../wic-shim/wic_proxy.c:2769-2915）】
//   登记只是**派发**：ext 句柄 → {格式/尺寸/借用像素/行距}；引用计数仍全在 MIL。
//   像素是**借用**（注销前调用方保证有效），锁对象只借用、不释放像素。
//   未登记句柄 ⇒ E_INVALIDARG（不伪造成功）；未借像素 ⇒ UNSUPPORTEDOPERATION（不编数据）。
//
// 【句柄寿命】锁对象是 wic_object（png_decode.h）并登记进 WicShim 活句柄表 ⇒
//   MILRelease → WicShim_OwnsHandle=1 → WicShim_Release 正常回收（与解码器对象同一条路）。

#define _GNU_SOURCE
#include <pthread.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "png_decode.h"

#define S_OK_                  0
#define E_INVALIDARG_          0x80070057u
#define E_OUTOFMEMORY_         0x8007000Eu
#define WINCODEC_ERR_UNSUPPORTEDOPERATION_ 0x88982F81u

#define WIC_LOCK_MAGIC 0x5749434Cu /* 'WICL' */

typedef struct {
    intptr_t ext;
    int used;
    uint8_t fmt[16];
    uint32_t width, height;
    int32_t isOpaque;
    const uint8_t *pixels;   /* 借用：不拥有 */
    uint32_t rowBytes;
} wic_foreign_entry;

#define WIC_FOREIGN_MAX 64
static wic_foreign_entry g_foreign[WIC_FOREIGN_MAX];
static int32_t g_foreign_borrows;
static pthread_mutex_t g_foreign_lock = PTHREAD_MUTEX_INITIALIZER;

// 锁对象：首个字段必须是 wic_object（WicShim_OwnsHandle / WicShim_Release 认它）
typedef struct {
    wic_object hdr;
    const uint8_t *pixels;
    uint32_t rowBytes;
    uint32_t width, height;
} wic_lock_obj;

// 供 wic_proxy.c 的源代理（GetSize/GetPixelFormat/CopyPixels）在 MIL 默认分支之前查
__attribute__((visibility("default")))
int WicShim_ForeignQuery(intptr_t ext, uint8_t fmt[16], uint32_t *w, uint32_t *h,
                         const uint8_t **pixels, uint32_t *rowBytes, int32_t *isOpaque)
{
    int found = 0;
    if (ext == 0) return 0;
    pthread_mutex_lock(&g_foreign_lock);
    for (int i = 0; i < WIC_FOREIGN_MAX; i++) {
        if (g_foreign[i].used && g_foreign[i].ext == ext) {
            if (fmt) memcpy(fmt, g_foreign[i].fmt, 16);
            if (w) *w = g_foreign[i].width;
            if (h) *h = g_foreign[i].height;
            if (pixels) *pixels = g_foreign[i].pixels;
            if (rowBytes) *rowBytes = g_foreign[i].rowBytes;
            if (isOpaque) *isOpaque = g_foreign[i].isOpaque;
            found = 1;
            break;
        }
    }
    pthread_mutex_unlock(&g_foreign_lock);
    return found;
}

__attribute__((visibility("default")))
int32_t WicShim_RegisterForeignSource(intptr_t ext, const void *pixelFormat,
                                      uint32_t width, uint32_t height, int32_t isOpaque,
                                      const void *pixels, uint32_t rowBytes)
{
    if (ext == 0 || !pixelFormat || width == 0 || height == 0) return E_INVALIDARG_;
    pthread_mutex_lock(&g_foreign_lock);
    wic_foreign_entry *e = NULL;
    for (int i = 0; i < WIC_FOREIGN_MAX; i++)
        if (g_foreign[i].used && g_foreign[i].ext == ext) { e = &g_foreign[i]; break; }
    if (!e) {
        for (int i = 0; i < WIC_FOREIGN_MAX; i++)
            if (!g_foreign[i].used) { e = &g_foreign[i]; break; }
    }
    if (!e) { pthread_mutex_unlock(&g_foreign_lock); return E_OUTOFMEMORY_; }
    if (e->used && e->pixels) g_foreign_borrows--;      /* 重复登记：先退旧账 */
    memset(e, 0, sizeof *e);
    e->used = 1;
    e->ext = ext;
    memcpy(e->fmt, pixelFormat, 16);
    e->width = width;
    e->height = height;
    e->isOpaque = isOpaque;
    e->rowBytes = rowBytes ? rowBytes : width * 4u;
    if (pixels) { e->pixels = (const uint8_t *)pixels; g_foreign_borrows++; }
    pthread_mutex_unlock(&g_foreign_lock);
    if (getenv("WPF_LINUX_WIC_TRACE"))
        fprintf(stderr, "WIC_TRACE FOREIGN_REGISTER ext=0x%llx %ux%u rowBytes=%u pixels=%p\n",
                (unsigned long long)ext, width, height, e->rowBytes, pixels);
    return S_OK_;
}

__attribute__((visibility("default")))
int32_t WicShim_UnregisterForeignSource(intptr_t ext)
{
    int32_t hr = E_INVALIDARG_;
    pthread_mutex_lock(&g_foreign_lock);
    for (int i = 0; i < WIC_FOREIGN_MAX; i++) {
        if (g_foreign[i].used && g_foreign[i].ext == ext) {
            if (g_foreign[i].pixels) g_foreign_borrows--;
            memset(&g_foreign[i], 0, sizeof g_foreign[i]);
            hr = S_OK_;
            break;
        }
    }
    pthread_mutex_unlock(&g_foreign_lock);
    return hr;
}

__attribute__((visibility("default")))
int32_t WicShim_ForeignSourceCount(void)
{
    int32_t n = 0;
    pthread_mutex_lock(&g_foreign_lock);
    for (int i = 0; i < WIC_FOREIGN_MAX; i++) if (g_foreign[i].used) n++;
    pthread_mutex_unlock(&g_foreign_lock);
    return n;
}

__attribute__((visibility("default")))
int32_t WicShim_ForeignPixelBorrows(void)
{
    int32_t n;
    pthread_mutex_lock(&g_foreign_lock);
    n = g_foreign_borrows;
    pthread_mutex_unlock(&g_foreign_lock);
    return n;
}

// ── IWICBitmap::Lock（只支持整图；不给子矩形做静默裁剪）────────────────────────
__attribute__((visibility("default")))
int32_t IWICBitmap_Lock_Proxy(void *bitmap, void *prcLock, uint32_t flags, void **ppILock)
{
    (void)flags;
    if (ppILock) *ppILock = NULL;
    if (!bitmap || !ppILock) return E_INVALIDARG_;

    uint8_t fmt[16];
    uint32_t w = 0, h = 0, rowBytes = 0;
    const uint8_t *pixels = NULL;
    int32_t isOpaque = 0;
    if (!WicShim_ForeignQuery((intptr_t)bitmap, fmt, &w, &h, &pixels, &rowBytes, &isOpaque))
        return E_INVALIDARG_;

    if (prcLock) {
        const int32_t *r = (const int32_t *)prcLock;
        if (r[0] != 0 || r[1] != 0 ||
            (r[2] != 0 && (uint32_t)r[2] != w) ||
            (r[3] != 0 && (uint32_t)r[3] != h))
            return WINCODEC_ERR_UNSUPPORTEDOPERATION_;
    }
    if (!pixels || rowBytes == 0) return WINCODEC_ERR_UNSUPPORTEDOPERATION_;

    wic_lock_obj *l = (wic_lock_obj *)calloc(1, sizeof *l);
    if (!l) return E_OUTOFMEMORY_;
    l->hdr.magic = WIC_LOCK_MAGIC;
    l->pixels = pixels;              /* 借用：obj_free/Release 不释放它 */
    l->rowBytes = rowBytes;
    l->width = w;
    l->height = h;
    wic_track_add(&l->hdr);          /* refcount=1，进活句柄表 ⇒ OwnsHandle/Release 可回收 */
    *ppILock = l;
    if (getenv("WPF_LINUX_WIC_TRACE"))
        fprintf(stderr, "WIC_TRACE BITMAP_LOCK %ux%u rowBytes=%u\n", w, h, rowBytes);
    return S_OK_;
}

__attribute__((visibility("default")))
int32_t IWICBitmapLock_GetDataPointer_STA_Proxy(void *lock, uint32_t *pcbBufferSize, void **ppbData)
{
    if (!lock || ((wic_object *)lock)->magic != WIC_LOCK_MAGIC) return E_INVALIDARG_;
    wic_lock_obj *l = (wic_lock_obj *)lock;
    if (pcbBufferSize) *pcbBufferSize = l->rowBytes * l->height;
    if (ppbData) *ppbData = (void *)l->pixels;
    return S_OK_;
}

__attribute__((visibility("default")))
int32_t IWICBitmapLock_GetStride_Proxy(void *lock, uint32_t *pcbStride)
{
    if (!lock || ((wic_object *)lock)->magic != WIC_LOCK_MAGIC || !pcbStride) return E_INVALIDARG_;
    *pcbStride = ((wic_lock_obj *)lock)->rowBytes;
    return S_OK_;
}
