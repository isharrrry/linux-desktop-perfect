// DOTNET_STARTUP_HOOKS 入口（.NET 硬性约定：**全局命名空间**下 public static class StartupHook
// + public static void Initialize()；名字/可见性不对就是「Could not resolve type 'StartupHook'」）。
//
// 本程序集是 **AT-SPI 通路的挂载点**：起后台线程等 System.Windows.Forms 出现，然后在
// UI 线程上反射遍历 Application.OpenForms + Control.Controls + ToolStrip.Items，把每个
// 可访问对象（名 = AccessibleName，**空就空**；角色按 TBL-012 由控件类型映射）注册进
// shim 的 AT-SPI 对象树（wpf_atspi_register_control / _at）。
//
// 与 LdpA11y 的关系：**无关**。LdpA11y 是「导出 IF-071 JSON 给 assert-tree」的判据通路；
// 本钩子只写 AT-SPI over D-Bus，客户端（pyatspi/gdbus）看的是总线，不读任何 JSON 文件。
using System;

public static class StartupHook
{
    public static void Initialize()
    {
        try
        {
            Ldp.WinFormsA11y.Bridge.Start();
        }
        catch (Exception e)
        {
            // 【X2】这里只兜住 `Start()`（建线程）本身的异常；钩子线程内的 `Run` 也整体
            //   try/catch（见 Bridge.Run），未捕获异常会结束宿主进程，两条都不能漏。
            try
            {
                Console.Error.WriteLine("[WF-A11Y] StartupHook EX " + e.GetType().Name + ": " + e.Message);
                Console.Error.Flush();
            }
            catch
            {
            }
        }
    }
}
