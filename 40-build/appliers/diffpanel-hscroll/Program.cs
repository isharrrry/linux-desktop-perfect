using Mono.Cecil;
using Mono.Cecil.Cil;

// diffpanel-hscroll-patcher <in.dll> <out.dll>
// 在 SourceTree.View.Repo.DiffViewPanel..ctor 末尾插入：
//   DiffPanelFix.Hook.Apply(this);
// 真正把 diff 列表的 ScrollViewer.HorizontalScrollBarVisibility 从 Disabled 改成 Auto 的逻辑
// 在 DiffPanelFix.dll（C#，可 jitverify）。
//
// 为什么需要（本任务）：
//   `DiffViewPanel` 里的 ItemsControl 外层 ScrollViewer 用的是 WPF 默认值 `Disabled`
//   ⇒ 窗口 600px 时 diff 面板只有 192px 宽，行号列 54px、内容视口 135px，
//     `ExtentWidth` 恒等于 viewport（无水平滚动条），长行只能被裁切。
//   把外层 ScrollViewer 设为 `Auto` 后，ExtentWidth = 内容自然宽（实测 33136），
//   底部出现水平滚动条，行号与内容在同一行内可横向查看。
//
// 幂等：如果 .ctor 里已经有一条 `call DiffPanelFix.Hook::Apply`，输出 ALREADY_PATCHED 并原样退出。
//
// 用法：diffpanel-hscroll-patcher <in.dll> <out.dll>
//   退出码：0 成功（或已 patch）；2 参数错；3 找不到类型/ctor；4 前置形态不符
internal static class P
{
    private const string TypeName = "SourceTree.View.Repo.DiffViewPanel";
    private const string HookAsm = "DiffPanelFix";
    private const string HookNs = "DiffPanelFix";
    private const string HookType = "Hook";
    private const string HookMethod = "Apply";

    private static int Main(string[] a)
    {
        bool verify = a.Length > 0 && a[0] == "--verify";
        if (verify) { a = a.Skip(1).ToArray(); if (a.Length < 1) { Console.WriteLine("usage: diffpanel-hscroll-patcher --verify <in.dll>"); return 2; } }
        else if (a.Length < 2) { Console.WriteLine("usage: diffpanel-hscroll-patcher <in.dll> <out.dll> | --verify <in.dll>"); return 2; }
        string app = null, fx = null;
        var rest = new System.Collections.Generic.List<string>();
        for (int i = 0; i < a.Length; i++)
        {
            if (a[i] == "--app" && i + 1 < a.Length) { app = a[++i]; continue; }
            if (a[i] == "--fx" && i + 1 < a.Length) { fx = a[++i]; continue; }
            rest.Add(a[i]);
        }
        a = rest.ToArray();
        if (a.Length < 1) { Console.WriteLine("usage: diffpanel-hscroll-patcher <in.dll> <out.dll> [--app dir] [--fx dir]"); return 2; }
        if (!verify && a.Length < 2) { Console.WriteLine("usage: diffpanel-hscroll-patcher <in.dll> <out.dll> [--app dir] [--fx dir]"); return 2; }

        var resolver = new DefaultAssemblyResolver();
        resolver.AddSearchDirectory(System.IO.Path.GetDirectoryName(System.IO.Path.GetFullPath(a[0])));
        if (!string.IsNullOrEmpty(app)) resolver.AddSearchDirectory(app);
        if (!string.IsNullOrEmpty(fx)) resolver.AddSearchDirectory(fx);
        var asm = AssemblyDefinition.ReadAssembly(a[0], new ReaderParameters { AssemblyResolver = resolver });
        var mod = asm.MainModule;
        var type = AllTypes(mod.Types).FirstOrDefault(t => t.FullName == TypeName);
        if (type == null) { Console.WriteLine("TYPE_MISSING " + TypeName); return 3; }
        var ctor = type.Methods.FirstOrDefault(m => m.Name == ".ctor" && m.Parameters.Count == 0);
        if (ctor == null) { Console.WriteLine("CTOR_MISSING"); return 4; }
        if (!ctor.HasBody) { Console.WriteLine("CTOR_NO_BODY"); return 4; }

        var il = ctor.Body.Instructions;
        int existing = il.Count(i => i.OpCode == OpCodes.Call
            && i.Operand is MethodReference mr
            && mr.Name == HookMethod && mr.DeclaringType != null && mr.DeclaringType.Name == HookType);
        if (verify)
        {
            Console.WriteLine(existing == 1 ? "ALREADY_PATCHED il=" + il.Count : "NOT_PATCHED il=" + il.Count + " hook_calls=" + existing);
            return existing == 1 ? 0 : 1;
        }
        if (existing == 1)
        {
            Console.WriteLine("ALREADY_PATCHED il=" + il.Count);
            return 0;
        }
        if (existing > 1) { Console.WriteLine("UNEXPECTED_HOOK_CALLS " + existing); return 4; }

        var asmRef = mod.AssemblyReferences.FirstOrDefault(r => r.Name == HookAsm)
                     ?? new AssemblyNameReference(HookAsm, new Version(1, 0, 0, 0));
        if (!mod.AssemblyReferences.Contains(asmRef)) mod.AssemblyReferences.Add(asmRef);

        var hookTypeRef = new TypeReference(HookNs, HookType, mod, asmRef);
        var apply = new MethodReference(HookMethod, mod.TypeSystem.Void, hookTypeRef) { HasThis = false };
        apply.Parameters.Add(new ParameterDefinition("panel", ParameterAttributes.None, mod.TypeSystem.Object));

        int insertAt = il.Count - 1;
        while (insertAt > 0 && il[insertAt].OpCode != OpCodes.Ret) insertAt--;
        if (il[insertAt].OpCode != OpCodes.Ret) { Console.WriteLine("RET_MISSING"); return 4; }
        Console.WriteLine("BEFORE il=" + il.Count + " insertAt=" + insertAt + " op=" + il[insertAt].OpCode);

        il.Insert(insertAt++, Instruction.Create(OpCodes.Ldarg_0));
        il.Insert(insertAt++, Instruction.Create(OpCodes.Call, apply));

        asm.Write(a[1]);

        var chkAsm = AssemblyDefinition.ReadAssembly(a[1]);
        var chkMod = chkAsm.MainModule;
        var chk = AllTypes(chkMod.Types).First(t => t.FullName == TypeName)
            .Methods.First(m => m.Name == ".ctor" && m.Parameters.Count == 0);
        int hookCalls = chk.Body.Instructions.Count(i => i.OpCode == OpCodes.Call
            && i.Operand is MethodReference mr && mr.Name == HookMethod);
        bool refOk = chkMod.AssemblyReferences.Any(r => r.Name == HookAsm);
        Console.WriteLine("AFTER il=" + chk.Body.Instructions.Count + " hook_calls=" + hookCalls + " asmref=" + refOk);
        return hookCalls == 1 && refOk ? 0 : 7;
    }

    private static IEnumerable<TypeDefinition> AllTypes(IEnumerable<TypeDefinition> types)
    {
        foreach (var t in types)
        {
            yield return t;
            foreach (var n in AllTypes(t.NestedTypes)) yield return n;
        }
    }
}
