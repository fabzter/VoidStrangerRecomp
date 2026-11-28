// vstool compile-check — round-trips every code entry of a data.win:
// decompile to GML (Underanalyzer) then compile back in memory (CompileGroup),
// recording per-entry success or the exact compiler error.
//
// This is the milestone-0 feasibility harness for the rebuild pipeline:
// it answers "can the GML the decompiler emits be compiled back by the
// same toolchain", per code entry, with real compiler diagnostics.

using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Text.Json;
using Underanalyzer.Decompiler;
using UndertaleModLib;
using UndertaleModLib.Compiler;
using UndertaleModLib.Decompiler;
using UndertaleModLib.Models;

namespace vstool
{
    public static class CompileHarness
    {
        // Directory containing UTMT CLI's GameSpecificData folder. The
        // decompiler needs these JSON definitions for correct GML output
        // (generic gamemaker.json applies to Void Stranger).
        private const string UtmtCliDir = "/Users/fabzter/tools/utmt-cli";

        public static int Run(string[] args)
        {
            var options = ParseArgs(args);

            Directory.CreateDirectory(options.OutDir);
            string reportPath = Path.Combine(options.OutDir, "compile-report.json");
            string progressPath = Path.Combine(options.OutDir, "compile-progress.ndjson");

            Console.Error.WriteLine($"compile-check: loading {options.DataWinPath} ...");
            UndertaleData data = LoadDataWin(options.DataWinPath);
            Console.Error.WriteLine($"loaded: {data.Code.Count} code entries, " +
                $"GML v{(data.IsGameMaker2() ? "2" : "1")}, bytecode version info: " +
                $"{data.GeneralInfo.Major}.{data.GeneralInfo.Minor}.{data.GeneralInfo.Release}.{data.GeneralInfo.Build}");

            // Game-specific data tailor decompiler output (builtin names etc).
            // BaseDirectory must contain the GameSpecificData folder.
            GameSpecificResolver.BaseDirectory = UtmtCliDir;
            GameSpecificResolver.Initialize(data);

            var globalContext = new GlobalDecompileContext(data);
            var decompileSettings = new DecompileSettings();

            var entries = data.Code.Cast<UndertaleCode>().ToList();
            if (options.Limit.HasValue)
                entries = entries.Take(options.Limit.Value).ToList();

            Console.Error.WriteLine($"processing {entries.Count} entries (strategy: {options.Strategy}) ...");

            var failures = new List<(string entry, string error)>();
            int compiled = 0;
            int processed = 0;

            using (var progress = new StreamWriter(progressPath, append: false))
            {
                void Journal(string entry, string status, string? error)
                {
                    // Compact hand-rolled JSON: NDJSON lines must survive partial writes.
                    progress.Write("{\"entry\":");
                    progress.Write(JsonSerializer.Serialize(entry));
                    progress.Write(",\"status\":");
                    progress.Write(JsonSerializer.Serialize(status));
                    if (error != null)
                    {
                        progress.Write(",\"error\":");
                        progress.Write(JsonSerializer.Serialize(error));
                    }
                    progress.WriteLine("}");
                    progress.Flush();
                }

                if (options.Strategy == "batch")
                {
                    (compiled, processed) = RunBatch(entries, data, globalContext, decompileSettings, failures, Journal);
                }
                else
                {
                    (compiled, processed) = RunPerEntry(entries, data, globalContext, decompileSettings, failures, Journal);
                }
            }

            var report = new CompileReport
            {
                Total = processed,
                Compiled = compiled,
                Failed = failures.Select(f => new CompileFailure { Entry = f.entry, Error = f.error }).ToList(),
                Strategy = options.Strategy,
            };

            string json = JsonSerializer.Serialize(report, new JsonSerializerOptions { WriteIndented = true });
            File.WriteAllText(reportPath, json);

            Console.Error.WriteLine($"done: {compiled}/{processed} compiled, {failures.Count} failed. Report: {reportPath}");
            return 0;
        }

