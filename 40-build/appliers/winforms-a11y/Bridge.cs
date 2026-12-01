// MOD-63 / TBL-012：WinForms → AT-SPI 的托管侧提供者。
//
// 事实链（决定为什么必须在这一侧做）：
//   · WinForms 的 accName 只在托管内存（Control.AccessibleName）里，原生窗口只有
//     WM_NAME（只有 Button/Label 这类带 Text 的控件才有）；xprop 实测 TextBox/ListBox/
//     ComboBox/Panel/MenuStrip 的子窗 WM_NAME 为空。
//   · .NET on Linux 没有 COM 互操作（Marshal.GetIUnknownForObject → PlatformNotSupportedException），
//     WinForms 自己的 WM_GETOBJECT/MSAA 路径又因缺 OLEAUT32!LoadRegTypeLib 崩
//     ⇒ 原生 shim 无法实现 oleacc/IAccessible 替身，只能由托管侧把节点**推**给 shim。
//   · shim 侧接口：wpf_atspi_register_control(hwnd, id, name, role, role_id, x,y,w,h, has_action)
//     与 wpf_atspi_register_control_at(hwnd, parent_id, id, ...)；名字原样透传，空就是空。
//
// 线程模型（【X1 / 2026-12-01】拆成两段，shim 调用不再占 UI 线程）：
//   · 后台线程（IsBackground）每 500 ms 看一眼 Application.OpenForms；一旦某个 Form 的
//     handle 已创建，就 BeginInvoke 到 **UI 线程**只做线程亲和的事：遍历 Controls /
//     ToolStrip.Items、读 AccessibleName / AccessibleRole / PointToScreen，组装 List<Node>。
//   · `s_clear` / `s_register*` / `s_update_name` / `s_notify` 全部搬回**钩子线程**执行
//     （shim 的节点表由 `g_nodes_lock` 保护，不依赖调用线程）；`dbus_connection_flush`
//     因此在后台线程上阻塞，不会卡宿主 UI。
//   · 只有「节点签名」变化或上一轮注册未全成功时才重注册，避免每秒 clear+register 造成
//     客户端树抖动。
using System;
using System.Collections;
using System.Collections.Generic;
using System.Drawing;
using System.Reflection;
using System.Runtime.InteropServices;
using System.Text;
using System.Threading;

namespace Ldp.WinFormsA11y
{
    internal static class Bridge
    {
        private const string LogPrefix = "[WF-A11Y] ";

        // ── shim 函数指针（不写 DllImport：钩子程序集要能在任意加载路径下找到 .so） ──
        [UnmanagedFunctionPointer(CallingConvention.Cdecl)]
        private delegate int RegisterFn(ulong hwnd, int id, IntPtr name, IntPtr role, uint roleId,
                                        int x, int y, int w, int h, int hasAction);
        [UnmanagedFunctionPointer(CallingConvention.Cdecl)]
        private delegate int RegisterAtFn(ulong hwnd, int parentId, int id, IntPtr name, IntPtr role,
                                          uint roleId, int x, int y, int w, int h, int hasAction);
        [UnmanagedFunctionPointer(CallingConvention.Cdecl)]
        private delegate void ClearFn(ulong hwnd);
        [UnmanagedFunctionPointer(CallingConvention.Cdecl)]
        private delegate void NotifyFn(ulong hwnd);
        [UnmanagedFunctionPointer(CallingConvention.Cdecl)]
        private delegate void UpdateNameFn(ulong hwnd, IntPtr name);

        private static RegisterFn s_register;
        private static RegisterAtFn s_registerAt;
        private static ClearFn s_clear;
        private static NotifyFn s_notify;
        private static UpdateNameFn s_updateName;
        private static bool s_shimTried;

        // ── UI 线程只写「采集结果」；注册状态只在钩子线程读写 ──
        private static readonly Dictionary<long, string> s_lastSig = new Dictionary<long, string>();
        private static readonly Dictionary<long, bool> s_lastOk = new Dictionary<long, bool>();

        // UI 线程派发的等待上限：超时就跳过这一拍（不阻塞宿主，也不无限等）。
        private const int UiDispatchBudgetMs = 5000;

        private sealed class Node
        {
            public int Id;
            public int ParentId;
            public string Name = "";
            public string Role = "filler";
            public Rectangle Bounds;
            public int HasAction;
        }

        // UI 线程产出的只读快照：钩子线程据此决定是否重注册。
        private sealed class Snapshot
        {
            public long Hwnd;
            public string FrameName;
            public List<Node> Nodes;
            public string Sig;
        }

