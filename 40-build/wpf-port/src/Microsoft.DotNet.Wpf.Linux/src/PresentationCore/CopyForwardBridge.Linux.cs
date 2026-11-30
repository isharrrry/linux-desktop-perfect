// cl-a 性能-16 · CopyForward 完成事件的托管侧桥
//
// 为什么需要这个文件：
//   WriteableBitmap.OnCommittingBatch 把 _copyCompletedEvent 的句柄交给
//   DuplicateHandle，随 0x3c 命令送到 milcore；合成器 SetEvent 后 UI 线程的
//   AcquireBackBuffer 才能继续。.NET 10 的 WaitHandle 句柄是 WaitSubsystem 的
//   索引（实测 0xdc 等，fcntl(F_GETFD)=EBADF），不是 fd；milcore 又是 NativeAOT
//   独立运行时，句柄表不共享 ⇒ 原生侧无法直接 set。
//
// 本文件在 PresentationCore 模块初始化时向 libwpfwin32.so 注册一个反向回调：
//   shim 的 DuplicateHandle 对"非本表句柄"建托管代理；SetEvent(代理) 时同步回调
//   这里（带原始 WaitSubsystem 句柄值）；这里用 SafeWaitHandle 别名 + Set()
//   真正唤醒写锁等待的 _copyCompletedEvent（.NET 10 实测可用：别名 Set 后原事件
//   WaitOne(0)=True）。
//
// 只在本进程内生效；找不到 shim 时静默跳过（行为与修前一致：失败在 DuplicateHandle）。

using System;
using System.Collections.Generic;
using System.IO;
using System.Runtime.CompilerServices;
using System.Runtime.InteropServices;
using System.Threading;
using Microsoft.Win32.SafeHandles;

namespace WpfLinux.Shims.PresentationCore
{
    internal static unsafe class CopyForwardBridge
    {
        private const string ShimFileName = "libwpfwin32.so";
        private const string ShimPathEnv = "WPF_LINUX_WIN32_SHIM";

        // 同一个 WaitSubsystem 句柄值只建一个别名，避免每帧泄漏 WaitHandle。
        private static readonly Dictionary<ulong, ManualResetEvent> Aliases =
            new Dictionary<ulong, ManualResetEvent>();

        private static bool _installed;

        [UnmanagedFunctionPointer(CallingConvention.Cdecl)]
        private delegate int RegisterCallbackFn(IntPtr callback);

        /// <summary>诊断：是否已接上 shim（只看一次，排障用）。</summary>
        internal static bool IsInstalled => _installed;

        [ModuleInitializer]
        internal static void Install()
        {
            try
            {
                foreach (string candidate in CandidatePaths())
                {
                    if (string.IsNullOrEmpty(candidate)) continue;
                    try
                    {
                        if (!NativeLibrary.TryLoad(candidate, out IntPtr lib) || lib == IntPtr.Zero) continue;
                        if (!NativeLibrary.TryGetExport(lib, "WpfShim_RegisterCopyCompletedCallback", out IntPtr reg)
                            || reg == IntPtr.Zero) continue;
                        RegisterCallbackFn fn = Marshal.GetDelegateForFunctionPointer<RegisterCallbackFn>(reg);
                        if (fn((IntPtr)(delegate* unmanaged<ulong, void>)&OnCopyCompleted) == 0) continue;
                        _installed = true;
                        return;
                    }
                    catch
                    {
                        // 换下一个候选
                    }
                }
            }
            catch
            {
                // 静默失败：不让加载期异常影响应用启动
            }
        }

        /// <summary>由 libwpfwin32.so 的 SetEvent 在本线程同步调用。</summary>
        [UnmanagedCallersOnly]
        private static void OnCopyCompleted(ulong managedHandle)
        {
            try
            {
                ManualResetEvent reset;
                lock (Aliases)
                {
                    if (!Aliases.TryGetValue(managedHandle, out reset))
                    {
                        // 关键：把别名的 SafeWaitHandle 指向**原事件**的 WaitSubsystem 句柄，
                        // 然后 Set() 就是置位原事件（ownsHandle=false：不关闭原事件）。
                        reset = new ManualResetEvent(false);
                        reset.SafeWaitHandle = new SafeWaitHandle((IntPtr)(long)managedHandle, ownsHandle: false);
                        Aliases[managedHandle] = reset;
                    }
                }
                reset.Set();
            }
            catch
            {
                // 反向回调内吞掉异常：绝不能让异常穿过原生边界。
            }
        }

        private static string[] CandidatePaths()
        {
            var list = new List<string>();
            string explicitPath = Environment.GetEnvironmentVariable(ShimPathEnv);
            if (!string.IsNullOrEmpty(explicitPath))
            {
                list.Add(explicitPath);
                if (!explicitPath.EndsWith(ShimFileName, StringComparison.Ordinal))
                    list.Add(Path.Combine(explicitPath, ShimFileName));
            }

            // PresentationCore.dll 所在目录 = 框架目录，libwpfwin32.so 就在旁边。
            try
            {
                string here = Path.GetDirectoryName(typeof(CopyForwardBridge).Assembly.Location);
                if (!string.IsNullOrEmpty(here)) list.Add(Path.Combine(here, ShimFileName));
            }
            catch
            {
                // ignore
            }

            list.Add(Path.Combine(AppContext.BaseDirectory ?? ".", ShimFileName));
            list.Add(ShimFileName);
            return list.ToArray();
        }
    }
}
