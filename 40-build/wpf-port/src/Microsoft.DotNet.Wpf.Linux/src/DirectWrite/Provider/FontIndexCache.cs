// PM-0281（B15-S4-T）—— 字体索引磁盘缓存（只解决"每次启动全量 open/读取系统字体"）。
//
// 【缓存什么】每个字体文件 (path, size, mtime) + 每个面的启动期索引元数据：
//   faceIndex / family / subFamily / postScript / weight / width / slant / nameId=1 本地化名。
//   不缓存 SKTypeface、不缓存度量与字形 —— 那些仍在真正需要时（LinuxFont.Typeface /
//   LinuxFontFace.OpenType 首次访问）按原路径懒构造，语义与改动前一致。
//
// 【失效条件（写死）】格式版本（Magic）+ 文件 size + mtime(UTC ticks)。
//   缓存缺失/损坏/版本不符/任何异常 → 返回 null → 调用方回退全量枚举（不崩）。
using System;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using System.Text;

namespace MS.Internal.Text.TextInterface.Linux
{
    internal sealed class CachedFace
    {
        internal int FaceIndex, Weight, Width, Slant;
        internal string Family = string.Empty, SubFamily = string.Empty, PostScript = string.Empty;
        internal Dictionary<CultureInfo, string> FamilyNames;
    }

    internal sealed class CachedFile
    {
        internal long Size, MTimeTicks;
        internal List<CachedFace> Faces = new List<CachedFace>();
    }

    internal static class FontIndexCache
    {
        private const string Magic = "LDPFONTIDX\t1";
        private static readonly Encoding Utf8 = new UTF8Encoding(false);

        /// <summary>缓存文件路径：$LDP_FONTINDEX_CACHE 优先，其次 $XDG_CACHE_HOME/ldp/，再次 ~/.cache/ldp/。</summary>
        internal static string CachePath()
        {
            string p = Environment.GetEnvironmentVariable("LDP_FONTINDEX_CACHE");
            if (!string.IsNullOrEmpty(p)) return p;
            string cache = Environment.GetEnvironmentVariable("XDG_CACHE_HOME");
            if (string.IsNullOrEmpty(cache))
            {
                string home = Environment.GetEnvironmentVariable("HOME");
                if (string.IsNullOrEmpty(home)) return null;
                cache = Path.Combine(home, ".cache");
            }
            return Path.Combine(cache, "ldp", "fontindex-v1.tsv");
        }

        /// <summary>size+mtime 未变 ⇒ 该文件可整文件跳过 open/读取。</summary>
        internal static bool UpToDate(CachedFile cf, string path)
        {
            try
            {
                var fi = new FileInfo(path);
                return fi.Exists && fi.Length == cf.Size && fi.LastWriteTimeUtc.Ticks == cf.MTimeTicks;
            }
            catch (Exception) { return false; }
        }

        internal static void FillStamp(string path, CachedFile cf)
        {
            var fi = new FileInfo(path);
            cf.Size = fi.Length;
            cf.MTimeTicks = fi.LastWriteTimeUtc.Ticks;
        }

