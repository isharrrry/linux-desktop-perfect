// MOD-81 的 AutomationPeerAdapter + MOD-86 的 TreeSnapshotter（托管侧实现）
//
// 把活的 WPF 结构树按 IF-071 形状导出：
//   { app:{name}, window:{title,id}, env:{runner,dpi,theme}, seq, nodes:[{path,role,name,states,actions,bounds,value,relations,child_count}] }
//
// 口径（与 50-verify/a11y/snapshot.mjs 的 diff 一致）：
//   · path：按树序编号；**没有 AutomationPeer 的元素不占 path 段**（Panel/Decorator 直接下沉到子元素），
//     这样路径与《界面设计说明》元素属性表对齐（StackPanel 不出现）；
//   · role：UIA `AutomationControlType` 经 TBL-012 映射到 AT-SPI 角色名；
//   · name：`AutomationPeer.GetName()`（空名**不补默认值**，按缺陷处理，IF-051）；
//   · states：enabled/sensitive/visible/editable/focusable/focused/showing/active/!iconified；
//   · actions：click（按钮）、set-text/focus（文本）、focus（窗口）；
//   · bounds：屏幕绝对像素（DIP × DPI/96）。
//
// 诚实边界：这是 UIA 侧的树，不是 AT-SPI 总线上的对象。AT-SPI 投影（D-Bus 服务）在 MOD-81 的第二半，
// 尚未实现；读数 env 里写 runner=uia-startup-hook，不得当 AT-SPI 真桥读数使用。
//
// 【c3 轮施工留痕 / 2026-12-01】本文件在工作区未提交状态下曾被一次脚本替换误删约 570 行
//   （IndexCounter→ThemeInfo 之间的实现），随后按**本会话开始时的文件内容**原样重建，并重新打上
//   当轮的 5 处改动（Ribbon 逻辑投影、RoleOf 补 RibbonTab/RibbonGroup、RibbonTab 的 selected/click、
//   IsContainer 收窄、WfBounds 真几何）。等价性验证：SCR-01/02/03/04/05/06 逐屏 `extra_nodes=0`、
//   `structural_diff=0`，ACC-021 PASS，`gates.sh` ALL GATES PASS。
//   **几何（bounds）不在上述等价性证据里**：`50-verify/a11y/expect/*.json` 的 bounds 全为 null，
//   `snapshot.mjs` 见期望 null 即跳过 ⇒ `bounds_diff=0` 恒真，不能当「几何已验收」。
//   bounds 的状态是「**已实现、未纳入判据**」；要立判据必须另加非 null 期望（窗口位置敏感，另案）。
//   **无法证明**与误删前那份未提交内容逐字节相同（差异只可能落在判据未断言的多余 states/actions 上）；
//   若要彻底消除风险，以提交前的工作区副本为准做一次 re-diff。

using System;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using System.Text;
using System.Threading;
using System.Windows;
using System.Windows.Automation.Peers;
using System.Reflection;
using System.Runtime.InteropServices;
using System.Windows.Input;
using System.Windows.Controls;
using System.Windows.Controls.Primitives;
using System.Windows.Media;
using System.Windows.Threading;

namespace Ldp.A11y
{
    internal static class TreeDumper
    {
        internal static void Run(string outPath, string scr)
        {
            var t = new Thread(() => Loop(outPath, scr)) { IsBackground = true, Name = "ldp-a11y-dump" };
            t.Start();
        }

        private static readonly string DebugPath = Environment.GetEnvironmentVariable("LDP_A11Y_DEBUG") ?? "";

        // 【X3】迟到写保护：Loop 在写超时 error 之前把 `s_abandoned` 置位；此后任何迟到的
        //   UI 回调只记日志、不写文件——否则它会在 error 落盘之后把文件覆盖成一份「成功」树。
        //   置位与写盘共用同一把锁，保证「error 最后写」的先后顺序。
        private static volatile bool s_abandoned;
        private static readonly object s_writeLock = new object();

        // UI 线程派发的等待上限（与 `StartRepeat` 的 1.5 s 同口径）：超时就跳过这一轮，
        //   绝不无超时地 `Dispatcher.Invoke` / `WaitOne`。
        private const int UiDispatchBudgetMs = 1500;

        // 【L14 原子写：2026-12-01】判据侧用 `existsSync(treePath)` 判「树写完了」，而
        //   `File.WriteAllText` 不是原子的：写到一半被 `existsSync` 看到就成了半截 JSON，
        //   上层 JSON.parse 抛错 ⇒ 一条读数都不落（L13 的假绿入口）。
        //   改成「同目录临时文件 + rename」：rename 在同文件系统上是原子的，exists ⇒ 内容完整。
        private static bool WriteAtomic(string outPath, string text) => WriteAtomic(outPath, text, false);

        private static bool WriteAtomic(string outPath, string text, bool force)
        {
            string tmp = outPath + ".tmp-" + Environment.ProcessId.ToString(CultureInfo.InvariantCulture);
            lock (s_writeLock)
            {
                if (s_abandoned && !force)
                {
                    Debug("abandoned：跳过迟到写盘 " + outPath);
                    return false;
                }
                File.WriteAllText(tmp, text, new UTF8Encoding(false));
                try
                {
                    File.Move(tmp, outPath, true);
                }
                catch
                {
                    try { File.Delete(outPath); } catch { }
                    File.Move(tmp, outPath);
                }
                return true;
            }
        }

        private static void Debug(string msg)
        {
            if (string.IsNullOrEmpty(DebugPath)) return;
            try { File.AppendAllText(DebugPath, DateTime.Now.ToString("HH:mm:ss.fff") + " " + msg + "\n"); } catch { }
        }

        private static void Loop(string outPath, string scr)
        {
            Debug("loop start out=" + outPath + " scr=" + scr);
            // 预算 30 s（不是 60 s）：判据侧（snapshot --uia）最多等 40 s 就判「没拿到树」，
            //   钩子必须**先落盘**——成功写树，失败写明确的 error 原因。
            //   修前只等 WPF `Application.Current.MainWindow`，WinForms 样本（SCR-07）永远等不到，
            //   40 s 被 kill / 60 s 写超时两种文案随 kill 时点摆动（读数一会儿「40 s」一会儿「60 s」）。
            //   30 s 对 WPF（Xvfb 上从 Main 到 IsVisible 实测 5~9 s）与 WinForms 窗体创建都够。
            const int BudgetMs = 30000;
            var sw = System.Diagnostics.Stopwatch.StartNew();
            int i = 0;
            for (; sw.ElapsedMilliseconds < BudgetMs; i++)
            {
                try
                {
                    if (TryDumpWpf(outPath, scr)) return;
                }
                catch (Exception e)
                {
                    if (i % 20 == 0) Debug("tick " + i + " wpf exception " + e.GetType().Name + ": " + e.Message);
                }
                try
                {
                    if (TryDumpWinForms(outPath, scr)) return;
                }
                catch (Exception e)
                {
                    if (i % 20 == 0) Debug("tick " + i + " winforms exception " + e.GetType().Name + ": " + e.Message);
                }
                if (i % 20 == 0) Debug("tick " + i + " 尚无窗口（wpf=" + (Application.Current != null) + " winforms=" + (WinFormsAssembly() != null) + "）");
                Thread.Sleep(100);
            }
            try
            {
                // 先置位（同一把锁内）再写 error：迟到的 UI 回调会被 WriteAtomic 拦下，
                //   不会把 error 覆盖成树。
                lock (s_writeLock)
                {
                    s_abandoned = true;
                    WriteAtomic(outPath, "{\"error\": " + J("timeout: " + (BudgetMs / 1000)
                        + " s 内 WPF MainWindow 与 WinForms Application.OpenForms 都不可用 "
                        + "（UI 线程 " + UiDispatchBudgetMs + " ms 未回则跳过该轮）") + "}", true);
                }
            }
            catch
            {
            }
        }

        // WPF 分支：`Window.IsVisible` / `VisualTreeHelper` 是**线程亲和**的，必须在 UI 线程上读
        //   （后台线程直接读会抛 InvalidOperationException，实测）。
        // 【X3】原来是无超时的阻塞 `Dispatcher.Invoke`：UI 线程一卡，观测线程就永久等下去，
        //   连 Loop 的 30 s 超时 error 都写不出来（错误读数永远不落盘）。
        //   改成 `InvokeAsync` + 1.5 s 有界等待（与 StartRepeat 同口径）：超时就跳过这一轮，
        //   下一拍再试；到预算仍拿不到就由 Loop 落 error（先置 s_abandoned，迟到回调不写文件）。
        // 只允许一个未完成的 UI 派发：否则 UI 线程卡住时每 100 ms 都往队列里塞一个动作，
        //   解卡后它们会连着跑一串快照（没有超时阻塞，但会制造无谓的写盘突发）。
        private static int s_wpfOpPending;

