// Licensed to the .NET Foundation under one or more agreements.
// The .NET Foundation licenses this file to you under the MIT license.
// See the LICENSE file in the project root for more information.

using System.ComponentModel;
using System.Drawing.Drawing2D;
using System.Drawing.Text;
using System.Runtime.InteropServices;
using Gdip = System.Drawing.SafeNativeMethods.Gdip;

namespace System.Drawing
{
    /// <summary>
    /// Encapsulates a GDI+ drawing surface.
    /// </summary>
    public sealed partial class Graphics : MarshalByRefObject, IDisposable, IDeviceContext
    {
        /// <summary>
        /// Handle to native DC - obtained from the GDI+ graphics object. We need to cache it to implement
        /// IDeviceContext interface.
        /// </summary>
        private IntPtr _nativeHdc;

        /// <summary>
        /// Handle to native GDI+ graphics object. This object is created on demand.
        /// </summary>
        internal IntPtr NativeGraphics { get; private set; }

        /// <summary>
        /// 【SCR-07 / c3】本 Graphics 绑定的 X11 Drawable（Window 或 Pixmap）；0 = 不绑（位图/离屏 GDI+）。
        /// 记它的目的：libgdiplus 的 `GdipGetDC` 返回的是 `GpGraphics*` 本身（实测），
        /// 不是 shim 能识别的 HDC ⇒ GDI 绘制（`TextRenderer`/`ControlPaint`）会静默落空。
        /// 有了 drawable 就能向 shim 换回真正绑定同一 surface 的 HDC。
        /// </summary>
        private IntPtr _xDrawable;

        /// <summary>
        /// 【SCR-07 / c3】`_nativeHdc` 是否来自 shim（`WpfLinuxWin32_HdcForDrawable`）。
        /// shim 的 HDC 由 shim 的句柄表管理，**不能**交给 `GdipReleaseDC` 释放。
        /// </summary>
        private bool _shimHdc;

        /// <summary>
        /// 【K-1530】最近一次交给调用方的 shim HDC —— clip 投影的清除簿记。
        /// `ReleaseHdcCtx()` 没有句柄入参，靠它记住要清哪一个（`ReleaseHdc(hdc)` 用入参）。
        /// </summary>
        private IntPtr _shimHdcLast;

        public Region Clip
        {
            get
            {
                var region = new Region();
                int status = Gdip.GdipGetClip(new HandleRef(this, NativeGraphics), new HandleRef(region, region.NativeRegion));
                Gdip.CheckStatus(status);

                return region;
            }
            set => SetClip(value, CombineMode.Replace);
        }

        public RectangleF ClipBounds
        {
            get
            {
                Gdip.CheckStatus(Gdip.GdipGetClipBounds(new HandleRef(this, NativeGraphics), out RectangleF rect));
                return rect;
            }
        }

        /// <summary>
        /// Gets or sets the <see cref='Drawing2D.CompositingMode'/> associated with this <see cref='Graphics'/>.
        /// </summary>
        public CompositingMode CompositingMode
        {
            get
            {
                Gdip.CheckStatus(Gdip.GdipGetCompositingMode(new HandleRef(this, NativeGraphics), out CompositingMode mode));
                return mode;
            }
            set
            {
                if (value < CompositingMode.SourceOver || value > CompositingMode.SourceCopy)
                    throw new InvalidEnumArgumentException(nameof(value), (int)value, typeof(CompositingMode));

                Gdip.CheckStatus(Gdip.GdipSetCompositingMode(new HandleRef(this, NativeGraphics), value));
            }
        }

        public CompositingQuality CompositingQuality
        {
            get
            {
                Gdip.CheckStatus(Gdip.GdipGetCompositingQuality(new HandleRef(this, NativeGraphics), out CompositingQuality cq));
                return cq;
            }
            set
            {
                if (value < CompositingQuality.Invalid || value > CompositingQuality.AssumeLinear)
                    throw new InvalidEnumArgumentException(nameof(value), (int)value, typeof(CompositingQuality));

                Gdip.CheckStatus(Gdip.GdipSetCompositingQuality(new HandleRef(this, NativeGraphics), value));
            }
        }

        public float DpiX
        {
            get
            {
                Gdip.CheckStatus(Gdip.GdipGetDpiX(new HandleRef(this, NativeGraphics), out float dpi));
                return dpi;
            }
        }

        public float DpiY
        {
            get
            {
                Gdip.CheckStatus(Gdip.GdipGetDpiY(new HandleRef(this, NativeGraphics), out float dpi));
                return dpi;
            }
        }

