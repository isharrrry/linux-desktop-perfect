using System;
using System.Collections.Generic;
using System.Linq;
using Mono.Cecil;
using Mono.Cecil.Cil;

// pm0134-abspath <in.dll> <out.dll> [dry]
// PM-0134 (A 方案): 在所有 System.Diagnostics.Process::Start(System.Diagnostics.ProcessStartInfo)
// 调用点之前插入等价于  psi.FileName = System.IO.Path.GetFullPath(psi.FileName)  的 IL。
//
// 插入序列（栈净变化 0，调用点原有的 psi 实例保留给 Process.Start）：
//   stloc V                      // [psi] -> [], V=psi
//   ldloc V                      // [V]
//   dup                          // [V,V]
//   callvirt get_FileName()      // [V,file]
//   call Path::GetFullPath(string) // [V,abs]
//   callvirt set_FileName(string)// []       (实例 V 与值 abs 都被消耗)
//   ldloc V                      // [V]      (恢复原 psi)
//
// 只在 --out 写新件；dry 只报点不动盘。写后重开逐点 VERIFY。
internal static class P
{
    private const string PsType = "System.Diagnostics.ProcessStartInfo";
    private const string ProcType = "System.Diagnostics.Process";
    private const string PathType = "System.IO.Path";

    private static IEnumerable<TypeDefinition> All(IEnumerable<TypeDefinition> ts)
    {
        foreach (var t in ts) { yield return t; foreach (var n in All(t.NestedTypes)) yield return n; }
    }

    private sealed class Site
    {
        public MethodDefinition Method;
        public Instruction Call;
        public int OrigOffset;
        public MethodReference Start;
    }

    private static List<Site> FindSites(ModuleDefinition mod, out int typeCount, out int methodsWithBody)
    {
        var sites = new List<Site>();
        typeCount = 0;
        methodsWithBody = 0;
        foreach (var t in All(mod.Types))
        {
            typeCount++;
            foreach (var m in t.Methods)
            {
                if (!m.HasBody) continue;
                methodsWithBody++;
                var il = m.Body.Instructions;
                for (int i = 0; i < il.Count; i++)
                {
                    var ins = il[i];
                    if (ins.OpCode.Code != Code.Call) continue;
                    var mr = ins.Operand as MethodReference;
                    if (mr == null) continue;
                    if (mr.Name != "Start") continue;
                    if (mr.DeclaringType.FullName != ProcType) continue;
                    if (mr.Parameters.Count != 1) continue;
                    if (mr.Parameters[0].ParameterType.FullName != PsType) continue;
                    sites.Add(new Site { Method = m, Call = ins, OrigOffset = ins.Offset, Start = mr });
                }
            }
        }
        return sites;
    }

    // 逐点检查：call 前的 7 条指令必须是插入序列，且 call 仍是 Process.Start(ProcessStartInfo)。
    private static string CheckPattern(MethodBody body, Instruction call)
    {
        var il = body.Instructions;
        int idx = il.IndexOf(call);
        if (idx < 0) return "call_not_in_body";
        if (idx < 7) return "no_room_before_call idx=" + idx;
        var seq = new Instruction[7];
        for (int k = 0; k < 7; k++) seq[k] = il[idx - 7 + k];

        if (seq[0].OpCode.Code != Code.Stloc) return "0_not_stloc:" + seq[0].OpCode;
        if (seq[1].OpCode.Code != Code.Ldloc) return "1_not_ldloc:" + seq[1].OpCode;
        if (seq[2].OpCode.Code != Code.Dup) return "2_not_dup:" + seq[2].OpCode;
        if (seq[3].OpCode.Code != Code.Callvirt) return "3_not_callvirt:" + seq[3].OpCode;
        var m3 = seq[3].Operand as MethodReference;
        if (m3 == null || m3.Name != "get_FileName" || m3.DeclaringType.FullName != PsType) return "3_not_get_FileName:" + seq[3].Operand;
        if (seq[4].OpCode.Code != Code.Call) return "4_not_call:" + seq[4].OpCode;
        var m4 = seq[4].Operand as MethodReference;
        if (m4 == null || m4.Name != "GetFullPath" || m4.DeclaringType.FullName != PathType) return "4_not_GetFullPath:" + seq[4].Operand;
        if (seq[5].OpCode.Code != Code.Callvirt) return "5_not_callvirt:" + seq[5].OpCode;
        var m5 = seq[5].Operand as MethodReference;
        if (m5 == null || m5.Name != "set_FileName" || m5.DeclaringType.FullName != PsType) return "5_not_set_FileName:" + seq[5].Operand;
        if (seq[6].OpCode.Code != Code.Ldloc) return "6_not_ldloc:" + seq[6].OpCode;

        var v0 = seq[0].Operand as VariableDefinition;
        var v1 = seq[1].Operand as VariableDefinition;
        var v6 = seq[6].Operand as VariableDefinition;
        if (v0 == null || v1 == null || v6 == null) return "local_operand_not_vardef";
        if (v0.Index != v1.Index || v1.Index != v6.Index) return "local_mismatch " + v0.Index + "," + v1.Index + "," + v6.Index;
        if (v0.VariableType.FullName != PsType) return "local_type=" + v0.VariableType.FullName;

        var mrCall = call.Operand as MethodReference;
        if (mrCall == null || mrCall.Name != "Start" || mrCall.DeclaringType.FullName != ProcType || mrCall.Parameters.Count != 1
            || mrCall.Parameters[0].ParameterType.FullName != PsType)
            return "call_not_Process.Start(ProcessStartInfo):" + call.Operand;
        return "OK";
    }