        private static bool TryDumpWpf(string outPath, string scr)
        {
            Application app = Application.Current;
            if (app == null) return false;
            if (System.Threading.Interlocked.CompareExchange(ref s_wpfOpPending, 1, 0) != 0)
                return false;   // 上一拍派发的 UI 动作还没回（或被卡住）
            bool dumped = false;
            Dispatcher d = app.Dispatcher;
            DispatcherOperation op;
            try
            {
                op = d.InvokeAsync(new Action(() =>
                {
                    try
                    {
                        if (s_abandoned) { Debug("abandoned：跳过迟到的 WPF 快照"); return; }
                        Window win = app.MainWindow;
                        if (win == null || !win.IsVisible) return;
                        InstallInputTrace(win);   // 必须在 UI 线程上注册事件处理器（跨线程会 InvalidOperationException）
                        Debug("dumping(wpf)");
                        // 快照前把窗口激活：Xvfb 无窗口管理器时焦点不由 WM 给，
                        // 不激活就读不到 active（AT-SPI 语义里 frame 应有 active）
                        try { win.Activate(); } catch { }
                        if (s_abandoned) { Debug("abandoned：放弃写入迟到的 WPF 快照"); return; }
                        Dump(win, outPath, scr, app);
                        Debug("dumped(wpf)");
                        // 事件回放判据要在输入后重新读数：LDP_A11Y_REPEAT=1 时每 400 ms 重写同一文件
                        if (Environment.GetEnvironmentVariable("LDP_A11Y_REPEAT") == "1")
                        {
                            StartRepeat(win, outPath, scr, app);
                        }
                        dumped = true;
                    }
                    finally
                    {
                        System.Threading.Interlocked.Exchange(ref s_wpfOpPending, 0);
                    }
                }), DispatcherPriority.Background);
            }
            catch (Exception e)
            {
                System.Threading.Interlocked.Exchange(ref s_wpfOpPending, 0);
                Debug("wpf InvokeAsync 失败 " + e.GetType().Name + ": " + e.Message);
                return false;
            }
            try
            {
                if (!op.Task.Wait(UiDispatchBudgetMs))
                {
                    Debug("wpf UI 线程 " + UiDispatchBudgetMs + " ms 未回，跳过这一轮");
                    return false;
                }
            }
            catch (Exception e)
            {
                Debug("wpf UI 回调异常 " + (e.InnerException == null ? e.GetType().Name + ": " + e.Message
                    : e.InnerException.GetType().Name + ": " + e.InnerException.Message));
                return false;
            }
            return dumped;
        }

        private static bool g_repeatStarted;
        private static bool g_inputTraceInstalled;

        // 输入链追踪（仅 LDP_A11Y_DEBUG 设置时）：把 WPF 侧真正看到的鼠标/键盘输入记进 debug 文件。
        // 用途：判据「点击后控件不聚焦」要能区分「WPF 根本没收到鼠标事件」与「收到了但命中测试/焦点没落对」。
        private static void InstallInputTrace(Window win)
        {
            if (g_inputTraceInstalled || string.IsNullOrEmpty(DebugPath)) return;
            g_inputTraceInstalled = true;
            try
            {
                // 路由事件层追踪：比 InputManager.PreProcessInput 更靠后、更接近控件实际收到的事件，
                // 用来判定「事件到窗口了但命中的是别的元素」还是「根本没到控件」。
                win.PreviewMouseDown += (s, e) => Debug("Routed MouseDown pos=" + e.GetPosition(win) + " src=" + (e.OriginalSource == null ? "null" : e.OriginalSource.GetType().Name) + " btn=" + e.ChangedButton + " state=" + e.ButtonState + " left=" + Mouse.LeftButton + " active=" + win.IsActive + " stylus=" + (e.StylusDevice == null ? "null" : e.StylusDevice.Name) + " devActive=" + MouseDeviceActive() + " ksLB=" + ((ushort)NativeGetKeyState(0x01)).ToString("x4") + " handled=" + e.Handled);
                win.PreviewMouseUp += (s, e) => Debug("Routed MouseUp pos=" + e.GetPosition(win) + " src=" + (e.OriginalSource == null ? "null" : e.OriginalSource.GetType().Name));
                win.PreviewMouseMove += (s, e) => Debug("Routed MouseMove pos=" + e.GetPosition(win));
            }
            catch { }
            try
            {
                InputManager.Current.PreProcessInput += (s, e) =>
                {
                    try
                    {
                        InputEventArgs input = e.StagingItem == null ? null : e.StagingItem.Input;
                        if (input is MouseButtonEventArgs mb)
                        {
                            Debug("INPUT " + mb.RoutedEvent.Name + " button=" + mb.ChangedButton + " pos=" + mb.GetPosition(null));
                        }
                        else if (input is MouseEventArgs mv)
                        {
                            Debug("INPUT " + mv.RoutedEvent.Name + " pos=" + mv.GetPosition(null));
                        }
                        else if (input is KeyboardFocusChangedEventArgs kf)
                        {
                            Debug("INPUT Focus " + kf.RoutedEvent.Name + " new=" + (kf.NewFocus == null ? "null" : kf.NewFocus.GetType().Name));
                        }
                    }
                    catch { }
                };
            }
            catch { }
        }

        // 重复导出：后台线程每 400 ms 在 UI 线程上重写同一个 JSON（seq 递增）。
        // 用途 = 事件回放判据（ACC-010）：输入前取一次、输入后再取一次，比 value 字段。
        private static void StartRepeat(Window win, string outPath, string scr, Application app)
        {
            if (g_repeatStarted) { Console.Error.WriteLine("[A11Y-REPEAT] StartRepeat 重复调用，已跳过"); Console.Error.Flush(); return; }
            g_repeatStarted = true;
            Console.Error.WriteLine("[A11Y-REPEAT] StartRepeat 开始（400ms 周期）pid=" + Environment.ProcessId); Console.Error.Flush();
            // 【K-011-解8】一刀切开两种可能：
            //   · 心跳（DispatcherTimer，Normal 优先级，1s）在卡住期间**也停了** ⇒ UI 线程真的不再转
            //     （渲染/死锁），那就不是调度公平性问题；
            //   · 心跳还在、只有我们的 `InvokeAsync(Background)` 不回 ⇒ 排队策略问题。
            try
            {
                var hb = new DispatcherTimer(DispatcherPriority.Normal)
                {
                    Interval = TimeSpan.FromSeconds(1)
                };
                hb.Tick += (s2, e2) =>
                {
                    Console.Error.WriteLine("[A11Y-HB] tick " + DateTime.UtcNow.ToString("HH:mm:ss.fff"));
                    Console.Error.Flush();
                };
                hb.Start();
                Console.Error.WriteLine("[A11Y-HB] 心跳已启动（1s）"); Console.Error.Flush();
            }
            catch (Exception ex)
            {
                Console.Error.WriteLine("[A11Y-HB] 启动失败：" + ex.GetType().Name); Console.Error.Flush();
            }
            Dispatcher d = app.Dispatcher;
            var t = new Thread(() =>
            {
                while (true)
                {
                    Thread.Sleep(400);
                    try
                    {
                        // 【K-011-解3】原来用 DispatcherPriority.Background —— 最低优先级。
                        //   实测 FAIL 那次 8 次重试（17.6 s）里树文件 mtime **一次没涨**，
                        //   而点击本身是有效的（同一坐标手工一次命中）。
                        //   最合理的解释：UI 线程持续有输入/渲染事件时，Background 的 dump
                        //   永远排不上队 ⇒ 判据一直读到同一份旧树 ⇒ 误判成"状态没变"。
                        //   【2026-10-31 负面结果，别重复踩】改成 Send 试过一轮：失败率反而从 2/5
                        //   升到 3/6，且失败那次 tree_mtime **仍然一次没涨** ⇒ **不是优先级问题**，已回滚。
                        // 【K-011-解5】实测：阻塞式 `d.Invoke` 在约 60% 的运行里**永不返回**
                        //   （`dumped=0`、`skip=0`，连 IsVisible 判断都没跑到），
                        //   导致判据侧一直读到同一份旧树、误判成"状态没变"。
                        //   换成 `InvokeAsync` + 有界等待：卡住就**跳过这一轮**继续下一轮，
                        //   而不是让观测线程永久死掉。
                        var op = d.InvokeAsync(new Action(() =>
                        {
                            if (win.IsVisible) { Dump(win, outPath, scr, app); Console.Error.WriteLine("[A11Y-REPEAT] dumped"); }
                            else { Console.Error.WriteLine("[A11Y-REPEAT] skip: not visible"); }
                            Console.Error.Flush();
                        }), DispatcherPriority.Background);
                        if (!op.Task.Wait(1500))
                        {
                            Console.Error.WriteLine("[A11Y-REPEAT] Invoke 超时（1.5s），跳过这一轮");
                            Console.Error.Flush();
                        }
                    }
                    catch (Exception ex)
                    {
                        // 【K-011 诊断】原来这里静默 return：只要第一次 d.Invoke 抛异常，
                        //   重复导出线程就**永久退出**，而判据侧只会看到"树一直不更新"、
                        //   进而把"state 没变"误读成"点击没生效"。
                        try { Console.Error.WriteLine("[A11Y-REPEAT] 停止：" + ex.GetType().Name + " " + ex.Message); Console.Error.Flush(); } catch { }
                        return; // 应用在退出：停止重复
                    }
                }
            })
            { IsBackground = true, Name = "ldp-a11y-repeat" };
            t.Start();
        }

