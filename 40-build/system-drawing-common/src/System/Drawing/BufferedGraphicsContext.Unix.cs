// Licensed to the .NET Foundation under one or more agreements.
// See the LICENSE file in the project root for more information.
//
// Copyright (C) 2005 Novell, Inc (http://www.novell.com)
//
// Permission is hereby granted, free of charge, to any person obtaining
// a copy of this software and associated documentation files (the
// "Software"), to deal in the Software without restriction, including
// without limitation the rights to use, copy, modify, merge, publish,
// distribute, sublicense, and/or sell copies of the Software, and to
// permit persons to whom the Software is furnished to do so, subject to
// the following conditions:
//
// The above copyright notice and this permission notice shall be
// included in all copies or substantial portions of the Software.
//
// THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND,
// EXPRESS OR IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF
// MERCHANTABILITY, FITNESS FOR A PARTICULAR PURPOSE AND
// NONINFRINGEMENT. IN NO EVENT SHALL THE AUTHORS OR COPYRIGHT HOLDERS BE
// LIABLE FOR ANY CLAIM, DAMAGES OR OTHER LIABILITY, WHETHER IN AN ACTION
// OF CONTRACT, TORT OR OTHERWISE, ARISING FROM, OUT OF OR IN CONNECTION
// WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE SOFTWARE.
//
// Authors:
//
//   Jordi Mas i Hernandez <jordimash@gmail.com>
//
//

using System.ComponentModel;
using System.Runtime.InteropServices;
using System.Runtime.Serialization;

namespace System.Drawing
{
    public sealed partial class BufferedGraphicsContext : IDisposable
    {
        // 【X4】缓冲复用：WinForms 每次 `OnPaint` 都会 `Allocate` + `Dispose`，原来每次都
        //   新建一整套 X/GDI+ 资源（`CreateCompatibleDC` + `Graphics.FromHdc`），Dispose 又
        //   全部拆掉。这里按 `(targetDC, 尺寸)` 缓存一份 shim 离屏表面：
        //     · 命中 ⇒ 返回一个只持有引用、不拥有资源的新 `BufferedGraphics`（便宜）；
        //     · 未命中/尺寸变化 ⇒ 只在这里重建一次；
        //     · 并发（同一 context 被两个线程同时 Allocate）⇒ 第二个走临时缓冲，不碰缓存。
        //   `BufferedGraphics.Dispose()` 通过 `ReleaseBuffer` 把占用状态还回来。
        private readonly object _cacheLock = new object();
        private Graphics _cacheSource;
        private IntPtr _cacheDc;
        private IntPtr _cacheTargetDc;
        private Size _cacheSize;
        private bool _busy;
        private bool _invalidateWhenFree;

        private BufferedGraphics AllocBuffer(Graphics targetGraphics, IntPtr targetDC, Rectangle targetRectangle)
        {
            // 托管 Bitmap 路径（targetGraphics != null）没有昂贵的 X 资源，保持旧行为。
            if (targetGraphics != null)
                return new BufferedGraphics(targetGraphics, targetDC, targetRectangle);

            lock (_cacheLock)
            {
                // 缓存已被占用：用临时缓冲（不缓存），避免两个包装对象共享同一绘图表面。
                if (_busy)
                    return new BufferedGraphics(targetGraphics, targetDC, targetRectangle);

                _busy = true;
                if (_cacheDc != IntPtr.Zero && _cacheTargetDc == targetDC && _cacheSize == targetRectangle.Size)
                {
                    Trace("cache hit dc=0x" + _cacheDc.ToString("x") + " size=" + _cacheSize.Width + "x" + _cacheSize.Height);
                    return new BufferedGraphics(targetGraphics, targetDC, targetRectangle,
                                                _cacheSource, _cacheDc, this);
                }

                // 目标/尺寸变了：旧的先拆（此刻没有别的包装对象持有它）。
                if (_cacheDc != IntPtr.Zero)
                    Trace("cache replace old=0x" + _cacheDc.ToString("x") + " new_size="
                        + targetRectangle.Width + "x" + targetRectangle.Height);
                DisposeCacheLocked();
                IntPtr dc;
                Graphics g = BufferedGraphics.TryCreateShimSurface(targetDC, out dc);
                if (g == null)
                {
                    _busy = false;   // 不是 shim HDC（伪 DC/托管 Bitmap 路径）：不缓存
                    return new BufferedGraphics(targetGraphics, targetDC, targetRectangle);
                }
                _cacheSource = g;
                _cacheDc = dc;
                _cacheTargetDc = targetDC;
                _cacheSize = targetRectangle.Size;
                Trace("cache create dc=0x" + dc.ToString("x") + " size=" + _cacheSize.Width + "x" + _cacheSize.Height);
                return new BufferedGraphics(targetGraphics, targetDC, targetRectangle,
                                            _cacheSource, _cacheDc, this);
            }
        }

        // 由 `BufferedGraphics.Dispose()` 调用：归还缓存占用；若 context 在占用期间被
        //   Dispose/Invalidate，则在这里补做真正的释放。
        internal void ReleaseBuffer(BufferedGraphics buffer)
        {
            lock (_cacheLock)
            {
                _busy = false;
                if (_invalidateWhenFree)
                {
                    _invalidateWhenFree = false;
                    DisposeCacheLocked();
                }
            }
        }

        private static void Trace(string msg)
        {
            if (Environment.GetEnvironmentVariable("LDP_BG_TRACE") != "1") return;
            try { Console.Error.WriteLine("[BG] " + msg); } catch { }
        }

        // 调用方必须已持 `_cacheLock`。
        private void DisposeCacheLocked()
        {
            Graphics source = _cacheSource;
            IntPtr dc = _cacheDc;
            _cacheSource = null;
            _cacheDc = IntPtr.Zero;
            _cacheTargetDc = IntPtr.Zero;
            _cacheSize = Size.Empty;
            if (source != null)
            {
                try { source.Dispose(); } catch { }
            }
            if (dc != IntPtr.Zero)
            {
                try { UnsafeNativeMethods.DeleteDC(new HandleRef(this, dc)); } catch { }
            }
        }

        private void Dispose(bool disposing)
        {
            lock (_cacheLock)
            {
                if (_busy) _invalidateWhenFree = true;   // 还有人用：等 ReleaseBuffer 再拆
                else DisposeCacheLocked();
            }
        }

        public void Invalidate()
        {
            lock (_cacheLock)
            {
                if (_busy) _invalidateWhenFree = true;
                else DisposeCacheLocked();
            }
        }
    }
}
