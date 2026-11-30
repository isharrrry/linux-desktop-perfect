// cl-a 性能-16 · MilCmdDoubleBufferedBitmap(0x3b) / MilCmdDoubleBufferedBitmapCopyForward(0x3c)
//
// 上游语义（WpfGfx/core/uce/…）：0x3b 把 WriteableBitmap 的 SwDoubleBufferedBitmap
// 绑定到通道资源；0x3c 让合成器把后台缓冲的脏区拷到前台缓冲，然后
// **置位 CopyCompletedEvent 并关闭该句柄**。UI 线程随后 AcquireBackBuffer 才不会
// 永久等 `_copyCompletedEvent`（WriteableBitmap.cs:1279-1320）。
//
// 本移植的关键事实：
//   · 命令派发点在 Commit()，而 Commit 由 UI 线程（CoreCLR）调用 —— 没有独立渲染线程
//     （见 Interop/MilNative.cs 里 MilResource_ReleaseOnChannel 的长注释）。
//   · DuplicateHandle 传进来的 "事件句柄" 是 .NET WaitSubsystem 的索引，不是 fd；
//     milcore 是 NativeAOT 独立运行时，句柄表不共享。因此 shim 的 DuplicateHandle
//     为它建"托管代理"，SetEvent(代理) 时回调 PresentationCore 注册进来的托管函数，
//     由 CopyForwardBridge.Linux.cs 用 SafeWaitHandle 别名 Set 原事件。
//
// 失败口径：0x3b 绑定失败不影响渲染（渲染走 WIC 外来源/像素令牌）；0x3c 的
// 拷贝失败也仍然要置位事件（否则 UI 线程死等）。二者都返回 S_OK，只记诊断。

using System;
using System.Runtime.CompilerServices;
using System.Runtime.InteropServices;
using WpfGfx.Linux.Resources;

namespace WpfGfx.Linux.Interop
{
    /// <summary>libwpfwin32.so 的 SetEvent / CloseHandle（与托管侧同一实例）。</summary>
    internal static class Win32EventBridge
    {
        private const string ShimFileName = "libwpfwin32.so";
        private const string ShimPathEnvVar = "WPF_LINUX_WIN32_SHIM";

        [UnmanagedFunctionPointer(CallingConvention.Cdecl)]
        private delegate int HandleToIntFn(IntPtr handle);

        private static readonly object Gate = new object();
        private static bool _probed;
        private static HandleToIntFn _setEvent;
        private static HandleToIntFn _closeHandle;

        public static string LastDetail { get; private set; } = "尚未探测";

        private static void EnsureProbed()
        {
            if (_probed) return;
            lock (Gate)
            {
                if (_probed) return;
                _probed = true;
                foreach (string candidate in CandidatePaths())
                {
                    if (string.IsNullOrEmpty(candidate)) continue;
                    try
                    {
                        if (!NativeLibrary.TryLoad(candidate, out IntPtr lib) || lib == IntPtr.Zero) continue;
                        if (!NativeLibrary.TryGetExport(lib, "SetEvent", out IntPtr setFn) || setFn == IntPtr.Zero) continue;
                        NativeLibrary.TryGetExport(lib, "CloseHandle", out IntPtr closeFn);
                        _setEvent = Marshal.GetDelegateForFunctionPointer<HandleToIntFn>(setFn);
                        _closeHandle = closeFn != IntPtr.Zero
                            ? Marshal.GetDelegateForFunctionPointer<HandleToIntFn>(closeFn)
                            : null;
                        LastDetail = $"已接上 {candidate}（CloseHandle={(_closeHandle != null ? "有" : "无")}）";
                        return;
                    }
                    catch
                    {
                        // 换下一个候选
                    }
                }
            }
        }

        public static bool SetEvent(ulong handle)
        {
            EnsureProbed();
            HandleToIntFn fn = _setEvent;
            if (fn == null || handle == 0) return false;
            try { return fn((IntPtr)(long)handle) != 0; }
            catch { return false; }
        }

        public static void CloseEventHandle(ulong handle)
        {
            EnsureProbed();
            HandleToIntFn fn = _closeHandle;
            if (fn == null || handle == 0) return;
            try { fn((IntPtr)(long)handle); } catch { }
        }

        private static string[] CandidatePaths()
        {
            var list = new System.Collections.Generic.List<string>();
            string explicitPath = Environment.GetEnvironmentVariable(ShimPathEnvVar);
            if (!string.IsNullOrEmpty(explicitPath))
            {
                list.Add(explicitPath);
                if (!explicitPath.EndsWith(ShimFileName, StringComparison.Ordinal))
                    list.Add(System.IO.Path.Combine(explicitPath, ShimFileName));
            }
            string searchDir = MilExternalHandleBridge.SearchDirectory;
            if (!string.IsNullOrEmpty(searchDir)) list.Add(System.IO.Path.Combine(searchDir, ShimFileName));
            list.Add(System.IO.Path.Combine(AppContext.BaseDirectory ?? ".", ShimFileName));
            list.Add(ShimFileName);
            return list.ToArray();
        }
    }