        private static int g_seq;

        private static void Dump(Window win, string outPath, string scr, Application app)
        {
            // 【K-011-解6】前面已确认：失败那次的 `d.InvokeAsync` 连等待超时都没返回，
            //   说明 UI 线程当时不可用。这里给 Dump 本体打点，看它是不是那个卡住 UI 的元凶。
            var __sw = System.Diagnostics.Stopwatch.StartNew();
            Console.Error.WriteLine("[A11Y-DUMP] 开始 " + DateTime.UtcNow.ToString("HH:mm:ss.fff"));
            Console.Error.Flush();
            try
            {
            var nodes = new List<Node>();
            // 根节点 = 窗口本身（path "0"，AT-SPI 的 frame）；其子节点从 "0/0" 起
            var winPeer = UIElementAutomationPeer.CreatePeerForElement(win) ?? new WindowAutomationPeer(win);
            var root = BuildNode(win, winPeer, "0", win);
            nodes.Add(root);
            Walk(win, "0", nodes, new IndexCounter());

            string env = "{\"runner\": \"uia-startup-hook\", \"dpi\": " + DpiOf(win).ToString(CultureInfo.InvariantCulture)
              + ", \"theme\": " + J(ThemeInfo(app))
              + ", \"wm\": " + (win.IsActive ? "true" : "false")
              + ", \"note\": \"UIA 树（AutomationPeer），非 AT-SPI 总线\"}";
            WriteAtomic(outPath, TreeJson(win.Title, win.Title, scr, env, nodes));
            GC.KeepAlive(app);
            }
            catch (Exception ex)
            {
                Console.Error.WriteLine("[A11Y-DUMP] 异常：" + ex.GetType().Name + " " + ex.Message);
                Console.Error.Flush();
                throw;
            }
            finally
            {
                Console.Error.WriteLine("[A11Y-DUMP] 结束 耗时=" + __sw.ElapsedMilliseconds + "ms");
                Console.Error.Flush();
            }
        }

        // IF-071 形状的树 JSON（WPF 分支与 WinForms 分支共用同一套 child_count 口径：
        //   按 path 段前缀统计，与 50-verify/a11y/snapshot.mjs 的 childCounts 一致）。
        private static string TreeJson(string appName, string windowTitle, string scr, string envJson, List<Node> nodes)
        {
            var sb = new StringBuilder();
            sb.Append("{\n");
            sb.Append("  \"app\": {\"name\": ").Append(J(appName)).Append("},\n");
            sb.Append("  \"window\": {\"title\": ").Append(J(windowTitle)).Append(", \"scr\": ").Append(J(scr)).Append("},\n");
            sb.Append("  \"env\": ").Append(envJson).Append(",\n");
            sb.Append("  \"seq\": ").Append(++g_seq).Append(",\n");
            var counts = new Dictionary<string, int>(StringComparer.Ordinal);
            foreach (Node n in nodes) counts[n.Path] = 0;
            foreach (Node n in nodes)
            {
                int slash = n.Path.LastIndexOf('/');
                if (slash <= 0) continue;
                string parent = n.Path.Substring(0, slash);
                if (counts.ContainsKey(parent)) counts[parent] = counts[parent] + 1;
            }
            foreach (Node n in nodes) n.ChildCount = counts[n.Path];
            sb.Append("  \"nodes\": [");
            for (int i = 0; i < nodes.Count; i++)
            {
                sb.Append(i == 0 ? "\n" : ",\n");
                sb.Append(nodes[i].ToJson());
            }
            sb.Append("\n  ]\n}\n");
            return sb.ToString();
        }

        // ---------------------------------------------------------------- WinForms 分支（ACC-027 / SCR-07）
        //
        // 问题：SCR-07 的样本是 WinForms，进程里永远没有 WPF `Application.Current.MainWindow`，
        //   修前钩子只能等到超时（读数文案在「40 s」与「60 s 超时」之间摆动）。
        // 做法：**反射**读 `System.Windows.Forms.Application.OpenForms` 与控件树——
        //   LdpA11y.csproj 不引用 WinForms（否则每个 WPF 进程都会被拖着加载它）；
        //   只在「进程里**已经**加载了 System.Windows.Forms」时才走这条分支（只枚举 Assembly，不主动 Load）。
        // 真实性：节点全部来自控件树与可访问属性（AccessibleName/AccessibleRole/Text/Enabled/Visible/Bounds），
        //   不写死任何节点；导出失败就返回 false（外层重试），最终由 Loop 写 {"error":…} 让判据落 FAIL。
        // 线程：Control 的属性有线程亲和 ⇒ 在窗口线程上跑（BeginInvoke + 8 s 有界等待，卡住就下一轮）。

        private static Assembly WinFormsAssembly()
        {
            foreach (Assembly a in AppDomain.CurrentDomain.GetAssemblies())
            {
                try
                {
                    if (string.Equals(a.GetName().Name, "System.Windows.Forms", StringComparison.Ordinal)) return a;
                }
                catch
                {
                }
            }
            return null;
        }

        private static bool TryDumpWinForms(string outPath, string scr)
        {
            Assembly forms = WinFormsAssembly();
            if (forms == null) return false;
            Type appType = forms.GetType("System.Windows.Forms.Application", false);
            PropertyInfo formsProp = appType == null ? null : appType.GetProperty("OpenForms", BindingFlags.Public | BindingFlags.Static);
            if (formsProp == null) return false;
            object openForms;
            try { openForms = formsProp.GetValue(null, null); }
            catch { return false; }
            object form = null;
            if (openForms is System.Collections.IEnumerable openList)
            {
                foreach (object f in openList) { if (f != null) { form = f; break; } }
            }
            if (form == null) return false;

            string json = null;
            Exception failure = null;
            var gate = new ManualResetEvent(false);
            Action act = () =>
            {
                try
                {
                    // 【X3】迟到的回调（Loop 已落 error）只记日志，不再读控件树/写文件。
                    if (s_abandoned) { Debug("abandoned：跳过迟到的 WinForms 快照"); return; }
                    // 同 WPF 分支：先激活再读，Xvfb 无窗口管理器时焦点/激活不由 WM 授予
                    MethodInfo activate = form.GetType().GetMethod("Activate", Type.EmptyTypes);
                    if (activate != null) { try { activate.Invoke(form, null); } catch { } }
                    json = BuildWinFormsJson(forms, form, scr);
                }
                catch (Exception e)
                {
                    failure = e;
                }
                finally
                {
                    try { gate.Set(); } catch { }
                }
            };
            MethodInfo begin = null;
            foreach (MethodInfo m in form.GetType().GetMethods(BindingFlags.Public | BindingFlags.Instance))
            {
                ParameterInfo[] ps = m.GetParameters();
                if (m.Name == "BeginInvoke" && ps.Length == 1 && ps[0].ParameterType == typeof(Delegate)) { begin = m; break; }
            }
            if (begin == null) return false;
            try
            {
                begin.Invoke(form, new object[] { act });
            }
            catch (Exception e)
            {
                Debug("winforms BeginInvoke 失败 " + e.GetType().Name + ": " + e.Message);
                return false;
            }
            if (!gate.WaitOne(UiDispatchBudgetMs))
            {
                Debug("winforms 窗口线程 " + UiDispatchBudgetMs + " ms 未回，跳过这一轮");
                return false;
            }
            if (s_abandoned)
            {
                Debug("abandoned：丢弃迟到的 WinForms 快照");
                return false;
            }
            if (json == null)
            {
                Debug("winforms 导出失败 " + (failure == null ? "?" : failure.GetType().Name + ": " + failure.Message));
                return false;
            }
            if (!WriteAtomic(outPath, json))
            {
                Debug("abandoned：WinForms 快照未落盘");
                return false;
            }
            Debug("dumped(winforms)");
            return true;
        }

        private static string BuildWinFormsJson(Assembly forms, object form, string scr)
        {
            Type toolStripType = forms.GetType("System.Windows.Forms.ToolStrip", false);
            Type toolStripItemType = forms.GetType("System.Windows.Forms.ToolStripItem", false);
            Type formType = forms.GetType("System.Windows.Forms.Form", false);
            object activeForm = null;
            if (formType != null)
            {
                PropertyInfo pa = formType.GetProperty("ActiveForm", BindingFlags.Public | BindingFlags.Static);
                try { activeForm = pa == null ? null : pa.GetValue(null, null); }
                catch { }
            }
            string title = WfStr(form, "Text") ?? "";
            var nodes = new List<Node>();
            nodes.Add(WfNode(form, "0", true, activeForm, toolStripType, toolStripItemType));
            WfWalk(form, "0", nodes, activeForm, toolStripType, toolStripItemType);
            string env = "{\"runner\": \"uia-startup-hook\", \"dpi\": 96, \"theme\": \"(none)\""
                + ", \"wm\": " + (ReferenceEquals(form, activeForm) ? "true" : "false")
                + ", \"note\": \"WinForms 控件树（反射：Application.OpenForms + Control 可访问属性），非 AT-SPI 总线\"}";
            return TreeJson(title, title, scr, env, nodes);
        }