        /// <summary>
        /// Gets or sets the interpolation mode associated with this Graphics.
        /// </summary>
        public InterpolationMode InterpolationMode
        {
            get
            {
                Gdip.CheckStatus(Gdip.GdipGetInterpolationMode(new HandleRef(this, NativeGraphics), out InterpolationMode mode));
                return mode;
            }
            set
            {
                if (value < InterpolationMode.Invalid || value > InterpolationMode.HighQualityBicubic)
                    throw new InvalidEnumArgumentException(nameof(value), (int)value, typeof(InterpolationMode));

                // GDI+ interprets the value of InterpolationMode and sets a value accordingly.
                // Libgdiplus does not, so do this manually here.
                switch (value)
                {
                    case InterpolationMode.Default:
                    case InterpolationMode.Low:
                        value = InterpolationMode.Bilinear;
                        break;
                    case InterpolationMode.High:
                        value = InterpolationMode.HighQualityBicubic;
                        break;
                    case InterpolationMode.Invalid:
                        throw new ArgumentException(SR.GdiplusInvalidParameter);
                    default:
                        break;
                }

                Gdip.CheckStatus(Gdip.GdipSetInterpolationMode(new HandleRef(this, NativeGraphics), value));
            }
        }

        public bool IsClipEmpty
        {
            get
            {
                Gdip.CheckStatus(Gdip.GdipIsClipEmpty(new HandleRef(this, NativeGraphics), out bool isEmpty));
                return isEmpty;
            }
        }

        public bool IsVisibleClipEmpty
        {
            get
            {
                Gdip.CheckStatus(Gdip.GdipIsVisibleClipEmpty(new HandleRef(this, NativeGraphics), out bool isEmpty));
                return isEmpty;
            }
        }

        public float PageScale
        {
            get
            {
                Gdip.CheckStatus(Gdip.GdipGetPageScale(new HandleRef(this, NativeGraphics), out float scale));
                return scale;
            }
            set
            {
                // Libgdiplus doesn't perform argument validation, so do this here for compatability.
                if (value <= 0 || value > 1000000032)
                    throw new ArgumentException(SR.GdiplusInvalidParameter);

                Gdip.CheckStatus(Gdip.GdipSetPageScale(new HandleRef(this, NativeGraphics), value));
            }
        }

        public GraphicsUnit PageUnit
        {
            get
            {
                Gdip.CheckStatus(Gdip.GdipGetPageUnit(new HandleRef(this, NativeGraphics), out GraphicsUnit unit));
                return unit;
            }
            set
            {
                if (value < GraphicsUnit.World || value > GraphicsUnit.Millimeter)
                    throw new InvalidEnumArgumentException(nameof(value), (int)value, typeof(GraphicsUnit));

                // GDI+ doesn't allow GraphicsUnit.World as a valid value for PageUnit.
                // Libgdiplus doesn't perform argument validation, so do this here.
                if (value == GraphicsUnit.World)
                    throw new ArgumentException(SR.GdiplusInvalidParameter);

                Gdip.CheckStatus(Gdip.GdipSetPageUnit(new HandleRef(this, NativeGraphics), value));
            }
        }

        public PixelOffsetMode PixelOffsetMode
        {
            get
            {
                Gdip.CheckStatus(Gdip.GdipGetPixelOffsetMode(new HandleRef(this, NativeGraphics), out PixelOffsetMode mode));
                return mode;
            }
            set
            {
                if (value < PixelOffsetMode.Invalid || value > PixelOffsetMode.Half)
                    throw new InvalidEnumArgumentException(nameof(value), unchecked((int)value), typeof(PixelOffsetMode));

                // GDI+ doesn't allow PixelOffsetMode.Invalid as a valid value for PixelOffsetMode.
                // Libgdiplus doesn't perform argument validation, so do this here.
                if (value == PixelOffsetMode.Invalid)
                    throw new ArgumentException(SR.GdiplusInvalidParameter);

                Gdip.CheckStatus(Gdip.GdipSetPixelOffsetMode(new HandleRef(this, NativeGraphics), value));
            }
        }

        public Point RenderingOrigin
        {
            get
            {
                Gdip.CheckStatus(Gdip.GdipGetRenderingOrigin(new HandleRef(this, NativeGraphics), out int x, out int y));
                return new Point(x, y);
            }
            set
            {
                Gdip.CheckStatus(Gdip.GdipSetRenderingOrigin(new HandleRef(this, NativeGraphics), value.X, value.Y));
            }
        }

