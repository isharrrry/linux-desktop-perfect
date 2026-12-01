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
//   Jordi Mas i Hernadez <jordimash@gmail.com>
//
//

using System.ComponentModel;
using System.Runtime.InteropServices;
using System.Drawing.Imaging;
using System.Runtime.Serialization;

namespace System.Drawing
{
    public sealed partial class BufferedGraphics
    {
        private Rectangle size;
        private Bitmap membmp = null;
        private Graphics source = null;
        // 【X4】缓存缓冲的 owner（`BufferedGraphicsContext`）；临时缓冲/托管 Bitmap 路径为 null。
        private BufferedGraphicsContext _context;
        // true = 本对象负责释放 source/_shimBufferDc/membmp；缓存缓冲由 context 统一释放。
        private bool _ownsResources;

        // 【SCR-07 / c3】目标 DC 是 shim 的真 HDC 时，双缓冲不再用 `Bitmap`，
        //   而是用 shim 的**离屏 X11 Pixmap**（`CreateCompatibleDC`）。
        //   为什么：WinForms 的 ToolStrip/MenuStrip 绘制是「GDI 与 GDI+ 混用」——
        //     `OnPaint` 拿到 `e.GraphicsInternal`（本类的 Graphics），随后
        //     `DeviceContextHdcScope` 向它要 HDC、用 `BitBlt` 把菜单项位图贴回来。
        //   用 `Bitmap` 时那个 HDC 是 libgdiplus 的 `GpGraphics*` ⇒ shim 的 BitBlt 认不出
        //   ⇒ 菜单项文字画在 item pixmap 上却**永远贴不回主窗口**（实测：`DrawTextW`
        //   len=2 有调用、`[BITBLT]` 也调了，但帧里没有「文件」）。
        //   换成 shim Pixmap 后，Graphics 的 `_xDrawable` 就是这块 Pixmap ⇒
        //   `GetHdcContext()` 换回 shim HDC ⇒ BitBlt/GDI+ 落在同一个 surface 上，
        //   最后 `RenderInternal` 用 `BitBlt` 一次拷回窗口。
        private IntPtr _shimBufferDc = IntPtr.Zero;

        // 【X4】shim 离屏表面（`CreateCompatibleDC` + `Graphics.FromHdc`）的**唯一创建入口**：
        //   context 的缓存与新缓冲都走这里，避免两套资源创建代码漂移。失败返回 null（调用方
        //   自己回落到托管 Bitmap）。
        internal static Graphics TryCreateShimSurface(IntPtr targetDc, out IntPtr bufferDc)
        {
            bufferDc = IntPtr.Zero;
            if (targetDc == IntPtr.Zero || targetDc == (IntPtr)1) return null;
            if (WpfWin32Bridge.HwndOf(targetDc) == IntPtr.Zero) return null;
            IntPtr buf = UnsafeNativeMethods.CreateCompatibleDC(new HandleRef(null, targetDc));
            if (buf == IntPtr.Zero || buf == (IntPtr)1) return null;
            Graphics g = null;
            try { g = Graphics.FromHdc(buf); }
            catch { g = null; }
            if (g == null)
            {
                try { UnsafeNativeMethods.DeleteDC(new HandleRef(null, buf)); } catch { }
                return null;
            }
            bufferDc = buf;
            return g;
        }

        internal BufferedGraphics(Graphics targetGraphics, IntPtr targetDc, Rectangle targetRectangle)
        {
            _targetGraphics = targetGraphics;
            _targetDC = targetDc;
            size = targetRectangle;
            _ownsResources = true;

            IntPtr buf = IntPtr.Zero;
            Graphics g = targetGraphics == null ? TryCreateShimSurface(targetDc, out buf) : null;
            if (g != null)
            {
                _shimBufferDc = buf;
                source = g;
                TraceShimBuffer("new");
                return;
            }

            membmp = new Bitmap(size.Width, size.Height);
        }

        // 【X4】复用 context 缓存的 shim 表面：本包装对象只持有引用，不拥有资源
        //   （`_ownsResources=false`），Dispose 时把占用状态还给 context。
        internal BufferedGraphics(Graphics targetGraphics, IntPtr targetDc, Rectangle targetRectangle,
                                  Graphics sharedSource, IntPtr sharedBufferDc, BufferedGraphicsContext context)
        {
            _targetGraphics = targetGraphics;
            _targetDC = targetDc;
            size = targetRectangle;
            source = sharedSource;
            _shimBufferDc = sharedBufferDc;
            _context = context;
            _ownsResources = false;
            TraceShimBuffer("bind");
        }

