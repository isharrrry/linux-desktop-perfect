// WPF-on-Linux · MS.Internal.Automation.UiaCoreProviderApi 的 Linux 替换件
//
// 【为什么必须整份替换】客户日志 56 次：
//   `Cannot marshal 'parameter #4': Invalid managed/unmanaged type combination
//    (Marshaling to and from COM interface pointers isn't supported)`
//   栈：HwndHost.OnWmGetObject → AutomationInteropProvider.ReturnRawElementProvider
//       → UiaCoreProviderApi.UiaReturnRawElementProvider → RawUiaReturnRawElementProvider
//   .NET（CoreCLR）在 Linux 上**不支持 COM 接口封送** ⇒ 调用在进入 native 之前就抛异常
//   （上游把这些入口声明成 `IRawElementProviderSimple` 参数，只有 Windows 的 COM 封送器能处理）。
//
// 【做法】沿用 shim 侧已实现的约定（K-937 / K-948 / K-949）：
//   `wpf_uia_register_provider(hwnd, gcHandle)` —— 第 4 参数改为 `IntPtr`（GCHandle），
//   不触发 COM 封送。native-shim/src/win32_gdi_text.c:257 保存 `hwnd → gcHandle`，
//   本文件用 `GCHandle.Alloc(el)` 提供强引用（按 hwnd 去重，旧句柄释放，不随调用次数增长）。
//   其余带 COM 接口参数的事件 API 在 shim 里本来全是空实现（win32_gdi_text.c:335-338），
//   这里直接空实现，避免同类 `MarshalDirectiveException` 再出现。

using System;
using System.Collections.Generic;
using System.Runtime.InteropServices;
using System.Windows.Automation;
using System.Windows.Automation.Provider;
using Microsoft.Internal;

namespace MS.Internal.Automation
{
    internal static class UiaCoreProviderApi
    {
        private const int UIA_E_ELEMENTNOTAVAILABLE = unchecked((int)0x80040201);

        // hwnd → el 的 GCHandle：shim 只存不读，托管侧必须自己保活；按窗口去重。
        private static readonly Dictionary<IntPtr, GCHandle> s_providerHandles = new Dictionary<IntPtr, GCHandle>();

        internal static IntPtr UiaReturnRawElementProvider(IntPtr hwnd, IntPtr wParam, IntPtr lParam, IRawElementProviderSimple el)
        {
            if (el == null)
            {
                return IntPtr.Zero;
            }

            lock (s_providerHandles)
            {
                if (s_providerHandles.TryGetValue(hwnd, out GCHandle old))
                {
                    old.Free();
                }

                GCHandle gch = GCHandle.Alloc(el);
                IntPtr raw = GCHandle.ToIntPtr(gch);
                IntPtr registered = RawUiaRegisterProvider(hwnd, raw);
                if (registered == IntPtr.Zero)
                {
                    gch.Free();
                    return IntPtr.Zero;
                }

                s_providerHandles[hwnd] = gch;
                return raw;   // = WM_GETOBJECT 的 lresult（Linux 无 UIA 客户端消费）
            }
        }

        // Linux 上没有 UIAutomationCore 的宿主 provider 服务 ⇒ 如实返回 null。
        internal static IRawElementProviderSimple UiaHostProviderFromHwnd(IntPtr hwnd)
        {
            return null;
        }

        // 事件 API：shim 侧本来就是空实现，托管侧不再做 COM 封送调用。
        internal static void UiaRaiseAutomationPropertyChangedEvent(IRawElementProviderSimple provider, int propertyId, object oldValue, object newValue) { }

        internal static void UiaRaiseAutomationEvent(IRawElementProviderSimple provider, int eventId) { }

        internal static void UiaRaiseStructureChangedEvent(IRawElementProviderSimple provider, StructureChangeType structureChangeType, int[] runtimeId) { }

        internal static void UiaRaiseAsyncContentLoadedEvent(IRawElementProviderSimple provider, AsyncContentLoadedState asyncContentLoadedState, double PercentComplete) { }

        internal static void UiaRaiseNotificationEvent(IRawElementProviderSimple provider,
            AutomationNotificationKind notificationKind, AutomationNotificationProcessing notificationProcessing, string displayString, string activityId) { }

        internal static void UiaRaiseActiveTextPositionChangedEvent(IRawElementProviderSimple provider, ITextRangeProvider textRange) { }

        internal static bool UiaClientsAreListening()
        {
            // shim 恒 FALSE：Linux 上没有 UIA 客户端（AT-SPI 桥走 D-Bus，不经这条）。
            return RawUiaClientsAreListening();
        }

        [DllImport(DllImport.UIAutomationCore, EntryPoint = "wpf_uia_register_provider", CharSet = CharSet.Unicode)]
        private static extern IntPtr RawUiaRegisterProvider(IntPtr hwnd, IntPtr gcHandle);

        [DllImport(DllImport.UIAutomationCore, EntryPoint = "UiaClientsAreListening", CharSet = CharSet.Unicode)]
        private static extern bool RawUiaClientsAreListening();
    }
}