        internal static Dictionary<string, CachedFile> Load()
        {
            try
            {
                string path = CachePath();
                if (path == null || !File.Exists(path)) return null;
                string[] lines = File.ReadAllLines(path, Utf8);
                if (lines.Length == 0 || lines[0] != Magic) return null;

                var map = new Dictionary<string, CachedFile>(StringComparer.Ordinal);
                CachedFile cur = null;
                for (int i = 1; i < lines.Length; i++)
                {
                    string[] c = lines[i].Split('\t');
                    if (c.Length >= 4 && c[0] == "F")
                    {
                        string file = Dec(c[1]);
                        cur = new CachedFile { Size = long.Parse(c[2], CultureInfo.InvariantCulture),
                                               MTimeTicks = long.Parse(c[3], CultureInfo.InvariantCulture) };
                        map[file] = cur;
                    }
                    else if (c.Length >= 9 && c[0] == "A" && cur != null)
                    {
                        var f = new CachedFace
                        {
                            FaceIndex = int.Parse(c[1], CultureInfo.InvariantCulture),
                            Weight = int.Parse(c[2], CultureInfo.InvariantCulture),
                            Width = int.Parse(c[3], CultureInfo.InvariantCulture),
                            Slant = int.Parse(c[4], CultureInfo.InvariantCulture),
                            Family = Dec(c[5]), SubFamily = Dec(c[6]), PostScript = Dec(c[7]),
                            FamilyNames = DecNames(Dec(c[8])),
                        };
                        cur.Faces.Add(f);
                    }
                    else return null;   // 任何结构不符都按损坏处理
                }
                return map;
            }
            catch (Exception) { return null; }
        }

        /// <summary>原子写（temp+rename）；失败静默（缓存是优化，不是功能）。</summary>
        internal static void Save(Dictionary<string, CachedFile> map)
        {
            string tmp = null;
            try
            {
                string path = CachePath();
                if (path == null || map == null) return;
                string dir = Path.GetDirectoryName(path);
                if (!string.IsNullOrEmpty(dir)) Directory.CreateDirectory(dir);
                tmp = path + "." + Guid.NewGuid().ToString("N") + ".tmp";
                using (var w = new StreamWriter(tmp, false, Utf8))
                {
                    w.WriteLine(Magic);
                    foreach (KeyValuePair<string, CachedFile> kv in map)
                    {
                        w.WriteLine("F\t" + Enc(kv.Key) + "\t" + kv.Value.Size.ToString(CultureInfo.InvariantCulture)
                                    + "\t" + kv.Value.MTimeTicks.ToString(CultureInfo.InvariantCulture));
                        foreach (CachedFace f in kv.Value.Faces)
                            w.WriteLine("A\t" + f.FaceIndex + "\t" + f.Weight + "\t" + f.Width + "\t" + f.Slant
                                        + "\t" + Enc(f.Family) + "\t" + Enc(f.SubFamily) + "\t" + Enc(f.PostScript)
                                        + "\t" + Enc(EncNames(f.FamilyNames)));
                    }
                }
                File.Move(tmp, path, overwrite: true);
            }
            catch (Exception)
            {
                try { if (File.Exists(tmp)) File.Delete(tmp); }
                catch (Exception) { }
            }
        }

        private static string Enc(string s) => s == null ? string.Empty : Convert.ToBase64String(Utf8.GetBytes(s));
        private static string Dec(string s) => string.IsNullOrEmpty(s) ? string.Empty : Utf8.GetString(Convert.FromBase64String(s));

        // 本地化名：每行 "LCID=值"（值可含任意字符，外层已 base64）。
        private static string EncNames(Dictionary<CultureInfo, string> names)
        {
            if (names == null || names.Count == 0) return string.Empty;
            var sb = new StringBuilder();
            foreach (KeyValuePair<CultureInfo, string> kv in names)
            {
                if (sb.Length > 0) sb.Append('\n');
                sb.Append(kv.Key.LCID.ToString(CultureInfo.InvariantCulture)).Append('=').Append(kv.Value);
            }
            return sb.ToString();
        }

        private static Dictionary<CultureInfo, string> DecNames(string s)
        {
            var map = new Dictionary<CultureInfo, string>();
            if (string.IsNullOrEmpty(s)) return map;
            foreach (string line in s.Split('\n'))
            {
                int eq = line.IndexOf('=');
                if (eq <= 0) continue;
                CultureInfo ci;
                try { ci = new CultureInfo(int.Parse(line.Substring(0, eq), CultureInfo.InvariantCulture)); }
                catch (Exception) { ci = CultureInfo.InvariantCulture; }
                map[ci] = line.Substring(eq + 1);
            }
            return map;
        }
    }
}
