using System;
using System.Collections.Generic;
using System.Reflection;
using System.Runtime.CompilerServices;
using System.Runtime.InteropServices;
using System.Windows;
using System.Windows.Automation.Peers;
using System.Windows.Controls;
using System.Windows.Controls.Primitives;
using System.Windows.Interop;
using System.Windows.Automation.Provider;
using System.Windows.Media;
using System.Windows.Threading;

namespace LdpFix
{
    // PM-0109 档1：托管侧控件注册桥。
    // 平台在 shim 侧提供 wpf_atspi_register_control / wpf_atspi_clear_controls；
    // 控件层只有托管侧看得见，所以由本 helper 在 UI 线程遍历整窗的 AutomationPeer，
    // 把可命名控件逐个注册进 AT-SPI 树。仅 WPF_LINUX_ATSPI=1 时工作。
    public static class UiaBridge
    {
        [DllImport("libwpfwin32.so", EntryPoint = "wpf_atspi_register_control", CallingConvention = CallingConvention.Cdecl)]
        private static extern int RegisterControl(IntPtr hwnd, int id,
            [MarshalAs(UnmanagedType.LPUTF8Str)] string name,
            [MarshalAs(UnmanagedType.LPUTF8Str)] string role,
            int roleId, int x, int y, int w, int h, int hasAction);

        [DllImport("libwpfwin32.so", EntryPoint = "wpf_atspi_clear_controls", CallingConvention = CallingConvention.Cdecl)]
        private static extern void ClearControls(IntPtr hwnd);

        // 【PM-0149】Text / Value 真值：*注册之后* 立刻补喂（不扩 register_control 的 ABI，
        //   老 .so + 新 dll 或反过来都不会把参数读串）。
        //   C 侧签名：int wpf_atspi_set_text_value(uint64_t hwnd, int ctl_id, const char *text,
        //                    int has_value, double cur, double min, double max, double inc)
        [DllImport("libwpfwin32.so", EntryPoint = "wpf_atspi_set_text_value", CallingConvention = CallingConvention.Cdecl)]
        private static extern int SetTextValue(IntPtr hwnd, int ctlId,
            [MarshalAs(UnmanagedType.LPUTF8Str)] string text,
            int hasValue, double cur, double min, double max, double inc);

        // ===== 【PM-0256 / PM-0258】契约 v1.2 §2/§3/§8：状态与 Value 两导出的推送通道 =====
        // 语义位是托管→shim 的约定，**不是 AT-SPI 位号**（映射归 shim，托管侧不碰位号）。
        private const uint ST_SELECTED = 0x0001, ST_SELECTABLE = 0x0002, ST_FOCUSED = 0x0004,
                           ST_FOCUSABLE = 0x0008, ST_EXPANDED = 0x0010, ST_COLLAPSED = 0x0020,
                           ST_CHECKED = 0x0040, ST_EXPANDABLE = 0x0080;

        [DllImport("libwpfwin32.so", EntryPoint = "wpf_atspi_set_state", CallingConvention = CallingConvention.Cdecl)]
        private static extern int SetStateNative(IntPtr hwnd, int ctlId, uint flags);

        [DllImport("libwpfwin32.so", EntryPoint = "wpf_atspi_set_value", CallingConvention = CallingConvention.Cdecl)]
        private static extern int SetValueNative(IntPtr hwnd, int ctlId, double cur, double min, double max, double inc);

        private static int s_hasState = -1, s_hasValue = -1;   // -1 未探测 / 0 无 / 1 有
        private static bool s_pushOff, s_probeDone;
        private static readonly Dictionary<string, uint> s_stateLast = new Dictionary<string, uint>();
        private static readonly Dictionary<string, double[]> s_valueLast = new Dictionary<string, double[]>();

        // ===== 【PM-0267】句柄级稳定 id =====
        // 按 (hwnd, UIElement 实例) 分配，元素存活期内跨拍不变；实例消亡后 id 退休、
        // 本会话不再发放（计数器只增），故「删除后不复用」由结构保证，不靠判据兜。
        // 注意：ConditionalWeakTable 用的是**实例身份**，不是对象地址；id 与指针无关，
        // 红线「不许拿对象地址当 id」不被触碰。
        private sealed class IdBox { public int Id; }
        private static readonly ConditionalWeakTable<UIElement, IdBox> s_idOf =
            new ConditionalWeakTable<UIElement, IdBox>();
        private static readonly Dictionary<IntPtr, int> s_idNext = new Dictionary<IntPtr, int>();
        private static readonly HashSet<string> s_liveKeys = new HashSet<string>();

        // 【PM-0267③】last 表条目数读数：只在 UIA_STATE_TABLE_TRACE=1 时于 tick 行尾追加，
        // 常驻默认不打印、不增加日志量；不参与推送/清理判定，行为零影响。
        private static int s_tblTrace = -1;
        private static bool TableTrace()
        {
            if (s_tblTrace < 0)
                s_tblTrace = Environment.GetEnvironmentVariable("UIA_STATE_TABLE_TRACE") == "1" ? 1 : 0;
            return s_tblTrace == 1;
        }

        // 首见分配、之后复用；isNew 供调用方打 REBUILD 事件（重建事件由托管侧产生）。
        private static int IdOf(IntPtr hwnd, UIElement ui, out bool isNew)
        {
            IdBox box;
            if (s_idOf.TryGetValue(ui, out box)) { isNew = false; return box.Id; }
            int next;
            if (!s_idNext.TryGetValue(hwnd, out next) || next < 1) next = 1;
            box = new IdBox { Id = next };
            s_idNext[hwnd] = next + 1;   // 只增， retirees 的号不再发
            s_idOf.Add(ui, box);
            isNew = true;
            return box.Id;
        }

