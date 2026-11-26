using System;
using System.Collections.Generic;
using System.Linq;
using Mono.Cecil;
using Mono.Cecil.Cil;

// PM-0281 B15-S4-AG: neutralize the RepoProcess launch race at the IL level.
// Target: SourceTree.Utils.RepoProcess::InternalLaunch(bool, ProcessPriorityClass)
//
// Two Process members inside the try race an instantly-exiting child and both throw
// InvalidOperationException("Cannot process request because the process (PID) has exited."),
// which the catch maps to _exitCode=999:
//   1) IL_048D..#0494: ldarg.0 / ldloc.1 / callvirt Process::get_StartTime / stfld processStartTime
//      (EnsureState(State.HaveProcessInfo): /proc entry gone -> ProcessHasExited).  This is the
//      offender actually hit in the B-strace scenario: every [999] log line shows
//      "Elapsed time 739945…" i.e. processStartTime is still default before the catch.
//   2) IL_04A9..#04AB: ldloc.1 / ldarg.2 / callvirt Process::set_PriorityClass
//      (AF's reported site; write value is always Normal = Linux default, semantic no-op).
//
// Patch (ticket option 2, extended to the real thrower):
//   (1) ldloc.1 -> nop ; callvirt get_StartTime -> call DateTime::get_Now
//       (reuse the existing memberref at IL_0009; stack [arg0] -> [arg0, DateTime] -> stfld)
//   (2) callvirt set_PriorityClass -> pop; pop (receiver + value consumed, never called)
// No new method/string/EH; stack stays balanced; one method changed.
//
// usage:
//   pm0281-prio <in.dll> <out.dll> [dry|--dry]   patch (dry = no write)
//   pm0281-prio --compare <a.dll> <b.dll>        method-level IL diff
//   pm0281-prio --dump <dll>                     print InternalLaunch IL + EH
internal static class P
{
    private const string TypeName = "SourceTree.Utils.RepoProcess";
    private const string MethodName = "InternalLaunch";
    private const string ProcType = "System.Diagnostics.Process";
    private const string PrioType = "System.Diagnostics.ProcessPriorityClass";

    private static IEnumerable<TypeDefinition> All(IEnumerable<TypeDefinition> ts)
    {
        foreach (var t in ts) { yield return t; foreach (var n in All(t.NestedTypes)) yield return n; }
    }

    private static Dictionary<string, string> MethodMap(AssemblyDefinition asm)
    {
        var map = new Dictionary<string, string>();
        foreach (var t in All(asm.MainModule.Types))
            foreach (var m in t.Methods)
            {
                if (!m.HasBody) continue;
                var sb = new System.Text.StringBuilder();
                foreach (var i in m.Body.Instructions) sb.Append(i.OpCode.Name).Append(' ').Append(i.Operand?.ToString() ?? "").Append('\n');
                map[t.FullName + "::" + m.FullName] = sb.ToString();
            }
        return map;
    }

    private static readonly List<string> ExtraRefDirs = new List<string>();

    private static AssemblyDefinition Read(string path)
    {
        var resolver = new DefaultAssemblyResolver();
        resolver.AddSearchDirectory(System.IO.Path.GetDirectoryName(System.IO.Path.GetFullPath(path)));
        foreach (var d in ExtraRefDirs) resolver.AddSearchDirectory(d);
        return AssemblyDefinition.ReadAssembly(path, new ReaderParameters { AssemblyResolver = resolver });
    }

    private static int Compare(string pa, string pb)
    {
        using (var A = Read(pa))
        using (var B = Read(pb))
        {
            var a = MethodMap(A); var b = MethodMap(B);
            int changed = 0, added = 0, removed = 0;
            foreach (var kv in a)
            {
                if (!b.ContainsKey(kv.Key)) { Console.WriteLine("REMOVED " + kv.Key); removed++; }
                else if (b[kv.Key] != kv.Value) { Console.WriteLine("CHANGED " + kv.Key); changed++; }
            }
            foreach (var kv in b) if (!a.ContainsKey(kv.Key)) { Console.WriteLine("ADDED " + kv.Key); added++; }
            Console.WriteLine($"SUMMARY changed={changed} added={added} removed={removed} totalA={a.Count} totalB={b.Count}");
            return (changed == 1 && added == 0 && removed == 0) ? 0 : 1;
        }
    }