        private void TraceShimBuffer(string what)
        {
            if (Environment.GetEnvironmentVariable("LDP_BG_TRACE") != "1") return;
            try
            {
                Console.Error.WriteLine("[BG] " + what + " shim buffer dc=0x" + _shimBufferDc.ToString("x")
                    + " size=" + size.Width + "x" + size.Height);
            }
            catch
            {
            }
        }

        public Graphics Graphics
        {
            get
            {
                if (source == null && membmp != null)
                {
                    source = Graphics.FromImage(membmp);
                }

                return source;
            }
        }

        // 【X4】幂等 Dispose：**先把字段清空**（第二次调用看到 null/Zero 直接返回），再在
        //   `try/finally` 里释放本对象拥有的资源。缓存缓冲只把「占用」还给 context，
        //   资源由 context 持有/复用——不能被这里的 Dispose 干掉。
        public void Dispose()
        {
            Graphics oldSource = source;
            Bitmap oldBitmap = membmp;
            IntPtr oldDc = _shimBufferDc;
            BufferedGraphicsContext ctx = _context;
            bool owns = _ownsResources;

            source = null;
            membmp = null;
            _shimBufferDc = IntPtr.Zero;
            _context = null;
            _ownsResources = false;
            _targetGraphics = null;

            try
            {
                if (ctx != null)
                {
                    ctx.ReleaseBuffer(this);
                    // 临时 manager（大缓冲）路径：context 只服务这一份缓冲，随它一起释放。
                    if (DisposeContext) ctx.Dispose();
                }
            }
            finally
            {
                if (owns)
                {
                    try
                    {
                        if (oldSource != null) oldSource.Dispose();
                    }
                    finally
                    {
                        try
                        {
                            if (oldDc != IntPtr.Zero) UnsafeNativeMethods.DeleteDC(new HandleRef(this, oldDc));
                        }
                        catch
                        {
                        }
                        try
                        {
                            if (oldBitmap != null) oldBitmap.Dispose();
                        }
                        catch
                        {
                        }
                    }
                }
            }
        }

        public void Render(Graphics target)
        {
            if (target == null)
                return;

            if (_shimBufferDc != IntPtr.Zero)
            {
                // 【SCR-07 / c3】Pixmap → 目标 Graphics 的 HDC（同一个 shim surface 时是 XCopyArea）。
                // 【X4】两条 X 连接不共享输出缓冲：拷走之前必须把 GDI+ 侧最后一笔显式刷出去，
                //   否则最后几笔可能还在 libgdiplus 的缓冲里、没落到 Pixmap 上。
                try { if (source != null) source.Flush(); } catch { }
                try
                {
                    IntPtr hdc = target.GetHdc();
                    try
                    {
                        SafeNativeMethods.BitBlt(new HandleRef(target, hdc), size.X, size.Y,
                                                 size.Width, size.Height,
                                                 new HandleRef(this, _shimBufferDc), 0, 0, 0x00CC0020);
                    }
                    finally { target.ReleaseHdc(hdc); }
                }
                catch { }
                return;
            }

            target.DrawImage(membmp, size);
        }

        // 【K-332】**暂不实现** `RenderInternal`（K-331 的尝试导致段错误）。
        //   试过的实现：
        //     `using (Graphics g = Graphics.FromHdc(refTargetDC.Handle)) Render(g);`
        //   ⇒ **进程直接 core dump**（日志只有 1 行就 SIGSEGV）。
        //   原因（推测）：`refTargetDC.Handle` 在 Unix 上不是有效的 `GpGraphics*`
        //   （它是 Win32 HDC 语义的句柄，可能为 0 或别的指针），`FromHdc` 拿它去解引用就崩。
        //   **⇒ 这条路需要先查清 `refTargetDC.Handle` 在 Unix 上的实际值，才能安全实现。**
        //   在此之前保持抛异常（WinForms 会捕获，走 `DEFPAINT` 兜底，至少画面可见）。
        // 【K-341】真正的实现 —— WinForms 双缓冲合成（K-330/K-338 定位的最后一环）。
        //   背景：`Control.PaintBackground` 走 `BufferedGraphicsContext.Allocate(IntPtr, Rectangle)`
        //   ⇒ `_targetGraphics = null` ⇒ `Render()` 只能调本方法（传的是伪 HDC `0x1`）。
        //   原实现是字面 throw ⇒ 每个控件每次绘制抛 `NotImplementedException`（实测 4 个）。
        //
        //   实现方式：**不再尝试 `Graphics.FromHdc(0x1)`**（那会解引用地址 1 ⇒ SIGSEGV，K-332 实测），
        //   而是用 `LockBits` 拿 `membmp` 的像素，经 shim 的 `WpfLinuxWin32_DrawImage`
        //   用 `XPutImage` **一次贴到屏幕**（K-340 已实现该 API）。
        [DllImport("USER32.dll", EntryPoint = "WpfLinuxWin32_DrawImage")]
        private static extern int NativeDrawImage(IntPtr hdc, int x, int y, int w, int h,
                                                  IntPtr bgra, int stride);