        private static (int compiled, int processed) RunBatch(
            List<UndertaleCode> entries,
            UndertaleData data,
            GlobalDecompileContext globalContext,
            IDecompileSettings decompileSettings,
            List<(string entry, string error)> failures,
            Action<string, string, string?> journal)
        {
            // Phase 1: decompile every entry. Entries whose decompilation fails
            // cannot be round-tripped; record them as failures and exclude them
            // from the compile batch.
            var toCompile = new List<(UndertaleCode code, string gml)>();
            int processed = 0;
            foreach (var code in entries)
            {
                processed++;
                string name = EntryName(code);
                string? gml = TryDecompile(code, globalContext, decompileSettings, out string? error);
                if (gml == null)
                {
                    failures.Add((name, "decompile: " + error));
                    journal(name, "decompile-failed", error);
                }
                else
                {
                    toCompile.Add((code, gml));
                }
                if (processed % 100 == 0)
                    Console.Error.WriteLine($"  decompiled {processed}/{entries.Count}");
            }

            // Phase 2: queue everything into one CompileGroup and compile.
            var group = NewCompileGroup(data, globalContext);
            foreach (var (code, gml) in toCompile)
                group.QueueCodeReplace(code, gml);

            CompileResult result;
            try
            {
                result = group.Compile();
            }
            catch (Exception ex)
            {
                // A crashing batch compile must not take the report down with it.
                foreach (var (code, _) in toCompile)
                {
                    string name = EntryName(code);
                    string message = "compile batch exception: " + ex.Message;
                    failures.Add((name, message));
                    journal(name, "compile-failed", message);
                }
                return (0, processed);
            }
            return FinishBatch(result, toCompile, failures, journal, processed);
        }

        private static (int compiled, int processed) RunPerEntry(
            List<UndertaleCode> entries,
            UndertaleData data,
            GlobalDecompileContext globalContext,
            IDecompileSettings decompileSettings,
            List<(string entry, string error)> failures,
            Action<string, string, string?> journal)
        {
            int compiled = 0;
            int processed = 0;
            foreach (var code in entries)
            {
                processed++;
                string name = EntryName(code);

                string? gml = TryDecompile(code, globalContext, decompileSettings, out string? decompileError);
                if (gml == null)
                {
                    failures.Add((name, "decompile: " + decompileError));
                    journal(name, "decompile-failed", decompileError);
                }
                else
                {
                    var group = NewCompileGroup(data, globalContext);
                    group.QueueCodeReplace(code, gml);
                    CompileResult result;
                    try
                    {
                        result = group.Compile();
                    }
                    catch (Exception ex)
                    {
                        failures.Add((name, "compile exception: " + ex.Message));
                        journal(name, "compile-failed", "exception: " + ex.Message);
                        ReportProgress(processed, entries.Count);
                        continue;
                    }

                    string? error = ErrorForEntry(result, code);
                    if (error == null && result.Successful)
                    {
                        compiled++;
                        journal(name, "compile-ok", null);
                    }
                    else
                    {
                        error ??= "compile failed (no entry-specific diagnostic)";
                        failures.Add((name, error));
                        journal(name, "compile-failed", error);
                    }
                }

                ReportProgress(processed, entries.Count);
            }
            return (compiled, processed);
        }

        private static (int compiled, int processed) FinishBatch(
            CompileResult result,
            List<(UndertaleCode code, string gml)> toCompile,
            List<(string entry, string error)> failures,
            Action<string, string, string?> journal,
            int processed)
        {
            // CompileResult.Errors carries per-entry CompileError objects with
            // a Code reference; use reference equality to map back to entries.
            var errorByCode = new Dictionary<UndertaleCode, string>();
            if (result.Errors != null)
            {
                foreach (CompileError err in result.Errors)
                {
                    string message = err.GenerateDetailedMessage();
                    if (string.IsNullOrWhiteSpace(message))
                        message = err.BaseMessage ?? "unknown compile error";
                    if (err.Code != null)
                        errorByCode[err.Code] = message;
                }
            }

            int compiled = 0;
            foreach (var (code, _) in toCompile)
            {
                string name = EntryName(code);
                if (errorByCode.TryGetValue(code, out string? message))
                {
                    failures.Add((name, message));
                    journal(name, "compile-failed", message);
                }
                else if (result.Successful)
                {
                    compiled++;
                    journal(name, "compile-ok", null);
                }
                else
                {
                    // Batch failed but this entry has no specific diagnostic:
                    // report it honestly instead of guessing.
                    string message2 = "compile failed (batch unsuccessful, no entry-specific diagnostic)";
                    failures.Add((name, message2));
                    journal(name, "compile-failed", message2);
                }
            }
            return (compiled, processed);
        }

        private static CompileGroup NewCompileGroup(UndertaleData data, GlobalDecompileContext globalContext)
        {
            globalContext.PrepareForCompilation();
            var group = new CompileGroup(data, globalContext)
            {
                // Console app: everything is the main thread; run synchronously.
                MainThreadAction = action => action(),
            };
            return group;
        }

