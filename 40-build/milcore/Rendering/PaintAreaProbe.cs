// 【PM-0116.6】每帧「光栅化面积 / 窗口面积」探针（env `WPF_LINUX_PAINT_AREA_DIAG`，默认关）。
//   只读：不改绘制、不改裁剪、不改调用次数与顺序；关着时除一次静态 bool 判断外零动作。
//
//   为什么按「面积之和」而不是「并集」：
//     Skia 的开销正比于**每一次绘制各自覆盖的像素数之和**——两块重叠的填充会被光栅化两遍。
//     并集只能回答"画布上哪些地方被动过"，会把重叠算成一份，从而低估真实工作量。
//
//   【本轮新增】按绘制命令聚合面积并对 top 10 排序（`[PAINT-TOP]`），回答
//     「6.3 倍 overdraw 是哪几次调用造成的、有没有整窗级别的重复填充」。
//     大肥鱼判据：若有整窗级的重复填充，砍掉它不改变像素结果、也没有漏画风险。
//
//   口径与已知偏差（如实写在这里，不做暗补）：
//     · 几何取 `path.Bounds`——椭圆/圆角的包围盒比实际墨迹略大，属上界；
//     · 图像取目标矩形，精确；
//     · 字形**不计面积**只计数：墨迹面积无法从指令流里低成本取得，硬按布局框计会放大一个数量级；
//       文字密集界面 sum_ratio 会偏小，判读时必须与 text_ops 一起看；
//     · 按命令聚合会把不同视觉、不同位置但**同名命令**的面积加在一起——这正是要看的
//       "同一类绘制重复了多少次"；要看单次最大面积用 max 列。
using System;
using System.Collections.Generic;
using SkiaSharp;

namespace WpfGfx.Linux.Rendering
{
    internal static class PaintAreaProbe
    {
        private const int MaxLogs = 300;
        private const int TopN = 10;
        private static readonly bool On = Environment.GetEnvironmentVariable("WPF_LINUX_PAINT_AREA_DIAG") != null;

        private struct Agg
        {
            public int Cnt;
            public double Area;
            public double Max;
        }

        private static readonly Dictionary<string, Agg> _aggs = new Dictionary<string, Agg>(32);

        private static int _w, _h;
        private static long _frames;
        private static long _geomOps, _imgOps, _textOps;
        private static double _geomArea, _imgArea;
        private static double _clearMs, _drawMs;
        private static long _clearT0, _drawT0;
        private static float _bx0, _by0, _bx1, _by1;
        private static int _bigOps;          // 单次覆盖 > 50% 窗口的绘制次数
        private static double _bigArea;
        private static int _lastW, _lastH, _sizeFrames;   // 每个尺寸各自数帧，供 top10 每尺寸前 3 帧打

        public static long Now() => System.Diagnostics.Stopwatch.GetTimestamp();

        public static double Ms(long t0) =>
            t0 == 0 ? 0.0 : (Now() - t0) * 1000.0 / System.Diagnostics.Stopwatch.Frequency;

        public static void Begin(int w, int h)
        {
            if (!On) return;
            _w = w < 1 ? 1 : w;
            _h = h < 1 ? 1 : h;
            _geomOps = _imgOps = _textOps = 0;
            _geomArea = _imgArea = 0;
            _bigOps = 0; _bigArea = 0;
            _clearMs = _drawMs = 0;
            _bx0 = float.MaxValue; _by0 = float.MaxValue;
            _bx1 = float.MinValue; _by1 = float.MinValue;
            _aggs.Clear();
            _clearT0 = Now();
            _drawT0 = 0;
        }

        public static void NoteClear()
        {
            if (!On) return;
            _clearMs = Ms(_clearT0);
            _drawT0 = Now();
        }