    private static MethodDefinition FindLaunch(ModuleDefinition mod, out TypeDefinition type)
    {
        type = All(mod.Types).FirstOrDefault(t => t.FullName == TypeName);
        if (type == null) return null;
        return type.Methods.FirstOrDefault(x => x.Name == MethodName && x.HasBody
            && x.Parameters.Count == 2
            && x.Parameters[0].ParameterType.FullName == "System.Boolean"
            && x.Parameters[1].ParameterType.FullName == PrioType);
    }

    private static int Dump(string path)
    {
        using (var asm = Read(path))
        {
            TypeDefinition type;
            var m = FindLaunch(asm.MainModule, out type);
            if (m == null) { Console.WriteLine("METHOD_MISSING"); return 3; }
            Console.WriteLine("=== " + m.FullName + " params=" + string.Join(",", m.Parameters.Select(p => p.ParameterType.Name))
                + " il=" + m.Body.CodeSize + " locals=" + m.Body.Variables.Count + " eh=" + m.Body.ExceptionHandlers.Count);
            foreach (var h in m.Body.ExceptionHandlers)
                Console.WriteLine("EH " + h.HandlerType + " try=" + h.TryStart.Offset.ToString("X4") + ".." + h.TryEnd.Offset.ToString("X4")
                    + " handler=" + h.HandlerStart.Offset.ToString("X4") + ".." + h.HandlerEnd.Offset.ToString("X4")
                    + " catch=" + (h.CatchType?.FullName ?? "-"));
            foreach (var x in m.Body.Instructions)
                Console.WriteLine("IL_" + x.Offset.ToString("X4") + ": " + x);
            return 0;
        }
    }