        // 判断位图是否有"实质内容"：抽样扫一遍，只要有一个像素的 A 通道非 0 就算有。
        //   为什么抽样：640x460 = 29 万像素，全扫不慢但没必要；每 7x7 取一个点已经足够判断
        //   "这是不是一张空图"（`BufferedGraphics` 的成员位图如果没被画过就是全 0）。
        private static unsafe bool BitmapHasContent(BitmapData data, int w, int h)
        {
            byte* p0 = (byte *)data.Scan0;
            for (int y = 0; y < h; y += 7) {
                byte *row = p0 + y * data.Stride;
                for (int x = 0; x < w; x += 7) {
                    if (row[x * 4 + 3] != 0) return true;    // A != 0
                }
            }
            return false;
        }

        private void RenderInternal(HandleRef refTargetDC)
        {
            if (refTargetDC.Handle == IntPtr.Zero)
                throw new NotImplementedException();

            // 【SCR-07 / c3】shim Pixmap 缓冲：一次 BitBlt 拷回目标 HDC（XCopyArea）。
            if (_shimBufferDc != IntPtr.Zero)
            {
                if (size.Width <= 0 || size.Height <= 0) return;
                if (Environment.GetEnvironmentVariable("LDP_BG_TRACE") == "1") {
                    try { Console.Error.WriteLine("[BG] RenderInternal(shim) hdc=0x" + refTargetDC.Handle.ToString("x")
                            + " size=" + size.Width + "x" + size.Height); } catch { }
                }
                // 【X4】同 Render：先 Flush（GDI+ 输出缓冲 → Pixmap），再 XCopyArea。
                try { if (source != null) source.Flush(); } catch { }
                SafeNativeMethods.BitBlt(refTargetDC, size.X, size.Y, size.Width, size.Height,
                                         new HandleRef(this, _shimBufferDc), 0, 0, 0x00CC0020);
                return;
            }

            if (membmp == null)
                throw new NotImplementedException();
            if (Environment.GetEnvironmentVariable("LDP_BG_TRACE") == "1") {
                try { Console.Error.WriteLine("[BG] RenderInternal hdc=0x" + refTargetDC.Handle.ToString("x")
                        + " size=" + membmp.Width + "x" + membmp.Height); } catch { }
            }
            int w = membmp.Width, h = membmp.Height;
            if (w <= 0 || h <= 0) return;
            BitmapData data = null;
            try {
                data = membmp.LockBits(new Rectangle(0, 0, w, h),
                                       ImageLockMode.ReadOnly, PixelFormat.Format32bppArgb);
                if (data == null || data.Scan0 == IntPtr.Zero) throw new NotImplementedException();
                // 【K-358】**先判断 `membmp` 是否有内容** ——
                //   实测（K-355）：不判断就直接贴，会把 `DEFPAINT` 兜底画的控件背景+标题**覆盖成空白**
                //   （截图从原版的 7046 字节掉到 921 字节）。那是"擦掉别人画的东西"。
                //   ⇒ 只在 `membmp` **确实有非零像素**时才贴；全零（全透明/未初始化）就跳过，
                //     让 `DEFPAINT` 的兜底内容保留。
                if (!BitmapHasContent(data, w, h)) {
                    if (Environment.GetEnvironmentVariable("LDP_BG_TRACE") == "1") {
                        try { Console.Error.WriteLine("[BG] membmp 全零，跳过贴图（保留 DEFPAINT 兜底）"); } catch { }
                    }
                    return;
                }
                NativeDrawImage(refTargetDC.Handle, 0, 0, w, h, data.Scan0, data.Stride);
            } finally {
                if (data != null) membmp.UnlockBits(data);
            }
        }
    }
}