        private static string? TryDecompile(
            UndertaleCode code,
            GlobalDecompileContext globalContext,
            IDecompileSettings settings,
            out string? error)
        {
            try
            {
                var context = new DecompileContext(globalContext, code, settings);
                string gml = context.DecompileToString();
                if (gml.IndexOf("DECOMPILER FAILED", StringComparison.OrdinalIgnoreCase) >= 0)
                {
                    // Underanalyzer sometimes emits its failure as commented-out
                    // GML instead of throwing; that is not a round-trippable entry.
                    error = "decompiler emitted DECOMPILER FAILED sentinel";
                    return null;
                }
                error = null;
                return gml;
            }
            catch (Exception ex)
            {
                error = ex.Message;
                if (string.IsNullOrWhiteSpace(error))
                    error = ex.GetType().Name;
                return null;
            }
        }

        private static string? ErrorForEntry(CompileResult result, UndertaleCode code)
        {
            if (result.Errors == null)
                return null;
            foreach (CompileError err in result.Errors)
            {
                if (ReferenceEquals(err.Code, code))
                {
                    string message = err.GenerateDetailedMessage();
                    return string.IsNullOrWhiteSpace(message) ? err.BaseMessage : message;
                }
            }
            return null;
        }

        private static string EntryName(UndertaleCode code)
        {
            return code.Name?.Content ?? "<unnamed>";
        }

        private static void ReportProgress(int processed, int total)
        {
            if (processed % 25 == 0 || processed == total)
                Console.Error.WriteLine($"  {processed}/{total} entries processed");
        }

        private static UndertaleData LoadDataWin(string path)
        {
            using var stream = new FileStream(path, FileMode.Open, FileAccess.Read, FileShare.Read);
            UndertaleData data = UndertaleIO.Read(
                stream,
                (warning, isImportant) =>
                {
                    Console.Error.WriteLine("data.win warning" + (isImportant ? " (important)" : "") + ": " + warning);
                },
                message => Console.Error.WriteLine("data.win: " + message));
            return data;
        }

        private sealed class Options
        {
            public required string DataWinPath;
            public required string OutDir;
            public int? Limit;
            public string Strategy = "batch";
        }

        private static Options ParseArgs(string[] args)
        {
            var positional = new List<string>();
            int? limit = null;
            string strategy = "batch";

            for (int i = 0; i < args.Length; i++)
            {
                string arg = args[i];
                switch (arg)
                {
                    case "--limit":
                        if (++i >= args.Length || !int.TryParse(args[i], out int n) || n <= 0)
                            throw new UsageException("--limit requires a positive integer");
                        limit = n;
                        break;
                    case "--strategy":
                        if (++i >= args.Length)
                            throw new UsageException("--strategy requires 'batch' or 'per-entry'");
                        strategy = args[i];
                        if (strategy != "batch" && strategy != "per-entry")
                            throw new UsageException($"unknown strategy '{strategy}' (want 'batch' or 'per-entry')");
                        break;
                    default:
                        if (arg.StartsWith("--"))
                            throw new UsageException($"unknown flag '{arg}'");
                        positional.Add(arg);
                        break;
                }
            }

            if (positional.Count != 2)
                throw new UsageException("compile-check requires exactly <data.win> and <outdir>");

            string dataWin = Path.GetFullPath(positional[0]);
            if (!File.Exists(dataWin))
                throw new UsageException($"data.win not found: {dataWin}");

            return new Options
            {
                DataWinPath = dataWin,
                OutDir = positional[1],
                Limit = limit,
                Strategy = strategy,
            };
        }

        // Report shapes — property names map to the required JSON keys.
        private sealed class CompileReport
        {
            [System.Text.Json.Serialization.JsonPropertyName("total")]
            public int Total { get; set; }

            [System.Text.Json.Serialization.JsonPropertyName("compiled")]
            public int Compiled { get; set; }

            [System.Text.Json.Serialization.JsonPropertyName("failed")]
            public required List<CompileFailure> Failed { get; set; }

            [System.Text.Json.Serialization.JsonPropertyName("strategy")]
            public required string Strategy { get; set; }
        }

        private sealed class CompileFailure
        {
            [System.Text.Json.Serialization.JsonPropertyName("entry")]
            public required string Entry { get; set; }

            [System.Text.Json.Serialization.JsonPropertyName("error")]
            public required string Error { get; set; }
        }
    }
}
