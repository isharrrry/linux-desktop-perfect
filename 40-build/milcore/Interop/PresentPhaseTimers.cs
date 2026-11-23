// PM-0102 阶段 3：present 三段计时（env WPF_LINUX_PRESENT3=1，默认关）。
// 【格式冻结（大肥鱼 18:3x 定）】每帧一行，一个字段都不改：
//   [PRESENT] ts_us=<CLOCK_MONOTONIC微秒> total_ms= s1_draw_ms= s2_readback_ms= s3_xfer_ms= damage=x,y,w,h;...
//   s1 = RenderChannel（整树绘制）；s2 = ReadFrame/ReadPixels+PackRegion；s3 = XPutImage+XFlush+XSync。
//   ts_us 用 CLOCK_MONOTONIC（与质量的外部采样器同一时钟源），否则采样帧与 damage 对不上。
using System;
using System.Diagnostics;
using System.Runtime.InteropServices;
using System.Text;

namespace WpfGfx.Linux.Interop
{
    internal static class PresentPhaseTimers
    {
        private static int _on = -1;
        internal static bool On
        {
            get
            {
                if (_on < 0) _on = Environment.GetEnvironmentVariable("WPF_LINUX_PRESENT3") == "1" ? 1 : 0;
                return _on == 1;
            }
        }

        [StructLayout(LayoutKind.Sequential)]
        private struct Timespec { public long tv_sec; public long tv_nsec; }

        [DllImport("libc", EntryPoint = "clock_gettime", SetLastError = false)]
        private static extern int ClockGetTime(int clkId, out Timespec ts);

        private const int CLOCK_MONOTONIC = 1;

        private static long FrameStartTicks;
        private static double DrawMs, ReadMs, XferMs;

        // ── PM-0139 S1 分段埋点（env WPF_LINUX_S1_SPLIT=1，默认关；只读计数，不改渲染语义） ──
        private static int _split = -1;
        internal static bool SplitOn
        {
            get
            {
                if (_split < 0) _split = Environment.GetEnvironmentVariable("WPF_LINUX_S1_SPLIT") == "1" ? 1 : 0;
                return _split == 1;
            }
        }

        private static long TraversalTicks;   // RenderVisualTree 总墙钟（含分发 + 光栅）
        private static long ExecTicks;        // 顶层 Execute 总墙钟（含光栅）
        private static long CTicks;           // DrawPath / DrawText 光栅墙钟
        private static long FixedTicks;       // surface 创建 / Clear / Snapshot
        private static int ExecDepth;
        private static int Visuals;
        private static int DrawCalls;

        internal static long SplitT0() => SplitOn ? Stopwatch.GetTimestamp() : 0L;

        internal static bool BeginExecute()
        {
            if (!SplitOn) return false;
            ExecDepth++;
            return ExecDepth == 1;
        }

        internal static void EndExecute(long t0)
        {
            if (!SplitOn) return;
            if (ExecDepth > 0) ExecDepth--;
            if (t0 != 0L) ExecTicks += Stopwatch.GetTimestamp() - t0;
        }

        internal static void AddTraversal(long t0) { if (SplitOn && t0 != 0L) TraversalTicks += Stopwatch.GetTimestamp() - t0; }
        internal static void AddC(long t0) { if (SplitOn && t0 != 0L) CTicks += Stopwatch.GetTimestamp() - t0; }
        internal static void AddFixed(long t0) { if (SplitOn && t0 != 0L) FixedTicks += Stopwatch.GetTimestamp() - t0; }
        internal static void CountVisual() { if (SplitOn) Visuals++; }
        internal static void CountDrawCall() { if (SplitOn) DrawCalls++; }

        private static double TicksToMs(long ticks) => ticks * 1000.0 / Stopwatch.Frequency;

        internal static double ElapsedMs(long t0) =>
            (Stopwatch.GetTimestamp() - t0) * 1000.0 / Stopwatch.Frequency;

        internal static void BeginFrame()
        {
            if (!On) return;
            DrawMs = ReadMs = XferMs = 0;
            TraversalTicks = ExecTicks = CTicks = FixedTicks = 0;
            ExecDepth = 0; Visuals = 0; DrawCalls = 0;
            FrameStartTicks = Stopwatch.GetTimestamp();
        }

        internal static void NoteDraw()
        {
            if (!On) return;
            DrawMs = ElapsedMs(FrameStartTicks);
        }

