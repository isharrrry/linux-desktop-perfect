// Licensed to the .NET Foundation under one or more agreements.
//
// 【PM-0117 第十四批】帧差分求 damage（env `WPF_LINUX_DIFF_DAMAGE=1`，**默认关**）。
//
// ── 为什么要有它 ────────────────────────────────────────────────────────────
//   上游 damage 的唯一来源是 `HwndTarget.InvalidateRect(rcDirty)`，而它只在
//   **WM_PAINT 处理**里被调用；本端口从不推 WM_PAINT（第十四批诊断窗 `paint=0`），
//   所以 `target.PendingHasDamage` 恒为 false ⇒ `MilPresentation` 每帧都回退整帧
//   （诊断窗实测 134/135 帧 `forceFull=1`、`n=0`），600x518 整窗上屏 ⇒ 每帧约
//   20 个 X 请求，对应空闲 40.2 次/秒。
//
// ── 它做什么 ────────────────────────────────────────────────────────────────
//   在 present 之前把**本帧**与**上一帧的本地副本**逐像素比对，取全部变化像素的
//   外包矩形当 damage；面积超过窗口 60% 回退整帧；完全没有变化时返回 0，让调用方
//   **整帧不上屏**（这才是"空闲真的停下来"，不是限帧率）。
//
// ── 三条硬约束（第十四批定的）──────────────────────────────────────────────
//   1) **不新增 X 往返**：只读 `SKImage` 的 CPU 像素（与既有 `ReadFrame` 同一条
//      `ReadPixels`），不向 X server 发 `XGetImage`。
//   2) **包围盒必须覆盖全部变化像素**：逐行扫出首/末变化像素再取并集，不采样。
//   3) **缓冲区按窗口各一份**：状态挂在 `X11PresentationTarget` 实例上，不共用。
//
// ── 代价 ────────────────────────────────────────────────────────────────────
//   每窗常驻 2 份 `width*height*4` 缓冲（600x518 时约 2.5 MB）；每帧一次
//   `ReadPixels`（与整帧路径同量）+ 一次全窗比对（600x518 约 31 万像素/帧）。
//   默认关时零开销：`Enabled` 是静态只读布尔，AOT 会折叠掉整段。

using System;
using SkiaSharp;

namespace WpfGfx.Linux.Interop
{
    /// <summary>env 开关：`WPF_LINUX_DIFF_DAMAGE=1` 打开帧差分，缺省关。</summary>
    internal static class DiffDamage
    {
        private static readonly bool _enabled =
            Environment.GetEnvironmentVariable("WPF_LINUX_DIFF_DAMAGE") == "1";

        internal static bool Enabled => _enabled;
    }

    /// <summary>一个窗口一份的帧差分状态（上一帧副本 + 本帧副本）。</summary>
    internal sealed class DiffDamageState
    {
        /// <summary>整帧回退阈值：与 `MilPresentation` 的 CoverageLimit 一致。</summary>
        private const double CoverageLimit = 0.6;

        private byte[] _prev;
        private byte[] _cur;
        private int _w = -1, _h = -1;
        private bool _hasPrev;

        /// <summary>"无变化 ⇒ 整帧不上屏"的次数（诊断用）。</summary>
        internal long FramesUnchanged;
        /// <summary>走局部上屏的次数（诊断用）。</summary>
        internal long FramesPartial;
        /// <summary>回退整帧的次数（首帧/尺寸变化/面积过大/读像素失败）。</summary>
        internal long FramesFull;

        /// <summary>丢弃上一帧副本：下一次 Compute 必然整帧（窗口重建/尺寸变化时用）。</summary>
        internal void Invalidate() => _hasPrev = false;

        /// <summary>
        /// 比对本帧与上一帧。返回：<c>0</c>=无变化（调用方整帧不上屏）；
        /// <c>1</c>=有变化且 <paramref name="rect"/> 有效；<c>2</c>=回退整帧。
        /// </summary>
        internal unsafe int Compute(SKImage frame, int width, int height, out MilRectI rect)
        {
            rect = default;
            if (frame == null || width <= 0 || height <= 0) { FramesFull++; return 2; }
            Ensure(width, height);

            var info = new SKImageInfo(width, height, SKColorType.Rgba8888, SKAlphaType.Premul);
            fixed (byte* cur = _cur)
            {
                if (!frame.ReadPixels(info, (IntPtr)cur, width * 4, 0, 0))
                {
                    _hasPrev = false;
                    FramesFull++;
                    return 2;
                }
            }

            if (!_hasPrev)
            {
                Swap();
                _hasPrev = true;
                FramesFull++;
                return 2;
            }

            int changed = Diff(width, height, out rect);
            Swap();

            if (changed == 0) { FramesUnchanged++; return 0; }
            long area = (long)rect.Width * rect.Height;
            if (area > (long)((double)width * height * CoverageLimit)) { FramesFull++; return 2; }
            FramesPartial++;
            return 1;
        }

        private void Ensure(int width, int height)
        {
            if (_cur != null && _w == width && _h == height) return;
            int bytes = checked(width * height * 4);
            _prev = new byte[bytes];
            _cur = new byte[bytes];
            _w = width;
            _h = height;
            _hasPrev = false;
        }

        private void Swap()
        {
            byte[] t = _prev;
            _prev = _cur;
            _cur = t;
        }

        /// <summary>逐行比对 RGBA8888，取全部变化像素的外包矩形。</summary>
        private unsafe int Diff(int width, int height, out MilRectI rect)
        {
            rect = default;
            int minX = width, minY = height, maxX = -1, maxY = -1;
            fixed (byte* pa = _prev)
            fixed (byte* pb = _cur)
            {
                uint* a = (uint*)pa;
                uint* b = (uint*)pb;
                for (int y = 0; y < height; y++)
                {
                    uint* ra = a + (long)y * width;
                    uint* rb = b + (long)y * width;
                    int first = -1, last = -1;
                    for (int x = 0; x < width; x++)
                    {
                        if (ra[x] != rb[x]) { if (first < 0) first = x; last = x; }
                    }
                    if (first < 0) continue;
                    if (first < minX) minX = first;
                    if (last > maxX) maxX = last;
                    if (y < minY) minY = y;
                    maxY = y;
                }
            }
            if (maxX < 0) return 0;
            rect = new MilRectI(minX, minY, maxX + 1, maxY + 1);
            return 1;
        }
    }
}