    private static int LoadCheck(string dll, string typeName, string methodName)
    {
        Console.WriteLine("LOADCHECK dll=" + dll);
        string dir = System.IO.Path.GetDirectoryName(System.IO.Path.GetFullPath(dll));
        var alc = new System.Runtime.Loader.AssemblyLoadContext("pm0134loadcheck", false);
        alc.Resolving += (ctx, name) =>
        {
            string p = System.IO.Path.Combine(dir, name.Name + ".dll");
            if (System.IO.File.Exists(p))
            {
                try { return ctx.LoadFromAssemblyPath(p); }
                catch (Exception e) { Console.WriteLine("RESOLVE_FAIL " + name.Name + " " + e.GetType().Name + ": " + e.Message); }
            }
            return null;
        };

        System.Reflection.Assembly asm;
        try { asm = alc.LoadFromAssemblyPath(System.IO.Path.GetFullPath(dll)); Console.WriteLine("LOAD_OK " + asm.FullName); }
        catch (Exception e) { Console.WriteLine("LOAD_FAIL " + e.GetType().Name + ": " + e.Message); return 9; }

        int bad = 0;
        Type[] types;
        try
        {
            types = asm.GetTypes();
            Console.WriteLine("GETTYPES_OK count=" + types.Length);
        }
        catch (System.Reflection.ReflectionTypeLoadException ex)
        {
            types = ex.Types;
            int loaded = types.Count(t => t != null), missing = types.Count(t => t == null);
            Console.WriteLine("GETTYPES_PARTIAL loaded=" + loaded + " missing=" + missing);
            var kinds = ex.LoaderExceptions.Where(e => e != null).GroupBy(e => e.GetType().Name).OrderBy(g => g.Key).Select(g => g.Key + "=" + g.Count());
            Console.WriteLine("LOADER_EXCEPTION_KINDS " + string.Join(" ", kinds));
            foreach (var e in ex.LoaderExceptions.Where(e => e != null))
            {
                var n = e.GetType().Name;
                if (n.Contains("BadImageFormat") || n.Contains("InvalidProgram")) { Console.WriteLine("BAD_LOAD_EXCEPTION " + n + ": " + e.Message); bad++; }
            }
        }
        catch (Exception e) { Console.WriteLine("GETTYPES_FAIL " + e.GetType().Name + ": " + e.Message); return 9; }

        if (typeName != null)
        {
            Type t = types.FirstOrDefault(x => x != null && x.FullName == typeName) ?? asm.GetType(typeName);
            if (t == null) { Console.WriteLine("TYPE_NOT_LOADED " + typeName); return 10; }
            Console.WriteLine("TYPE_OK " + t.FullName);
            if (methodName != null)
            {
                var ms = t.GetMethods(System.Reflection.BindingFlags.Public | System.Reflection.BindingFlags.NonPublic
                                      | System.Reflection.BindingFlags.Static | System.Reflection.BindingFlags.Instance)
                          .Where(m => m.Name == methodName).ToList();
                Console.WriteLine("METHOD_COUNT " + methodName + "=" + ms.Count);
                if (ms.Count == 0) return 11;
                foreach (var m in ms)
                {
                    try
                    {
                        System.Runtime.CompilerServices.RuntimeHelpers.PrepareMethod(m.MethodHandle);
                        Console.WriteLine("JIT_METHOD_OK " + t.FullName + "::" + m.Name + " params=" + m.GetParameters().Length);
                    }
                    catch (Exception e) { Console.WriteLine("JIT_METHOD_FAIL " + t.FullName + "::" + m.Name + " " + e.GetType().Name + ": " + e.Message); bad++; }
                }
            }
        }
        Console.WriteLine(bad == 0 ? "LOADCHECK_RESULT OK" : "LOADCHECK_RESULT FAIL bad=" + bad);
        return bad == 0 ? 0 : 12;
    }