        // path 编号与 WPF 分支同一套规则：**每个可访问对象占一段**（WinForms 的每个 Control 都有
        //   MSAA 可访问对象；ToolStripItem 不是 Control 但同样是可访问对象，走 Items/DropDownItems）。
        private static void WfWalk(object container, string path, List<Node> nodes, object activeForm, Type toolStripType, Type toolStripItemType)
        {
            int idx = 0;
            // ① 子控件（Controls）
            foreach (object child in WfCollection(container, "Controls"))
            {
                string cp = path + "/" + idx.ToString(CultureInfo.InvariantCulture);
                idx++;
                nodes.Add(WfNode(child, cp, false, activeForm, toolStripType, toolStripItemType));
                WfWalk(child, cp, nodes, activeForm, toolStripType, toolStripItemType);
            }
            // ② ToolStrip 的项（MenuStrip/StatusStrip/ToolStrip）：ToolStripItem 不是 Control
            if (toolStripType != null && toolStripType.IsAssignableFrom(container.GetType()))
            {
                foreach (object item in WfCollection(container, "Items"))
                {
                    string ip = path + "/" + idx.ToString(CultureInfo.InvariantCulture);
                    idx++;
                    nodes.Add(WfNode(item, ip, false, activeForm, toolStripType, toolStripItemType));
                    WfWalk(item, ip, nodes, activeForm, toolStripType, toolStripItemType);
                }
            }
            // ③ ToolStripItem 的下拉项（子菜单）
            if (toolStripItemType != null && toolStripItemType.IsAssignableFrom(container.GetType()))
            {
                foreach (object item in WfCollection(container, "DropDownItems"))
                {
                    string ip = path + "/" + idx.ToString(CultureInfo.InvariantCulture);
                    idx++;
                    nodes.Add(WfNode(item, ip, false, activeForm, toolStripType, toolStripItemType));
                    WfWalk(item, ip, nodes, activeForm, toolStripType, toolStripItemType);
                }
            }
        }

        private static System.Collections.IEnumerable WfCollection(object o, string prop)
        {
            try
            {
                PropertyInfo pi = o.GetType().GetProperty(prop);
                if (pi == null) return Array.Empty<object>();
                return pi.GetValue(o, null) as System.Collections.IEnumerable ?? (System.Collections.IEnumerable)Array.Empty<object>();
            }
            catch
            {
                return (System.Collections.IEnumerable)Array.Empty<object>();
            }
        }

        private static Node WfNode(object o, string path, bool isRoot, object activeForm, Type toolStripType, Type toolStripItemType)
        {
            var n = new Node { Path = path };
            n.Role = WfRole(o, isRoot, toolStripType, toolStripItemType);
            string name = WfStr(o, "AccessibleName");
            if (string.IsNullOrEmpty(name)) name = WfStr(o, "Text");
            n.Name = name ?? string.Empty;

            var states = new List<string>();
            var actions = new List<string>();
            bool enabled = WfBool(o, "Enabled", true);
            bool visible = WfBool(o, "Visible", true);
            if (isRoot)
            {
                if (visible) states.Add("showing");
                if (ReferenceEquals(o, activeForm)) states.Add("active");
                states.Add(WfInt(o, "WindowState", 0) == 1 ? "iconified" : "!iconified");
                actions.Add("focus");
            }
            else
            {
                switch (n.Role)
                {
                    case "push button":
                    case "check box":
                    case "radio button":
                    case "menu item":
                        if (enabled) { states.Add("enabled"); states.Add("sensitive"); } else { states.Add("!enabled"); states.Add("!sensitive"); }
                        if (visible) states.Add("visible");
                        if (n.Role == "check box" || n.Role == "radio button") states.Add("checkable");
                        if (enabled) actions.Add("click");
                        break;
                    case "entry":
                        if (enabled) { states.Add("enabled"); states.Add("sensitive"); } else { states.Add("!enabled"); states.Add("!sensitive"); }
                        if (visible) states.Add("visible");
                        if (!WfBool(o, "ReadOnly", false)) states.Add("editable");
                        actions.Add("set-text");
                        actions.Add("focus");
                        break;
                    case "list":
                        if (enabled) { states.Add("enabled"); states.Add("sensitive"); } else { states.Add("!enabled"); states.Add("!sensitive"); }
                        if (visible) states.Add("visible");
                        actions.Add("select");
                        break;
                    case "combo box":
                        if (enabled) { states.Add("enabled"); states.Add("sensitive"); } else { states.Add("!enabled"); states.Add("!sensitive"); }
                        if (visible) states.Add("visible");
                        states.Add("expandable");
                        actions.Add("expand");
                        actions.Add("select");
                        break;
                    default:
                        if (visible) states.Add("visible");
                        if (!enabled) states.Add("!enabled");
                        break;
                }
            }
            states.Sort((a, b) => string.CompareOrdinal(a, b));
            n.States = states;
            n.Actions = actions;
            n.Value = n.Role == "entry" ? WfStr(o, "Text") : null;
            n.Relations = new List<string>();
            n.Bounds = WfBounds(o);
            return n;
        }

        // 角色映射：**只有一处定义**（`40-build/appliers/winforms-a11y/WinFormsRoleMap.cs`，
        //   `LdpA11y.csproj` 以 `<Compile Include ... Link=...>` 共用同一份源码）。
        //   原来这里与 `Bridge.cs` 各有一张表，实测已分叉（Text/LinkLabel/未知 ToolStripItem/
        //   TabPage/ListView）；现在两条 AT-SPI/IF-071 通路调用同一个函数，逐条相等。
        private static string WfRole(object o, bool isRoot, Type toolStripType, Type toolStripItemType)
        {
            int action = 0;
            return Ldp.WinFormsA11y.WinFormsRoleMap.RoleFor(o, isRoot, toolStripType, toolStripItemType, ref action);
        }

        private static string WfStr(object o, string prop)
        {
            try
            {
                PropertyInfo pi = o.GetType().GetProperty(prop);
                if (pi == null) return null;
                object v = pi.GetValue(o, null);
                return v == null ? null : v.ToString();
            }
            catch
            {
                return null;
            }
        }

        private static string WfEnumName(object o, string prop)
        {
            try
            {
                PropertyInfo pi = o.GetType().GetProperty(prop);
                if (pi == null || !pi.PropertyType.IsEnum) return null;
                object v = pi.GetValue(o, null);
                return v == null ? null : v.ToString();
            }
            catch
            {
                return null;
            }
        }

        private static bool WfBool(object o, string prop, bool def)
        {
            try
            {
                PropertyInfo pi = o.GetType().GetProperty(prop);
                if (pi == null || pi.PropertyType != typeof(bool)) return def;
                return (bool)pi.GetValue(o, null);
            }
            catch
            {
                return def;
            }
        }

        private static int WfInt(object o, string prop, int def)
        {
            try
            {
                PropertyInfo pi = o.GetType().GetProperty(prop);
                if (pi == null) return def;
                object v = pi.GetValue(o, null);
                return v == null ? def : Convert.ToInt32(v, CultureInfo.InvariantCulture);
            }
            catch
            {
                return def;
            }
        }