        // 本拍没出现的 key 从 last 表摘掉：id 退休后不再回来，表不随累计控件数增长。
        // 只清「本 hwnd 前缀」的条目，多窗不互相误删。
        private static void PruneDeadKeys(IntPtr hwnd)
        {
            if (s_liveKeys.Count == 0) return;
            string prefix = ((long)hwnd.ToInt64()).ToString() + ":";
            var dead = new List<string>();
            foreach (var k in s_stateLast.Keys)
                if (k.StartsWith(prefix, StringComparison.Ordinal) && !s_liveKeys.Contains(k)) dead.Add(k);
            foreach (var k in dead) s_stateLast.Remove(k);
            dead.Clear();
            foreach (var k in s_valueLast.Keys)
                if (k.StartsWith(prefix, StringComparison.Ordinal) && !s_liveKeys.Contains(k)) dead.Add(k);
            foreach (var k in dead) s_valueLast.Remove(k);
            s_liveKeys.Clear();
        }
        private static int s_stateSent, s_stateChg, s_stateRc0, s_stateRcNeg1;
        private static int s_valueSent, s_valueChg, s_valueRc0, s_valueRcNeg1;
        private static DateTime s_summaryAt = DateTime.MinValue;

        // 【§8.2】能力探测：进程内只探一次；结果进日志，失败路径不许静默。
        private static void ProbeExports()
        {
            if (s_probeDone) return;
            s_probeDone = true;
            try
            {
                IntPtr h;
                if (NativeLibrary.TryLoad("libwpfwin32.so", out h))
                {
                    IntPtr p;
                    s_hasState = NativeLibrary.TryGetExport(h, "wpf_atspi_set_state", out p) ? 1 : 0;
                    s_hasValue = NativeLibrary.TryGetExport(h, "wpf_atspi_set_value", out p) ? 1 : 0;
                }
                else { s_hasState = 0; s_hasValue = 0; }
            }
            catch (Exception) { s_hasState = 0; s_hasValue = 0; }
            string env = null;
            try { env = Environment.GetEnvironmentVariable("WPF_ATSPI_PUSH"); } catch (Exception) { }
            s_pushOff = (env == "0");
            Console.Error.WriteLine("[ATSPI] exports set_state=" + s_hasState + " set_value=" + s_hasValue);
            if (s_pushOff)
                Console.Error.WriteLine("[ATSPI] push disabled by env");
            else if (s_hasState == 0 || s_hasValue == 0)
                Console.Error.WriteLine("[ATSPI] exports missing set_state=" + s_hasState + " set_value=" + s_hasValue + " → push 跳过（本拍节点数见 tick）");
        }

        // 离线自检入口（窗与 harness 都调它；不改任何运行期行为）
        public static void SelfCheck() { ProbeExports(); }

        private static T FindAncestorEx<T>(DependencyObject node) where T : DependencyObject
        {
            while (node != null)
            {
                T t = node as T;
                if (t != null) return t;
                try { node = VisualTreeHelper.GetParent(node); } catch (Exception) { return null; }
            }
            return null;
        }

        // 【§8.1】状态来源：容器（ListBoxItem）的选中态是真值；模型 SidebarNode.IsSelected 至今无写入者，
        // 所以这里不去读模型，读的是客户端真正关心的容器状态。
        private static uint StateOf(UIElement ui, AutomationPeer peer)
        {
            uint f = 0;
            ListBoxItem lbi = FindAncestorEx<ListBoxItem>(ui);
            if (lbi != null)
            {
                if (lbi.IsSelected) f |= ST_SELECTED;
                if (lbi.IsKeyboardFocused || lbi.IsKeyboardFocusWithin) f |= ST_FOCUSED;
                if (lbi.Focusable) { f |= ST_FOCUSABLE; f |= ST_SELECTABLE; }
            }
            else
            {
                if (ui != null && ui.IsKeyboardFocusWithin) f |= ST_FOCUSED;
                if (ui != null && ui.Focusable) f |= ST_FOCUSABLE;
            }
            ToggleButton tb = ui as ToggleButton;
            if (tb != null && tb.IsChecked == true) f |= ST_CHECKED;
            return f;
        }

