// Hardcoded-path copy of stock ExportAllFonts.csx for Void Stranger (no interactive prompts — CLI safe).
// Dumps every font texture as PNG + glyph metrics CSV into <repo>/decompiled/fonts/,
// plus a fonts_summary.json with per-font metadata.
using System.Text;
using System;
using System.IO;
using System.Threading;
using System.Threading.Tasks;
using UndertaleModLib.Util;
using System.Linq;

EnsureDataLoaded();

string fntFolder = "/Users/fabzter/src/VoidStrangerRecomp/decompiled/fonts";
Directory.CreateDirectory(fntFolder);

int exportedCount = 0;
object countLock = new();

TextureWorker worker = null;
using (worker = new())
{
    await Task.Run(() => Parallel.ForEach(Data.Fonts, DumpFont));
}

// Summary JSON (written after parallel dump; read order from Data.Fonts for stable indexing)
{
    StringBuilder json = new StringBuilder("[\n");
    for (int i = 0; i < Data.Fonts.Count; i++)
    {
        var font = Data.Fonts[i];
        if (font is null) continue;
        json.Append("  {\n");
        json.Append($"    \"index\": {i},\n");
        json.Append($"    \"name\": {JsonifyString(font.Name?.Content ?? "")},\n");
        json.Append($"    \"displayName\": {JsonifyString(font.DisplayName?.Content ?? "")},\n");
        json.Append($"    \"emSize\": \"{font.EmSize}\",\n");
        json.Append($"    \"bold\": {font.Bold.ToString().ToLowerInvariant()},\n");
        json.Append($"    \"italic\": {font.Italic.ToString().ToLowerInvariant()},\n");
        json.Append($"    \"charset\": {font.Charset},\n");
        json.Append($"    \"antiAliasing\": {font.AntiAliasing},\n");
        json.Append($"    \"scaleX\": {font.ScaleX},\n");
        json.Append($"    \"scaleY\": {font.ScaleY},\n");
        json.Append($"    \"glyphCount\": {font.Glyphs.Count},\n");
        json.Append($"    \"ascender\": {font.Ascender}\n");
        json.Append("  }" + (i < Data.Fonts.Count - 1 ? "," : "") + "\n");
    }
    json.Append("]\n");
    File.WriteAllText(Path.Combine(fntFolder, "fonts_summary.json"), json.ToString());
}

Console.WriteLine($"Exported {exportedCount} fonts to {fntFolder}");

void DumpFont(UndertaleFont font)
{
    if (font is not null)
    {
        worker.ExportAsPNG(font.Texture, Path.Combine(fntFolder, $"{font.Name.Content}.png"));
        using (StreamWriter writer = new(Path.Combine(fntFolder, $"glyphs_{font.Name.Content}.csv")))
        {
            writer.WriteLine($"{font.DisplayName};{font.EmSize};{font.Bold};{font.Italic};{font.Charset};{font.AntiAliasing};{font.ScaleX};{font.ScaleY}");

            foreach (var g in font.Glyphs)
            {
                writer.WriteLine($"{g.Character};{g.SourceX};{g.SourceY};{g.SourceWidth};{g.SourceHeight};{g.Shift};{g.Offset}");
            }
        }
        lock (countLock) { exportedCount++; }
    }
}

static string JsonifyString(string str)
{
    StringBuilder sb = new StringBuilder();
    foreach (char ch in str)
    {
        if (ch == '\"') { sb.Append("\\\""); continue; }
        if (ch == '\\') { sb.Append("\\\\"); continue; }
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