        private sealed class Types
        {
            public Type Control;
            public Type Form;
            public Type ToolStrip;
            public Type ToolStripItem;
        }

        public static void Start()
        {
            if (Environment.GetEnvironmentVariable("WPF_LINUX_ATSPI") == "0") return; // shim 已显式禁用
            var th = new Thread(Run) { IsBackground = true, Name = "wf-atspi-bridge" };
            th.Start();
        }

        // ─────────────────────────────────────────────────────────────────────
        // 后台线程：等 WinForms → 轮询 OpenForms → UI 线程采集 → 本线程注册 shim
        // ─────────────────────────────────────────────────────────────────────
        private static void Run()
        {
            try
            {
                RunCore();
            }
            catch (Exception e)
            {
                // 【X2】钩子线程上的任何异常都只写日志：未捕获异常会结束宿主进程。
                Log("钩子线程退出 " + e.GetType().Name + ": " + e.Message);
            }
        }

        private static void RunCore()
        {
            Type appType = WaitForApplication(30000);
            if (appType == null)
            {
                Log("30 s 内没等到 System.Windows.Forms（非 WinForms 进程，正常退出）");
                return;
            }
            PropertyInfo openForms = appType.GetProperty("OpenForms", BindingFlags.Public | BindingFlags.Static);
            if (openForms == null)
            {
                Log("Application.OpenForms 属性不存在");
                return;
            }
            Assembly forms = appType.Assembly;
            var types = new Types
            {
                Control = forms.GetType("System.Windows.Forms.Control", false),
                Form = forms.GetType("System.Windows.Forms.Form", false),
                ToolStrip = forms.GetType("System.Windows.Forms.ToolStrip", false),
                ToolStripItem = forms.GetType("System.Windows.Forms.ToolStripItem", false),
            };
            if (types.Control == null)
            {
                Log("System.Windows.Forms.Control 类型不存在");
                return;
            }
            MethodInfo beginInvoke = types.Control.GetMethod("BeginInvoke", new[] { typeof(Delegate) });

            while (true)
            {
                object seed = null;
                try
                {
                    if (openForms.GetValue(null, null) is IEnumerable formsNow)
                    {
                        foreach (object f in formsNow)
                        {
                            if (f != null && Bool(f, "IsHandleCreated", false)) { seed = f; break; }
                        }
                    }
                }
                catch (Exception e)
                {
                    Log("枚举 OpenForms 失败 " + e.GetType().Name + ": " + e.Message);
                }

                if (seed != null && beginInvoke != null)
                {
                    List<Snapshot> shots = null;
                    Exception collectError = null;
                    var done = new ManualResetEvent(false);
                    Action act = () =>
                    {
                        // UI 线程只做线程亲和的事（遍历/读属性/PointToScreen/组装 List<Node>）；
                        // shim 调用一律不在这里执行。
                        try { shots = CollectAll(openForms, types); }
                        catch (Exception e) { collectError = e; }
                        finally { try { done.Set(); } catch { } }
                    };
                    try
                    {
                        beginInvoke.Invoke(seed, new object[] { act });
                        if (!done.WaitOne(UiDispatchBudgetMs))
                        {
                            Log("UI 线程 " + UiDispatchBudgetMs + " ms 未回，跳过这一拍");
                        }
                    }
                    catch (Exception e)
                    {
                        Log("BeginInvoke 失败 " + e.GetType().Name + ": " + e.Message);
                    }
                    finally
                    {
                        try { done.Close(); } catch { }
                    }

                    if (collectError != null)
                        Log("UI 线程采集失败 " + collectError.GetType().Name + ": " + collectError.Message);
                    if (shots != null)
                    {
                        try { ApplySnapshots(shots); }
                        catch (Exception e) { Log("注册失败 " + e.GetType().Name + ": " + e.Message); }
                    }
                }
                Thread.Sleep(500);
            }
        }

        private static Type WaitForApplication(int timeoutMs)
        {
            int waited = 0;
            while (waited < timeoutMs)
            {
                foreach (Assembly a in AppDomain.CurrentDomain.GetAssemblies())
                {
                    try
                    {
                        if (!string.Equals(a.GetName().Name, "System.Windows.Forms", StringComparison.Ordinal)) continue;
                        Type t = a.GetType("System.Windows.Forms.Application", false);
                        if (t != null) return t;
                    }
                    catch
                    {
                    }
                }
                Thread.Sleep(250);
                waited += 250;
            }
            return null;
        }