        // bounds：**实测的屏幕绝对矩形**（`[left, top, width, height]`），与 WPF 分支同一 Rectangle 语义。
        //
        // 【坐标系来源（唯一，别再叠加）】`Control.PointToScreen(Point.Empty)` = 该控件**客户区左上角
        //   在屏幕坐标系里的点**（WinForms 公共 API）。本仓 shim 已把 `ClientToScreen`/`ScreenToClient`/
        //   `MapWindowPoints`/`GetWindowRect` 统一到**同一套屏幕绝对坐标**（唯一换算入口
        //   `wpf_window_screen_origin()`，沿 parent 链累加，见
        //   `40-build/native-shim/src/win32_core.c`），所以这里**只调 PointToScreen、不再加父控件原点** ——
        //   再加一次就是修前那个「重复平移」缺陷（实测 TextBox 的 `Location` 漂到 712,348 =
        //   屏幕绝对 362,198 + 窗体原点 350,150）。
        //
        // 【修前为什么只能返回 null（历史，留作对照）】Shim 的 `w->x/y` 同时被写进两套坐标系
        //   （建窗/SetWindowPos 写「父相对」、ConfigureNotify 写「root 绝对」），于是同一窗体的
        //   8 个控件里 4 个读成屏幕绝对、4 个读成「绝对 + 窗体原点」，`PointToScreen` 还给符号相反的值
        //   （-12,-12）、`GetWindowRect` 对子窗给父坐标 ⇒ 三套 API 互不一致，只能置 null。
        //   shim 侧修好后（2026-12-01：`wpf_window_screen_origin()` 为唯一换算入口，
        //   ConfigureNotify 对子窗按父相对落表，`MapWindowPoints` 方向改正），四种取法逐项相等，
        //   ⇒ 这里改成返回真值，不再用 null 兜底。
        //
        // 只走反射：本钩子不引用 System.Windows.Forms（那是应用侧框架），树里既有 Control，
        //   也有 ToolStripItem（`Owner` = 所属 ToolStrip，`Bounds` 在 ToolStrip 客户区坐标系里）。
        private static int[] WfBounds(object o)
        {
            try
            {
                if (o == null) return null;
                Type t = o.GetType();

                // ── ① Control：PointToScreen(Point.Empty) + Size ─────────────────────────
                MethodInfo p2s = WfPointToScreen(t);
                if (p2s != null)
                {
                    object pt = Activator.CreateInstance(p2s.GetParameters()[0].ParameterType);
                    object screenPt = p2s.Invoke(o, new object[] { pt });
                    PropertyInfo piSize = t.GetProperty("Size");
                    object size = piSize == null ? null : piSize.GetValue(o, null);
                    if (screenPt == null || size == null) return null;
                    return new[]
                    {
                        WfPropInt(screenPt, "X"), WfPropInt(screenPt, "Y"),
                        WfPropInt(size, "Width"), WfPropInt(size, "Height"),
                    };
                }

                // ── ② ToolStripItem：Owner.PointToScreen(Bounds.Location) + Bounds.Size ──
                PropertyInfo piOwner = t.GetProperty("Owner");
                PropertyInfo piBounds = t.GetProperty("Bounds");
                if (piOwner == null || piBounds == null) return null;
                object owner = piOwner.GetValue(o, null);
                object bounds = piBounds.GetValue(o, null);
                if (owner == null || bounds == null) return null;
                MethodInfo op2s = WfPointToScreen(owner.GetType());
                if (op2s == null) return null;
                object loc = bounds.GetType().GetProperty("Location").GetValue(bounds, null);
                if (loc == null) return null;
                object spt = op2s.Invoke(owner, new object[] { loc });
                if (spt == null) return null;
                return new[]
                {
                    WfPropInt(spt, "X"), WfPropInt(spt, "Y"),
                    WfPropInt(bounds, "Width"), WfPropInt(bounds, "Height"),
                };
            }
            catch
            {
                // 句柄未建/对象已释放：按 IF-071 允许 null（不是 0,0,0,0 的假几何）
                return null;
            }
        }

        // 找 `PointToScreen(Point)`：参数类型带 X/Y 属性（不引用 System.Drawing，纯反射判定）
        private static MethodInfo WfPointToScreen(Type t)
        {
            try
            {
                foreach (MethodInfo m in t.GetMethods(BindingFlags.Public | BindingFlags.Instance))
                {
                    if (m.Name != "PointToScreen") continue;
                    ParameterInfo[] ps = m.GetParameters();
                    if (ps.Length != 1) continue;
                    Type pt = ps[0].ParameterType;
                    if (pt.GetProperty("X") != null && pt.GetProperty("Y") != null) return m;
                }
            }
            catch { }
            return null;
        }

        private static int WfPropInt(object o, string prop)
        {
            PropertyInfo pi = o.GetType().GetProperty(prop);
            object v = pi == null ? null : pi.GetValue(o, null);
            return v == null ? 0 : Convert.ToInt32(v, CultureInfo.InvariantCulture);
        }

        // 层内序号计数器：**必须跨「下沉」共享**。
        //   修前 `Walk` 里的 `int childIndex` 是每层一个局部变量：peerless 的子件（ContentPresenter/
        //   Border/AdornerDecorator…）下沉时另起一层，下沉后产出的 peer 从 0 重新取号，
        //   而上层计数器**没有前进** ⇒ 后面的兄弟 peer 也取到同一个号 ⇒ 重复 path
        //   （实测 SCR-04：0/5/0 出现 5 次、0/1/0 出现 2 次；SCR-05：0/1/0 两次）。
        //   现在：同层（含被压平的下沉链）共用一个计数器；peer 节点占号后，它的子树另起新计数器。
        private sealed class IndexCounter
        {
            public int Next;
        }

        // 树序遍历：有 peer 且属于 UIA control view 的元素占一个 path；没有 peer 的下沉（子元素接续父 path 段）
        private static void Walk(DependencyObject root, string path, List<Node> outNodes, IndexCounter counter)
        {
            foreach (DependencyObject child in VisualChildren(root))
            {
                var el = child as UIElement;
                // Separator 是纯装饰：AT-SPI 侧没有对应角色，且《界面设计说明》的元素属性表里也不列它。
                if (el is Separator) continue;
                // 滚动条是滚动动作的视觉实现：属性表用 `scroll` 动作表达滚动，不列滚动条节点。
                //   不跳过时，ListBox/TabControl 的模板滚动条会作为子节点入树 ⇒ child_count 与
                //   属性表冲突（SCR-03 的 5 项列表会变成 7 个子节点）。
                if (el is ScrollBar) continue;
                AutomationPeer peer = el != null ? PeerFor(el) : null;
                // 【L2】UIA control view：模板内部的 ScrollViewer/TextBlock 等 peer 的
                //   `IsControlElement()==false`（ScrollViewerAutomationPeer 在 TemplatedParent 非
                //   ContentPresenter 时返回 false）。修前只看「有没有 peer」⇒ 这些模板件占了节点、
                //   又因为不是容器而**阻断下探** ⇒ ListBox/ComboBox 的项永远出不来
                //   （SCR-03 0/1/0 是面板不是 list item 的直接原因）。
                //   现在：不产出节点，但继续下探；其可访问子代在当前层按共享计数器取号。
                bool controlView = true;
                if (peer != null)
                {
                    try
                    {
                        // 注意：UIA 的 control view 默认**排除不可见元素**
                        //   （UIElementAutomationPeer.IsControlElementCore = IncludeInvisible || IsVisible）。
                        //   但 IF-071 的快照要能断言「某节点不可见」（SCR-06 的 0/4 就是 `!visible（默认）`），
                        //   所以这里只过滤**可见的模板件**：不可见元素仍入树，可见性由 states 表达。
                        controlView = peer.IsControlElement() || !el.IsVisible;
                    }
                    catch { controlView = true; }
                }
                if (peer != null && controlView)
                {
                    string childPath = path + "/" + counter.Next.ToString(CultureInfo.InvariantCulture);
                    counter.Next++;
                    outNodes.Add(BuildNode(el, peer, childPath, child));
                    // 【R-012 路径稳定性】TabControl 的 TabItem 视觉顺序会随选中项变化：
                    //   TabPanel 把选中的标签页提到 z 序最前（TabPanel 注释「Bringing the selected tab
                    //   to the front」）。按视觉顺序编号会让 path 随选中项漂移（实测 SCR-04：
                    //   0/4/0/0 是「第二页」而不是属性表的「第一页」）。
                    //   这里按 `Items` 的逻辑顺序投影，选中态交给 states；标签页内容不在结构判据内。
                    if (el is TabControl tcb)
                    {
                        int tabIdx = 0;
                        for (int k = 0; k < tcb.Items.Count; k++)
                        {
                            TabItem item = tcb.Items[k] as TabItem
                                ?? (tcb.ItemContainerGenerator.ContainerFromIndex(k) as TabItem);
                            if (item == null) continue;
                            AutomationPeer ip = PeerFor(item);
                            if (ip == null) continue;
                            bool icv = true;
                            try { icv = ip.IsControlElement() || !item.IsVisible; } catch { }
                            if (!icv) continue;
                            string ipath = childPath + "/" + tabIdx.ToString(CultureInfo.InvariantCulture);
                            tabIdx++;
                            outNodes.Add(BuildNode(item, ip, ipath, item));
                        }
                        continue;
                    }
                    // 【TBL-012 / ACC-021】Ribbon 子树按 UIA 的 **Tab 模型**投影：
                    //   Ribbon/RibbonTab/RibbonGroup 都是 ItemsControl，UIA 对端的子件由**逻辑项**决定
                    //   （`RibbonAutomationPeer.GetChildrenCore` 取 Tabs、`RibbonTabAutomationPeer` 取 Groups）。
                    //   按视觉树下探会把 Ribbon 模板件（快速访问工具栏、应用菜单、上下文标签组条、
                    //   标签头条 RibbonTabHeaderItemsControl）和项容器 RibbonControl 当成子节点导出 ⇒
                    //   实测 `0/5` 的 child_count=5、`0/5/0`=4，与 Tab 模型的 1/1 冲突，且组被埋在
                    //   模板件后面。这里只投影逻辑项（不合成节点）：page tab list > page tab > panel > item。
                    if (IsRibbonTabModelHost(el))
                    {
                        ProjectRibbonItems(el, childPath, outNodes);
                        continue;
                    }
                    // 【TBL-012「行头与列头语义需桥补齐」】DataGrid 的数据行来自 Items（本样本无数据），
                    //   列头 presenter 在快照时刻没有可访问子件；视觉树里只剩模板按钮 + 空 presenter。
                    //   属性表要 `0/3/2/0/0`（行 → 单元格），所以按**逻辑结构**投影表头行：
                    //   一行表头（table row，无名）+ 每列一个单元格（table cell，名称取 `Column.Header`，
                    //   不猜文本）。数据行未实现（样本无 Items）—— 需要时再按 Items 追加行节点。
                    if (el is DataGrid dg)
                    {
                        string rowPath = childPath + "/0";
                        outNodes.Add(new Node
                        {
                            Path = rowPath,
                            Role = "table row",
                            Name = "",
                            States = new List<string> { "visible" },
                            Actions = new List<string>(),
                            Value = null,
                            Relations = new List<string>(),
                            Bounds = null,
                            ChildCount = 0,
                        });
                        int colIdx = 0;
                        foreach (DataGridColumn col in dg.Columns)
                        {
                            string cname = col.Header == null ? "" : col.Header.ToString();
                            outNodes.Add(new Node
                            {
                                Path = rowPath + "/" + colIdx.ToString(CultureInfo.InvariantCulture),
                                Role = "table cell",
                                Name = cname,
                                States = new List<string> { "visible" },
                                Actions = new List<string>(),
                                Value = null,
                                Relations = new List<string>(),
                                Bounds = null,
                                ChildCount = 0,
                            });
                            colIdx++;
                        }
                        continue;
                    }
                    // 文档宿主：段落只在应用侧缓存的 `FlowDocument.Tag` 里（D-015 第十三步）。
                    //   走视觉树会带出滚动条等模板件，且 `Block` 遍历会触发同步排版（D-015 挂死前科），
                    //   所以文档宿主**不按视觉树下探**，只投影缓存段落（L10）。
                    if (IsDocHost(el))
                    {
                        WalkDocumentBlocks(el, childPath, outNodes);
                        continue;
                    }
                    // 只对「容器」继续递归：控件（Button/TextBox 等）的内部视觉件（ContentPresenter/TextBlock/
                    // ScrollViewer）不是独立 accessible 对象，递归会让路径与元素属性表错位。
                    if (IsContainer(el))
                    {
                        Walk(child, childPath, outNodes, new IndexCounter());
                    }
                }
                else
                {
                    Walk(child, path, outNodes, counter);
                }
            }
        }