        private static SKRect Map(SKMatrix m, SKRect r)
        {
            SKPoint p0 = m.MapPoint(new SKPoint(r.Left, r.Top));
            SKPoint p1 = m.MapPoint(new SKPoint(r.Right, r.Top));
            SKPoint p2 = m.MapPoint(new SKPoint(r.Right, r.Bottom));
            SKPoint p3 = m.MapPoint(new SKPoint(r.Left, r.Bottom));
            float l = Math.Min(Math.Min(p0.X, p1.X), Math.Min(p2.X, p3.X));
            float t = Math.Min(Math.Min(p0.Y, p1.Y), Math.Min(p2.Y, p3.Y));
            float rr = Math.Max(Math.Max(p0.X, p1.X), Math.Max(p2.X, p3.X));
            float b = Math.Max(Math.Max(p0.Y, p1.Y), Math.Max(p2.Y, p3.Y));
            return new SKRect(l, t, rr, b);
        }

        private static void Extend(SKRect d)
        {
            if (d.Left < _bx0) _bx0 = d.Left;
            if (d.Top < _by0) _by0 = d.Top;
            if (d.Right > _bx1) _bx1 = d.Right;
            if (d.Bottom > _by1) _by1 = d.Bottom;
        }

        private static void NoteAgg(string tag, double area)
        {
            if (string.IsNullOrEmpty(tag)) tag = "(unknown)";
            _aggs.TryGetValue(tag, out Agg a);
            a.Cnt++;
            a.Area += area;
            if (area > a.Max) a.Max = area;
            _aggs[tag] = a;
        }

        private static void Note(string tag, SKRect local, SKMatrix ctm, bool image)
        {
            if (!On) return;
            if (!(local.Width > 0) || !(local.Height > 0)) return;
            SKRect d = Map(ctm, local);
            double area = (double)d.Width * d.Height;
            if (image) { ++_imgOps; _imgArea += area; }
            else { ++_geomOps; _geomArea += area; }
            double win = (double)_w * _h;
            if (win > 0 && area > win * 0.5) { ++_bigOps; _bigArea += area; }
            Extend(d);
            NoteAgg(tag, area);
        }

        public static void NoteGeom(string tag, SKRect local, SKMatrix ctm) => Note(tag, local, ctm, false);

        public static void NoteImage(string tag, SKRect local, SKMatrix ctm) => Note(tag, local, ctm, true);

        public static void NoteText()
        {
            if (On) ++_textOps;
        }

        public static void End()
        {
            if (!On) return;
            ++_frames;
            _drawMs = Ms(_drawT0);
            if (_frames > MaxLogs) return;

            double win = (double)_w * _h;
            double sum = _geomArea + _imgArea;
            double bbox = (_bx1 > _bx0 && _by1 > _by0) ? (double)(_bx1 - _bx0) * (_by1 - _by0) : 0.0;
            Console.Error.WriteLine(
                $"[PAINT-AREA] f={_frames} size={_w}x{_h} " +
                $"sum_ratio={(win > 0 ? sum / win : 0):F3} bbox_ratio={(win > 0 ? bbox / win : 0):F3} " +
                $"geom_ops={_geomOps} geom_area={(long)_geomArea} img_ops={_imgOps} img_area={(long)_imgArea} " +
                $"text_ops={_textOps} big_ops={_bigOps} big_area={(long)_bigArea} " +
                $"clear_ms={_clearMs:F2} draw_ms={_drawMs:F2}");

            if (_w != _lastW || _h != _lastH) { _lastW = _w; _lastH = _h; _sizeFrames = 0; }
            ++_sizeFrames;
            if (_sizeFrames > 3) return;   // top10 每个尺寸只打前 3 帧，免刷屏

            var list = new List<KeyValuePair<string, Agg>>(_aggs);
            list.Sort((a, b) => b.Value.Area.CompareTo(a.Value.Area));
            int n = Math.Min(TopN, list.Count);
            for (int i = 0; i < n; i++)
            {
                var kv = list[i];
                Console.Error.WriteLine(
                    $"[PAINT-TOP] f={_frames} rank={i + 1} tag={kv.Key} cnt={kv.Value.Cnt} " +
                    $"area={(long)kv.Value.Area} avg={(long)(kv.Value.Area / Math.Max(1, kv.Value.Cnt))} " +
                    $"max={(long)kv.Value.Max} sum_ratio={(win > 0 ? kv.Value.Area / win : 0):F3}");
            }
        }
    }
}