        // 【§8.1】注册成功后即时推；【PM-0256 返工①】每拍无条件调用 native，
        // s_stateLast/s_valueLast 只决定「打不打 first|chg 行、走不走计数」，不许用来跳过调用。
        private static void PushStateAndValue(IntPtr hwnd, int ctlId, UIElement ui, AutomationPeer peer)
        {
            if (s_pushOff) return;
            if (s_hasState == 0 && s_hasValue == 0) return;
            string key = ((long)hwnd.ToInt64()).ToString() + ":" + ctlId;
            s_liveKeys.Add(key);   // 【PM-0267】本拍存活集合，拍末用它清退休 id 的 last 条目

            if (s_hasState == 1)
            {
                uint f = StateOf(ui, peer);
                uint last;
                bool had = s_stateLast.TryGetValue(key, out last);
                bool changed = !had || last != f;
                /* 【PM-0256 返工①】每拍无条件重推：C 侧 register_control 每次重注册都把
                   has_semantic/semantic_flags 清 0（win32_atspi.c:1899-1900），GetStates 在
                   has_semantic=0 时回落历史常量底盘（win32_atspi.c:983-996）⇒ 只推变化会让
                   第 2 拍起状态丢掉（刚选中又变 False）。去重只用于「是否打日志/计数」，
                   不许用来跳过调用。契约 §8.1.3「树重建后重推」就在这里兑现。 */
                int rc;
                try { rc = SetStateNative(hwnd, ctlId, f); }
                catch (EntryPointNotFoundException) { s_hasState = 0; rc = -2; }
                if (rc == 1)
                {
                    s_stateLast[key] = f;
                    if (changed)
                    {
                        if (had) s_stateChg++; else s_stateSent++;
                        Console.Error.WriteLine("[ATSPI] set_state " + (had ? "chg" : "first")
                            + " hwnd=0x" + hwnd.ToString("x") + " ctl=" + ctlId
                            + (had ? (" from=0x" + last.ToString("x4") + " to=0x" + f.ToString("x4")) : (" flags=0x" + f.ToString("x4")))
                            + " rc=" + rc);
                    }
                }
                else
                {
                    if (rc == 0) s_stateRc0++; else s_stateRcNeg1++;
                    if (s_stateRc0 + s_stateRcNeg1 <= 5)
                        Console.Error.WriteLine("[ATSPI] set_state fail hwnd=0x" + hwnd.ToString("x")
                            + " ctl=" + ctlId + " flags=0x" + f.ToString("x4") + " rc=" + rc);
                }
            }

            if (s_hasValue == 1)
            {
                double cur, min, max, inc;
                if (ValueOf(peer, out cur, out min, out max, out inc))
                {
                    double[] last;
                    bool had = s_valueLast.TryGetValue(key, out last);
                    bool same = had && last[0] == cur && last[1] == min && last[2] == max && last[3] == inc;
                    /* 【PM-0256 返工①】同 state：注册槽位每拍把 has_value 清 0
                       （win32_atspi.c:1895），只推变化会让第 2 拍起 Value 回落。 */
                    int rc;
                    try { rc = SetValueNative(hwnd, ctlId, cur, min, max, inc); }
                    catch (EntryPointNotFoundException) { s_hasValue = 0; rc = -2; }
                    if (rc == 1)
                    {
                        s_valueLast[key] = new double[] { cur, min, max, inc };
                        if (!same)
                        {
                            if (had) s_valueChg++; else s_valueSent++;
                            Console.Error.WriteLine("[ATSPI] set_value " + (had ? "chg" : "first")
                                + " hwnd=0x" + hwnd.ToString("x") + " ctl=" + ctlId
                                + " cur=" + cur.ToString("0.###") + " min=" + min.ToString("0.###")
                                + " max=" + max.ToString("0.###") + " inc=" + inc.ToString("0.###") + " rc=" + rc);
                        }
                    }
                    else
                    {
                        if (rc == 0) s_valueRc0++; else s_valueRcNeg1++;
                        if (s_valueRc0 + s_valueRcNeg1 <= 5)
                            Console.Error.WriteLine("[ATSPI] set_value fail hwnd=0x" + hwnd.ToString("x")
                                + " ctl=" + ctlId + " cur=" + cur.ToString("0.###") + " rc=" + rc);
                    }
                }
            }
        }

        // 【§8.3】限流：只按事件打，按帧打会把 app-x10.log 冲爆。
        private static void MaybeSummary()
        {
            if ((DateTime.UtcNow - s_summaryAt).TotalSeconds < 10) return;
            s_summaryAt = DateTime.UtcNow;
            if (s_hasState != 1 && s_hasValue != 1) return;
            Console.Error.WriteLine("[ATSPI] set_state summary sent=" + s_stateSent + " chg=" + s_stateChg
                + " rc0=" + s_stateRc0 + " rcneg1=" + s_stateRcNeg1);
            Console.Error.WriteLine("[ATSPI] set_value summary sent=" + s_valueSent + " chg=" + s_valueChg
                + " rc0=" + s_valueRc0 + " rcneg1=" + s_valueRcNeg1);
        }

        // 【回滚兼容】老 .so 没有这个导出：第一次 EntryPointNotFound 后置位，之后每拍不再尝试。
        private static bool s_tvUnavailable;
        private static int s_tvFail;
        // 本拍统计（只进 [UIA] tick 行，给窗口判定用）
        // 本拍统计（只进 [UIA] tick 行，给窗口判定用）
        //   texts / values = 托管侧**算出来**的个数；vw / tvmiss = 真正写进 shim 的结果（E 格定位用）
        private static int s_textNodes, s_valueNodes, s_valueWritten, s_tvMiss;

        // 【PM-0142】语义动作回调：shim 侧 DoAction 走这里（托管侧 AutomationPeer 派发），不再坐标注入。
        // 签名必须与 C 侧 `wpf_atspi_action_invoker2_t` 一致：int (uint64_t hwnd, int ctl_id)。
        [DllImport("libwpfwin32.so", EntryPoint = "wpf_atspi_set_action_invoker2", CallingConvention = CallingConvention.Cdecl)]
        private static extern void SetActionInvoker(IntPtr fn);

        [UnmanagedFunctionPointer(CallingConvention.Cdecl)]
        private delegate int ActionInvokerFn(ulong hwnd, int ctl);

        // 【必须用静态字段持有】否则委托被 GC 回收后，shim 里留下的是野指针（会直接崩应用）。
        private static readonly ActionInvokerFn s_invoker = InvokeSemantic;
        private static bool s_invokerSet;
        // 本拍注册的控件：key = "hwnd:ctl" → peer。RegisterNow 与 invoker 都跑在 UI 线程，加锁只为稳。
        // 【不做 clear 再填】重注册是每秒一拍；先填 s_peersNext 再整表换入，
        // 这样注册期间 invoker 仍读上一拍的表，不会出现「表被清空、动作落到 miss」的空窗。
        private static Dictionary<string, AutomationPeer> s_peers = new Dictionary<string, AutomationPeer>();
        private static Dictionary<string, AutomationPeer> s_peersNext = new Dictionary<string, AutomationPeer>();
        // 【PM-0142 返工②】peer 三种模式都空时（FastTree 用 CustomDummyItemAutomationPeer，见代码链），
        // 回退到「容器/数据项」的语义动作 —— 需要元素本体，所以同一拍也把 UIElement 存一份。
        private static Dictionary<string, UIElement> s_elems = new Dictionary<string, UIElement>();
        private static Dictionary<string, UIElement> s_elemsNext = new Dictionary<string, UIElement>();
        private static readonly object s_peersLock = new object();
        private static int s_invoked, s_invokeFailed;

        private static FrameworkElement s_seed;
        private static DispatcherTimer s_timer;
        private static bool s_disabled;
        private static int s_tick;
        // 【PM-0270】上一拍出现过的窗口 hwnd：本拍不再出现的要清掉它的控件子树。
        private static readonly List<IntPtr> s_lastHwnds = new List<IntPtr>();
        // 【PM-0270 T3】窗口 walk 顺序（最近走过的在末尾）；>8 扇只保留最近 8 扇，其余本拍跳过。
        private static readonly List<IntPtr> s_walkOrder = new List<IntPtr>();
        private const int MaxWindowsPerTick = 8;