        public SmoothingMode SmoothingMode
        {
            get
            {
                Gdip.CheckStatus(Gdip.GdipGetSmoothingMode(new HandleRef(this, NativeGraphics), out SmoothingMode mode));
                return mode;
            }
            set
            {
                if (value < SmoothingMode.Invalid || value > SmoothingMode.AntiAlias)
                    throw new InvalidEnumArgumentException(nameof(value), unchecked((int)value), typeof(SmoothingMode));

                // GDI+ interprets the value of SmoothingMode and sets a value accordingly.
                // Libgdiplus does not, so do this manually here.
                switch (value)
                {
                    case SmoothingMode.Default:
                    case SmoothingMode.HighSpeed:
                        value = SmoothingMode.None;
                        break;
                    case SmoothingMode.HighQuality:
                        value = SmoothingMode.AntiAlias;
                        break;
                    case SmoothingMode.Invalid:
                        throw new ArgumentException(SR.GdiplusInvalidParameter);
                    default:
                        break;
                }

                Gdip.CheckStatus(Gdip.GdipSetSmoothingMode(new HandleRef(this, NativeGraphics), value));
            }
        }

        public int TextContrast
        {
            get
            {
                Gdip.CheckStatus(Gdip.GdipGetTextContrast(new HandleRef(this, NativeGraphics), out int textContrast));
                return textContrast;
            }
            set
            {
                Gdip.CheckStatus(Gdip.GdipSetTextContrast(new HandleRef(this, NativeGraphics), value));
            }
        }

        /// <summary>
        /// Gets or sets the rendering mode for text associated with this <see cref='Graphics'/>.
        /// </summary>
        public TextRenderingHint TextRenderingHint
        {
            get
            {
                Gdip.CheckStatus(Gdip.GdipGetTextRenderingHint(new HandleRef(this, NativeGraphics), out TextRenderingHint hint));
                return hint;
            }
            set
            {
                if (value < TextRenderingHint.SystemDefault || value > TextRenderingHint.ClearTypeGridFit)
                    throw new InvalidEnumArgumentException(nameof(value), unchecked((int)value), typeof(TextRenderingHint));

                Gdip.CheckStatus(Gdip.GdipSetTextRenderingHint(new HandleRef(this, NativeGraphics), value));
            }
        }

        /// <summary>
        /// Gets or sets the world transform for this <see cref='Graphics'/>.
        /// </summary>
        public Matrix Transform
        {
            get
            {
                var matrix = new Matrix();
                Gdip.CheckStatus(Gdip.GdipGetWorldTransform(
                    new HandleRef(this, NativeGraphics), new HandleRef(matrix, matrix.NativeMatrix)));

                return matrix;
            }
            set
            {
                Gdip.CheckStatus(Gdip.GdipSetWorldTransform(
                    new HandleRef(this, NativeGraphics), new HandleRef(value, value.NativeMatrix)));
            }
        }