    private static int Main(string[] a)
    {
        if (a.Length >= 2 && a[0] == "--loadcheck")
            return LoadCheck(a[1], a.Length > 2 ? a[2] : null, a.Length > 3 ? a[3] : null);

        // 支持任务约定的 --in <dll> --out <dll> [dry]；也兼容 pm0137a 的位置参数形式。
        string inDll = null, outDll = null;
        bool dry = false;
        for (int i = 0; i < a.Length; i++)
        {
            if (a[i] == "--in") { if (++i >= a.Length) { Console.WriteLine("ARG_MISSING --in value"); return 2; } inDll = a[i]; }
            else if (a[i] == "--out") { if (++i >= a.Length) { Console.WriteLine("ARG_MISSING --out value"); return 2; } outDll = a[i]; }
            else if (a[i] == "dry" || a[i] == "--dry") dry = true;
            else if (inDll == null) inDll = a[i];
            else if (outDll == null) outDll = a[i];
            else { Console.WriteLine("usage: pm0134-abspath --in <dll> --out <dll> [dry]"); return 2; }
        }
        if (inDll == null || outDll == null) { Console.WriteLine("usage: pm0134-abspath --in <dll> --out <dll> [dry]"); return 2; }
        Console.WriteLine("ARGS in=" + inDll + " out=" + outDll + " dry=" + dry);

        // 写元数据时要解析参数/常量类型（本件遇到 TaskDialog），搜索目录＝输入件所在 app 目录。
        var resolver = new DefaultAssemblyResolver();
        resolver.AddSearchDirectory(System.IO.Path.GetDirectoryName(System.IO.Path.GetFullPath(inDll)));
        var rp = new ReaderParameters { AssemblyResolver = resolver };
        var asm = AssemblyDefinition.ReadAssembly(inDll, rp);
        var mod = asm.MainModule;
        Console.WriteLine("INPUT " + inDll);
        Console.WriteLine("MODULE " + mod.Name + " runtime=" + mod.Runtime);
        Console.WriteLine("CORLIB " + mod.TypeSystem.CoreLibrary);
        foreach (var r in mod.AssemblyReferences) Console.WriteLine("ASMREF " + r.Name + " " + r.Version);

        int typeCount, methodsWithBody;
        var sites = FindSites(mod, out typeCount, out methodsWithBody);
        Console.WriteLine("SCAN types=" + typeCount + " methods_with_body=" + methodsWithBody + " points=" + sites.Count);
        for (int i = 0; i < sites.Count; i++)
            Console.WriteLine("POINT[" + i + "] " + sites[i].Method.FullName + " @IL_" + sites[i].OrigOffset.ToString("x4"));

        int bad = 0;
        Action<bool, string> need = (ok, what) =>
        {
            if (!ok) { Console.WriteLine("PRECOND_FAIL " + what); bad++; }
        };
        need(sites.Count >= 1, "call_sites>=1 (found " + sites.Count + ")");
        for (int i = 0; i < sites.Count; i++)
        {
            var s = sites[i];
            need(s.Method.HasBody, "[" + i + "] target has body " + s.Method.FullName);
            need(s.Start.Parameters.Count == 1 && s.Start.Parameters[0].ParameterType.FullName == PsType,
                "[" + i + "] Start(ProcessStartInfo) signature");
            need(!(s.Start.Parameters[0].ParameterType is TypeSpecification), "[" + i + "] psi type is not a TypeSpecification");
        }
        if (bad != 0) { Console.WriteLine("PRECOND_FAIL_COUNT " + bad); return 7; }
        Console.WriteLine("PRECOND_OK");

        if (dry)
        {
            Console.WriteLine("DRY_RUN_WOULD_CHANGE_POINTS=" + sites.Count);
            for (int i = 0; i < sites.Count; i++)
                Console.WriteLine("DRY_POINT[" + i + "] method=" + sites[i].Method.FullName + " IL_" + sites[i].OrigOffset.ToString("x4"));
            Console.WriteLine("DRY_RUN_NOTHING_WRITTEN");
            return 0;
        }

        // System.IO.Path 的 TypeReference：用模块自己的核心库作用域（mscorlib / System.Runtime），
        // 不能用当前 .NET 10 进程里的 System.Private.CoreLib（被补丁件跑在别的运行时上）。
        var pathRef = new TypeReference("System.IO", "Path", mod, mod.TypeSystem.CoreLibrary);
        Console.WriteLine("PATHTYPE System.IO.Path scope=" + pathRef.Scope);

        for (int i = 0; i < sites.Count; i++)
        {
            var s = sites[i];
            var body = s.Method.Body;
            var psiType = s.Start.Parameters[0].ParameterType;

            var v = new VariableDefinition(psiType);
            body.Variables.Add(v);

            var getF = new MethodReference("get_FileName", mod.TypeSystem.String, psiType) { HasThis = true };
            var setF = new MethodReference("set_FileName", mod.TypeSystem.Void, psiType) { HasThis = true };
            setF.Parameters.Add(new ParameterDefinition(mod.TypeSystem.String));
            var getFull = new MethodReference("GetFullPath", mod.TypeSystem.String, pathRef) { HasThis = false };
            getFull.Parameters.Add(new ParameterDefinition(mod.TypeSystem.String));

            var seq = new List<Instruction>
            {
                Instruction.Create(OpCodes.Stloc, v),
                Instruction.Create(OpCodes.Ldloc, v),
                Instruction.Create(OpCodes.Dup),
                Instruction.Create(OpCodes.Callvirt, getF),
                Instruction.Create(OpCodes.Call, getFull),
                Instruction.Create(OpCodes.Callvirt, setF),
                Instruction.Create(OpCodes.Ldloc, v),
            };

            var ilp = body.GetILProcessor();
            foreach (var ins in seq) ilp.InsertBefore(s.Call, ins);

            // 若有分支/switch 直接跳到原 call，改指到插入序列首条，保证该路径也执行解析。
            foreach (var other in body.Instructions)
            {
                if (other == seq[0]) continue;
                if (ReferenceEquals(other.Operand, s.Call)) other.Operand = seq[0];
                else if (other.Operand is Instruction[] targets)
                {
                    for (int k = 0; k < targets.Length; k++)
                        if (ReferenceEquals(targets[k], s.Call)) targets[k] = seq[0];
                }
            }

            // 插入序列在该点的峰值比原栈深多 1；原 MaxStackSize 是原栈深上界，故 +1 足够。
            body.MaxStackSize = (ushort)(body.MaxStackSize + 1);
            Console.WriteLine("PATCH_INSERT[" + i + "] " + s.Method.FullName + " before IL_" + s.OrigOffset.ToString("x4")
                + " local=V_" + v.Index + " maxstack=" + body.MaxStackSize);
        }

        asm.Write(outDll);
        Console.WriteLine("WRITE_OK " + outDll);

        // ---- 写后 VERIFY：重开输出件，逐点断言 ----
        var chk = AssemblyDefinition.ReadAssembly(outDll);
        int cTypes, cMethods;
        var csites = FindSites(chk.MainModule, out cTypes, out cMethods);
        Console.WriteLine("VERIFY_SCAN types=" + cTypes + " methods_with_body=" + cMethods + " points=" + csites.Count + " expected=" + sites.Count);

        int fail = 0;
        if (csites.Count != sites.Count) { Console.WriteLine("VERIFY_FAIL point_count=" + csites.Count + " expected=" + sites.Count); fail++; }
        if (cTypes != typeCount) { Console.WriteLine("VERIFY_FAIL type_count=" + cTypes + " expected=" + typeCount); fail++; }

        var exp = sites.GroupBy(s => s.Method.FullName).ToDictionary(g => g.Key, g => g.Count());
        var act = csites.GroupBy(s => s.Method.FullName).ToDictionary(g => g.Key, g => g.Count());
        foreach (var kv in exp)
        {
            if (!act.TryGetValue(kv.Key, out int n) || n != kv.Value)
            { Console.WriteLine("VERIFY_FAIL method_points " + kv.Key + " expected=" + kv.Value + " actual=" + (act.ContainsKey(kv.Key) ? act[kv.Key] : 0)); fail++; }
        }
        foreach (var kv in act)
            if (!exp.ContainsKey(kv.Key))
            { Console.WriteLine("VERIFY_FAIL unexpected_method " + kv.Key); fail++; }

        for (int i = 0; i < csites.Count; i++)
        {
            var s = csites[i];
            var r = CheckPattern(s.Method.Body, s.Call);
            if (r != "OK")
            {
                Console.WriteLine("VERIFY_FAIL [" + i + "] " + s.Method.FullName + " @IL_" + s.Call.Offset.ToString("x4") + " " + r);
                fail++;
            }
            else
            {
                Console.WriteLine("VERIFY_OK [" + i + "] " + s.Method.FullName + " @IL_" + s.Call.Offset.ToString("x4")
                    + " seq7=stloc/ldloc/dup/get_FileName/GetFullPath/set_FileName/ldloc call=Process.Start(ProcessStartInfo)");
            }
        }

        if (fail != 0) { Console.WriteLine("VERIFY_FAIL_COUNT " + fail); return 8; }
        Console.WriteLine("VERIFY_OK_ALL points=" + csites.Count);
        return 0;
    }
}