        // ─────────────────────────────────────────────────────────────────────
        // UI 线程：只采集（不碰 shim）
        // ─────────────────────────────────────────────────────────────────────
        private static List<Snapshot> CollectAll(PropertyInfo openForms, Types types)
        {
            var shots = new List<Snapshot>();
            var forms = new List<object>();
            try
            {
                if (openForms.GetValue(null, null) is IEnumerable now)
                {
                    foreach (object f in now) { if (f != null) forms.Add(f); }
                }
            }
            catch (Exception e)
            {
                Log("UI 线程枚举 OpenForms 失败 " + e.GetType().Name);
                return shots;
            }

            foreach (object form in forms)
            {
                try
                {
                    if (Bool(form, "IsDisposed", false)) continue;
                    IntPtr handle = (IntPtr)(Prop(form, "Handle") ?? IntPtr.Zero);
                    long hwnd = handle.ToInt64();
                    if (hwnd == 0) continue;

                    // frame 的 accName 取 Control.AccessibleName（不是窗口标题）：
                    //   SCR-07 的标题是 "WinFormsBasics [SCR-07]"，而样本的可访问名是
                    //   "WinFormsBasics"（IF-051 的口径：name 来自可访问属性）。
                    var nodes = new List<Node>();
                    int nextId = 0;
                    if (Coll(form, "Controls") is IEnumerable kids)
                    {
                        foreach (object child in kids) WalkControl(child, 0, nodes, types, ref nextId);
                    }
                    shots.Add(new Snapshot
                    {
                        Hwnd = hwnd,
                        FrameName = Str(form, "AccessibleName"),
                        Nodes = nodes,
                        Sig = Signature(nodes),
                    });
                }
                catch (Exception e)
                {
                    Log("UI 线程采集窗体失败 " + e.GetType().Name + ": " + e.Message);
                }
            }
            return shots;
        }

        // ─────────────────────────────────────────────────────────────────────
        // 钩子线程：shim 调用（clear/register/update_name/notify）
        // ─────────────────────────────────────────────────────────────────────
        private static void ApplySnapshots(List<Snapshot> shots)
        {
            bool shimOk = LoadShim();
            foreach (Snapshot s in shots)
            {
                try
                {
                    // 每拍重推 frame name：`SetWindowTextW` 可能在本拍之后把 frame name 改回
                    // 窗口标题，下一拍要能纠回来（shim 侧 update_name 已做同名幂等）。
                    if (shimOk && s_updateName != null && s.FrameName.Length > 0)
                    {
                        IntPtr nptr = IntPtr.Zero;
                        try
                        {
                            nptr = Marshal.StringToCoTaskMemUTF8(s.FrameName);
                            s_updateName((ulong)s.Hwnd, nptr);
                        }
                        catch (Exception e)
                        {
                            Log("update_name 失败 " + e.GetType().Name + ": " + e.Message);
                        }
                        finally
                        {
                            if (nptr != IntPtr.Zero) Marshal.FreeCoTaskMem(nptr);
                        }
                    }

                    if (s_lastOk.TryGetValue(s.Hwnd, out bool wasOk) && wasOk
                        && s_lastSig.TryGetValue(s.Hwnd, out string oldSig) && oldSig == s.Sig)
                    {
                        continue; // 树没变、上一轮全成功 ⇒ 不打扰客户端
                    }

                    bool all = RegisterNodes(s.Hwnd, s.Nodes);
                    s_lastSig[s.Hwnd] = s.Sig;
                    s_lastOk[s.Hwnd] = all;
                    Log("form hwnd=0x" + s.Hwnd.ToString("x") + " nodes=" + s.Nodes.Count
                        + " ok=" + all + (all ? "" : "（部分失败，下一拍重试）"));
                }
                catch (Exception e)
                {
                    Log("处理窗体失败 " + e.GetType().Name + ": " + e.Message);
                }
            }
        }

        private static void WalkControl(object c, int parentId, List<Node> nodes, Types types, ref int nextId)
        {
            if (c == null) return;
            if (!Bool(c, "Visible", true)) return;          // 不可见的不进结构树（真值来自控件）
            int id = ++nextId;
            int action = 0;
            string role = WinFormsRoleMap.RoleFor(c, false, types.ToolStrip, types.ToolStripItem, ref action);
            nodes.Add(new Node
            {
                Id = id,
                ParentId = parentId,
                Name = Str(c, "AccessibleName"),             // 只取 AccessibleName：空就是空
                Role = role,
                Bounds = ScreenBounds(c, types.Control),
                HasAction = action,
            });

            if (types.ToolStrip != null && types.ToolStrip.IsInstanceOfType(c))
            {
                WalkToolStripItems(c, id, nodes, types, ref nextId);
            }

            if (Coll(c, "Controls") is IEnumerable kids)
            {
                foreach (object child in kids) WalkControl(child, id, nodes, types, ref nextId);
            }
        }

