// Hardcoded-path strings exporter for Void Stranger (no interactive prompts — CLI safe).
// Outputs into <repo>/decompiled/strings/:
//   strings.json              — lossless, array ordered by string-table index (index == array position)
//   strings.txt               — classic one-string-per-line dump, EXCLUDING strings containing newlines
//   strings_with_newlines.txt — informational dump of the strings skipped from strings.txt
//   manifest.txt              — counts and stats
using System.Text;
using System;
using System.IO;
using System.Threading;
using System.Threading.Tasks;
using UndertaleModLib.Util;

EnsureDataLoaded();

string outDir = "/Users/fabzter/src/VoidStrangerRecomp/decompiled/strings";
Directory.CreateDirectory(outDir);

int total = Data.Strings.Count;
int withNewlines = 0;
long totalChars = 0;

// 1. Lossless JSON (array ordered by index)
{
    StringBuilder json = new StringBuilder("{\n  \"count\": " + total + ",\n  \"strings\": [\n");
    for (int i = 0; i < total; i++)
    {
        string content = Data.Strings[i].Content ?? "";
        totalChars += content.Length;
        if (content.Contains('\n') || content.Contains('\r'))
            withNewlines++;
        json.Append("    " + JsonifyString(content));
        if (i < total - 1)
            json.Append(",");
        json.Append("\n");
    }
    json.Append("  ]\n}\n");
    File.WriteAllText(Path.Combine(outDir, "strings.json"), json.ToString());
}

// 2. Classic newline-free txt + separate newline list
using (StreamWriter writer = new StreamWriter(Path.Combine(outDir, "strings.txt")))
using (StreamWriter nlWriter = new StreamWriter(Path.Combine(outDir, "strings_with_newlines.txt")))
{
    foreach (var str in Data.Strings)
    {
        string content = str.Content ?? "";
        if (content.Contains('\n') || content.Contains('\r'))
        {
            nlWriter.WriteLine("---");
            nlWriter.WriteLine(content);
            continue;
        }
        writer.WriteLine(content);
    }
}

// 3. Manifest
File.WriteAllText(Path.Combine(outDir, "manifest.txt"),
    $"total_strings={total}\nstrings_with_newlines={withNewlines}\ntotal_chars={totalChars}\n");

Console.WriteLine($"Exported {total} strings ({withNewlines} containing newlines) to {outDir}");

static string JsonifyString(string str)
{
    StringBuilder sb = new StringBuilder();
    foreach (char ch in str)
    {
        if (ch == '\"') { sb.Append("\\\""); continue; }
        if (ch == '\\') { sb.Append("\\\\"); continue; }
        if (ch == '\b') { sb.Append("\\b"); continue; }
        if (ch == '\f') { sb.Append("\\f"); continue; }
        if (ch == '\n') { sb.Append("\\n"); continue; }
        if (ch == '\r') { sb.Append("\\r"); continue; }
        if (ch == '\t') { sb.Append("\\t"); continue; }
        if (Char.IsControl(ch))
        {
            sb.Append("\\u" + ((int)ch).ToString("x4"));
            continue;
        }
        sb.Append(ch);
    }
    return "\"" + sb.ToString() + "\"";
}