        // Ribbon 件的类型判定：按类型全名，不反向依赖 System.Windows.Controls.Ribbon（与 IsContainer 同做法）。
        private static bool IsRibbonType(UIElement el, string typeName)
        {
            string tn = el == null ? null : el.GetType().FullName;
            return tn == "System.Windows.Controls.Ribbon." + typeName;
        }

        // Ribbon 的「项宿主」：Ribbon（→ 标签页）、RibbonTab（→ 组）、RibbonGroup（→ 控件）。
        //   这三类的 UIA 子件由 Items 决定（见 Walk 里的 Tab 模型投影），不是视觉子件。
        private static bool IsRibbonTabModelHost(UIElement el)
        {
            return el is ItemsControl
                && (IsRibbonType(el, "Ribbon") || IsRibbonType(el, "RibbonTab") || IsRibbonType(el, "RibbonGroup"));
        }

        // Ribbon 的 Tab 模型投影：逻辑项逐个成节点（组在标签页之下、按钮在组之下），
        //   项容器（RibbonControl）与模板件不占 path 段 —— 与 TabControl 按 `Items` 投影同一口径。
        private static void ProjectRibbonItems(UIElement hostEl, string path, List<Node> outNodes)
        {
            var host = (ItemsControl)hostEl;
            int idx = 0;
            for (int k = 0; k < host.Items.Count; k++)
            {
                var iel = host.Items[k] as UIElement
                    ?? (host.ItemContainerGenerator.ContainerFromIndex(k) as UIElement);
                if (iel == null) continue;
                AutomationPeer peer = PeerFor(iel);
                if (peer == null) continue;
                bool controlView = true;
                try { controlView = peer.IsControlElement() || !iel.IsVisible; } catch { }
                if (!controlView) continue;
                string ipath = path + "/" + idx.ToString(CultureInfo.InvariantCulture);
                idx++;
                outNodes.Add(BuildNode(iel, peer, ipath, iel));
                if (IsRibbonTabModelHost(iel)) ProjectRibbonItems(iel, ipath, outNodes);
            }
        }

        // WPF 的 RibbonTab 既不是 TabItem 也不是 SelectorItem，`IsSelected` 只能反射读
        //   （选中 = Tab 模型的 selected，未选中 = selectable，同 TabItem 的口径）。
        private static bool IsSelectedOf(UIElement el)
        {
            try
            {
                PropertyInfo pi = el.GetType().GetProperty("IsSelected", BindingFlags.Public | BindingFlags.Instance);
                if (pi == null || pi.PropertyType != typeof(bool)) return false;
                return (bool)pi.GetValue(el);
            }
            catch
            {
                return false;
            }
        }

        private static bool IsDocHost(UIElement el)
        {
            return el is System.Windows.Controls.FlowDocumentScrollViewer
                || el is System.Windows.Controls.FlowDocumentReader
                || el is System.Windows.Controls.RichTextBox;
        }

        /// <summary>
        /// 文档宿主的**逻辑树**投影（D-015 第十三步）。
        /// 只读 `FlowDocument.Tag` 里应用侧预先缓存的段落文本（`"P|…"` / `"L|…"`），
        /// **绝不在投影路径上遍历 `Block`** —— 实测访问 Block 会触发同步排版并让 dump 卡住。
        /// Tag 没有缓存的宿主直接跳过（节点缺失会在 snapshot 的 missing_node 里如实体现）。
        /// </summary>
        private static void WalkDocumentBlocks(UIElement host, string path, List<Node> outNodes, int maxBlocks = 64)
        {
            try
            {
                // 视觉树里遇到的往往是宿主的**内部 ScrollViewer**（role 会投影成 unknown），
                //   不是宿主本身 ⇒ 沿祖先链找真正的 FlowDocument*Viewer/Reader/RichTextBox。
                System.Windows.Documents.FlowDocument doc = null;
                DependencyObject cur = host;
                for (int depth = 0; cur != null && depth < 8; ++depth)
                {
                    if (cur is System.Windows.Controls.FlowDocumentScrollViewer sv) { doc = sv.Document; break; }
                    if (cur is System.Windows.Controls.FlowDocumentReader rdr) { doc = rdr.Document; break; }
                    if (cur is System.Windows.Controls.RichTextBox rtb) { doc = rtb.Document; break; }
                    try { cur = VisualTreeHelper.GetParent(cur); } catch { break; }
                }
                if (doc == null) { if (Environment.GetEnvironmentVariable("LDP_DOC_DIAG") == "1") Console.Error.WriteLine("[DOC] host=" + host.GetType().Name + " doc=null"); return; }
                if (Environment.GetEnvironmentVariable("LDP_DOC_DIAG") == "1")
                {
                    Console.Error.WriteLine("[DOC] host=" + host.GetType().Name + " path=" + path
                        + " tag=" + (doc.Tag == null ? "null" : doc.Tag.GetType().Name));
                    Console.Error.Flush();
                }
                if (doc.Tag is not string[] cached || cached.Length == 0) return;

                int idx = 0;
                foreach (string entry in cached)
                {
                    if (idx >= maxBlocks) break;
                    bool isList = entry != null && entry.StartsWith("L|", StringComparison.Ordinal);
                    string text = entry == null ? string.Empty : entry.Substring(entry.IndexOf('|') + 1);
                    if (text.Length > 40) text = text.Substring(0, 40);
                    outNodes.Add(new Node
                    {
                        Path = path + "/" + idx.ToString(CultureInfo.InvariantCulture),
                        // 角色口径按 D-015 第十七步的设计取舍：段落以 `label` 暴露，不用 `paragraph`
                        // （上游不为 Paragraph 提供 AutomationPeer；这里只是表示层锚点）。
                        Role = isList ? "list" : "label",
                        Name = text,
                        States = new List<string> { "visible" },
                        Actions = new List<string>(),
                        Value = null,
                        Relations = new List<string>(),
                        ChildCount = 0,
                    });
                    idx++;
                }
            }
            catch { }
        }

        private static bool IsContainer(UIElement el)
        {
            if (el is Window) return true;
            if (el is Canvas) return true;
            if (el is StatusBar) return true;
            if (el is Panel) return true;
            // 【L3/L7】容器族要逐类列，不能笼统用 `ItemsControl`：
            //   · ListBox/ListView/TreeView/DataGrid 的项是真正的 UIElement（ListBoxItem/TreeViewItem…），
            //     它们的 peer 必须被递归出来（SCR-03 的 0/1/0~4、SCR-04 的 0/3/0/0）；
            //   · ComboBox 也是 ItemsControl，但它的项在 Popup 里（**另一棵视觉树**），静态快照看不到；
            //     若把它当容器，只会把模板内部的 ToggleButton/选中项文本当子节点导出 ⇒
            //     与属性表（combo box 无子行）的 child_count 冲突（SCR-04 0/1、SCR-05 0/1）。
            if (el is ListBox) return true;
            if (el is TreeView) return true;
            if (el is DataGrid) return true;
            if (el is TabControl) return true;
            // 分组框：GroupBox 提供 peer（AutomationControlType.Group → panel），其内容是可访问对象
            //   （SCR-04 的 0/2/0~4、0/3/0~2、0/4/0~2 都在三个 GroupBox 里）。
            if (el is GroupBox) return true;
            // Ribbon 的项宿主（Ribbon/RibbonTab/RibbonGroup）由 Walk 里的 Tab 模型投影处理；
            //   这里只兜住其余的 Ribbon **ItemsControl**（如 RibbonComboBox/Gallery 的项）继续下探。
            //   必须加 `ItemsControl` 限制：叶子件（RibbonButton 等）的模板件（image/两行文本）不是
            //   可访问对象，当容器下探会给 `0/5/0/0/0` 多出 image/label 两个子节点（SCR-04 实测）。
            string tn = el.GetType().FullName;
            if (tn != null && tn.StartsWith("System.Windows.Controls.Ribbon.", StringComparison.Ordinal) && el is ItemsControl) return true;
            // 文档宿主：段落走 WalkDocumentBlocks（Tag 缓存），不走视觉树下探（见 Walk）。
            if (el is System.Windows.Controls.FlowDocumentReader) return true;
            if (el is System.Windows.Controls.FlowDocumentScrollViewer) return true;
            return false;
        }