        private static void WalkToolStripItems(object strip, int parentId, List<Node> nodes, Types types, ref int nextId)
        {
            if (!(Coll(strip, "Items") is IEnumerable items)) return;
            foreach (object item in items)
            {
                if (item == null) continue;
                if (!Bool(item, "Available", true)) continue;
                int id = ++nextId;
                int action = 0;
                string role = WinFormsRoleMap.RoleFor(item, false, types.ToolStrip, types.ToolStripItem, ref action);
                nodes.Add(new Node
                {
                    Id = id,
                    ParentId = parentId,
                    Name = Str(item, "AccessibleName"),
                    Role = role,
                    Bounds = ItemBounds(item, strip, types.Control),
                    HasAction = action,
                });
                if (Coll(item, "DropDownItems") is IEnumerable drop)
                {
                    WalkToolStripChildren(drop, strip, id, nodes, types, ref nextId);
                }
            }
        }

        private static void WalkToolStripChildren(IEnumerable items, object strip, int parentId,
                                                  List<Node> nodes, Types types, ref int nextId)
        {
            foreach (object item in items)
            {
                if (item == null) continue;
                if (!Bool(item, "Available", true)) continue;
                int id = ++nextId;
                int action = 0;
                string role = WinFormsRoleMap.RoleFor(item, false, types.ToolStrip, types.ToolStripItem, ref action);
                nodes.Add(new Node
                {
                    Id = id,
                    ParentId = parentId,
                    Name = Str(item, "AccessibleName"),
                    Role = role,
                    Bounds = ItemBounds(item, strip, types.Control),
                    HasAction = action,
                });
                if (Coll(item, "DropDownItems") is IEnumerable drop)
                {
                    WalkToolStripChildren(drop, strip, id, nodes, types, ref nextId);
                }
            }
        }

        private static bool RegisterNodes(long hwnd, List<Node> nodes)
        {
            if (!LoadShim()) return false;
            ulong h = (ulong)hwnd;
            try { s_clear(h); } catch (Exception e) { Log("clear_controls 失败 " + e.GetType().Name); return false; }
            bool all = true;
            foreach (Node n in nodes)
            {
                IntPtr name = IntPtr.Zero, role = IntPtr.Zero;
                try
                {
                    name = Marshal.StringToCoTaskMemUTF8(n.Name ?? "");
                    role = Marshal.StringToCoTaskMemUTF8(n.Role ?? "filler");
                    int rc;
                    if (n.ParentId == 0 || s_registerAt == null)
                    {
                        rc = s_register(h, n.Id, name, role, 0,
                                        n.Bounds.X, n.Bounds.Y, n.Bounds.Width, n.Bounds.Height, n.HasAction);
                    }
                    else
                    {
                        rc = s_registerAt(h, n.ParentId, n.Id, name, role, 0,
                                          n.Bounds.X, n.Bounds.Y, n.Bounds.Width, n.Bounds.Height, n.HasAction);
                    }
                    if (rc == 0) all = false;
                }
                catch (Exception e)
                {
                    all = false;
                    Log("register_control 异常 " + e.GetType().Name + ": " + e.Message);
                }
                finally
                {
                    if (name != IntPtr.Zero) Marshal.FreeCoTaskMem(name);
                    if (role != IntPtr.Zero) Marshal.FreeCoTaskMem(role);
                }
            }
            try { s_notify(h); } catch (Exception e) { Log("notify_children_changed 失败 " + e.GetType().Name); }
            return all;
        }