        public IntPtr GetHdc()
        {
            IntPtr hdc = IntPtr.Zero;
            // 【SCR-07 / c3】绑了 X11 drawable 就返回 shim 的 HDC（GDI 落同一 surface）。
            //   修前这里只会走 `GdipGetDC` ⇒ 拿到 libgdiplus 的 `GpGraphics*` ⇒ shim 不认。
            if (_xDrawable != IntPtr.Zero)
            {
                IntPtr shimHdc = WpfWin32Bridge.HdcForDrawable(_xDrawable);
                if (shimHdc != IntPtr.Zero)
                {
                    _nativeHdc = shimHdc;
                    _shimHdc = true;
                    ApplyShimHdcClip(shimHdc);   // 【K-1530】交出 HDC 前把轴对齐 clip 投影到 shim
                    return shimHdc;
                }
            }
            _shimHdc = false;
            // 【ACC-028 / K-026 诊断】确认真的走到 GdipGetDC（下一轮可删）
            try { System.IO.File.AppendAllText("/tmp/getHdc.log", "[Graphics.GetHdc] native=" + NativeGraphics.ToString("x") + "\n"); } catch { }
            Console.Error.WriteLine("[Graphics.GetHdc] 调 GdipGetDC, nativeGraphics=" + NativeGraphics.ToString("x"));
            Console.Error.Flush();
            try
            {
                Gdip.CheckStatus(Gdip.GdipGetDC(new HandleRef(this, NativeGraphics), out hdc));
            }
            catch (Exception ex)
            {
                // 【ACC-028 / K-153】不让 `GetHdc` 抛。
                //   背景（FirstChanceException 实测，/tmp/wfb-ex2.log）：
                //   `ButtonBaseAdapter.ColorOptions.Calculate()`
                //     → `DeviceContextExtensions.ToHdcScope(...)`
                //     → `DeviceContextHdcScope..ctor(...)`
                //     → `IHdcContext.GetHdc()` → 本方法 → `EntryPointNotFoundException`
                //   → `Control.PaintWithErrorHandling` 的 catch 里
                //     `SetState(States.ExceptionWhilePainting, true)` ⇒ **之后所有 WM_PAINT 开头就 return**
                //   ⇒ 整个窗口永久空白（K-152 已确认 Form 的 paintBackground 也是 false）。
                //   本机 libgdiplus 有 `GdipGetDC` 的 T 符号，但走的是 NativeLibrary 手动绑定，
                //   拿不到入口就抛 "Entry point was not found."。
                //   ⇒ 这里返回 0：`DeviceContextHdcScope` 会退到 GDI+/Graphics 路径，不再污染
                //     `ExceptionWhilePainting` 状态。
                if (Environment.GetEnvironmentVariable("WPF_LINUX_KEY_DIAG") != null)
                {
                    Console.Error.WriteLine("[Graphics.GetHdc] GdipGetDC 失败(" + ex.GetType().Name + ") ⇒ 返回 0");
                    Console.Error.Flush();
                }
                _nativeHdc = IntPtr.Zero;
                return IntPtr.Zero;
            }
            Console.Error.WriteLine("[Graphics.GetHdc] 返回 hdc=" + hdc.ToString("x"));
            Console.Error.Flush();

            _nativeHdc = hdc; // need to cache the hdc to be able to release with a call to IDeviceContext.ReleaseHdc().
            return _nativeHdc;
        }

        [EditorBrowsable(EditorBrowsableState.Advanced)]

        // ══ 【K-305】为「Windows Forms 自绘」补齐 GDI+ 上下文接口的**占位实现** ═══════
        //   背景：WinForms 的 `Control.PaintBackColor` 会走 `DeviceContextHdcScope..ctor`，
        //   要求 `Graphics` 实现 `System.Drawing.IGraphicsContextInfo`（GdiPlus 里的 internal 接口）。
        //   直接实现不了（类型 internal、且 .NET 不允许给已有类型追加接口）。
        //   做法：**在源码里用占位类型写方法**（编译器生成正确的元数据签名），
        //   再由 `40-build/appliers/` 的 Cecil 脚本把占位类型的 TypeRef **重定向**到官方类型。
        //   关键：签名 blob 只记 TypeDefOrRef 索引，不记字段 ⇒ 重定向后签名就是官方的。
        internal global::System.ValueTuple<LdpPlaceholders.GpHdcStub, int> GetHdcContext(LdpPlaceholders.GpApplyGraphicsStub apply, bool alwaysSaveState)
        {
            // 【SCR-07 / c3】有 X11 drawable 时返回 **shim 的真 HDC**（与 libgdiplus 的 Graphics 同 surface）；
            //   没有（位图/离屏）才退回 NativeGraphics（行为与修前一致）。
            IntPtr shimHdc = WpfWin32Bridge.HdcForDrawable(_xDrawable);
            if (shimHdc != global::System.IntPtr.Zero) ApplyShimHdcClip(shimHdc);   // 【K-1530】
            return new global::System.ValueTuple<LdpPlaceholders.GpHdcStub, int>(
                new LdpPlaceholders.GpHdcStub { Value = shimHdc != global::System.IntPtr.Zero ? shimHdc : NativeGraphics }, 0);
        }

        internal global::System.IntPtr GetPointerGpGraphics()
        {
            return NativeGraphics;
        }

        internal LdpPlaceholders.GpHdcStub GetHdcCtx()
        {
            // 【SCR-07 / c3】同 GetHdcContext：drawable 可用就换成 shim HDC。
            IntPtr shimHdc = WpfWin32Bridge.HdcForDrawable(_xDrawable);
            if (shimHdc != global::System.IntPtr.Zero) ApplyShimHdcClip(shimHdc);   // 【K-1530】
            return new LdpPlaceholders.GpHdcStub { Value = shimHdc != global::System.IntPtr.Zero ? shimHdc : NativeGraphics };
        }

        internal void ReleaseHdcCtx()
        {
            ClearShimHdcClip();   // 【K-1530】对应 GetHdcCtx：ClearShimHdcClip 无入参时用 _shimHdcLast
        }

