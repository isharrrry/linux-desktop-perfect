using System;
using System.Collections.Generic;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Controls.Primitives;
using System.Windows.Media;

namespace DiffPanelFix
{
    // PM 任务「diff 面板过窄（192px）+ 无水平滚动条」的 app 层修法。
    //
    // 现象（实测 600x518 窗口）：
    //   DiffViewPanel 192x243；其 ItemsControl 外层 ScrollViewer
    //   `HScrollVis=Disabled / Extent=192 / Viewport=192 / Scrollable=0 / ComputedH=Collapsed`
    //   ⇒ 行号列 54px + 内容视口 135px，长行被裁切，没有水平滚动条。
    //
    // 修法：只把 DiffViewPanel 里那个「Content 是 ItemsPresenter 且 HorizontalScrollBarVisibility
    //   == Disabled」的 ScrollViewer 改成 Auto。
    //   为什么不改 BAML/主题：该值是 WPF ScrollViewer 的**默认值**（Disabled），模板里没有可替换的字符串；
    //   主题级改会波及全应用所有 ScrollViewer。为什么不改 MinWidth：600px 窗口下 400px 的 MinWidth
    //   只会让面板溢出并被父 Grid 裁切（实测 DiffViewPanel.ActualWidth=400 但可视区仍 192，见交付记录），
    //   不会重排。
    //
    // 安全边界：只碰 diff 面板的这一个 ScrollViewer；不触发布局高度、不动数据、不改模板。
    //   全部逻辑包在 try/catch 里 —— 修法失败时保持原行为（Disabled），绝不让 diff 面板崩。
    public static class Hook
    {
        private static readonly HashSet<DependencyObject> Done = new HashSet<DependencyObject>();
        private const double FallbackBarThickness = 14.0;   // SystemParameters 在 Linux 端口返回 0 时的兜底

        // DiffViewPanel..ctor 末尾调用（Cecil 注入）。panel 是 this。
        public static void Apply(object panel)
        {
            var fe = panel as FrameworkElement;
            if (fe == null) return;
            try
            {
                if (fe.IsLoaded) { ApplyCore(fe); return; }
                fe.Loaded += (s, e) => ApplyCore(fe);
                // 兜底：个别路径（视图切换/模板重应用）Loaded 早于 ItemsControl 模板展开；
                // LayoutUpdated 里再试一次，Found+Done 保证幂等、不反复触发布局。
                fe.LayoutUpdated += (s, e) => ApplyCore(fe);
            }
            catch { }
        }

        private static void ApplyCore(FrameworkElement panel)
        {
            try
            {
                if (Done.Contains(panel)) return;
                var sv = FindDiffScrollViewer(panel);
                if (sv == null) return;
                Log("core panel=" + panel.GetType().Name + " sv=" + (sv != null) + " hvis=" + sv.HorizontalScrollBarVisibility
                    + " extent=" + sv.ExtentWidth + " viewport=" + sv.ViewportWidth);
                if (sv.HorizontalScrollBarVisibility == ScrollBarVisibility.Disabled)
                    sv.HorizontalScrollBarVisibility = ScrollBarVisibility.Auto;

                // 端口 SystemParameters.HorizontalScrollBarHeight / VerticalScrollBarWidth 实测均为 0
                // ⇒ 主题 ScrollBar 模板量出 0 厚（有 bar 元素、不可见、不可拖）。这里只修 diff 面板这一处：
                // 给两条 bar 补上兜底厚度（Windows 常规 17；主题是 14 风格）。SystemParameters 正常时不动。
                double hThick = System.Windows.SystemParameters.HorizontalScrollBarHeight;
                double vThick = System.Windows.SystemParameters.VerticalScrollBarWidth;
                bool hFallback = hThick <= 0;
                bool vFallback = vThick <= 0;
                if (hFallback || vFallback)
                {
                    var bars = new List<ScrollBar>(FindOwnScrollBars(sv));
                    if (bars.Count == 0) return;   // 模板还没展开：留给下一次 LayoutUpdated，不要标记 Done
                    foreach (var bar in bars)
                    {
                        Log("bar orient=" + bar.Orientation + " aw=" + bar.ActualWidth + " ah=" + bar.ActualHeight
                            + " w=" + bar.Width + " h=" + bar.Height);
                        // 注意：主题 Style 可能把 Width/Height 绑到 SystemParameters.*（端口=0），
                        // 此时不是 NaN 而是 0.0 ⇒ 不能只判 IsNaN，<=0 也要兜底。
                        if (bar.Orientation == Orientation.Horizontal && hFallback && bar.ActualHeight < 1
                            && (double.IsNaN(bar.Height) || bar.Height < 1))
                            bar.Height = FallbackBarThickness;
                        else if (bar.Orientation == Orientation.Vertical && vFallback && bar.ActualWidth < 1
                            && (double.IsNaN(bar.Width) || bar.Width < 1))
                            bar.Width = FallbackBarThickness;
                    }
                }
                Done.Add(panel);
            }
            catch { }
        }

        // 只取「最近的 ScrollViewer 祖先就是 sv」的 ScrollBar：
        //   排除 TextView 内层自己的 ScrollBar（那些的最近 ScrollViewer 是内层）。
        private static IEnumerable<ScrollBar> FindOwnScrollBars(DependencyObject root)
        {
            var outl = new List<ScrollBar>();
            var queue = new Queue<DependencyObject>();
            queue.Enqueue(root);
            while (queue.Count > 0)
            {
                var d = queue.Dequeue();
                var bar = d as ScrollBar;
                if (bar != null && NearestScrollViewer(bar) == root) { outl.Add(bar); continue; }
                int n = 0;
                try { n = VisualTreeHelper.GetChildrenCount(d); }
                catch { continue; }
                for (int i = 0; i < n; i++)
                {
                    try { queue.Enqueue(VisualTreeHelper.GetChild(d, i)); }
                    catch { }
                }
            }
            return outl;
        }

        private static DependencyObject NearestScrollViewer(DependencyObject d)
        {
            var p = VisualTreeHelper.GetParent(d);
            while (p != null)
            {
                if (p is ScrollViewer) return p;
                p = VisualTreeHelper.GetParent(p);
            }
            return null;
        }

        // 仅当设置 DIFFPANEL_FIX_LOG=<路径> 时写；默认零输出、零文件。
        private static void Log(string s)
        {
            try
            {
                var p = Environment.GetEnvironmentVariable("DIFFPANEL_FIX_LOG");
                if (string.IsNullOrEmpty(p)) return;
                System.IO.File.AppendAllText(p, DateTime.Now.ToString("HH:mm:ss.fff") + " " + s + "\n");
            }
            catch { }
        }

        // BFS：取第一个「Content 是 ItemsPresenter」的 ScrollViewer（即 diff 列表外层）。
        // 内层 GutenbergTextView 的 ScrollViewer 的 Content 是 Canvas，且本来就是 Auto，不会被选中。
        private static ScrollViewer FindDiffScrollViewer(DependencyObject root)
        {
            var queue = new Queue<DependencyObject>();
            queue.Enqueue(root);
            while (queue.Count > 0)
            {
                var d = queue.Dequeue();
                var sv = d as ScrollViewer;
                if (sv != null && sv.Content is ItemsPresenter)
                    return sv;
                int n = 0;
                try { n = VisualTreeHelper.GetChildrenCount(d); }
                catch { continue; }
                for (int i = 0; i < n; i++)
                {
                    try { queue.Enqueue(VisualTreeHelper.GetChild(d, i)); }
                    catch { }
                }
            }
            return null;
        }
    }
}
