// 【D-015 第十三步 / SCR-05】把 FlowDocument 的段落文本**预先缓存**进 FlowDocument.Tag。
//
// 为什么必须在应用侧做（而不是在 LdpA11y 的投影路径上读 Blocks）：
//   `Block` 上的属性在 AT-SPI dump 的时机读取会触发**同步排版**，而移植版在无渲染线程的
//   dump 路径上等不到排版完成 ⇒ 样本卡住（D-015 第十六~十七步的实测结论）。
//   所以由应用侧在 Loaded（布局已完成）里取一次文本、存进 `FlowDocument.Tag`；
//   LdpA11y 只读 Tag（`WalkDocumentBlocks`），不在投影路径上碰 `Block`。
//
// 与 WpfTextDemo/DocCache.cs 同一套路；SCR-05 的宿主是 `FlowDocumentReader`（分页视图），
// 属性表 `0/5/0` 的段落节点就靠这份缓存。缓存格式：`"P|段落文本"` / `"L|列表文本"`。
using System;
using System.Collections.Generic;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Documents;
using System.Windows.Media;
using System.Runtime.CompilerServices;

namespace LinuxDesktopPerfect.Samples.WpfPrintDoc
{
    internal static class DocCache
    {
        // 静态类的静态构造只在类被使用时执行；没人引用 DocCache 就永远不会注册类处理器
        // （实测症状：`doc.Tag` 一直是 null）。`[ModuleInitializer]` 在模块加载时强制跑一次。
        [System.Runtime.CompilerServices.ModuleInitializer]
        internal static void Init() { RuntimeHelpers.RunClassConstructor(typeof(DocCache).TypeHandle); }

        static DocCache()
        {
            EventManager.RegisterClassHandler(typeof(PrintWindow), FrameworkElement.LoadedEvent,
                new RoutedEventHandler(OnLoaded));
        }

        private static void OnLoaded(object sender, RoutedEventArgs e)
        {
            try
            {
                if (sender is not PrintWindow w) return;
                foreach (var host in Hosts(w))
                {
                    FlowDocument doc = host.Document;
                    if (doc is null) continue;
                    var acc = new List<string>();
                    foreach (Block blk in doc.Blocks)
                    {
                        string t = new TextRange(blk.ContentStart, blk.ContentEnd).Text;
                        string kind = blk is System.Windows.Documents.List ? "L|" : "P|";
                        acc.Add(kind + (t ?? string.Empty).Replace("\r", " ").Replace("\n", " ").Trim());
                    }
                    doc.Tag = acc.ToArray();
                }
            }
            catch (Exception ex)
            {
                System.Diagnostics.Debug.WriteLine("doc-cache: " + ex.Message);
            }
        }

        private static IEnumerable<FlowDocumentReader> Hosts(DependencyObject root)
        {
            int n = VisualTreeHelper.GetChildrenCount(root);
            for (int i = 0; i < n; ++i)
            {
                DependencyObject c = VisualTreeHelper.GetChild(root, i);
                if (c is FlowDocumentReader r) yield return r;
                foreach (var d in Hosts(c)) yield return d;
            }
        }
    }
}