        /// <summary>
        /// 【K-1530】把 GDI+ 侧的 clip 投影到 shim 的 HDC（`WpfLinuxWin32_SetHdcClipRect`）。
        ///
        /// 背景：`GetHdc*` 在绑了 X11 drawable 时换回 **shim 的真 HDC**，GDI 绘制
        /// （`TextRenderer`/`ControlPaint`）走 shim 的 X 连接与 GC，而 libgdiplus 的 clip
        /// 只作用于 GDI+ 绘制 ⇒ 混用时 GDI 侧会画到 clip 外（K-1530）。
        ///
        /// 口径（只多画、不少画）：
        /// · `Clip` 的包围盒取自 `ClipBounds`（`GdipGetClipBounds` —— 与 `Clip.GetBounds()`
        ///   同一读数，但少一次 `Region` 分配）；只取**轴对齐包围盒** ⇒ 只可能比真 clip 大
        ///   （只多画、不少画）；
        /// · **恒等 transform**：`ClipBounds` 就是设备坐标（世界 = 设备），floor/ceil 后直接投影；
        /// · **非恒等 transform**（平移/旋转/缩放/错切）：本机 libgdiplus 实测 `ClipBounds` 是
        ///   **世界坐标**（`TranslateTransform(30,40)` 后 `SetClip(50,50,80,40)` 仍读回同一个矩形）
        ///   ⇒ 把四个角经当前世界变换矩阵映射到设备坐标，再取**轴对齐包围盒**（floor/ceil 向外
        ///   取整）作为 shim 的 clip 矩形下传。这是**包围盒近似，不是精确仿射**：旋转/错切时
        ///   包围盒比真 clip 多出四角外的一圈（只多画、不会少画）；GDI 侧的线条/文字本身仍不带
        ///   几何变换 ⇒ 这一层只把越界范围收进包围盒，不等价于 GDI+ 的精确裁剪。
        ///   诊断行（`LDP_SDC_HDC_DIAG=1`）固定带 `transform 近似` 字样；
        /// · libgdiplus 用超大矩形表示"无裁剪"（实测 (-4194304,-4194304,8388608,8388608)）
        ///   ⇒ 判为无裁剪，不往 GC 上挂 65535×65535；空 clip（X 矩形表达不了"什么都不画"）
        ///   同样退化为清空（此时 GDI 侧可能多画）并写明；
        /// · 矩阵读数失败 / 映射出非有限值 / 包围盒大到 X 表达不了 ⇒ 退化为"无裁剪"（只多画）；
        /// · 任何读数/绑定异常都**不**让 `GetHdc` 抛（ACC-028 / K-153 的教训），只记诊断。
        /// </summary>
        private void ApplyShimHdcClip(IntPtr hdc)
        {
            _shimHdcLast = hdc;
            RectangleF b;
            try { b = ClipBounds; }
            catch
            {
                // 读数不可用（EntryPointNotFound 等）⇒ 不裁剪：只多画、不少画
                WpfWin32Bridge.ClearHdcClip(hdc);
                K1530Diag("clip 读数失败 ⇒ 未投影（按无裁剪处理，只多画不少画）");
                return;
            }
            // libgdiplus 的"无裁剪"= 超大矩形（见上）；空 clip 也无法用 X 矩形表达
            if (b.Width >= 1e6f || b.Height >= 1e6f || b.X <= -1e6f || b.Y <= -1e6f)
            {
                WpfWin32Bridge.ClearHdcClip(hdc);
                K1530Diag("clip=无裁剪（超大矩形）⇒ ClearHdcClip");
                return;
            }
            if (b.Width <= 0 || b.Height <= 0)
            {
                WpfWin32Bridge.ClearHdcClip(hdc);
                K1530Diag("clip 为空（X 矩形表达不了空裁剪）⇒ ClearHdcClip，GDI 侧可能多画");
                return;
            }

            // 世界 → 设备：`ClipBounds` 是世界坐标；恒等时世界 = 设备，非恒等时按四角映射取包围盒
            bool approx = false;
            double[] m = null;
            try
            {
                using (Matrix xf = Transform)
                {
                    if (!xf.IsIdentity)
                    {
                        float[] e = xf.Elements;
                        m = new double[6];
                        for (int i = 0; i < 6; i++) m[i] = e[i];
                        approx = true;
                    }
                }
            }
            catch
            {
                WpfWin32Bridge.ClearHdcClip(hdc);
                K1530Diag("transform 读数失败 ⇒ 未投影（按无裁剪处理，只多画不少画）");
                return;
            }

            double x0, y0, x1, y1;
            if (!approx)
            {
                x0 = b.X; y0 = b.Y; x1 = b.Right; y1 = b.Bottom;
            }
            else
            {
                // 四角映射（System.Drawing 的行向量约定：x' = x*m11 + y*m21 + dx，y' = x*m12 + y*m22 + dy）
                double m11 = m[0], m12 = m[1], m21 = m[2], m22 = m[3], dx = m[4], dy = m[5];
                double[] cx = { b.Left, b.Right, b.Left, b.Right };
                double[] cy = { b.Top, b.Top, b.Bottom, b.Bottom };
                x0 = double.MaxValue; y0 = double.MaxValue;
                x1 = double.MinValue; y1 = double.MinValue;
                for (int i = 0; i < 4; i++)
                {
                    double px = cx[i] * m11 + cy[i] * m21 + dx;
                    double py = cx[i] * m12 + cy[i] * m22 + dy;
                    if (!double.IsFinite(px) || !double.IsFinite(py))
                    {
                        WpfWin32Bridge.ClearHdcClip(hdc);
                        K1530Diag("transform 近似 ⇒ 角点非有限值，退化为无裁剪（只多画不少画）");
                        return;
                    }
                    if (px < x0) x0 = px;
                    if (py < y0) y0 = py;
                    if (px > x1) x1 = px;
                    if (py > y1) y1 = py;
                }
            }

            // X 矩形能表达的范围有限（shim 侧按 16 位夹紧）：远到/大到表达不了就退化为"无裁剪"，
            // 方向始终是"多画"而不是"少画"
            if (x0 <= -1e6 || y0 <= -1e6 || x1 >= 1e6 || y1 >= 1e6)
            {
                WpfWin32Bridge.ClearHdcClip(hdc);
                K1530Diag(approx ? "transform 近似 ⇒ 包围盒超出可表达范围，退化为无裁剪（只多画不少画）"
                                 : "clip 超出可表达范围 ⇒ ClearHdcClip");
                return;
            }

            // 取整方向：左上 floor、右下 ceil ⇒ 投影矩形是包围盒的**超集**
            int x = (int)Math.Floor(x0);
            int y = (int)Math.Floor(y0);
            int w = (int)Math.Ceiling(x1) - x;
            int h = (int)Math.Ceiling(y1) - y;
            if (w <= 0 || h <= 0)
            {
                WpfWin32Bridge.ClearHdcClip(hdc);
                K1530Diag(approx ? "transform 近似 ⇒ 包围盒退化为空，ClearHdcClip（GDI 侧可能多画）"
                                 : "clip 为空（X 矩形表达不了空裁剪）⇒ ClearHdcClip，GDI 侧可能多画");
                return;
            }
            WpfWin32Bridge.SetHdcClipRect(hdc, x, y, w, h);
            if (approx)
                K1530Diag("transform 近似（四角经世界变换取轴对齐包围盒，非精确仿射）⇒ clip=(" +
                          x + "," + y + " " + w + "x" + h + ") m=(" +
                          m[0].ToString("0.###") + "," + m[1].ToString("0.###") + "," +
                          m[2].ToString("0.###") + "," + m[3].ToString("0.###") + "," +
                          m[4].ToString("0.###") + "," + m[5].ToString("0.###") + ")");
            else
                K1530Diag("clip 已投影 rect=(" + x + "," + y + " " + w + "x" + h + ")");
        }