        internal static void AddRead(double ms) { if (On) ReadMs += ms; }
        internal static void AddXfer(double ms) { if (On) XferMs += ms; }

        internal static void EndFrame(int w, int h, System.Collections.Generic.IReadOnlyList<MilRectI> damage, bool full)
        {
            if (!On) return;
            double total = ElapsedMs(FrameStartTicks);
            long tsUs = 0;
            if (ClockGetTime(CLOCK_MONOTONIC, out Timespec ts) == 0)
                tsUs = ts.tv_sec * 1000000L + ts.tv_nsec / 1000L;

            var sb = new StringBuilder(96);
            sb.Append("[PRESENT] ts_us=").Append(tsUs)
              .Append(" total_ms=").Append(total.ToString("F2"))
              .Append(" s1_draw_ms=").Append(DrawMs.ToString("F2"))
              .Append(" s2_readback_ms=").Append(ReadMs.ToString("F2"))
              .Append(" s3_xfer_ms=").Append(XferMs.ToString("F2"))
              .Append(" damage=");
            if (full || damage == null || damage.Count == 0)
            {
                sb.Append('0').Append(',').Append('0').Append(',').Append(w).Append(',').Append(h);
            }
            else
            {
                for (int i = 0; i < damage.Count; i++)
                {
                    if (i > 0) sb.Append(';');
                    MilRectI r = damage[i];
                    sb.Append(r.Left).Append(',').Append(r.Top).Append(',')
                      .Append(r.Width).Append(',').Append(r.Height);
                }
            }
            Console.Error.WriteLine(sb.ToString());
            if (SplitOn) WriteSplitLine(tsUs, w, h, full || damage == null || damage.Count == 0);
            Console.Error.Flush();
        }

        /// <summary>PM-0139：紧跟 [PRESENT]、复用同一个 tsUs 的 S1 分段行（门控关时零输出）。</summary>
        private static void WriteSplitLine(long tsUs, int w, int h, bool fullFrame)
        {
            double a = TicksToMs(TraversalTicks - ExecTicks);
            double b = TicksToMs(ExecTicks - CTicks);
            double c = TicksToMs(CTicks);
            double fixedMs = TicksToMs(FixedTicks);
            if (a < 0) a = 0;
            if (b < 0) b = 0;
            var sb = new StringBuilder(192);
            sb.Append("[S1_SPLIT] ts_us=").Append(tsUs)
              .Append(" a_ms=").Append(a.ToString("F2"))
              .Append(" b_ms=").Append(b.ToString("F2"))
              .Append(" c_ms=").Append(c.ToString("F2"))
              .Append(" fixed_ms=").Append(fixedMs.ToString("F2"))
              .Append(" visuals=").Append(Visuals)
              .Append(" drawcalls=").Append(DrawCalls)
              .Append(" view=").Append(ViewName())
              .Append(" content_state=").Append(fullFrame ? "full" : "dirty")
              .Append(" env_hash=").Append(EnvHash(w, h))
              .Append(" win_w=").Append(w)
              .Append(" win_h=").Append(h);
            Console.Error.WriteLine(sb.ToString());
        }

        private static string ViewName()
        {
            string v = Environment.GetEnvironmentVariable("WPF_LINUX_S1_VIEW");
            return string.IsNullOrEmpty(v) ? "unknown" : v;
        }

        /// <summary>8 位十六进制：影响分段/几何的环境与窗口尺寸指纹，混比能一眼看出来。</summary>
        private static string EnvHash(int w, int h)
        {
            string s = (Environment.GetEnvironmentVariable("WPF_LINUX_PRESENT3") ?? "?") + "|"
                + (Environment.GetEnvironmentVariable("WPF_LINUX_S1_SPLIT") ?? "?") + "|"
                + (Environment.GetEnvironmentVariable("WPF_LINUX_S1_VIEW") ?? "?") + "|"
                + (Environment.GetEnvironmentVariable("WPF_LINUX_UI_FONT") ?? "?") + "|"
                + (Environment.GetEnvironmentVariable("WPF_LINUX_MIL_TRACE") ?? "?") + "|"
                + (Environment.GetEnvironmentVariable("DISPLAY") ?? "?") + "|"
                + w.ToString() + "x" + h.ToString();
            uint hsh = 2166136261u;
            for (int i = 0; i < s.Length; i++) { hsh ^= s[i]; hsh *= 16777619u; }
            return hsh.ToString("x8");
        }
    }
}
