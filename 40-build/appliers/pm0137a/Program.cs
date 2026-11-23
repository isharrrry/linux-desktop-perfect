using Mono.Cecil;
using Mono.Cecil.Cil;

// pm0137a-patcher <in.dll> <out.dll> [dry]
// PM-0137a (plan B): FileHelper.OpenFile - skip the doomed Process.Start(file) attempt
// and let the existing xdg-open fallback run. Two opcodes change, nothing else.
internal static class P
{
    private const string TypeName = "SourceTree.Utils.FileHelper";
    private const string MethodName = "OpenFile";

    private static IEnumerable<TypeDefinition> All(IEnumerable<TypeDefinition> ts)
    {
        foreach (var t in ts) { yield return t; foreach (var n in All(t.NestedTypes)) yield return n; }
    }

    private static string Dump(MethodBody b, int i)
    {
        var il = b.Instructions;
        if (i < 0 || i >= il.Count) return "  " + i + " OUT_OF_RANGE";
        var ins = il[i];
        return "  " + i + "@IL_" + ins.Offset.ToString("x4") + " " + ins.OpCode
            + (ins.Operand == null ? "" : " " + ins.Operand);
    }

    private static int Main(string[] a)
    {
        if (a.Length < 2) { Console.WriteLine("usage: pm0137a-patcher <in.dll> <out.dll> [dry]"); return 2; }
        string inDll = a[0], outDll = a[1];
        bool dry = a.Length > 2 && a[2] == "dry";

        var asm = AssemblyDefinition.ReadAssembly(inDll);
        var mod = asm.MainModule;
        var type = All(mod.Types).FirstOrDefault(t => t.FullName == TypeName);
        if (type == null) { Console.WriteLine("TYPE_MISSING " + TypeName); return 3; }
        var ms = type.Methods.Where(m => m.Name == MethodName).ToList();
        if (ms.Count != 1) { Console.WriteLine("METHOD_COUNT " + ms.Count); return 4; }
        var m = ms[0];
        if (!m.HasBody) { Console.WriteLine("NO_BODY"); return 5; }

        var body = m.Body;
        var il = body.Instructions;
        int handlersBefore = body.ExceptionHandlers.Count;

        Console.WriteLine("BEFORE il=" + il.Count + " handlers=" + handlersBefore + " maxstack=" + body.MaxStackSize);
        for (int i = 6; i <= 14; i++) Console.WriteLine(Dump(body, i));

        int bad = 0;
        Action<int, Code, string> need = (idx, code, what) =>
        {
            if (idx >= il.Count) { Console.WriteLine("PRECOND_FAIL out_of_range " + idx + " (" + what + ")"); bad++; return; }
            if (il[idx].OpCode.Code != code) { Console.WriteLine("PRECOND_FAIL " + what + ": idx " + idx + " is " + il[idx].OpCode + ", want " + code); bad++; }
        };
        need(7, Code.Ldc_I4_0, "flag init");
        need(10, Code.Ldarg_1, "push path");
        need(11, Code.Call, "doomed exec");
        need(12, Code.Pop, "pop result");
        need(30, Code.Brfalse_S, "flag test");
        if (il.Count != 67) { Console.WriteLine("PRECOND_FAIL il_count=" + il.Count + " want 67"); bad++; }
        if (il[11].OpCode.Code == Code.Call)
        {
            var mr = il[11].Operand as MethodReference;
            if (mr == null || mr.Name != "Start" || mr.DeclaringType.FullName != "System.Diagnostics.Process" || mr.Parameters.Count != 1)
            { Console.WriteLine("PRECOND_FAIL operand=" + il[11].Operand); bad++; }
            else Console.WriteLine("PRECOND target=" + mr.DeclaringType.FullName + "::" + mr.Name + " params=" + mr.Parameters.Count);
        }
        if (bad != 0) { Console.WriteLine("PRECOND_FAIL_COUNT " + bad); return 7; }
        Console.WriteLine("PRECOND_OK");

        if (dry) { Console.WriteLine("DRY_RUN_NOTHING_WRITTEN"); return 0; }

        il[7].OpCode = OpCodes.Ldc_I4_1;
        il[11].OpCode = OpCodes.Nop;
        il[11].Operand = null;
        asm.Write(outDll);

        var chk = AssemblyDefinition.ReadAssembly(outDll);
        var ct = All(chk.MainModule.Types).First(t => t.FullName == TypeName);
        var cm = ct.Methods.First(x => x.Name == MethodName);
        var ci = cm.Body.Instructions;
        Console.WriteLine("AFTER  il=" + ci.Count + " handlers=" + cm.Body.ExceptionHandlers.Count + " maxstack=" + cm.Body.MaxStackSize);
        for (int i = 6; i <= 14; i++) Console.WriteLine(Dump(cm.Body, i));

        int fail = 0;
        if (ci.Count != il.Count) { Console.WriteLine("VERIFY_FAIL il_count " + ci.Count); fail++; }
        if (ci[7].OpCode.Code != Code.Ldc_I4_1) { Console.WriteLine("VERIFY_FAIL idx7=" + ci[7].OpCode); fail++; }
        if (ci[11].OpCode.Code != Code.Nop) { Console.WriteLine("VERIFY_FAIL idx11=" + ci[11].OpCode); fail++; }
        if (ci[12].OpCode.Code != Code.Pop) { Console.WriteLine("VERIFY_FAIL idx12=" + ci[12].OpCode); fail++; }
        if (cm.Body.ExceptionHandlers.Count != handlersBefore) { Console.WriteLine("VERIFY_FAIL handlers " + cm.Body.ExceptionHandlers.Count + " vs " + handlersBefore); fail++; }
        if (fail != 0) { Console.WriteLine("VERIFY_FAIL_COUNT " + fail); return 8; }
        Console.WriteLine("VERIFY_OK");
        return 0;
    }
}