        /// <summary>
        /// 【K-1530】清掉投影到 shim HDC 的 clip。`ReleaseHdc*`/`Dispose` 必须调：
        /// shim 的 HDC（及其 GC）按 drawable **复用**，clip 是 GC 状态，不清就会泄漏给下一次绘制。
        /// </summary>
        private void ClearShimHdcClip(IntPtr hdc)
        {
            if (hdc == global::System.IntPtr.Zero) return;
            WpfWin32Bridge.ClearHdcClip(hdc);
            if (_shimHdcLast == hdc) _shimHdcLast = global::System.IntPtr.Zero;
        }

        private void ClearShimHdcClip() => ClearShimHdcClip(_shimHdcLast);

        private static int _k1530DiagCount;

        /// <summary>【K-1530】诊断开关 `LDP_SDC_HDC_DIAG=1`；限流 50 行（绘制热路径，不刷日志）。</summary>
        private static void K1530Diag(string msg)
        {
            if (Environment.GetEnvironmentVariable("LDP_SDC_HDC_DIAG") == null) return;
            if (_k1530DiagCount++ >= 50) return;
            try { Console.Error.WriteLine("[SDC/K-1530] " + msg); Console.Error.Flush(); } catch { }
        }
        public void ReleaseHdc(IntPtr hdc) => ReleaseHdcInternal(hdc);