        private static AutomationPeer PeerFor(UIElement el)
        {
            try
            {
                AutomationPeer peer = UIElementAutomationPeer.CreatePeerForElement(el);
                if (peer != null) return peer;
                // Canvas 这类没有默认 peer 的元素：按属性表口径要投影成 drawing area
                if (el is Canvas) return new UIElementAutomationPeer(el);
                return null;
            }
            catch
            {
                return null;
            }
        }

        private static IEnumerable<DependencyObject> VisualChildren(DependencyObject d)
        {
            int n = 0;
            try
            {
                n = VisualTreeHelper.GetChildrenCount(d);
            }
            catch
            {
                yield break;
            }
            for (int i = 0; i < n; i++)
            {
                DependencyObject c = null;
                try
                {
                    c = VisualTreeHelper.GetChild(d, i);
                }
                catch
                {
                }
                if (c != null) yield return c;
            }
        }

        private static double DpiOf(Visual v)
        {
            try
            {
                return VisualTreeHelper.GetDpi(v).PixelsPerInchX;
            }
            catch
            {
                return 96.0;
            }
        }

        private static Node BuildNode(UIElement el, AutomationPeer peer, string path, DependencyObject visual)
        {
            var n = new Node { Path = path };
            n.Role = RoleOf(peer, el);
            try
            {
                n.Name = peer.GetName() ?? string.Empty;
            }
            catch
            {
                n.Name = string.Empty;
            }

            var states = new List<string>();
            var actions = new List<string>();
            var fe = el as FrameworkElement;
            var ctl = el as Control;

            bool enabled = fe == null || fe.IsEnabled;
            bool visible = fe == null || fe.IsVisible;

            if (el is Window w)
            {
                if (visible) states.Add("showing");
                if (w.IsActive) states.Add("active");
                if (w.WindowState == WindowState.Minimized) states.Add("iconified");
                else states.Add("!iconified");
                actions.Add("focus");
            }
            else if (el is TextBox tb)
            {
                if (enabled) { states.Add("enabled"); states.Add("sensitive"); }
                else { states.Add("!enabled"); states.Add("!sensitive"); }
                if (!tb.IsReadOnly) states.Add("editable");
                if (tb.Focusable) states.Add("focusable");
                if (visible) states.Add("visible");
                actions.Add("set-text");
                actions.Add("focus");
            }
            else if (el is ToggleButton tgb)
            {
                // 【L6】CheckBox/RadioButton/ToggleButton 是 ButtonBase 的派生类，但 AT-SPI 侧
                //   要有 CHECKABLE（选中时再加 CHECKED）才算对上。修前它们只走 ButtonBase 分支，
                //   SCR-03 的 `0/4`（应用 ICC）报 state_missing=checkable。
                if (enabled) { states.Add("enabled"); states.Add("sensitive"); }
                else { states.Add("!enabled"); states.Add("!sensitive"); }
                if (visible) states.Add("visible");
                states.Add("checkable");
                if (tgb.IsChecked == true) states.Add("checked");
                if (enabled) actions.Add("click");
            }
            else if (el is ButtonBase b)
            {
                if (enabled) { states.Add("enabled"); states.Add("sensitive"); }
                else { states.Add("!enabled"); states.Add("!sensitive"); }
                if (visible) states.Add("visible");
                if (enabled) actions.Add("click");
            }
            else if (el is Expander ex)
            {
                // 【L8】折叠面板：EXPANDABLE + EXPANDED/COLLAPSED + expand 动作。
                //   不作为容器下探：其模板内部的 ToggleButton 是模板件，属性表不列它（列了会多出子节点）。
                if (enabled) { states.Add("enabled"); states.Add("sensitive"); }
                else { states.Add("!enabled"); states.Add("!sensitive"); }
                if (visible) states.Add("visible");
                states.Add("expandable");
                states.Add(ex.IsExpanded ? "expanded" : "!expanded");
                actions.Add("expand");
            }
            else if (el is System.Windows.Controls.FlowDocumentScrollViewer || el is System.Windows.Controls.FlowDocumentReader)
            {
                if (visible) states.Add("visible");
                actions.Add("scroll");          // 属性表要求
            }
            else if (el is System.Windows.Controls.ComboBox cb)
            {
                if (enabled) { states.Add("enabled"); states.Add("sensitive"); }
                else { states.Add("!enabled"); states.Add("!sensitive"); }
                if (visible) states.Add("visible");
                states.Add("expandable");       // AT-SPI 的 EXPANDABLE
                actions.Add("select");          // 属性表要求「选择一项」的动作
                actions.Add("expand");          // 【L5】属性表 0/1、0/3/1 要求 expand
                if (cb.Focusable) actions.Add("focus");
            }
            else if (el is TabControl tctl)
            {
                // 【L3】选项卡容器：属性表要 `enabled`；子项（TabItem）按 page tab 投影。
                if (enabled) { states.Add("enabled"); states.Add("sensitive"); }
                else { states.Add("!enabled"); states.Add("!sensitive"); }
                if (visible) states.Add("visible");
            }
            else if (el is ListBox || el is DataGrid || el is TreeView)
            {
                // 【L3】ItemsControl 族（ListBox/TreeView/DataGrid）：属性表要求 enabled 状态 +
                //   select 动作（DataGrid 还要 scroll）。修前它们落进 else，只有 visible。
                if (enabled) { states.Add("enabled"); states.Add("sensitive"); }
                else { states.Add("!enabled"); states.Add("!sensitive"); }
                if (visible) states.Add("visible");
                actions.Add("select");
                if (el is DataGrid) actions.Add("scroll");
            }
            else if (el is ListBoxItem || el is ComboBoxItem || el is TabItem || el is TreeViewItem)
            {
                // 【L4】选择项容器（ListBoxItem/ComboBoxItem/TabItem/TreeViewItem）：选中 → selected，
                //   未选中 → selectable；都要 click。修前它们落进 else，只有 visible。
                //   WPF 里没有 UWP 的 `SelectorItem` 基类，只能按具体类型取 IsSelected。
                bool selected = false;
                if (el is ListBoxItem lbi) selected = lbi.IsSelected;
                else if (el is ComboBoxItem cbi) selected = cbi.IsSelected;
                else if (el is TabItem tbi) selected = tbi.IsSelected;
                else if (el is TreeViewItem tvi) selected = tvi.IsSelected;
                if (visible) states.Add("visible");
                states.Add(selected ? "selected" : "selectable");
                actions.Add("click");
            }
            else if (IsRibbonType(el, "RibbonTab"))
            {
                // 【L4 / TBL-012】RibbonTab 就是 Tab 模型里的 page tab：选中 → selected，未选中 → selectable，
                //   都要 click（与上面的 TabItem 同口径；IsSelected 走反射，见 IsSelectedOf）。
                if (visible) states.Add("visible");
                states.Add(IsSelectedOf(el) ? "selected" : "selectable");
                actions.Add("click");
            }
            else if (el is System.Windows.Controls.Primitives.RangeBase rb)
            {
                // Slider/ScrollBar 这类连续值控件：属性表要求 `enabled` 状态与 `focus` 动作。
                //   修前它们落进下面的 else 分支，只拿到 `visible` ⇒ ACC-027 报
                //   "state_missing 1 / action_missing 1"（SCR-06 的 `0/2` 进度滑杆）。
                if (enabled) { states.Add("enabled"); states.Add("sensitive"); }
                else { states.Add("!enabled"); states.Add("!sensitive"); }
                if (visible) states.Add("visible");
                if (rb.Focusable) { states.Add("focusable"); actions.Add("focus"); }
            }
            else
            {
                if (visible) states.Add("visible");
                if (ctl != null && !ctl.IsEnabled) states.Add("!enabled");
            }
            // 焦点是**跨控件通用**的状态（AT-SPI 里就是 FOCUSED），不只在窗口分支里判
            bool focused = false;
            try { focused = el.IsKeyboardFocused; } catch { }
            if (focused && !states.Contains("focused")) states.Add("focused");
            n.States = states;
            n.Actions = actions;

            n.Value = el is TextBox t ? t.Text : null;
            n.Relations = new List<string>();
            n.ChildCount = 0; // 由写 JSON 时按 path 统计补齐（与 snapshot.mjs 的 childCounts 同口径）

            try
            {
                var v = (Visual)el;
                double dpi = DpiOf(v) / 96.0;
                Point p = v.PointToScreen(new Point(0, 0));
                n.Bounds = new[] { (int)Math.Round(p.X), (int)Math.Round(p.Y), (int)Math.Round(fe != null ? fe.ActualWidth * dpi : 0), (int)Math.Round(fe != null ? fe.ActualHeight * dpi : 0) };
            }
            catch
            {
                n.Bounds = new[] { 0, 0, 0, 0 };
            }
            GC.KeepAlive(visual);

            // 状态位排序：与期望文件对齐（enabled, sensitive, visible, editable, focusable）
            states.Sort((a, b) => string.CompareOrdinal(a, b));
            return n;
        }