        public static void Install(object element)
        {
            try
            {
                if (s_disabled) return;
                if (Environment.GetEnvironmentVariable("WPF_LINUX_ATSPI") != "1") return;
                if (!s_invokerSet)
                {
                    // 【PM-0142】注册语义派发回调；注册成功后 shim 的 DoAction 不再取 bounds 中心注入。
                    SetActionInvoker(Marshal.GetFunctionPointerForDelegate(s_invoker));
                    s_invokerSet = true;
                    Console.Error.WriteLine("[UIA] semantic invoker registered (PM-0142)");
                }
                var fe = element as FrameworkElement;
                if (fe == null) return;
                if (s_seed == null) s_seed = fe;
                if (s_timer == null)
                {
                    s_timer = new DispatcherTimer(DispatcherPriority.Background, Dispatcher.CurrentDispatcher)
                    {
                        Interval = TimeSpan.FromSeconds(1)
                    };
                    s_timer.Tick += (s, e) => RegisterNow();
                    s_timer.Start();
                }
                RegisterNow();
            }
            catch (Exception e)
            {
                s_disabled = true;
                Console.Error.WriteLine("[UIA] install EX " + e.GetType().Name + ": " + e.Message);
            }
        }

        public static void RegisterNow()
        {
            if (s_disabled || s_seed == null) return;
            ProbeExports();   // 【§8.2】一启动就打 exports 行，窗内好认
            try
            {
                /* 【PM-0270 T3】多窗：逐窗 ClearControls + Walk；只取本 Dispatcher 的窗；
                   每拍全走（v1 不降频），>8 扇按「最久未 walk」保留 8 扇、其余 WINDOW_SKIP；
                   单窗异常只跳过该窗，不 disabled；枚举异常本拍跳过、下一拍重试。 */
                int otherDispatcher = 0, noHwnd = 0, skipped = 0, windowEx = 0;
                var wins = new List<Window>();
                try
                {
                    if (Application.Current != null)
                        foreach (Window w in Application.Current.Windows)
                        {
                            if (w == null) continue;
                            if (w.Dispatcher != Dispatcher.CurrentDispatcher) { otherDispatcher++; continue; }
                            wins.Add(w);
                        }
                }
                catch (Exception) { }
                Window seedWin = Window.GetWindow(s_seed);
                if (seedWin != null && !wins.Contains(seedWin)
                    && seedWin.Dispatcher == Dispatcher.CurrentDispatcher) wins.Add(seedWin);
                int windowsSeen = wins.Count + otherDispatcher;

                // 排序：new 窗（不在上拍 walk 表里）最前；已走过的按上拍顺序，越靠前越久未走
                if (wins.Count > 1)
                    wins.Sort((a, b) =>
                    {
                        int ia = s_walkOrder.IndexOf(HwndOf(a));
                        int ib = s_walkOrder.IndexOf(HwndOf(b));
                        return (ia < 0 ? -1 : ia).CompareTo(ib < 0 ? -1 : ib);
                    });
                if (wins.Count > MaxWindowsPerTick)
                {
                    skipped = wins.Count - MaxWindowsPerTick;
                    wins.RemoveRange(MaxWindowsPerTick, skipped);
                }

                s_textNodes = s_valueNodes = s_valueWritten = s_tvMiss = 0;   // 【PM-0149】本拍统计清零
                lock (s_peersLock)
                {
                    s_peersNext = new Dictionary<string, AutomationPeer>();   // 【PM-0142】新表，填完再换入
                    s_elemsNext = new Dictionary<string, UIElement>();
                }
                int registered = 0, visited = 0, peers = 0, empty = 0, emptyNamed = 0,
                    roleSkip = 0, maxDepth = 0;
                var sample = new System.Text.StringBuilder();
                var emptySample = new System.Text.StringBuilder();
                var liveHwnds = new List<IntPtr>();
                s_tick++;

                foreach (Window w in wins)
                {
                    IntPtr h = IntPtr.Zero;
                    try
                    {
                        h = HwndOf(w);
                        if (h == IntPtr.Zero) { noHwnd++; continue; }
                        liveHwnds.Add(h);
                        int vis0 = visited, peers0 = peers;
                        ClearControls(h);
                        int id = 1;   // 每窗独立序号；真正 id 由 IdOf(hwnd, ui) 分配
                        Walk((DependencyObject)w, h, ref id, ref registered, ref visited, ref peers,
                            ref empty, ref emptyNamed, ref roleSkip, ref maxDepth, 0, sample, emptySample);
                        PruneDeadKeys(h);   // 【PM-0267】退休 id 的 last 条目本拍摘掉
                        Console.Error.WriteLine("[UIA] tick=" + s_tick + " hwnd=0x" + h.ToString("x")
                            + " visited=" + (visited - vis0) + " peers=" + (peers - peers0));   // 【PM-0270】每窗一行
                    }
                    catch (Exception e)
                    {
                        windowEx++;
                        Console.Error.WriteLine("[UIA] window EX hwnd=0x" + h.ToString("x")
                            + " " + e.GetType().Name + ": " + e.Message);
                    }
                }
                foreach (IntPtr h in s_lastHwnds)
                {
                    if (liveHwnds.Contains(h)) continue;
                    ClearControls(h);    // 窗口没了：不再应答旧 path
                    PruneDeadKeys(h);
                }
                s_lastHwnds.Clear();
                s_lastHwnds.AddRange(liveHwnds);
                s_walkOrder.Clear();
                s_walkOrder.AddRange(liveHwnds);

                lock (s_peersLock)
                {
                    s_peers = s_peersNext;   // 【PM-0142】整表换入（注册期不空窗）
                    s_elems = s_elemsNext;
                }
                IntPtr first = liveHwnds.Count > 0 ? liveHwnds[0] : IntPtr.Zero;
                Console.Error.WriteLine("[UIA] tick=" + s_tick + " hwnd=0x" + first.ToString("x")
                    + " windows=" + windowsSeen + " walked=" + liveHwnds.Count
                    + " skipped=" + skipped + " other_dispatcher=" + otherDispatcher
                    + " no_hwnd=" + noHwnd + " window_ex=" + windowEx
                    + " visited=" + visited + " peers=" + peers + " empty=" + empty
                    + " empty_named=" + emptyNamed + " role_skip=" + roleSkip
                    + " controls=" + registered + " maxdepth=" + maxDepth
                    + " texts=" + s_textNodes + " values=" + s_valueNodes
                    + " vw=" + s_valueWritten + " tvmiss=" + s_tvMiss
                    + (TableTrace() ? (" last=" + s_stateLast.Count + "/" + s_valueLast.Count) : ""));   // 【PM-0267③】
                MaybeSummary();   // 【§8.3】两导出的 10 秒汇总
                if (s_tick <= 3 && registered > 0)
                    Console.Error.WriteLine("[UIA] sample=[" + sample + "]");
                if (s_tick <= 3 && emptySample.Length > 0)
                    Console.Error.WriteLine("[UIA] empty_sample=[" + emptySample + "]");
            }
            catch (Exception e)
            {
                // 【PM-0270 T3】整拍异常：本拍跳过，不 disabled，下一拍重试
                Console.Error.WriteLine("[UIA] register EX " + e.GetType().Name + ": " + e.Message);
            }
        }