        public void ReleaseHdc() => ReleaseHdcInternal(_nativeHdc);

        /// <summary>
        /// Forces immediate execution of all operations currently on the stack.
        /// </summary>
        public void Flush() => Flush(FlushIntention.Flush);

        /// <summary>
        /// Forces execution of all operations currently on the stack.
        /// </summary>
        public void Flush(FlushIntention intention)
        {
            Gdip.CheckStatus(Gdip.GdipFlush(new HandleRef(this, NativeGraphics), intention));
            FlushCore();
        }

        public void SetClip(Graphics g) => SetClip(g, CombineMode.Replace);

        public void SetClip(Graphics g, CombineMode combineMode)
        {
            if (g == null)
                throw new ArgumentNullException(nameof(g));

            Gdip.CheckStatus(Gdip.GdipSetClipGraphics(
                new HandleRef(this, NativeGraphics),
                new HandleRef(g, g.NativeGraphics),
                combineMode));
        }

        public void SetClip(Rectangle rect) => SetClip(rect, CombineMode.Replace);

        public void SetClip(Rectangle rect, CombineMode combineMode)
        {
            Gdip.CheckStatus(Gdip.GdipSetClipRectI(
                new HandleRef(this, NativeGraphics),
                rect.X, rect.Y, rect.Width, rect.Height,
                combineMode));
        }

        public void SetClip(RectangleF rect) => SetClip(rect, CombineMode.Replace);

        public void SetClip(RectangleF rect, CombineMode combineMode)
        {
            Gdip.CheckStatus(Gdip.GdipSetClipRect(
                new HandleRef(this, NativeGraphics),
                rect.X, rect.Y, rect.Width, rect.Height,
                combineMode));
        }

        public void SetClip(GraphicsPath path) => SetClip(path, CombineMode.Replace);

        public void SetClip(GraphicsPath path, CombineMode combineMode)
        {
            if (path == null)
                throw new ArgumentNullException(nameof(path));

            Gdip.CheckStatus(Gdip.GdipSetClipPath(
                new HandleRef(this, NativeGraphics),
                new HandleRef(path, path._nativePath),
                combineMode));
        }

        public void SetClip(Region region, CombineMode combineMode)
        {
            if (region == null)
                throw new ArgumentNullException(nameof(region));

            Gdip.CheckStatus(Gdip.GdipSetClipRegion(
                new HandleRef(this, NativeGraphics),
                new HandleRef(region, region.NativeRegion),
                combineMode));
        }

        public void IntersectClip(Rectangle rect)
        {
            Gdip.CheckStatus(Gdip.GdipSetClipRectI(
                new HandleRef(this, NativeGraphics),
                rect.X, rect.Y, rect.Width, rect.Height,
                CombineMode.Intersect));
        }

        public void IntersectClip(RectangleF rect)
        {
            Gdip.CheckStatus(Gdip.GdipSetClipRect(
                new HandleRef(this, NativeGraphics),
                rect.X, rect.Y, rect.Width, rect.Height,
                CombineMode.Intersect));
        }

        public void IntersectClip(Region region)
        {
            if (region == null)
                throw new ArgumentNullException(nameof(region));

            Gdip.CheckStatus(Gdip.GdipSetClipRegion(
                new HandleRef(this, NativeGraphics),
                new HandleRef(region, region.NativeRegion),
                CombineMode.Intersect));
        }

        public void ExcludeClip(Rectangle rect)
        {
            Gdip.CheckStatus(Gdip.GdipSetClipRectI(
                new HandleRef(this, NativeGraphics),
                rect.X, rect.Y, rect.Width, rect.Height,
                CombineMode.Exclude));
        }

        public void ExcludeClip(Region region)
        {
            if (region == null)
                throw new ArgumentNullException(nameof(region));

            Gdip.CheckStatus(Gdip.GdipSetClipRegion(
                new HandleRef(this, NativeGraphics),
                new HandleRef(region, region.NativeRegion),
                CombineMode.Exclude));
        }

        public void ResetClip()
        {
            Gdip.CheckStatus(Gdip.GdipResetClip(new HandleRef(this, NativeGraphics)));
        }

        public void TranslateClip(float dx, float dy)
        {
            Gdip.CheckStatus(Gdip.GdipTranslateClip(new HandleRef(this, NativeGraphics), dx, dy));
        }

