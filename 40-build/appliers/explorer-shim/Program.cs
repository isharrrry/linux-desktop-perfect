// PM-0119 applier：把 SourceTree 的「资源管理器」调用从 Windows 的 `explorer.exe`
//   改到 Linux shim（`wpf-explorer-shim`），其余 IL 一字不动。
//
// 为什么只换字面量、不改方法体：
//   `ShowPathInExplorer` 的方法体是（IL 实测，30 条指令）：
//     FileExists(path) ? Process.Start("explorer.exe", "/select, \"" + path + "\"")
//                      : DirectoryExists(path) ? Process.Start("explorer.exe", path) : ret
//   两处调用共用同一个 `ldstr "explorer.exe"` 字面量。把这两条 ldstr 换成 shim 的绝对路径，
//   进程启动、异常传播（ENOENT/EACCES 仍会抛给调用方）全部保持原语义 —— 失败不静默。
//
// 三级降级不在 IL 里：由 `wpf-explorer-shim` 脚本按
//   FileManager1.ShowItems → nautilus --select → xdg-open <dir> 依次降级，全失败退出 1。
//
// 用法：
//   explorer-shim-patcher <dll> <shim 绝对路径> [--dump]
//   PATCH_RESOLVE_DIRS=/path/a:/path/b   # Cecil 写盘时解析依赖用（实测缺 TaskDialog 会抛）
//
// 退出码：0 = 成功或已是目标状态；3 = 字面量结构不符；4 = 找不到方法；5 = 模块内另有引用。

using System;
using System.Linq;
using Mono.Cecil;
using Mono.Cecil.Cil;

internal static class P
{
    private const string TypeName = "WindowsOSHelper";
    private const string MethodName = "ShowPathInExplorer";
    private const string WindowsExe = "explorer.exe";

    private static int Main(string[] args)
    {
        if (args.Length < 2)
        {
            Console.Error.WriteLine("用法: explorer-shim-patcher <dll> <shim 绝对路径> [--dump]");
            return 2;
        }

        string dll = args[0];
        string shim = args[1];
        bool dump = args.Length > 2 && args[2] == "--dump";

        var resolver = new DefaultAssemblyResolver();
        resolver.AddSearchDirectory(System.IO.Path.GetDirectoryName(System.IO.Path.GetFullPath(dll)));
        string extra = Environment.GetEnvironmentVariable("PATCH_RESOLVE_DIRS");
        if (!string.IsNullOrEmpty(extra))
        {
            foreach (string dir in extra.Split(':'))
                if (dir.Length > 0 && System.IO.Directory.Exists(dir))
                    resolver.AddSearchDirectory(dir);
        }

        using var asm = AssemblyDefinition.ReadAssembly(dll, new ReaderParameters
        {
            ReadWrite = false,
            InMemory = true,
            AssemblyResolver = resolver,
        });

        MethodDefinition target = null;
        foreach (var t in asm.MainModule.Types.SelectMany(AllTypes))
        {
            if (t.Name != TypeName) continue;
            foreach (var m in t.Methods)
                if (m.Name == MethodName && m.HasBody) target = m;
        }

        if (target == null)
        {
            Console.Error.WriteLine($"FAIL 找不到 {TypeName}::{MethodName}");
            return 4;
        }

        Console.WriteLine($"FOUND {target.DeclaringType.FullName}::{target.Name} instrs={target.Body.Instructions.Count}");
        if (dump)
            foreach (var i in target.Body.Instructions) Console.WriteLine("  " + i);

        int alreadyShim = 0, windowsRefs = 0;
        foreach (var i in target.Body.Instructions)
        {
            if (i.OpCode != OpCodes.Ldstr) continue;
            if (i.Operand is string s && s == shim) ++alreadyShim;
            if (i.Operand is string w && w == WindowsExe) ++windowsRefs;
        }
        Console.WriteLine($"ldstr shim={alreadyShim} explorer.exe={windowsRefs}");

        if (dump) return 0;

        if (windowsRefs == 0 && alreadyShim == 2)
        {
            Console.WriteLine("ALREADY_PATCHED");
            return 0;
        }
        if (windowsRefs != 2 || alreadyShim != 0)
        {
            Console.Error.WriteLine($"FAIL 字面量结构不符（explorer.exe={windowsRefs} shim={alreadyShim}），拒绝改写");
            return 3;
        }

        int otherRefs = 0;
        foreach (var t in asm.MainModule.Types.SelectMany(AllTypes))
        {
            if (t.Name == TypeName) continue;
            foreach (var m in t.Methods)
            {
                if (!m.HasBody) continue;
                foreach (var i in m.Body.Instructions)
                    if (i.OpCode == OpCodes.Ldstr && i.Operand is string s && s == WindowsExe) ++otherRefs;
            }
        }
        if (otherRefs != 0)
        {
            Console.Error.WriteLine($"FAIL 模块内另有 {otherRefs} 处 explorer.exe 字面量（不在 {TypeName}::{MethodName}），需人工确认");
            return 5;
        }

        foreach (var i in target.Body.Instructions)
            if (i.OpCode == OpCodes.Ldstr && i.Operand is string s && s == WindowsExe)
                i.Operand = shim;
        Console.WriteLine("-> 替换 2 处 ldstr");

        string tmp = dll + ".tmp";
        asm.Write(tmp);
        asm.Dispose();
        System.IO.File.Move(tmp, dll, true);
        Console.WriteLine("written");
        return 0;
    }

    private static System.Collections.Generic.IEnumerable<TypeDefinition> AllTypes(TypeDefinition t)
    {
        yield return t;
        foreach (var n in t.NestedTypes.SelectMany(AllTypes)) yield return n;
    }
}