        private static IntPtr HwndOf(Window win)
        {
            if (win == null) return IntPtr.Zero;
            IntPtr h = new WindowInteropHelper(win).Handle;
            if (h != IntPtr.Zero) return h;
            var src = HwndSource.FromVisual(win) as HwndSource;
            return src != null ? src.Handle : IntPtr.Zero;
        }

        private static void Walk(DependencyObject node, IntPtr hwnd,
            ref int id, ref int registered, ref int visited, ref int peers,
            ref int empty, ref int emptyNamed, ref int roleSkip, ref int maxDepth,
            int depth, System.Text.StringBuilder sample, System.Text.StringBuilder emptySample)
        {
            if (node == null || depth > 60) return;
            visited++;
            if (depth > maxDepth) maxDepth = depth;

            try
            {
                var ui = node as UIElement;
                if (ui != null)
                {
                    AutomationPeer peer = null;
                    try { peer = UIElementAutomationPeer.CreatePeerForElement(ui); }
                    catch (Exception) { peer = null; }
                    if (peer != null)
                    {
                        peers++;
                        string name = null;
                        try { name = peer.GetName(); } catch (Exception) { name = null; }

                        string role;
                        int roleId;
                        bool hasRole = RoleOf(peer, out role, out roleId);

                        if (!string.IsNullOrEmpty(name))
                        {
                            if (hasRole) { Register(hwnd, ref id, ui, name, role, roleId, peer, ref registered, sample); }
                            else { roleSkip++; }
                        }
                        else
                        {
                            empty++;
                            // 空名兜底：从可视子树取可见文本（例如列表行的模板 TextBlock）
                            string derived = TextOf(ui, 0);
                            if (!string.IsNullOrEmpty(derived) && hasRole)
                            {
                                emptyNamed++;
                                Register(hwnd, ref id, ui, derived, role, roleId, peer, ref registered, sample);
                            }
                            else if (hasRole && IsRangeValueRole(role) && SupportsRangeValue(peer))
                            {
                                // 【PM-0149 返工】无名字 + 数值语义：只收 **range-value 角色**
                                //   （scroll bar / progress bar / slider / spin button）。
                                //   修前判的是 SupportsValuePattern（含 IValueProvider），把无名字的
                                //   entry 也收进来 ⇒ 凭空多出 name="entry" 的节点，还和真 entry 重名。
                                //   名字留空：AT-SPI 允许无名节点，客户端按 role + Value 接口找；
                                //   不给它编 "scroll bar" 这种会重名的人造名。
                                emptyNamed++;
                                Register(hwnd, ref id, ui, "", role, roleId, peer, ref registered, sample);
                            }
                            else if (emptySample.Length < 600)
                            {
                                emptySample.Append(ui.GetType().Name)
                                    .Append('|').Append(derived ?? "-").Append(';');
                            }
                        }
                    }
                }
            }
            catch (Exception) { }

            int count;
            try { count = VisualTreeHelper.GetChildrenCount(node); } catch (Exception) { count = 0; }
            for (int i = 0; i < count; i++)
            {
                DependencyObject child = null;
                try { child = VisualTreeHelper.GetChild(node, i); } catch (Exception) { }
                if (child != null)
                    Walk(child, hwnd, ref id, ref registered, ref visited, ref peers, ref empty,
                        ref emptyNamed, ref roleSkip, ref maxDepth, depth + 1, sample, emptySample);
            }
        }

