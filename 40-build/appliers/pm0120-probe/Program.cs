using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using Mono.Cecil;
using Mono.Cecil.Cil;

// PM-0120 插桩件生成器（只读打点，不换件）
//
// 用法：
//   pm0120-probe <src.dll> <out.dll>     生成候选件（7 点注入）
//   pm0120-probe --verify <dll>          重开候选件做 7/7 自检
//
// 注入内容：在候选件里新增 internal static class LdpProbe.OpenTrace（本模块内），
// 7 个注入点只插入「读字段/局部变量 + 调 OpenTrace.TraceN」的栈中性指令序列，
// 不改任何跳转、不动 OpenBookmark 调用条件；注入点序列自身不加 try/catch。
// v2：打点函数（Trace1..8 + IStr/TypeName/NameOf/PathOf）自身带 try/catch(Exception) 兜底，
//     任一打点异常都被吞掉并返回（字符串返回 null），绝不让观测改变被测进程行为。
//
// 门控：仅当环境变量 WPF_LINUX_OPEN_TRACE 非空且不等于 "0" 时写 stderr；
// 每个点每进程最多 200 行（静态计数器）。
class Program
{
    const string TargetType = "app-s.View.Bookmarks.BookmarksPanel";
    const string HelperNs = "LdpProbe";
    const string HelperType = "OpenTrace";
    const string EnvName = "WPF_LINUX_OPEN_TRACE";
    const int MaxLinesPerPoint = 200;

    static int Main(string[] argv)
    {
        try
        {
            if (argv.Length == 2 && argv[0] == "--verify")
                return Verify(argv[1]);
            if (argv.Length == 2)
                return Inject(argv[0], argv[1]);
            Console.Error.WriteLine("用法: pm0120-probe <src.dll> <out.dll> | pm0120-probe --verify <dll>");
            return 2;
        }
        catch (Exception ex)
        {
            Console.Error.WriteLine("[pm0120-probe] FATAL: " + ex);
            return 3;
        }
    }

    // ---------------------------------------------------------------- inject