    /// <summary>0x3b / 0x3c 的托管实现。</summary>
    internal static unsafe class MilCopyForwardBridge
    {
        private static long s_copies;
        private static long s_signals;
        private static long s_lastDirtyCount = -1;

        /// <summary>0x3b：把 SwDoubleBufferedBitmap 设备对象绑定到通道资源。</summary>
        public static int Bind(MilResource res, ulong deviceHandle, bool useBackBuffer)
        {
            MilDoubleBufferedState state = Resolve((IntPtr)(long)deviceHandle);
            if (state != null) res.Tag = state;
            if (MilPresentation.DiagnosticSinkEnabled)
                MilPresentation.Trace(
                    $"[0x3b] 双缓冲绑定资源 {res.GetType().Name} → state={(state != null ? "OK" : "未找到")} " +
                    $"device=0x{deviceHandle:x} UseBackBuffer={(useBackBuffer ? 1 : 0)}");
            return HResult.S_OK;
        }

        /// <summary>0x3c：拷贝脏区 + 置位完成后事件（+ 关闭句柄）。</summary>
        public static int CopyForward(MilResource res, ulong copyCompletedEvent)
        {
            long n = ++s_copies;
            if (res.Tag is MilDoubleBufferedState state)
            {
                CopyDirty(state);
                s_lastDirtyCount = state.DirtyRectCount;
            }

            bool signaled = Win32EventBridge.SetEvent(copyCompletedEvent);
            if (signaled) s_signals++;
            Win32EventBridge.CloseEventHandle(copyCompletedEvent);

            // 只记前几次 + 失败，避免每帧刷屏。
            if (!signaled || n <= 3 || (n % 100) == 0)
            {
                MilDiagnostics.Note(
                    $"[0x3c] CopyForward n={n} state={(res.Tag is MilDoubleBufferedState ? "OK" : "无绑定")} " +
                    $"dirtyCount={s_lastDirtyCount} event=0x{copyCompletedEvent:x} set={signaled} " +
                    $"shim={Win32EventBridge.LastDetail} signals={s_signals}");
            }
            return HResult.S_OK;
        }

        /// <summary>资源不可解析时的兜底：只置位事件，保证 UI 线程不永久等待。</summary>
        public static int SignalOnly(ulong copyCompletedEvent, int resourceHr)
        {
            bool signaled = Win32EventBridge.SetEvent(copyCompletedEvent);
            if (signaled) s_signals++;
            Win32EventBridge.CloseEventHandle(copyCompletedEvent);
            MilDiagnostics.Note(
                $"[0x3c] CopyForward 资源不可解析 hr=0x{resourceHr:x8}；只置位事件 " +
                $"event=0x{copyCompletedEvent:x} set={signaled} shim={Win32EventBridge.LastDetail}");
            return HResult.S_OK;
        }

        private static MilDoubleBufferedState Resolve(IntPtr deviceHandle)
        {
            if (deviceHandle == IntPtr.Zero) return null;
            MilDeviceObject obj = MilDeviceObjectTable.Resolve(deviceHandle);
            if (obj == null || obj.Kind != MilDeviceObjectKind.SwDoubleBufferedBitmap) return null;
            return obj.Payload as MilDoubleBufferedState;
        }

        /// <summary>
        /// 把后台缓冲的后台像素拷到前台缓冲。脏矩形只有一条（LastDirtyRect）时
        /// 只拷该矩形；没有记录时整幅拷（不丢像素优先）。
        /// 注意：**不交换** Front/Back —— 渲染通过 WIC 外来源直接读 Back，
        /// GetBackBuffer 的令牌也必须始终指向同一张 Back（见 MilNative.Offscreen.cs）。
        /// </summary>
        private static void CopyDirty(MilDoubleBufferedState state)
        {
            if (state == null || state.Back == null || state.Front == null) return;

            int bpp = state.Back.Info.BytesPerPixel;
            int rowBytes = state.Back.RowBytes;
            if (bpp <= 0 || rowBytes <= 0) return;

            IntPtr srcPixels = state.Back.GetPixels();
            IntPtr dstPixels = state.Front.GetPixels();
            if (srcPixels == IntPtr.Zero || dstPixels == IntPtr.Zero) return;

            int x0 = 0, y0 = 0, w = state.Width, h = state.Height;
            if (state.LastDirtyRect.HasValue)
            {
                MilInt32Rect r = state.LastDirtyRect.Value;
                int x1 = Math.Min(w, r.X + r.Width);
                int y1 = Math.Min(h, r.Y + r.Height);
                x0 = Math.Max(0, r.X);
                y0 = Math.Max(0, r.Y);
                w = x1 - x0;
                h = y1 - y0;
            }
            if (w <= 0 || h <= 0) return;

            byte* src = (byte*)srcPixels;
            byte* dst = (byte*)dstPixels;
            long lineBytes = (long)w * bpp;
            for (int y = 0; y < h; y++)
            {
                Buffer.MemoryCopy(
                    src + (long)(y0 + y) * rowBytes + (long)x0 * bpp,
                    dst + (long)(y0 + y) * rowBytes + (long)x0 * bpp,
                    lineBytes, lineBytes);
            }
        }
    }
}