        private static void Register(IntPtr hwnd, ref int id, UIElement ui, string name, string role, int roleId,
            AutomationPeer peer, ref int registered, System.Text.StringBuilder sample)
        {
            Rect r = Rect.Empty;
            try { r = peer.GetBoundingRectangle(); } catch (Exception) { }
            // 【PM-0142】has_action 由「peer 模式」或「元素级回退是否可行」共同决定。
            // 修前这里写死 0，于是 shim 侧只能靠「有 bounds 就给动作」，DoAction 只会点坐标。
            int hasAction = (SupportsAction(peer) || HasElementFallback(ui)) ? 1 : 0;
            // 【PM-0267】句柄级稳定 id：同一元素跨拍同号、删除后不复用；不再是每拍 walk 序号。
            bool idNew;
            int myId = IdOf(hwnd, ui, out idNew);
            if (idNew)
                Console.Error.WriteLine("[UIA] REBUILD role=" + role + " name=" + name
                    + " ctl=" + myId + " hwnd=0x" + hwnd.ToString("x"));
            RegisterControl(hwnd, myId, name, role, roleId,
                (int)r.X, (int)r.Y, (int)r.Width, (int)r.Height, hasAction);
            string key = ((long)hwnd.ToInt64()).ToString() + ":" + myId;
            lock (s_peersLock)
            {
                s_peersNext[key] = peer;      // 【PM-0142】语义派发用
                s_elemsNext[key] = ui;        // 【PM-0142 v2】元素级回退用
            }
            // 【PM-0149】Text / Value 真值：注册后立刻补喂（同一拍，不留「声明了但没数」的窗口）。
            //   text 优先取 AutomationPeer 的 ITextProvider 文档全文（编辑框/多行文本的真内容），
            //   拿不到就用注册名（名字就是 AT-SPI 客户端看到的显示文本）；
            //   value 只在 peer 真有 IRangeValueProvider 时才置 has_value。
            //   【返工】把「算出来的值」与「真写进 shim 的值」分开计数：
            //     values= 托管侧认为有值的个数；vw= 写成功个数；tvmiss= 节点没找到的次数。
            //   E 格那次的教训就是这三者混在一个数里，谁也说不清断在哪一环。
            if (!s_tvUnavailable)
            {
                try
                {
                    string text = TextFor(peer, name) ?? "";
                    double vcur = 0, vmin = 0, vmax = 0, vinc = 0;
                    int hasValue = ValueOf(peer, out vcur, out vmin, out vmax, out vinc) ? 1 : 0;
                    int rc = SetTextValue(hwnd, myId, text, hasValue, vcur, vmin, vmax, vinc);
                    if (rc == 1)
                    {
                        if (hasValue == 1) s_valueWritten++;
                    }
                    else
                    {
                        s_tvMiss++;
                        if (s_tvMiss <= 3)
                            Console.Error.WriteLine("[UIA-TEXT] set_text_value 未命中 ctl=" + myId + " name=" + name);
                    }
                    if (text.Length > 0) s_textNodes++;
                    if (hasValue == 1) s_valueNodes++;
                }
                catch (EntryPointNotFoundException)
                {
                    s_tvUnavailable = true;
                    Console.Error.WriteLine("[UIA-TEXT] 老 .so 无 wpf_atspi_set_text_value（回滚态）⇒ Text/Value 不补喂");
                }
                catch (Exception e)
                {
                    if (s_tvFail++ < 3)
                        Console.Error.WriteLine("[UIA-TEXT] set_text_value 失败 #" + s_tvFail + " " + e.GetType().Name);
                }
            }
            // 【PM-0256 / PM-0258 §8.1】注册成功后同一拍即时推状态与 Value（不留「声明了没数」的窗口）
            PushStateAndValue(hwnd, myId, ui, peer);
            registered++;
            if (sample.Length < 700) sample.Append(role).Append(':').Append(name).Append(';');
        }

        // 只在 peer 名字为空时用：收集可视子树里的可见文本（最多 4 层、取第一段非空）
        private static string TextOf(DependencyObject node, int depth)
        {
            if (node == null || depth > 4) return null;
            var tb = node as TextBlock;
            if (tb != null && !string.IsNullOrEmpty(tb.Text)) return tb.Text;
            var acc = node as AccessText;
            // 【PM-0149】AccessText 的 Text 是**带访问键标记的原文**（"文件(_F)"），
            //   屏幕上渲染出来是 "文件(F)"（下划线被消费掉）。AT-SPI 的 name/text 要的是**显示文本**，
            //   否则「GetText 与人眼截图逐字一致」这条在菜单项上先天不成立。
            if (acc != null && !string.IsNullOrEmpty(acc.Text)) return StripAccessKey(acc.Text);
            int n;
            try { n = VisualTreeHelper.GetChildrenCount(node); } catch (Exception) { return null; }
            for (int i = 0; i < n; i++)
            {
                DependencyObject c = null;
                try { c = VisualTreeHelper.GetChild(node, i); } catch (Exception) { }
                string t = TextOf(c, depth + 1);
                if (!string.IsNullOrEmpty(t)) return t;
            }
            return null;
        }

        // "_F" → "F"（访问键下划线被 AccessText 消费，不显示）；"__" → "_"
        private static string StripAccessKey(string s)
        {
            if (string.IsNullOrEmpty(s) || s.IndexOf('_') < 0) return s;
            var sb = new System.Text.StringBuilder(s.Length);
            for (int i = 0; i < s.Length; i++)
            {
                char c = s[i];
                if (c == '_' && i + 1 < s.Length)
                {
                    if (s[i + 1] == '_') { sb.Append('_'); i++; }
                    else { sb.Append(s[i + 1]); i++; }
                    continue;
                }
                if (c == '_') continue;      // 结尾孤下划线：不显示
                sb.Append(c);
            }
            return sb.ToString();
        }

        // ── 【PM-0149】Text / Value 取真值 ────────────────────────────────────────
        // 文本：优先 ITextProvider 的文档全文（编辑框/多行文本的真内容），否则用注册名。
        private static string TextFor(AutomationPeer peer, string registeredName)
        {
            try
            {
                var tp = peer.GetPattern(PatternInterface.Text) as ITextProvider;
                if (tp != null)
                {
                    var range = tp.DocumentRange;
                    if (range != null)
                    {
                        string t = range.GetText(-1);
                        if (!string.IsNullOrEmpty(t)) return t;
                    }
                }
            }
            catch (Exception) { }
            return registeredName ?? "";
        }

