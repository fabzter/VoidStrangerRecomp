// ExportAssetSummary.csx — dump FONT/SHDR/EXTN chunk summaries to JSON for
// cross-generation semantic comparison (task 6 round-trip verification).
// The SAME script reads the original data.win and the 2024.14-compiled
// game.ios — UndertaleModLib abstracts the serialization generation, so
// decoded-content equality is generation-independent.
//
// Fonts: name, displayName, emSize, bold/italic/charset/antiAliasing,
//        ascender, glyph count, per-glyph character/x/y/w/h/shift/offset
//        (the full table — it is the fidelity evidence), texture size.
// Shaders: name, type, GLSL_ES vertex/fragment source hashes + lengths
//          (full sources are large; hash comparison is exact evidence), and
//          vertex attribute names.
// Extensions: raw EXTN chunk entries — original (real steamworks dll) vs
//             recomp (GML stub: the IDE emits GML extension content into the
//             game code, so the EXTN difference is expected and documented
//             by the comparator, not a failure).
//
// Run:
//   ASSETSUMMARY_OUT=/abs/out.json UndertaleModCli load <data.win|game.ios> \
//       -s tools/utmt/ExportAssetSummary.csx
using System;
using System.IO;
using System.Linq;
using System.Collections.Generic;
using System.Security.Cryptography;
using System.Text;
using System.Text.Json;
using System.Text.Json.Serialization;

EnsureDataLoaded();

string outPath = Environment.GetEnvironmentVariable("ASSETSUMMARY_OUT");
if (string.IsNullOrEmpty(outPath))
    outPath = Path.Combine(Path.GetDirectoryName(FilePath) ?? ".", "assetsummary.json");
Directory.CreateDirectory(Path.GetDirectoryName(Path.GetFullPath(outPath)) ?? ".");

var jsonOpts = new JsonSerializerOptions
{
    WriteIndented = false,
    DefaultIgnoreCondition = JsonIgnoreCondition.WhenWritingNull,
    IncludeFields = true
};

string N(UndertaleModLib.Models.UndertaleString s) => s?.Content;

string Sha(string s)
{
    if (s == null) return null;
    using (var sha = SHA256.Create())
    {
        byte[] hash = sha.ComputeHash(Encoding.UTF8.GetBytes(s));
        return Convert.ToHexString(hash).ToLowerInvariant();
    }
}

// ---------- fonts ----------
var fonts = new List<object>();
foreach (var font in Data.Fonts)
{
    if (font == null) continue;
    var glyphs = new List<object>();
    foreach (var g in font.Glyphs)
    {
        glyphs.Add(new
        {
            character = (int)g.Character,
            x = g.SourceX, y = g.SourceY,
            w = g.SourceWidth, h = g.SourceHeight,
            shift = g.Shift, offset = g.Offset
        });
    }
    // Kerning (task T8-kerning): the FONT chunk stores kerning PER GLYPH —
    // glyph X's Kerning list carries entries (Character Y, ShiftModifier)
    // meaning the pair (X,Y) shifts advance by ShiftModifier. Exported as a
    // flat list in canonical order (sorted first-then-second) so comparisons
    // are deterministic across serialization generations regardless of how
    // each compiler sequences the serialized glyph table.
    var kernPairs = new List<int[]>();
    int kernGlyphCount = 0;
    foreach (var g in font.Glyphs)
    {
        if (g.Kerning == null || g.Kerning.Count == 0) continue;
        kernGlyphCount++;
        foreach (var k in g.Kerning)
        {
            kernPairs.Add(new int[] { (int)g.Character, (int)k.Character, (int)k.ShiftModifier });
        }
    }
    var sortedKerning = kernPairs
        .OrderBy(k => k[0])
        .ThenBy(k => k[1])
        .Select(k => new { first = k[0], second = k[1], amount = k[2] })
        .ToList();
    fonts.Add(new
    {
        name = N(font.Name),
        displayName = N(font.DisplayName),
        emSize = font.EmSize.ToString(),
        bold = font.Bold,
        italic = font.Italic,
        charset = font.Charset,
        antiAliasing = font.AntiAliasing,
        scaleX = font.ScaleX,
        scaleY = font.ScaleY,
        ascender = font.Ascender,
        ascenderOffset = font.AscenderOffset,
        sdfSpread = font.SDFSpread,
        lineHeight = font.LineHeight,
        rangeStart = font.RangeStart,
        rangeEnd = font.RangeEnd,
        glyphCount = font.Glyphs.Count,
        kerningPairCount = sortedKerning.Count,
        kerningGlyphCount = kernGlyphCount,
        kerningPairs = sortedKerning,
        textureWidth = font.Texture?.BoundingWidth,
        textureHeight = font.Texture?.BoundingHeight,
        glyphs = glyphs
    });
}

// ---------- shaders ----------
var shaders = new List<object>();
foreach (var shader in Data.Shaders)
{
    if (shader == null) continue;
    string esf = shader.GLSL_ES_Fragment?.Content;
    string esv = shader.GLSL_ES_Vertex?.Content;
    shaders.Add(new
    {
        name = N(shader.Name),
        type = shader.Type.ToString(),
        glslEsFragmentLen = esf?.Length,
        glslEsFragmentSha = Sha(esf),
        glslEsVertexLen = esv?.Length,
        glslEsVertexSha = Sha(esv),
        vertexAttrs = shader.VertexShaderAttributes.Select(a => N(a.Name)).ToList()
    });
}

// ---------- extensions ----------
var extensions = new List<object>();
if (Data.Extensions != null)
{
    foreach (var ext in Data.Extensions)
    {
        if (ext == null) continue;
        var files = new List<object>();
        foreach (var f in ext.Files)
        {
            files.Add(new
            {
                filename = N(f.Filename),
                kind = f.Kind.ToString(),
                functionCount = f.Functions?.Count ?? 0,
                functions = f.Functions == null
                    ? new List<string>()
                    : f.Functions.Select(fn => N(fn.Name)).ToList()
            });
        }
        extensions.Add(new { name = N(ext.Name), folderName = N(ext.FolderName), files = files });
    }
}

// ---------- chunk inventory (sizes as serialized in this generation) ----------
var chunks = new Dictionary<string, object>();
foreach (var kv in Data.FORM.Chunks)
{
    chunks[kv.Key] = new { length = kv.Value.Length };
}

var result = new
{
    file = FilePath,
    fontCount = fonts.Count,
    shaderCount = shaders.Count,
    extensionCount = extensions.Count,
    fonts = fonts,
    shaders = shaders,
    extensions = extensions,
    chunks = chunks
};

File.WriteAllText(outPath, JsonSerializer.Serialize(result, jsonOpts) + "\n");
Console.WriteLine("asset summary written: " + outPath
    + " fonts=" + fonts.Count + " shaders=" + shaders.Count
    + " extensions=" + extensions.Count);