    private static int Main(string[] argv)
    {
        int rd = Array.IndexOf(argv, "--refdir");
        if (rd >= 0 && rd + 1 < argv.Length) ExtraRefDirs.Add(argv[rd + 1]);
        if (argv.Length >= 4 && argv[0] == "--compare") return Compare(argv[1], argv[2]);
        if (argv.Length >= 2 && argv[0] == "--dump") return Dump(argv[1]);
        if (argv.Length < 2) { Console.WriteLine("usage: pm0281-prio <in.dll> <out.dll> [dry] | --compare a b | --dump dll"); return 2; }
        bool dry = argv.Skip(2).Any(x => x == "dry" || x == "--dry");
        int typesBefore = 0, methodsBefore = 0;
        List<string> stringsBefore = null;
        Dictionary<string, string> ehBefore = null;
        AssemblyDefinition asm;
        try { asm = Read(argv[0]); }
        catch (Exception e) { Console.WriteLine("READ_FAIL " + e.GetType().Name + " " + e.Message); return 3; }
        using (asm)
        {
            var mod = asm.MainModule;
            TypeDefinition type;
            var m = FindLaunch(mod, out type);
            if (m == null) { Console.WriteLine("METHOD_MISSING " + TypeName + "::" + MethodName); return 3; }

            var ins = m.Body.Instructions;
            var sites = new List<Instruction>();
            var startSites = new List<Instruction>();
            foreach (var i in ins)
            {
                if (i.OpCode != OpCodes.Callvirt || !(i.Operand is MethodReference mr) || mr.DeclaringType == null || mr.DeclaringType.FullName != ProcType) continue;
                if (mr.Name == "set_PriorityClass") sites.Add(i);
                else if (mr.Name == "get_StartTime") startSites.Add(i);
            }
            int moduleWide = All(mod.Types).SelectMany(t => t.Methods).Where(x => x.HasBody)
                .SelectMany(x => x.Body.Instructions).Count(i => i.OpCode == OpCodes.Callvirt
                    && i.Operand is MethodReference r && r.DeclaringType != null && r.DeclaringType.FullName == ProcType
                    && (r.Name == "set_PriorityClass" || r.Name == "get_StartTime"));

            Console.WriteLine("METHOD " + m.FullName + " ins=" + ins.Count + " eh=" + m.Body.ExceptionHandlers.Count
                + " sites_prio=" + sites.Count + " sites_starttime=" + startSites.Count + " proc_race_sites_modulewide=" + moduleWide);
            if (sites.Count != 1 || startSites.Count != 1) { Console.WriteLine("PATTERN_FAIL expected exactly 1 site of each kind in method"); return 4; }
            var tgt = sites[0];
            int idx = ins.IndexOf(tgt);
            if (idx < 10) { Console.WriteLine("PATTERN_FAIL idx=" + idx); return 4; }

            // Expected pre-image (AF ildump #447..#456).
            var e10 = ins[idx - 10]; var e9 = ins[idx - 9]; var e8 = ins[idx - 8]; var e7 = ins[idx - 7];
            var e6 = ins[idx - 6]; var e5 = ins[idx - 5]; var e4 = ins[idx - 4]; var e3 = ins[idx - 3];
            var e2 = ins[idx - 2]; var e1 = ins[idx - 1];
            bool e4br = e4.OpCode == OpCodes.Brfalse || e4.OpCode == OpCodes.Brfalse_S;
            bool pre = e10.OpCode == OpCodes.Ldloc_1
                && e9.OpCode == OpCodes.Callvirt && e9.Operand is MethodReference mg && mg.Name == "get_HasExited" && mg.DeclaringType.FullName == ProcType
                && e8.OpCode == OpCodes.Ldc_I4_0
                && e7.OpCode == OpCodes.Ceq
                && e6.OpCode.Name.StartsWith("stloc")
                && e5.OpCode.Name.StartsWith("ldloc")
                && e4br
                && e3.OpCode == OpCodes.Nop
                && e2.OpCode == OpCodes.Ldloc_1
                && e1.OpCode == OpCodes.Ldarg_2;
            if (!pre)
            {
                Console.WriteLine("PATTERN_FAIL pre-image mismatch: "
                    + string.Join(" | ", new[] { e10, e9, e8, e7, e6, e5, e4, e3, e2, e1 }.Select(x => x.ToString())));
                return 4;
            }
            Console.WriteLine("PREIMAGE_OK prio-block at idx=" + idx + " brfalse->" + e4.Operand);

            // StartTime pre-image: ldarg.0 / ldloc.1 / callvirt get_StartTime / stfld processStartTime
            var ts = startSites[0];
            int si = ins.IndexOf(ts);
            if (si < 2 || si + 1 >= ins.Count) { Console.WriteLine("PATTERN_FAIL starttime idx=" + si); return 4; }
            var s2 = ins[si - 2]; var s1 = ins[si - 1]; var s0 = ins[si + 1];
            bool sPre = s2.OpCode == OpCodes.Ldarg_0 && s1.OpCode == OpCodes.Ldloc_1
                && s0.OpCode == OpCodes.Stfld && s0.Operand is FieldReference sfr && sfr.Name == "processStartTime";
            bool sTargeted = ins.Any(x => x.Operand == s1 || x.Operand == ts);
            if (!sPre || sTargeted)
            {
                Console.WriteLine("PATTERN_FAIL starttime pre-image: " + s2 + " | " + s1 + " | " + ts + " | " + s0 + " targeted=" + sTargeted);
                return 4;
            }
            Console.WriteLine("PREIMAGE_OK starttime-block at idx=" + si + " field=" + s0.Operand);

            // Reuse an existing System.DateTime::get_Now memberref (IL_0009 already calls it).
            MethodReference nowRef = All(mod.Types).SelectMany(t => t.Methods).Where(x => x.HasBody)
                .SelectMany(x => x.Body.Instructions).Select(x => x.Operand).OfType<MethodReference>()
                .FirstOrDefault(x => x.Name == "get_Now" && x.DeclaringType != null && x.DeclaringType.FullName == "System.DateTime");
            if (nowRef == null) { Console.WriteLine("PATTERN_FAIL DateTime::get_Now ref missing"); return 4; }
            Console.WriteLine("NOW_REF=" + nowRef.FullName);

            // Track module shape for the no-new-* assertions.
            typesBefore = All(mod.Types).Count();
            methodsBefore = All(mod.Types).SelectMany(t => t.Methods).Count(x => x.HasBody);
            stringsBefore = All(mod.Types).SelectMany(t => t.Methods).Where(x => x.HasBody)
                .SelectMany(x => x.Body.Instructions).Where(x => x.OpCode == OpCodes.Ldstr)
                .Select(x => (string)x.Operand).OrderBy(x => x, StringComparer.Ordinal).ToList();
            ehBefore = All(mod.Types).SelectMany(t => t.Methods).Where(x => x.HasBody)
                .ToDictionary(x => x.FullName, x => x.Body.ExceptionHandlers.Count + "/" + string.Join(",", x.Body.ExceptionHandlers.Select(h => h.HandlerType + (h.CatchType == null ? "" : ":" + h.CatchType.FullName))));

            if (dry)
            {
                Console.WriteLine("DRY_RUN would patch: ldloc.1->nop + `" + ts + "` -> call DateTime::get_Now");
                Console.WriteLine("DRY_RUN would patch: `" + tgt + "` -> pop; pop");
                Console.WriteLine("DRY_RUN points=2 changed=1 added=0 removed=0");
                return 0;
            }

            var il = m.Body.GetILProcessor();
            // (1) StartTime race: kill the Process read, use DateTime.Now instead.
            il.Replace(s1, il.Create(OpCodes.Nop));
            il.Replace(ts, il.Create(OpCodes.Call, nowRef));
            Console.WriteLine("PATCHED ldloc.1 -> nop; callvirt get_StartTime -> call DateTime::get_Now");
            // (2) PriorityClass no-op.
            var popA = il.Create(OpCodes.Pop);
            var popB = il.Create(OpCodes.Pop);
            il.Replace(tgt, popA);
            il.InsertAfter(popA, popB);
            Console.WriteLine("PATCHED callvirt set_PriorityClass -> pop; pop");

            try { asm.Write(argv[1], new WriterParameters { WriteSymbols = false }); }
            catch (Exception e) { Console.WriteLine("WRITE_FAIL " + e.GetType().Name + " " + e.Message); return 5; }
            Console.WriteLine("WROTE " + argv[1]);
        }

        // ---- reopen and VERIFY the written file ----
        using (var v = Read(argv[1]))
        {
            var mod = v.MainModule;
            TypeDefinition type;
            var m = FindLaunch(mod, out type);
            if (m == null) { Console.WriteLine("VERIFY_FAIL method_missing"); return 8; }
            var ins = m.Body.Instructions;
            int sites = ins.Count(i => i.OpCode == OpCodes.Callvirt && i.Operand is MethodReference mr
                && mr.Name == "set_PriorityClass" && mr.DeclaringType.FullName == ProcType);
            int startReads = ins.Count(i => i.OpCode == OpCodes.Callvirt && i.Operand is MethodReference mr2
                && mr2.Name == "get_StartTime" && mr2.DeclaringType.FullName == ProcType);
            int pops = ins.Count(i => i.OpCode == OpCodes.Pop);
            Console.WriteLine("VERIFY method_ins=" + ins.Count + " set_PriorityClass=" + sites + " get_StartTime=" + startReads + " pop=" + pops + " eh=" + m.Body.ExceptionHandlers.Count);
            if (sites != 0) { Console.WriteLine("VERIFY_FAIL set_PriorityClass still present"); return 8; }
            if (startReads != 0) { Console.WriteLine("VERIFY_FAIL get_StartTime still present"); return 8; }
            if (pops < 2) { Console.WriteLine("VERIFY_FAIL pops=" + pops); return 8; }
            foreach (var h in m.Body.ExceptionHandlers)
                Console.WriteLine("VERIFY_EH " + h.HandlerType + " catch=" + (h.CatchType?.FullName ?? "-"));
            // the 999 mapping must survive untouched
            bool has999 = ins.Any(i => i.OpCode == OpCodes.Ldc_I4 && (int)i.Operand == 999);
            Console.WriteLine("VERIFY has_999_path=" + has999);
            if (!has999) { Console.WriteLine("VERIFY_FAIL 999 path gone"); return 8; }
            int typesAfter = All(mod.Types).Count();
            int methodsAfter = All(mod.Types).SelectMany(t => t.Methods).Count(x => x.HasBody);
            var stringsAfter = All(mod.Types).SelectMany(t => t.Methods).Where(x => x.HasBody)
                .SelectMany(x => x.Body.Instructions).Where(x => x.OpCode == OpCodes.Ldstr)
                .Select(x => (string)x.Operand).OrderBy(x => x, StringComparer.Ordinal).ToList();
            var ehAfter = All(mod.Types).SelectMany(t => t.Methods).Where(x => x.HasBody)
                .ToDictionary(x => x.FullName, x => x.Body.ExceptionHandlers.Count + "/" + string.Join(",", x.Body.ExceptionHandlers.Select(h => h.HandlerType + (h.CatchType == null ? "" : ":" + h.CatchType.FullName))));
            Console.WriteLine("VERIFY types=" + typesAfter + " methods_with_body=" + methodsAfter + " ldstr=" + stringsAfter.Count);
            if (typesAfter != typesBefore || methodsAfter != methodsBefore) { Console.WriteLine("VERIFY_FAIL type/method count changed"); return 8; }
            if (!stringsAfter.SequenceEqual(stringsBefore)) { Console.WriteLine("VERIFY_FAIL ldstr set changed"); return 8; }
            int ehDiff = ehAfter.Count(kv => !ehBefore.TryGetValue(kv.Key, out var s) || s != kv.Value);
            Console.WriteLine("VERIFY eh_methods_differing=" + ehDiff);
            if (ehDiff != 0) { Console.WriteLine("VERIFY_FAIL exception handlers changed"); return 8; }
            // starttime site: ldarg.0 / nop / call DateTime::get_Now / stfld processStartTime
            int nowSite = -1;
            for (int i = 1; i + 1 < ins.Count; i++)
                if (ins[i].OpCode == OpCodes.Call && ins[i].Operand is MethodReference nr
                    && nr.Name == "get_Now" && nr.DeclaringType != null && nr.DeclaringType.FullName == "System.DateTime"
                    && ins[i - 1].OpCode == OpCodes.Nop
                    && ins[i + 1].OpCode == OpCodes.Stfld && (ins[i + 1].Operand?.ToString() ?? "").Contains("processStartTime"))
                { nowSite = i; break; }
            Console.WriteLine("VERIFY_NOW_SITE_FOUND=" + (nowSite >= 0));
            if (nowSite >= 0)
            {
                int from = Math.Max(0, nowSite - 3), to = Math.Min(ins.Count - 1, nowSite + 3);
                for (int i = from; i <= to; i++) Console.WriteLine("  IL_" + ins[i].Offset.ToString("X4") + ": " + ins[i]);
            }
            // priority site: ldloc.1 / ldarg.2 / pop / pop
            int pi = -1;
            for (int i = 3; i < ins.Count; i++)
                if (ins[i].OpCode == OpCodes.Pop && ins[i - 1].OpCode == OpCodes.Pop && ins[i - 2].OpCode == OpCodes.Ldarg_2 && ins[i - 3].OpCode == OpCodes.Ldloc_1) { pi = i; break; }
            Console.WriteLine("VERIFY_PRIO_SITE_FOUND=" + (pi >= 0));
            if (pi >= 0)
            {
                int from = Math.Max(0, pi - 4), to = Math.Min(ins.Count - 1, pi + 4);
                for (int i = from; i <= to; i++) Console.WriteLine("  IL_" + ins[i].Offset.ToString("X4") + ": " + ins[i]);
            }
            if (pi < 0 || nowSite < 0) return 8;
        }

        // method-level compare against the input (same口径 as PM-0140 changed=1/added=0/removed=0)
        int rc = Compare(argv[0], argv[1]);
        Console.WriteLine("SELFCOMPARE_RC=" + rc);
        return rc == 0 ? 0 : 8;
    }
}