        public void TranslateClip(int dx, int dy)
        {
            Gdip.CheckStatus(Gdip.GdipTranslateClip(new HandleRef(this, NativeGraphics), dx, dy));
        }

        public bool IsVisible(int x, int y) => IsVisible(new Point(x, y));

        public bool IsVisible(Point point)
        {
            Gdip.CheckStatus(Gdip.GdipIsVisiblePointI(
                new HandleRef(this, NativeGraphics),
                point.X, point.Y,
                out bool isVisible));

            return isVisible;
        }

        public bool IsVisible(float x, float y) => IsVisible(new PointF(x, y));

        public bool IsVisible(PointF point)
        {
            Gdip.CheckStatus(Gdip.GdipIsVisiblePoint(
                new HandleRef(this, NativeGraphics),
                point.X, point.Y,
                out bool isVisible));

            return isVisible;
        }

        public bool IsVisible(int x, int y, int width, int height)
        {
            return IsVisible(new Rectangle(x, y, width, height));
        }

        public bool IsVisible(Rectangle rect)
        {
            Gdip.CheckStatus(Gdip.GdipIsVisibleRectI(
                new HandleRef(this, NativeGraphics),
                rect.X, rect.Y, rect.Width, rect.Height,
                out bool isVisible));

            return isVisible;
        }

        public bool IsVisible(float x, float y, float width, float height)
        {
            return IsVisible(new RectangleF(x, y, width, height));
        }

        public bool IsVisible(RectangleF rect)
        {
            Gdip.CheckStatus(Gdip.GdipIsVisibleRect(
                new HandleRef(this, NativeGraphics),
                rect.X, rect.Y, rect.Width, rect.Height,
                out bool isVisible));

            return isVisible;
        }

        /// <summary>
        /// Resets the world transform to identity.
        /// </summary>
        public void ResetTransform()
        {
            Gdip.CheckStatus(Gdip.GdipResetWorldTransform(new HandleRef(this, NativeGraphics)));
        }

        /// <summary>
        /// Multiplies the <see cref='Matrix'/> that represents the world transform and <paramref name="matrix"/>.
        /// </summary>
        public void MultiplyTransform(Matrix matrix) => MultiplyTransform(matrix, MatrixOrder.Prepend);

        /// <summary>
        /// Multiplies the <see cref='Matrix'/> that represents the world transform and <paramref name="matrix"/>.
        /// </summary>
        public void MultiplyTransform(Matrix matrix, MatrixOrder order)
        {
            if (matrix == null)
                throw new ArgumentNullException(nameof(matrix));

            // Multiplying the transform by a disposed matrix is a nop in GDI+, but throws
            // with the libgdiplus backend. Simulate a nop for compatability with GDI+.
            if (matrix.NativeMatrix == IntPtr.Zero)
                return;

            Gdip.CheckStatus(Gdip.GdipMultiplyWorldTransform(
                new HandleRef(this, NativeGraphics), new HandleRef(matrix, matrix.NativeMatrix), order));
        }

        public void TranslateTransform(float dx, float dy) => TranslateTransform(dx, dy, MatrixOrder.Prepend);

        public void TranslateTransform(float dx, float dy, MatrixOrder order)
        {
            Gdip.CheckStatus(Gdip.GdipTranslateWorldTransform(new HandleRef(this, NativeGraphics), dx, dy, order));
        }

        public void ScaleTransform(float sx, float sy) => ScaleTransform(sx, sy, MatrixOrder.Prepend);

        public void ScaleTransform(float sx, float sy, MatrixOrder order)
        {
            Gdip.CheckStatus(Gdip.GdipScaleWorldTransform(new HandleRef(this, NativeGraphics), sx, sy, order));
        }

        public void RotateTransform(float angle) => RotateTransform(angle, MatrixOrder.Prepend);

        public void RotateTransform(float angle, MatrixOrder order)
        {
            Gdip.CheckStatus(Gdip.GdipRotateWorldTransform(new HandleRef(this, NativeGraphics), angle, order));
        }
    }

// ══ 【K-305】占位类型（由 Cecil 脚本重定向 TypeRef 到官方类型）═══════════════
//   `GpHdcStub`   → `Windows.Win32.Graphics.Gdi.HDC`            (System.Private.Windows.Core)
//   `GpApplyGraphicsStub` → `System.Drawing.ApplyGraphicsProperties` (System.Private.Windows.GdiPlus)
namespace LdpPlaceholders
{
    internal struct GpHdcStub
    {
        public global::System.IntPtr Value;
    }

    internal enum GpApplyGraphicsStub
    {
        None = 0,
    }
}
}