        // ─────────────────────────────────────────────────────────────────────
        // shim 绑定
        // ─────────────────────────────────────────────────────────────────────
        private static bool LoadShim()
        {
            if (s_register != null) return true;
            if (s_shimTried) return false;
            s_shimTried = true;
            try
            {
                string p = Environment.GetEnvironmentVariable("WPF_LINUX_WIN32_SHIM");
                IntPtr lib = IntPtr.Zero;
                if (!string.IsNullOrEmpty(p) && System.IO.File.Exists(p)) lib = NativeLibrary.Load(p);
                else lib = NativeLibrary.Load("libwpfwin32.so");
                s_register = Marshal.GetDelegateForFunctionPointer<RegisterFn>(
                    NativeLibrary.GetExport(lib, "wpf_atspi_register_control"));
                s_clear = Marshal.GetDelegateForFunctionPointer<ClearFn>(
                    NativeLibrary.GetExport(lib, "wpf_atspi_clear_controls"));
                s_notify = Marshal.GetDelegateForFunctionPointer<NotifyFn>(
                    NativeLibrary.GetExport(lib, "wpf_atspi_notify_children_changed"));
                try
                {
                    s_registerAt = Marshal.GetDelegateForFunctionPointer<RegisterAtFn>(
                        NativeLibrary.GetExport(lib, "wpf_atspi_register_control_at"));
                }
                catch
                {
                    s_registerAt = null; // 老 shim：嵌套节点退化成平铺（不伪造父子）
                    Log("shim 无 wpf_atspi_register_control_at，嵌套节点按平铺注册");
                }
                try
                {
                    s_updateName = Marshal.GetDelegateForFunctionPointer<UpdateNameFn>(
                        NativeLibrary.GetExport(lib, "wpf_atspi_update_name"));
                }
                catch
                {
                    s_updateName = null; // 老 shim：frame name 只能来自窗口标题
                }
                Log("shim 已绑定 " + (string.IsNullOrEmpty(p) ? "libwpfwin32.so" : p));
                return true;
            }
            catch (Exception e)
            {
                Log("绑定 shim 失败 " + e.GetType().Name + ": " + e.Message);
                // 下个周期允许重试（例如 shim 是稍后才被 dlopen 的）
                s_shimTried = false;
                return false;
            }
        }

        // 角色映射：**只有一处定义**（WinFormsRoleMap.cs，与 LdpA11y 的 WinForms 分支共用同一份
        //   源码）。这里不再维护第二张表——分叉会导致同一控件在两条通路上角色不同。
        //   （TBL-012；映射优先级与未知兜底见共享文件头注释。）

        // ─────────────────────────────────────────────────────────────────────
        // 反射/几何工具
        // ─────────────────────────────────────────────────────────────────────
        private static object Prop(object o, string name)
        {
            if (o == null) return null;
            try
            {
                PropertyInfo p = o.GetType().GetProperty(name, BindingFlags.Public | BindingFlags.Instance);
                return p == null ? null : p.GetValue(o, null);
            }
            catch
            {
                return null;
            }
        }

        private static string Str(object o, string name)
        {
            return Prop(o, name) as string ?? "";
        }

        private static bool Bool(object o, string name, bool dflt)
        {
            object v = Prop(o, name);
            return v is bool b ? b : dflt;
        }

        private static IEnumerable Coll(object o, string name)
        {
            return Prop(o, name) as IEnumerable;
        }

        private static Rectangle ScreenBounds(object control, Type controlType)
        {
            try
            {
                if (controlType == null) return Rectangle.Empty;
                MethodInfo m = controlType.GetMethod("PointToScreen", new[] { typeof(Point) });
                if (m == null) return Rectangle.Empty;
                Point p = (Point)m.Invoke(control, new object[] { new Point(0, 0) });
                Size s = (Size)(Prop(control, "Size") ?? Size.Empty);
                return new Rectangle(p, s);
            }
            catch
            {
                return Rectangle.Empty;
            }
        }

        private static Rectangle ItemBounds(object item, object strip, Type controlType)
        {
            try
            {
                if (!(Prop(item, "Bounds") is Rectangle r)) return Rectangle.Empty;
                if (controlType == null) return r;
                MethodInfo m = controlType.GetMethod("PointToScreen", new[] { typeof(Point) });
                if (m == null) return r;
                Point p = (Point)m.Invoke(strip, new object[] { r.Location });
                return new Rectangle(p, r.Size);
            }
            catch
            {
                return Rectangle.Empty;
            }
        }

        private static string Signature(List<Node> nodes)
        {
            var sb = new StringBuilder(nodes.Count * 48);
            foreach (Node n in nodes)
            {
                sb.Append(n.Id).Append(':').Append(n.ParentId).Append(':').Append(n.Role).Append(':')
                  .Append(n.Name).Append(':')
                  .Append(n.Bounds.X).Append(',').Append(n.Bounds.Y).Append(',')
                  .Append(n.Bounds.Width).Append(',').Append(n.Bounds.Height).Append(';');
            }
            return sb.ToString();
        }

        private static void Log(string msg)
        {
            try
            {
                Console.Error.WriteLine(LogPrefix + msg);
                Console.Error.Flush();
            }
            catch
            {
            }
        }
    }
}