    static int Inject(string src, string outPath)
    {
        var resolver = new DefaultAssemblyResolver();
        resolver.AddSearchDirectory(Path.GetDirectoryName(Path.GetFullPath(src)));
        var appDir = Environment.GetEnvironmentVariable("APP_DIR")
            ?? Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.UserProfile), "app-s");
        if (Directory.Exists(appDir)) resolver.AddSearchDirectory(appDir);

        var asm = AssemblyDefinition.ReadAssembly(src, new ReaderParameters { AssemblyResolver = resolver });
        var mod = asm.MainModule;

        var bp = mod.GetType(TargetType);
        if (bp == null) { Console.Error.WriteLine("点定位失败: 找不到类型 " + TargetType); return 3; }
        var mDown = FindMethod(bp, "Node_PreviewMouseDown", 2);
        var mTry = FindMethod(bp, "TryOpenBookmarkFromControl", 1);
        var mKey = FindMethod(bp, "RepoList_PreviewKeyDown", 2);
        if (mDown == null || mTry == null || mKey == null)
        {
            Console.Error.WriteLine($"点定位失败: mDown={mDown != null} mTry={mTry != null} mKey={mKey != null}");
            return 3;
        }

        // 先按原 IL 偏移核验锚点（偏移来自 PM-0120-IL-BRANCHES-20261124.md 的 ildump）
        var aP1 = Anchor(mDown, 0x0008, OpCodes.Clt, "P1 Node_PreviewMouseDown IL_0008");
        var aP2 = Anchor(mDown, 0x0014, OpCodes.Call, "P2 Node_PreviewMouseDown IL_0014");
        var aP3 = Anchor(mTry, 0x0012, OpCodes.Br_S, "P3 TryOpenBookmarkFromControl IL_0012");
        var aP4a = Anchor(mTry, 0x0033, OpCodes.Isinst, "P4 TryOpenBookmarkFromControl IL_0033");
        var aP4b = Anchor(mTry, 0x0053, OpCodes.Isinst, "P4 TryOpenBookmarkFromControl IL_0053");
        var aP5 = Anchor(mTry, 0x006a, OpCodes.Ldloc_1, "P5 TryOpenBookmarkFromControl IL_006a");
        var aP6 = Anchor(mTry, 0x007c, OpCodes.Callvirt, "P6 TryOpenBookmarkFromControl IL_007c");
        var aP7 = Anchor(mKey, 0x0031, OpCodes.Callvirt, "P7 RepoList_PreviewKeyDown IL_0031");

        // 从原指令取要复用的框架 MethodRef（只读）
        var getClickCount = mod.ImportReference(FindCall(mDown, "get_ClickCount"));
        var getDataContext = mod.ImportReference(FindCall(mTry, "get_DataContext"));
        var getOriginalSource = mod.ImportReference(FindCall(mKey, "get_OriginalSource"));

        var helper = BuildHelper(mod, out var trace);

        // ---- 逐点注入（每个序列都是栈中性的） ----
        void Log(string point, string method, int insCount, string status)
            => Console.WriteLine($"[INJECT] {point} method={method} inserted={insCount} status={status}");

        // P1: IL_0008 (clt) 之后：读 arg.2.ClickCount + arg.1 -> Trace1
        InsertAfter(mDown.Body.GetILProcessor(), aP1, new[]
        {
            Instruction.Create(OpCodes.Ldarg_2),
            Instruction.Create(OpCodes.Callvirt, getClickCount),
            Instruction.Create(OpCodes.Ldarg_1),
            Instruction.Create(OpCodes.Call, trace[1]),
        });
        Log("P1", "Node_PreviewMouseDown", 4, "OK(after IL_0008 clt)");

        // P2: IL_0014 (call TryOpenBookmarkFromControl) 之前：willCall=1
        InsertBefore(mDown.Body.GetILProcessor(), aP2, new[]
        {
            Instruction.Create(OpCodes.Call, trace[2]),
        });
        Log("P2", "Node_PreviewMouseDown", 1, "OK(before IL_0014 call TryOpenBookmarkFromControl)");

        // P3: IL_0012 (br.s 静默 ret) 之前：fe(local0) 空/类型
        InsertBefore(mTry.Body.GetILProcessor(), aP3, new[]
        {
            Instruction.Create(OpCodes.Ldloc, mTry.Body.Variables[0]),
            Instruction.Create(OpCodes.Call, trace[3]),
        });
        Log("P3", "TryOpenBookmarkFromControl", 2, "OK(before IL_0012 br.s silent-ret)");

        // P4a: IL_0033 (isinst BookmarkNode) 之前：dc=fe.DataContext、treeItem=local2
        InsertBefore(mTry.Body.GetILProcessor(), aP4a, new[]
        {
            Instruction.Create(OpCodes.Ldloc, mTry.Body.Variables[0]),
            Instruction.Create(OpCodes.Callvirt, getDataContext),
            Instruction.Create(OpCodes.Ldloc, mTry.Body.Variables[2]),
            Instruction.Create(OpCodes.Call, trace[4]),
        });
        Log("P4a", "TryOpenBookmarkFromControl", 4, "OK(before IL_0033 isinst)");

        // P4b: IL_0053 (isinst BookmarkNode) 之前：dup 栈上 DataContext、treeItem=local2
        InsertBefore(mTry.Body.GetILProcessor(), aP4b, new[]
        {
            Instruction.Create(OpCodes.Dup),
            Instruction.Create(OpCodes.Ldloc, mTry.Body.Variables[2]),
            Instruction.Create(OpCodes.Call, trace[4]),
        });
        Log("P4b", "TryOpenBookmarkFromControl", 3, "OK(before IL_0053 isinst)");

        // P5: IL_006a (ldloc.1) 之后：dup 栈上 node -> Trace5
        InsertAfter(mTry.Body.GetILProcessor(), aP5, new[]
        {
            Instruction.Create(OpCodes.Dup),
            Instruction.Create(OpCodes.Call, trace[5]),
        });
        Log("P5", "TryOpenBookmarkFromControl", 2, "OK(after IL_006a ldloc.1)");

        // P6: IL_007c (callvirt OpenBookmark) 前 call enter，后 call exit
        InsertBefore(mTry.Body.GetILProcessor(), aP6, new[]
        {
            Instruction.Create(OpCodes.Call, trace[6]),
        });
        InsertAfter(mTry.Body.GetILProcessor(), aP6, new[]
        {
            Instruction.Create(OpCodes.Call, trace[7]),
        });
        Log("P6", "TryOpenBookmarkFromControl", 2, "OK(before/after IL_007c callvirt OpenBookmark)");

        // P7: IL_0031 (callvirt set_Handled) 之前：key=local1、OriginalSource=arg.2.get_OriginalSource()
        InsertBefore(mKey.Body.GetILProcessor(), aP7, new[]
        {
            Instruction.Create(OpCodes.Ldloc, mKey.Body.Variables[1]),
            Instruction.Create(OpCodes.Conv_I4),
            Instruction.Create(OpCodes.Ldarg_2),
            Instruction.Create(OpCodes.Callvirt, getOriginalSource),
            Instruction.Create(OpCodes.Call, trace[8]),
        });
        Log("P7", "RepoList_PreviewKeyDown", 5, "OK(before IL_0031 callvirt set_Handled)");

        Console.WriteLine($"[INJECT] helper type={helper.FullName} methods={helper.Methods.Count} fields={helper.Fields.Count}");
        Console.WriteLine("[INJECT] total_points=7 injected_calls=8");

        // 注入序列会加深求值栈：显式抬高 MaxStackSize（只影响栈分配，不改语义）
        mDown.Body.MaxStackSize = Math.Max(mDown.Body.MaxStackSize, 8);
        mTry.Body.MaxStackSize = Math.Max(mTry.Body.MaxStackSize, 8);
        mKey.Body.MaxStackSize = Math.Max(mKey.Body.MaxStackSize, 8);
        Console.WriteLine($"[INJECT] maxstack P1/P2={mDown.Body.MaxStackSize} P3..P6={mTry.Body.MaxStackSize} P7={mKey.Body.MaxStackSize}");

        // 让普通 strings -a 也能看到 ASCII 标记（ldstr 的 #US 堆是 UTF-16；这里用
        // AssemblyMetadataAttribute 的 SerString 参数存一份 UTF-8 原文，仅诊断用）
        AddAsciiMarker(asm, mod);

        asm.Write(outPath);
        Console.WriteLine("[INJECT] wrote " + outPath);
        return 0;
    }

    static void AddAsciiMarker(AssemblyDefinition asm, ModuleDefinition mod)
    {
        var corlib = mod.TypeSystem.Object.Scope;
        var attrType = new TypeReference("System.Reflection", "AssemblyMetadataAttribute", mod, corlib);
        var ctor = new MethodReference(".ctor", mod.TypeSystem.Void, attrType) { HasThis = true };
        ctor.Parameters.Add(new ParameterDefinition(mod.TypeSystem.String));
        ctor.Parameters.Add(new ParameterDefinition(mod.TypeSystem.String));
        var ca = new CustomAttribute(ctor);
        ca.ConstructorArguments.Add(new CustomAttributeArgument(mod.TypeSystem.String, EnvName));
        ca.ConstructorArguments.Add(new CustomAttributeArgument(mod.TypeSystem.String, "[OPEN_TRACE]"));
        asm.CustomAttributes.Add(ca);
        Console.WriteLine("[INJECT] asm marker=AssemblyMetadataAttribute(\"WPF_LINUX_OPEN_TRACE\",\"[OPEN_TRACE]\")");
    }

    static MethodDefinition FindMethod(TypeDefinition t, string name, int paramCount)
        => t.Methods.FirstOrDefault(m => m.Name == name && m.Parameters.Count == paramCount && m.HasBody);

    static Instruction Anchor(MethodDefinition m, int offset, OpCode op, string what)
    {
        var ins = m.Body.Instructions.FirstOrDefault(i => i.Offset == offset);
        if (ins == null) throw new Exception($"{what}: 找不到该偏移的指令（方法 {m.FullName}）");
        if (ins.OpCode != op) throw new Exception($"{what}: 该偏移是 {ins.OpCode}，期望 {op}（方法 {m.FullName}）");
        return ins;
    }

    static MethodReference FindCall(MethodDefinition m, string name)
    {
        foreach (var i in m.Body.Instructions)
            if ((i.OpCode == OpCodes.Call || i.OpCode == OpCodes.Callvirt)
                && i.Operand is MethodReference mr && mr.Name == name)
                return mr;
        throw new Exception($"{m.FullName}: 找不到调用 {name}");
    }

    static void InsertBefore(ILProcessor il, Instruction anchor, IEnumerable<Instruction> seq)
    {
        // 每条都插在 anchor 正前方：顺序 ins1, ins2, ..., anchor
        foreach (var ins in seq)
            il.InsertBefore(anchor, ins);
    }

    static void InsertAfter(ILProcessor il, Instruction anchor, IEnumerable<Instruction> seq)
    {
        var cur = anchor;
        foreach (var ins in seq)
        {
            il.InsertAfter(cur, ins);
            cur = ins;
        }
    }

    // ---------------------------------------------------------------- helper

    // trace[1..8]：Trace1..Trace8（P6 用 Trace6/Trace7；P7 用 Trace8）
    static TypeDefinition BuildHelper(ModuleDefinition mod, out MethodDefinition[] trace)
    {
        var voidType = mod.TypeSystem.Void;
        var td = new TypeDefinition(HelperNs, HelperType,
            TypeAttributes.NotPublic | TypeAttributes.Abstract | TypeAttributes.Sealed | TypeAttributes.BeforeFieldInit,
            mod.TypeSystem.Object);
        mod.Types.Add(td);

        var counters = new FieldDefinition[8];
        for (int i = 1; i <= 7; i++)
        {
            var f = new FieldDefinition("_p" + i, FieldAttributes.Assembly | FieldAttributes.Static, mod.TypeSystem.Int32);
            td.Fields.Add(f);
            counters[i] = f;
        }

        var corlib = mod.TypeSystem.Object.Scope;
        var typeType = new TypeReference("System", "Type", mod, corlib);
        var textWriterType = new TypeReference("System.IO", "TextWriter", mod, corlib);
        var consoleType = new TypeReference("System", "Console", mod, corlib);
        var envType = new TypeReference("System", "Environment", mod, corlib);

        var getError = new MethodReference("get_Error", textWriterType, consoleType) { HasThis = false };
        var writeLine = new MethodReference("WriteLine", voidType, textWriterType) { HasThis = true };
        writeLine.Parameters.Add(new ParameterDefinition(mod.TypeSystem.String));
        var getEnv = new MethodReference("GetEnvironmentVariable", mod.TypeSystem.String, envType) { HasThis = false };
        getEnv.Parameters.Add(new ParameterDefinition(mod.TypeSystem.String));
        var isNullOrEmpty = new MethodReference("IsNullOrEmpty", mod.TypeSystem.Boolean, mod.TypeSystem.String) { HasThis = false };
        isNullOrEmpty.Parameters.Add(new ParameterDefinition(mod.TypeSystem.String));
        var strEq = new MethodReference("op_Equality", mod.TypeSystem.Boolean, mod.TypeSystem.String) { HasThis = false };
        strEq.Parameters.Add(new ParameterDefinition(mod.TypeSystem.String));
        strEq.Parameters.Add(new ParameterDefinition(mod.TypeSystem.String));
        var intToString = new MethodReference("ToString", mod.TypeSystem.String, mod.TypeSystem.Int32) { HasThis = true };
        var objGetType = new MethodReference("GetType", typeType, mod.TypeSystem.Object) { HasThis = true };
        var typeGetFullName = new MethodReference("get_FullName", mod.TypeSystem.String, typeType) { HasThis = true };

        var concat3 = new MethodReference("Concat", mod.TypeSystem.String, mod.TypeSystem.String) { HasThis = false };
        for (int i = 0; i < 3; i++) concat3.Parameters.Add(new ParameterDefinition(mod.TypeSystem.String));
        var concat4 = new MethodReference("Concat", mod.TypeSystem.String, mod.TypeSystem.String) { HasThis = false };
        for (int i = 0; i < 4; i++) concat4.Parameters.Add(new ParameterDefinition(mod.TypeSystem.String));

        var frameworkRef = mod.AssemblyReferences.FirstOrDefault(r => r.Name == "app-s.Api.Framework");
        var dvcsRef = mod.AssemblyReferences.FirstOrDefault(r => r.Name == "app-s.Api.Dvcs");
        if (frameworkRef == null || dvcsRef == null)
            throw new Exception($"缺程序集引用: framework={frameworkRef != null} dvcs={dvcsRef != null}");

        var treeNodeType = mod.GetTypeReferences().FirstOrDefault(t => t.FullName == "app-s.Model.TreeViewNode")
                           ?? new TypeReference("app-s.Model", "TreeViewNode", mod, frameworkRef);
        var bookmarkNodeType = mod.GetTypeReferences().FirstOrDefault(t => t.FullName == "app-s.Model.BookmarkNode")
                               ?? new TypeReference("app-s.Model", "BookmarkNode", mod, dvcsRef);
        var fastTreeNodeType = mod.GetTypeReferences().FirstOrDefault(t => t.FullName == "Atlassian.FastTree.TreeNode");
        if (fastTreeNodeType == null)
        {
            var fastRef = mod.AssemblyReferences.FirstOrDefault(r => r.Name == "Atlassian.FastTree");
            if (fastRef == null) throw new Exception("缺 Atlassian.FastTree 程序集引用");
            fastTreeNodeType = new TypeReference("Atlassian.FastTree", "TreeNode", mod, fastRef);
        }

        var getName = new MethodReference("get_Name", mod.TypeSystem.String, treeNodeType) { HasThis = true };
        var getPath = new MethodReference("get_Path", mod.TypeSystem.String, bookmarkNodeType) { HasThis = true };

        // bool Enabled()
        var enabled = NewMethod(td, "Enabled", mod.TypeSystem.Boolean, new (string, TypeReference)[0]);
        {
            var e = new Emitter(enabled);
            var toFalse = Instruction.Create(OpCodes.Ldc_I4_0);
            e.EmitStr(EnvName);
            e.EmitCall(getEnv);
            e.EmitCall(isNullOrEmpty);
            e.EmitBranch(OpCodes.Brtrue, toFalse);
            e.EmitStr(EnvName);
            e.EmitCall(getEnv);
            e.EmitStr("0");
            e.EmitCall(strEq);
            e.EmitBranch(OpCodes.Brtrue, toFalse);
            e.Emit(OpCodes.Ldc_I4_1);
            e.Emit(OpCodes.Ret);
            e.Append(toFalse);
            e.Emit(OpCodes.Ret);
        }

        // void Out(string)
        var outM = NewMethod(td, "Out", voidType, new[] { ("s", mod.TypeSystem.String) });
        {
            var e = new Emitter(outM);
            e.EmitCall(getError);
            e.Emit(OpCodes.Ldarg_0);
            e.EmitCallVirt(writeLine);
            e.Emit(OpCodes.Ret);
        }

        // string Flag(bool)
        var flagM = NewMethod(td, "Flag", mod.TypeSystem.String, new[] { ("b", mod.TypeSystem.Boolean) });
        {
            var e = new Emitter(flagM);
            var z = Instruction.Create(OpCodes.Ldstr, "0");
            e.Emit(OpCodes.Ldarg_0);
            e.EmitBranch(OpCodes.Brfalse, z);
            e.EmitStr("1");
            e.Emit(OpCodes.Ret);
            e.Append(z);
            e.Emit(OpCodes.Ret);
        }

        // string IStr(int)
        // 注意：Int32.ToString() 是值类型实例方法 —— (1) 必须用 call（callvirt 会把未装箱 int
        // 当对象引用解引用，运行期 NullReferenceException）；(2) 值类型实例方法的 this 是
        // 托管指针（int32&），必须用 ldarga 取参数地址（ldarg.0 直接传值 → 运行期 AV）。
        // 全仓仅此一处值类型实例方法。
        var istrM = NewMethod(td, "IStr", mod.TypeSystem.String, new[] { ("v", mod.TypeSystem.Int32) });
        {
            var e = new Emitter(istrM);
            e.EmitLdarga(istrM.Parameters[0]);
            e.EmitCall(intToString);
            e.Emit(OpCodes.Ret);
        }

        // string TypeName(object)
        var typeNameM = NewMethod(td, "TypeName", mod.TypeSystem.String, new[] { ("o", mod.TypeSystem.Object) });
        {
            var e = new Emitter(typeNameM);
            var nonNull = Instruction.Create(OpCodes.Ldarg_0);
            e.Emit(OpCodes.Ldarg_0);
            e.EmitBranch(OpCodes.Brtrue, nonNull);
            e.EmitStr("null");
            e.Emit(OpCodes.Ret);
            e.Append(nonNull);
            e.EmitCallVirt(objGetType);
            e.EmitCallVirt(typeGetFullName);
            e.Emit(OpCodes.Ret);
        }

        // string NameOf(object)
        var nameOfM = NewMethod(td, "NameOf", mod.TypeSystem.String, new[] { ("node", mod.TypeSystem.Object) });
        {
            var e = new Emitter(nameOfM);
            var nonNull = Instruction.Create(OpCodes.Ldarg_0);
            e.Emit(OpCodes.Ldarg_0);
            e.EmitBranch(OpCodes.Brtrue, nonNull);
            e.EmitStr("null");
            e.Emit(OpCodes.Ret);
            e.Append(nonNull);
            e.Emit(OpCodes.Ldarg_0);
            e.EmitCast(bookmarkNodeType);
            e.EmitCallVirt(getName);
            e.Emit(OpCodes.Ret);
        }

        // string PathOf(object)
        var pathOfM = NewMethod(td, "PathOf", mod.TypeSystem.String, new[] { ("node", mod.TypeSystem.Object) });
        {
            var e = new Emitter(pathOfM);
            var nonNull = Instruction.Create(OpCodes.Ldarg_0);
            e.Emit(OpCodes.Ldarg_0);
            e.EmitBranch(OpCodes.Brtrue, nonNull);
            e.EmitStr("null");
            e.Emit(OpCodes.Ret);
            e.Append(nonNull);
            e.Emit(OpCodes.Ldarg_0);
            e.EmitCast(bookmarkNodeType);
            e.EmitCallVirt(getPath);
            e.Emit(OpCodes.Ret);
        }

        trace = new MethodDefinition[9];

        // Trace1(int clickCount, object sender)
        trace[1] = AddTrace(td, "Trace1", 1, counters[1], enabled, outM,
            new[] { ("clickCount", mod.TypeSystem.Int32), ("sender", mod.TypeSystem.Object) },
            e =>
            {
                e.EmitStr("[OPEN_TRACE] P1 clickCount=");
                e.Emit(OpCodes.Ldarg_0);
                e.EmitCall(istrM);
                e.EmitStr(" senderType=");
                e.Emit(OpCodes.Ldarg_1);
                e.EmitCall(typeNameM);
                e.EmitCall(concat4);
            });

        // Trace2()
        trace[2] = AddTrace(td, "Trace2", 2, counters[2], enabled, outM,
            new (string, TypeReference)[0],
            e => e.EmitStr("[OPEN_TRACE] P2 willCall=1"));

        // Trace3(object fe)
        trace[3] = AddTrace(td, "Trace3", 3, counters[3], enabled, outM,
            new[] { ("fe", mod.TypeSystem.Object) },
            e =>
            {
                e.EmitStr("[OPEN_TRACE] P3 feNull=");
                var nonNull = Instruction.Create(OpCodes.Ldc_I4_0);
                var done = Instruction.Create(OpCodes.Call, flagM);
                e.Emit(OpCodes.Ldarg_0);
                e.EmitBranch(OpCodes.Brtrue, nonNull);
                e.Emit(OpCodes.Ldc_I4_1);
                e.EmitBranch(OpCodes.Br, done);
                e.Append(nonNull);
                e.Append(done);
                e.EmitStr(" feType=");
                e.Emit(OpCodes.Ldarg_0);
                e.EmitCall(typeNameM);
                e.EmitCall(concat4);
            });

        // Trace4(object dc, object treeItem)
        trace[4] = AddTrace(td, "Trace4", 4, counters[4], enabled, outM,
            new[] { ("dc", mod.TypeSystem.Object), ("treeItem", mod.TypeSystem.Object) },
            e =>
            {
                e.EmitStr("[OPEN_TRACE] P4 dcType=");
                e.Emit(OpCodes.Ldarg_0);
                e.EmitCall(typeNameM);
                e.EmitStr(" treeItemType=");
                e.Emit(OpCodes.Ldarg_1);
                e.EmitCall(typeNameM);
                e.EmitCall(concat4);
                e.EmitStr(" dcIsTreeNode=");
                e.Emit(OpCodes.Ldarg_0);
                e.EmitIsinst(fastTreeNodeType);
                e.Emit(OpCodes.Ldnull);
                e.Emit(OpCodes.Cgt_Un);
                e.EmitCall(flagM);
                e.EmitCall(concat3);
            });

        // Trace5(object node)
        trace[5] = AddTrace(td, "Trace5", 5, counters[5], enabled, outM,
            new[] { ("node", mod.TypeSystem.Object) },
            e =>
            {
                e.EmitStr("[OPEN_TRACE] P5 nodeIsNull=");
                var nonNull = Instruction.Create(OpCodes.Ldc_I4_0);
                var done = Instruction.Create(OpCodes.Call, flagM);
                e.Emit(OpCodes.Ldarg_0);
                e.EmitBranch(OpCodes.Brtrue, nonNull);
                e.Emit(OpCodes.Ldc_I4_1);
                e.EmitBranch(OpCodes.Br, done);
                e.Append(nonNull);
                e.Append(done);
                e.EmitStr(" nodeName=");
                e.Emit(OpCodes.Ldarg_0);
                e.EmitCall(nameOfM);
                e.EmitCall(concat4);
                e.EmitStr(" nodePath=");
                e.Emit(OpCodes.Ldarg_0);
                e.EmitCall(pathOfM);
                e.EmitCall(concat3);
            });

        // Trace6() -> P6 enter
        trace[6] = AddTrace(td, "Trace6", 6, counters[6], enabled, outM,
            new (string, TypeReference)[0],
            e => e.EmitStr("[OPEN_TRACE] P6 openBookmarkEnter=1"));

        // Trace7() -> P6 exit（P6 共用 _p6）
        trace[7] = AddTrace(td, "Trace7", 6, counters[6], enabled, outM,
            new (string, TypeReference)[0],
            e => e.EmitStr("[OPEN_TRACE] P6 openBookmarkExit=1"));

        // Trace8(int key, object src) -> P7
        trace[8] = AddTrace(td, "Trace8", 7, counters[7], enabled, outM,
            new[] { ("key", mod.TypeSystem.Int32), ("src", mod.TypeSystem.Object) },
            e =>
            {
                e.EmitStr("[OPEN_TRACE] P7 key=");
                e.Emit(OpCodes.Ldarg_0);
                e.EmitCall(istrM);
                e.EmitStr(" originalSourceType=");
                e.Emit(OpCodes.Ldarg_1);
                e.EmitCall(typeNameM);
                e.EmitCall(concat4);
            });

        // PM-0120 v2：所有打点函数加异常兜底 —— try { 原逻辑 } catch (Exception) { 静默返回 }。
        // 目的：任一打点自身异常都不得改变被观测进程行为（只读、不崩）。
        var exceptionType = new TypeReference("System", "Exception", mod, corlib);
        var guarded = new[]
        {
            istrM, typeNameM, nameOfM, pathOfM,
            trace[1], trace[2], trace[3], trace[4], trace[5], trace[6], trace[7], trace[8],
        };
        foreach (var m in guarded)
            AddExceptionGuard(m, exceptionType);
        Console.WriteLine($"[INJECT] exception_guards={guarded.Length} methods={string.Join(",", guarded.Select(x => x.Name))}");

        return td;
    }

    // 给已生成的方法体包一层 try/catch(Exception)：
    //   原逻辑里的每处 ret 改为 (按需 stloc 返回值) + leave 到方法末尾的 ret；
    //   catch 体：pop 异常对象，字符串方法返回 null（ldnull -> 局部），再 leave 到末尾 ret。
    // 说明：ECMA-335 不允许在 try/catch 保护块内直接 ret，必须用 leave 跳出；语义等同「catch 内直接返回」。
    static void AddExceptionGuard(MethodDefinition m, TypeReference exceptionType)
    {
        var body = m.Body;
        var il = body.GetILProcessor();

        bool returnsValue = m.ReturnType.MetadataType != MetadataType.Void;
        VariableDefinition retLocal = null;
        if (returnsValue)
        {
            retLocal = new VariableDefinition(m.ReturnType);
            body.Variables.Add(retLocal);
        }

        var first = body.Instructions[0];
        var exitRet = Instruction.Create(OpCodes.Ret);
        var exitStart = returnsValue ? Instruction.Create(OpCodes.Ldloc, retLocal) : exitRet;

        foreach (var ins in body.Instructions.Where(i => i.OpCode == OpCodes.Ret).ToList())
        {
            if (returnsValue)
                il.InsertBefore(ins, Instruction.Create(OpCodes.Stloc, retLocal));
            ins.OpCode = OpCodes.Leave;
            ins.Operand = exitStart;
        }

        var handlerStart = Instruction.Create(OpCodes.Pop);
        il.Append(handlerStart);
        if (returnsValue)
        {
            il.Append(Instruction.Create(OpCodes.Ldnull));
            il.Append(Instruction.Create(OpCodes.Stloc, retLocal));
        }
        il.Append(Instruction.Create(OpCodes.Leave, exitStart));
        if (returnsValue)
            il.Append(exitStart);
        il.Append(exitRet);

        body.ExceptionHandlers.Add(new ExceptionHandler(ExceptionHandlerType.Catch)
        {
            TryStart = first,
            TryEnd = handlerStart,
            HandlerStart = handlerStart,
            HandlerEnd = exitStart,
            CatchType = exceptionType,
        });

        body.MaxStackSize = Math.Max(body.MaxStackSize, 8);
    }

    static MethodDefinition AddTrace(TypeDefinition td, string name, int point, FieldDefinition counter,
        MethodReference enabled, MethodReference outM, (string, TypeReference)[] pars, Action<Emitter> pushLine)
    {
        var m = NewMethod(td, name, td.Module.TypeSystem.Void, pars);
        var e = new Emitter(m);
        var ret = Instruction.Create(OpCodes.Ret);
        e.EmitCall(enabled);
        e.EmitBranch(OpCodes.Brfalse, ret);
        e.EmitLdField(counter);
        e.EmitInt(MaxLinesPerPoint);
        e.EmitBranch(OpCodes.Bge, ret);
        e.EmitLdField(counter);
        e.Emit(OpCodes.Ldc_I4_1);
        e.Emit(OpCodes.Add);
        e.EmitStField(counter);
        pushLine(e);
        e.EmitCall(outM);
        e.Append(ret);
        return m;
    }

    static MethodDefinition NewMethod(TypeDefinition td, string name, TypeReference ret, (string, TypeReference)[] pars)
    {
        var m = new MethodDefinition(name,
            MethodAttributes.Assembly | MethodAttributes.Static | MethodAttributes.HideBySig, ret);
        foreach (var (pn, pt) in pars)
            m.Parameters.Add(new ParameterDefinition(pn, ParameterAttributes.None, pt));
        td.Methods.Add(m);
        return m;
    }

    sealed class Emitter
    {
        readonly ILProcessor il;
        public Emitter(MethodDefinition m)
        {
            if (m.Body == null) m.Body = new MethodBody(m);
            m.Body.InitLocals = false;
            il = m.Body.GetILProcessor();
        }
        public void Append(Instruction i) => il.Append(i);
        public void Emit(OpCode op) => Append(il.Create(op));
        public void EmitLdarga(ParameterDefinition p) => Append(il.Create(OpCodes.Ldarga_S, p));
        public void EmitStr(string s) => Append(il.Create(OpCodes.Ldstr, s));
        public void EmitCall(MethodReference m) => Append(il.Create(OpCodes.Call, m));
        public void EmitCallVirt(MethodReference m) => Append(il.Create(OpCodes.Callvirt, m));
        public void EmitLdField(FieldReference f) => Append(il.Create(OpCodes.Ldsfld, f));
        public void EmitStField(FieldReference f) => Append(il.Create(OpCodes.Stsfld, f));
        public void EmitInt(int v) => Append(il.Create(OpCodes.Ldc_I4, v));
        public void EmitBranch(OpCode op, Instruction target) => Append(il.Create(op, target));
        public void EmitCast(TypeReference t) => Append(il.Create(OpCodes.Castclass, t));
        public void EmitIsinst(TypeReference t) => Append(il.Create(OpCodes.Isinst, t));
    }

    // ---------------------------------------------------------------- verify

    static int Verify(string path)
    {
        var asm = AssemblyDefinition.ReadAssembly(path);
        var mod = asm.MainModule;
        var bp = mod.GetType(TargetType);
        if (bp == null)
        {
            Console.Error.WriteLine($"[VERIFY] 找不到类型 {TargetType}");
            return 3;
        }
        var mDown = FindMethod(bp, "Node_PreviewMouseDown", 2);
        var mTry = FindMethod(bp, "TryOpenBookmarkFromControl", 1);
        var mKey = FindMethod(bp, "RepoList_PreviewKeyDown", 2);
        if (mDown == null || mTry == null || mKey == null)
        {
            Console.Error.WriteLine("[VERIFY] 方法缺失");
            return 3;
        }
        var helper = mod.GetType(HelperNs + "." + HelperType);
        Console.WriteLine($"[VERIFY] candidate={Path.GetFileName(path)} bytes={new FileInfo(path).Length}");
        Console.WriteLine($"[VERIFY] helper={HelperType} present={(helper != null)} methods={(helper?.Methods.Count ?? 0)} fields={(helper?.Fields.Count ?? 0)}");

        int ok = 0;
        ok += CheckPoint("P1", mDown, "Trace1", 1, "prev=ldarg.1 next=ldc.i4.0",
            c => c.Previous?.OpCode == OpCodes.Ldarg_1 && c.Next?.OpCode == OpCodes.Ldc_I4_0) ? 1 : 0;
        ok += CheckPoint("P2", mDown, "Trace2", 1, "next=call TryOpenBookmarkFromControl",
            c => c.Next?.OpCode == OpCodes.Call && Name(c.Next.Operand) == "TryOpenBookmarkFromControl") ? 1 : 0;
        ok += CheckPoint("P3", mTry, "Trace3", 1, "next=br.s",
            c => c.Next?.OpCode == OpCodes.Br_S) ? 1 : 0;
        ok += CheckPoint("P4", mTry, "Trace4", 2, "next=isinst",
            c => c.Next?.OpCode == OpCodes.Isinst) ? 1 : 0;
        ok += CheckPoint("P5", mTry, "Trace5", 1, "prev=dup next=ldnull",
            c => c.Previous?.OpCode == OpCodes.Dup && c.Next?.OpCode == OpCodes.Ldnull) ? 1 : 0;
        ok += CheckPoint("P6-enter", mTry, "Trace6", 1, "next=callvirt OpenBookmark",
            c => c.Next?.OpCode == OpCodes.Callvirt && Name(c.Next.Operand) == "OpenBookmark") ? 1 : 0;
        ok += CheckPoint("P6-exit", mTry, "Trace7", 1, "prev=callvirt OpenBookmark",
            c => c.Previous?.OpCode == OpCodes.Callvirt && Name(c.Previous.Operand) == "OpenBookmark") ? 1 : 0;
        ok += CheckPoint("P7", mKey, "Trace8", 1, "next=callvirt set_Handled",
            c => c.Next?.OpCode == OpCodes.Callvirt && Name(c.Next.Operand) == "set_Handled") ? 1 : 0;

        int points = 0;
        points += PointHit(mDown, "Trace1") ? 1 : 0;
        points += PointHit(mDown, "Trace2") ? 1 : 0;
        points += PointHit(mTry, "Trace3") ? 1 : 0;
        points += PointHit(mTry, "Trace4", 2) ? 1 : 0;
        points += PointHit(mTry, "Trace5") ? 1 : 0;
        points += (PointHit(mTry, "Trace6") && PointHit(mTry, "Trace7")) ? 1 : 0;
        points += PointHit(mKey, "Trace8") ? 1 : 0;
        Console.WriteLine($"[VERIFY] SELFCHECK={points}/7");
        Console.WriteLine($"[VERIFY] detail_checks_ok={ok}");
        return points == 7 ? 0 : 4;
    }

    static bool PointHit(MethodDefinition m, string helperName, int expected = 1)
        => Calls(m, helperName).Count == expected;

    static List<Instruction> Calls(MethodDefinition m, string helperName)
        => m.Body.Instructions.Where(i => i.OpCode == OpCodes.Call
            && i.Operand is MethodReference mr
            && mr.DeclaringType.Name == HelperType && mr.Name == helperName).ToList();

    static bool CheckPoint(string id, MethodDefinition m, string helperName, int expected, string shapeDesc, Func<Instruction, bool> shape)
    {
        var calls = Calls(m, helperName);
        bool ok = calls.Count == expected;
        foreach (var c in calls)
        {
            bool s = shape(c);
            if (!s) ok = false;
            var prev = c.Previous;
            var next = c.Next;
            Console.WriteLine($"[VERIFY] {id} call={HelperType}::{helperName} @IL_{c.Offset:x4} " +
                              $"prev={Op(prev)}@{prev?.Offset:x4} next={Op(next)}@{next?.Offset:x4} " +
                              $"shape={(s ? "OK" : "BAD")} ({shapeDesc})");
        }
        if (calls.Count != expected)
            Console.WriteLine($"[VERIFY] {id} call={HelperType}::{helperName} count={calls.Count}/{expected} MISS");
        return ok;
    }

    static string Op(Instruction i) => i == null ? "-" : i.OpCode.Name;
    static string Name(object operand) => (operand as MethodReference)?.Name ?? "-";
}
