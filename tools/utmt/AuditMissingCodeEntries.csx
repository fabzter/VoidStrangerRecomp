// Audits which code entries did NOT get a dumped .gml file in decompiled/code/CodeEntries, and why.
// Writes decompiled/code/missing_entries.txt.
using System.Text;
using System;
using System.IO;
using System.Linq;
using System.Threading;
using System.Threading.Tasks;
using UndertaleModLib.Util;
using UndertaleModLib.Decompiler;
using UndertaleModLib.Models;

EnsureDataLoaded();

string outFile = "/Users/fabzter/src/VoidStrangerRecomp/decompiled/code/missing_entries.txt";
string codeDir = "/Users/fabzter/src/VoidStrangerRecomp/decompiled/code/CodeEntries";

var filesOnDisk = new System.Collections.Generic.HashSet<string>(
    Directory.GetFiles(codeDir, "*.gml").Select(f => Path.GetFileNameWithoutExtension(f)),
    StringComparer.OrdinalIgnoreCase);

StringBuilder report = new();
int total = Data.Code.Count;
int present = 0, missing = 0, zeroInstr = 0, childEntries = 0, unknownNonEmpty = 0, dumpableButMissing = 0;

GlobalDecompileContext context = new(Data);

foreach (var entry in Data.Code)
{
    string name = entry.Name.Content;
    bool onDisk = filesOnDisk.Contains(name);
    bool isChild = entry.ParentEntry != null;
    int instrLen = -1;
    try { instrLen = entry.Instructions.Count; } catch { }

    if (onDisk)
    {
        present++;
        continue;
    }

    missing++;
    string reason;
    if (isChild)
    {
        childEntries++;
        reason = "child-entry of " + (entry.ParentEntry.Name?.Content ?? "?");
    }
    else if (instrLen == 0)
    {
        zeroInstr++;
        reason = "zero instructions (root entry)";
    }
    else
    {
        unknownNonEmpty++;
        // Actually try to decompile: if it produces content, the dump SHOULD have written it
        string gml = null;
        string err = null;
        try
        {
            gml = GetDecompiledText(entry, context);
        }
        catch (Exception ex)
        {
            err = ex.Message.Split('\n')[0];
        }
        if (err != null)
        {
            reason = $"decompile threw: {err} (instructions={instrLen})";
        }
        else if (!string.IsNullOrWhiteSpace(gml))
        {
            dumpableButMissing++;
            reason = $"PRODUCES GML (len={gml.Length}, instructions={instrLen}) but no file on disk — possible filename collision";
        }
        else
        {
            reason = $"decompiles to empty (instructions={instrLen})";
        }
    }
    report.AppendLine($"{name}\t{reason}");
}

// check for case-insensitive filename collisions across ALL entry names
var allNames = Data.Code.Select(e => e.Name.Content).ToList();
var collisions = allNames
    .GroupBy(n => n.ToLowerInvariant())
    .Where(g => g.Count() > 1)
    .Select(g => $"{g.Key} x{g.Count()}: {string.Join(" | ", g)}")
    .ToList();

string summary =
    $"total_entries={total}\n" +
    $"distinct_files_on_disk={filesOnDisk.Count}\n" +
    $"present={present}\n" +
    $"missing={missing}\n" +
    $"missing_child_entries={childEntries}\n" +
    $"missing_zero_instructions={zeroInstr}\n" +
    $"missing_decompile_throws_or_empty={unknownNonEmpty - dumpableButMissing}\n" +
    $"missing_but_produces_gml={dumpableButMissing}\n" +
    $"case_insensitive_name_collisions={collisions.Count}\n";

File.WriteAllText(outFile, summary + "\n--- collisions ---\n" + string.Join("\n", collisions) + "\n\n--- missing entries ---\n" + report.ToString());
Console.WriteLine(summary + "Report written to " + outFile);