        // TBL-012 的 UIA ControlType → AT-SPI role 映射（子集；未列出的按 unknown 记，不猜）
        private static string RoleOf(AutomationPeer peer, UIElement el)
        {
            if (el is Canvas) return "drawing area";
            // 文档宿主：属性表用 `document frame`（AT-SPI 的 ROLE_DOCUMENT_FRAME）
            if (el is System.Windows.Controls.FlowDocumentScrollViewer) return "document frame";
            if (el is System.Windows.Controls.FlowDocumentReader) return "document frame";
            // 墨迹画布：InkCanvas 没有默认 peer（它的可视化子件是 InkPresenter），
            //   WPF 的 GetAutomationControlType 对它返回 Custom ⇒ 树上会变成 "unknown"。
            //   属性表把 SCR-06 的 `0/5` 定为 drawing area（与 Canvas 同口径，
            //   因为两者在 AT-SPI 侧都是"可绘制区域"）。
            if (el is System.Windows.Controls.InkCanvas) return "drawing area";
            if (el is Window) return "frame";
            if (el is StatusBar) return "status bar";
            // TabItem 的 OnCreateAutomationPeer 返回的是 `TabItemWrapperAutomationPeer`
            //   （FrameworkElementAutomationPeer，ControlType=Custom）——真正的 `TabItemAutomationPeer`
            //   由 TabControl 的 ItemsControl 对端生成。按元素类型映射到 TBL-012 的 `page tab`。
            if (el is TabItem) return "page tab";
            // 【TBL-012 / ACC-021】Ribbon 的 Tab 模型：RibbonTab 的对端口是 `RibbonTabAutomationPeer`
            //   （`ItemsControlAutomationPeer` 子类，ControlType 报 Custom ⇒ 直接走 switch 会落 unknown），
            //   但它就是 Tab 模型里的 page tab；RibbonGroup 无对应 AT-SPI 角色，按 GAP-008 映射为 panel。
            if (IsRibbonType(el, "RibbonTab")) return "page tab";
            if (IsRibbonType(el, "RibbonGroup")) return "panel";
            // 【TBL-012】DataGrid 一族：`table` / `table cell`；行口/列头语义由桥补齐
            //   （DataGridCell/DataGridColumnHeader 的 UIA ControlType 是 Custom/HeaderItem，
            //   直接走 switch 会落 unknown —— 与 TBL-012「table / table cell」的口径不符）。
            if (el is DataGridCell) return "table cell";
            if (el is DataGridColumnHeader) return "table cell";
            if (el is DataGridRow) return "table row";
            AutomationControlType ct;
            try
            {
                ct = peer.GetAutomationControlType();
            }
            catch
            {
                return "unknown";
            }
            switch (ct)
            {
                case AutomationControlType.Button: return "push button";
                case AutomationControlType.Edit: return "entry";
                case AutomationControlType.Text: return "label";
                case AutomationControlType.Window: return "frame";
                case AutomationControlType.Pane: return "panel";
                case AutomationControlType.StatusBar: return "status bar";
                case AutomationControlType.CheckBox: return "check box";
                case AutomationControlType.RadioButton: return "radio button";
                case AutomationControlType.ComboBox: return "combo box";
                case AutomationControlType.List: return "list";
                case AutomationControlType.ListItem: return "list item";
                case AutomationControlType.Menu: return "menu";
                case AutomationControlType.MenuBar: return "menu bar";
                case AutomationControlType.MenuItem: return "menu item";
                case AutomationControlType.ProgressBar: return "progress bar";
                case AutomationControlType.ScrollBar: return "scroll bar";
                case AutomationControlType.Slider: return "slider";
                case AutomationControlType.Spinner: return "spin button";
                case AutomationControlType.Tab: return "page tab list";
                case AutomationControlType.TabItem: return "page tab";
                case AutomationControlType.Table: return "table";
                case AutomationControlType.DataGrid: return "table";
                case AutomationControlType.Image: return "image";
                case AutomationControlType.Hyperlink: return "link";
                case AutomationControlType.ToolBar: return "tool bar";
                case AutomationControlType.ToolTip: return "tool tip";
                case AutomationControlType.Tree: return "tree";
                case AutomationControlType.TreeItem: return "tree item";
                case AutomationControlType.Group: return "panel";
                default: return "unknown";
            }
        }

        // 主题字典的真实状态：加载了哪一本、有多少条目。ACC-020 的结构判据靠这行区分
        //   「--theme 没生效（字典 0 本）」与「字典加载了但控件模板没换」。
        private static string ThemeInfo(Application app)
        {
            try
            {
                var md = app.Resources.MergedDictionaries;   // 类型是 internal 的 ResourceDictionaryCollection：用 var
                if (md == null || md.Count == 0) return "(none)";
                var sb = new StringBuilder();
                for (int i = 0; i < md.Count; i++)
                {
                    ResourceDictionary d = md[i];
                    if (i > 0) sb.Append("; ");
                    sb.Append(d.Source == null ? "(inline)" : d.Source.OriginalString);
                    sb.Append("#").Append(d.Count.ToString(CultureInfo.InvariantCulture));
                }
                return sb.ToString();
            }
            catch (Exception e)
            {
                return "(error: " + e.GetType().Name + ")";
            }
        }

        // MouseDevice.IsActive 是 internal（= _inputSource != null）：反射读，用于区分
        //   「事件到了但 MouseDevice 认为没激活」与「激活了但按钮态没更新」。
        [DllImport("user32.dll", EntryPoint = "GetKeyState")]
        private static extern short NativeGetKeyState(int vk);

        private static string MouseDeviceActive()
        {
            try
            {
                InputDevice dev = InputManager.Current.PrimaryMouseDevice;
                if (dev == null) return "nodev";
                PropertyInfo pi = dev.GetType().GetProperty("IsActive", BindingFlags.NonPublic | BindingFlags.Instance);
                if (pi == null) return "noprop";
                return ((bool)pi.GetValue(dev)) ? "true" : "false";
            }
            catch (Exception e)
            {
                return "(err:" + e.GetType().Name + ")";
            }
        }

        private static string J(string s)
        {
            if (s == null) return "null";
            var sb = new StringBuilder("\"");
            foreach (char c in s)
            {
                switch (c)
                {
                    case '"': sb.Append("\\\""); break;
                    case '\\': sb.Append("\\\\"); break;
                    case '\n': sb.Append("\\n"); break;
                    case '\r': sb.Append("\\r"); break;
                    case '\t': sb.Append("\\t"); break;
                    default:
                        if (c < 0x20) sb.Append("\\u").Append(((int)c).ToString("x4"));
                        else sb.Append(c);
                        break;
                }
            }
            return sb.Append('"').ToString();
        }

        private sealed class Node
        {
            public string Path;
            public string Role;
            public string Name;
            public List<string> States;
            public List<string> Actions;
            public string Value;
            public List<string> Relations;
            public int[] Bounds;
            public int ChildCount;

            public string ToJson()
            {
                var sb = new StringBuilder("    {");
                sb.Append("\"path\": ").Append(J(Path));
                sb.Append(", \"role\": ").Append(J(Role));
                sb.Append(", \"name\": ").Append(J(Name));
                sb.Append(", \"states\": [");
                for (int i = 0; i < States.Count; i++) sb.Append(i == 0 ? "" : ", ").Append(J(States[i]));
                sb.Append("]");
                sb.Append(", \"actions\": [");
                for (int i = 0; i < Actions.Count; i++) sb.Append(i == 0 ? "" : ", ").Append(J(Actions[i]));
                sb.Append("]");
                // 段落节点（D-015 / GAP-007）：文档没有稳定几何，bound 置 null 表示「不提供」
                //   —— 属性表也不判段落几何（bounds 为 null 时 snapshot 不比）；填 0 会被误读成
                //   "有一个位于原点的矩形"。
                sb.Append(", \"bounds\": ");
                if (Bounds == null) sb.Append("null");
                else sb.Append("[").Append(Bounds[0]).Append(", ").Append(Bounds[1]).Append(", ").Append(Bounds[2]).Append(", ").Append(Bounds[3]).Append("]");
                sb.Append(", \"value\": ").Append(Value == null ? "null" : J(Value));
                sb.Append(", \"relations\": []");
                sb.Append(", \"child_count\": ").Append(ChildCount);
                sb.Append("}");
                return sb.ToString();
            }
        }
    }
}