        // 数值：RangeValue（滚动条/进度条/滑块）优先，其次 Value（可解析成数的输入框）。
        // 两者都拿不到就**不置 has_value** —— 不编一个 0 冒充「控件值」。
        private static bool ValueOf(AutomationPeer peer, out double cur, out double min, out double max, out double inc)
        {
            cur = min = max = inc = 0;
            try
            {
                var rv = peer.GetPattern(PatternInterface.RangeValue) as IRangeValueProvider;
                if (rv != null)
                {
                    cur = rv.Value; min = rv.Minimum; max = rv.Maximum; inc = rv.SmallChange;
                    return true;
                }
            }
            catch (Exception) { }
            try
            {
                var vp = peer.GetPattern(PatternInterface.Value) as IValueProvider;
                if (vp != null)
                {
                    string s = null;
                    try { s = vp.Value; } catch (Exception) { }
                    double d;
                    if (!string.IsNullOrEmpty(s) && s.Trim().Length > 0
                        && double.TryParse(s.Trim(), System.Globalization.NumberStyles.Float,
                                            System.Globalization.CultureInfo.InvariantCulture, out d))
                    {
                        cur = min = max = d; inc = 0;
                        return true;
                    }
                }
            }
            catch (Exception) { }
            return false;
        }

        private static bool SupportsValuePattern(AutomationPeer peer)
        {
            if (peer == null) return false;
            try { if (peer.GetPattern(PatternInterface.RangeValue) != null) return true; } catch (Exception) { }
            try { if (peer.GetPattern(PatternInterface.Value) != null) return true; } catch (Exception) { }
            return false;
        }

        // 【PM-0149 返工】只有这几类角色允许「无名字也注册」——它们是 AT-SPI 里 Value 的天然宿主，
        //   WPF 侧对应 RangeValue 模式。entry（IValueProvider）不算：无名字的输入框对客户端没用，
        //   而且会和真 entry 重名（上一版就是栽在这）。
        private static bool IsRangeValueRole(string role)
        {
            return role == "scroll bar" || role == "progress bar"
                || role == "slider" || role == "spin button";
        }

        private static bool SupportsRangeValue(AutomationPeer peer)
        {
            if (peer == null) return false;
            try { if (peer.GetPattern(PatternInterface.RangeValue) != null) return true; } catch (Exception) { }
            return false;
        }

        // ── 【PM-0142】语义动作（不注入坐标）────────────────────────────────────
        // 顺序：Invoke（按钮/菜单项）→ SelectionItem.Select（树节点/列表项）→ Expand（可展开节点）。
        // 判据要求「应用侧自证」，所以每次派发都打一行 `[UIA-INVOKE]`（ctl / via / ok / role / name）。
        private static bool SupportsAction(AutomationPeer peer)
        {
            if (peer == null) return false;
            try { if (peer.GetPattern(PatternInterface.Invoke) != null) return true; } catch (Exception) { }
            try { if (peer.GetPattern(PatternInterface.SelectionItem) != null) return true; } catch (Exception) { }
            try { if (peer.GetPattern(PatternInterface.ExpandCollapse) != null) return true; } catch (Exception) { }
            return false;
        }

        private static MethodInfo s_wrap, s_wrapInvoke;
        private static bool s_wrapInit;

        // WPF 的 Invoke 语义在 internal 的 InvokeProviderWrapper 里（K-1111 验证过），只能反射取。
        private static bool TryInvokePeer(AutomationPeer peer)
        {
            if (peer == null) return false;
            if (!s_wrapInit)
            {
                s_wrapInit = true;
                Type t = Type.GetType("MS.Internal.Automation.InvokeProviderWrapper, PresentationCore");
                if (t != null)
                {
                    s_wrap = t.GetMethod("Wrap", BindingFlags.Public | BindingFlags.NonPublic | BindingFlags.Static);
                    s_wrapInvoke = t.GetMethod("Invoke", BindingFlags.Public | BindingFlags.NonPublic | BindingFlags.Instance,
                                               null, Type.EmptyTypes, null);
                }
                if (s_wrap == null || s_wrapInvoke == null)
                    Console.Error.WriteLine("[UIA-INVOKE] InvokeProviderWrapper 反射失败（该 peer 走 select/expand 回退）");
            }
            if (s_wrap == null || s_wrapInvoke == null) return false;
            try
            {
                object pattern = peer.GetPattern(PatternInterface.Invoke);
                if (pattern == null) return false;
                object wrapper = s_wrap.Invoke(null, new object[] { peer, pattern });
                if (wrapper == null) return false;
                s_wrapInvoke.Invoke(wrapper, null);
                return true;
            }
            catch (Exception) { return false; }
        }

        private static bool TrySelectPeer(AutomationPeer peer)
        {
            try
            {
                var p = peer.GetPattern(PatternInterface.SelectionItem) as ISelectionItemProvider;
                if (p == null) return false;
                p.Select();
                return true;
            }
            catch (Exception) { return false; }
        }

        private static bool TryExpandPeer(AutomationPeer peer)
        {
            try
            {
                var p = peer.GetPattern(PatternInterface.ExpandCollapse) as IExpandCollapseProvider;
                if (p == null) return false;
                p.Expand();
                return true;
            }
            catch (Exception) { return false; }
        }

        // shim 在 UI 线程（GetMessageW 消费语义队列时）回调这里。
        private static int InvokeSemantic(ulong hwnd, int ctl)
        {
            string key = ((long)hwnd).ToString() + ":" + ctl;
            AutomationPeer peer = null;
            UIElement elem = null;
            lock (s_peersLock)
            {
                s_peers.TryGetValue(key, out peer);
                s_elems.TryGetValue(key, out elem);
            }
            string role = "-", name = "-";
            try
            {
                if (peer != null)
                {
                    role = peer.GetAutomationControlType().ToString();
                    name = peer.GetName() ?? "";
                }
            }
            catch (Exception) { }
            if (peer == null)
            {
                s_invokeFailed++;
                Console.Error.WriteLine("[UIA-INVOKE] miss key=" + key + " fail=" + s_invokeFailed);
                return 0;
            }
            string via = null;
            if (TryInvokePeer(peer)) via = "invoke";
            else if (TrySelectPeer(peer)) via = "select";
            else if (TryExpandPeer(peer)) via = "expand";
            // 【PM-0142 返工②】peer 三模式全空时走元素级回退（FastTree 行就是这一类）
            if (via == null && TryElementAction(elem, out via)) { /* via 已置 */ }
            if (via != null) s_invoked++; else s_invokeFailed++;
            // peer/elem 类型一并打出来：下一窗据此可判定「是哪一层不支持」，
            // 不再只看到 via=none 就只剩猜（0142 窗 ctl=37 的教训）。
            string pt = "-", et = "-";
            try { if (peer != null) pt = peer.GetType().FullName; } catch (Exception) { }
            try { if (elem != null) et = elem.GetType().FullName; } catch (Exception) { }
            Console.Error.WriteLine("[UIA-INVOKE] ctl=" + ctl + " via=" + (via ?? "none")
                + " ok=" + (via != null ? 1 : 0) + " role=" + role + " name=" + name
                + " peer=" + pt + " elem=" + et
                + " total_ok=" + s_invoked + " fail=" + s_invokeFailed);
            return via != null ? 1 : 0;
        }

        // ── 【PM-0142 返工②】元素级语义回退（不注入坐标，全部走 WPF 自己的状态）──────
        private static bool HasElementFallback(UIElement ui)
        {
            if (ui == null) return false;
            if (ui is ListBoxItem || ui is TreeViewItem) return true;
            if (FindAncestorSelector(ui) != null) return true;
            return DataItemHasExpandable(ui);
        }

        private static Selector FindAncestorSelector(DependencyObject node)
        {
            for (int i = 0; i < 40 && node != null; i++)
            {
                var sel = node as Selector;
                if (sel != null) return sel;
                try { node = VisualTreeHelper.GetParent(node); } catch (Exception) { return null; }
            }
            return null;
        }

        private static object DataItemOf(UIElement ui)
        {
            var cc = ui as ContentControl;
            if (cc != null) return cc.Content;
            var cp = ui as System.Windows.Controls.ContentPresenter;
            if (cp != null) return cp.Content;
            return null;
        }

        private static bool DataItemHasExpandable(UIElement ui)
        {
            object item = DataItemOf(ui);
            if (item == null) return false;
            try
            {
                var p = item.GetType().GetProperty("IsExpanded", BindingFlags.Public | BindingFlags.Instance);
                return p != null && p.CanWrite && p.PropertyType == typeof(bool);
            }
            catch (Exception) { return false; }
        }

        private static bool TryElementAction(UIElement ui, out string via)
        {
            via = null;
            if (ui == null) return false;
            // ① 容器本身就是 SelectorItem ⇒ 直接选中
            try
            {
                var lbi = ui as ListBoxItem;
                if (lbi != null) { lbi.IsSelected = true; via = "elem-listboxitem"; return true; }
                var tvi = ui as TreeViewItem;
                if (tvi != null) { tvi.IsSelected = true; via = "elem-treeviewitem"; return true; }
            }
            catch (Exception) { }
            // ② 祖先里有 Selector（FastTree 的 VirtualizingTreeView : ListBox）⇒ 设 SelectedItem
            try
            {
                Selector sel = FindAncestorSelector(ui);
                if (sel != null)
                {
                    object item = null;
                    try { item = sel.ItemContainerGenerator.ItemFromContainer(ui); } catch (Exception) { }
                    if (item == null || ReferenceEquals(item, DependencyProperty.UnsetValue))
                        item = DataItemOf(ui);
                    if (item != null && !ReferenceEquals(item, DependencyProperty.UnsetValue))
                    {
                        sel.SelectedItem = item;
                        via = "elem-selector";
                        return true;
                    }
                }
            }
            catch (Exception) { }
            // ③ 数据项有可写的 IsExpanded（Atlassian.FastTree.TreeNode.IsExpanded）⇒ 展开
            try
            {
                object item = DataItemOf(ui);
                if (item != null)
                {
                    var p = item.GetType().GetProperty("IsExpanded", BindingFlags.Public | BindingFlags.Instance);
                    if (p != null && p.CanWrite && p.PropertyType == typeof(bool))
                    {
                        p.SetValue(item, true, null);
                        via = "elem-expand-dataproperty";
                        return true;
                    }
                }
            }
            catch (Exception) { }
            return false;
        }

        private static bool RoleOf(AutomationPeer peer, out string role, out int roleId)
        {
            role = null;
            roleId = 0;
            AutomationControlType t;
            try { t = peer.GetAutomationControlType(); } catch (Exception) { return false; }
            switch (t)
            {
                case AutomationControlType.Button: role = "push button"; roleId = 43; return true;
                case AutomationControlType.TabItem: role = "page tab"; roleId = 37; return true;
                case AutomationControlType.Tab: role = "page tab list"; roleId = 38; return true;
                case AutomationControlType.DataItem: role = "table cell"; roleId = 56; return true;
                case AutomationControlType.ListItem: role = "list item"; roleId = 32; return true;
                case AutomationControlType.Text: role = "text"; roleId = 61; return true;
                case AutomationControlType.Window: role = "frame"; roleId = 23; return true;
                case AutomationControlType.MenuItem: role = "menu item"; roleId = 35; return true;
                case AutomationControlType.CheckBox: role = "check box"; roleId = 7; return true;
                case AutomationControlType.Edit: role = "entry"; roleId = 79; return true;
                case AutomationControlType.ToolBar: role = "tool bar"; roleId = 53; return true;
                case AutomationControlType.Tree: role = "tree"; roleId = 65; return true;
                case AutomationControlType.TreeItem: role = "tree item"; roleId = 91; return true;
                case AutomationControlType.ComboBox: role = "combo box"; roleId = 11; return true;
                case AutomationControlType.List: role = "list"; roleId = 31; return true;
                // 【PM-0149】数值类控件：AT-SPI 里 Value 接口的典型宿主。
                //   角色号按 at-spi2-core 2.44 的 Atspi.Role 实测取（48/42/51/52），不猜。
                case AutomationControlType.ScrollBar: role = "scroll bar"; roleId = 48; return true;
                case AutomationControlType.ProgressBar: role = "progress bar"; roleId = 42; return true;
                case AutomationControlType.Slider: role = "slider"; roleId = 51; return true;
                case AutomationControlType.Spinner: role = "spin button"; roleId = 52; return true;
                default: return false;
            }
        }
    }
}
