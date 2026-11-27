// ExportGraphics.csx — hardcoded-path graphics + metadata exporter for Void Stranger.
// Exports: sprite frame PNGs + per-sprite JSON, embedded texture pages, tilesets (bg) PNG+JSON,
// and the global texture-page-item map. Run:
//   UndertaleModCli load original/data.win -s tools/utmt/ExportGraphics.csx
using System;
using System.IO;
using System.Text;
using System.Linq;
using System.Collections.Generic;
using System.Collections.Concurrent;
using System.Threading;
using System.Threading.Tasks;
using UndertaleModLib.Util;

EnsureDataLoaded();

string rootDir = "/Users/fabzter/src/VoidStrangerRecomp/decompiled";
string sprRoot = Path.Join(rootDir, "sprites");
string texDir  = Path.Join(rootDir, "textures");
string tlsDir  = Path.Join(rootDir, "tilesets");
string metaDir = Path.Join(rootDir, "metadata");
Directory.CreateDirectory(sprRoot);
Directory.CreateDirectory(texDir);
Directory.CreateDirectory(tlsDir);
Directory.CreateDirectory(metaDir);

var errors = new ConcurrentBag<string>();

// ---------- JSON helpers (hand-rolled, no external deps) ----------
string JStr(string s)
{
    if (s == null) return "null";
    var sb = new StringBuilder(s.Length + 8);
    sb.Append('"');
    foreach (char c in s)
    {
        switch (c)
        {
            case '"': sb.Append("\\\""); break;
            case '\\': sb.Append("\\\\"); break;
            case '\n': sb.Append("\\n"); break;
            case '\r': sb.Append("\\r"); break;
            case '\t': sb.Append("\\t"); break;
            default:
                if (c < 32) sb.Append("\\u").Append(((int)c).ToString("x4"));
                else sb.Append(c);
                break;
        }
    }
    sb.Append('"');
    return sb.ToString();
}
string FmtFloat(float f) => f.ToString("0.######", System.Globalization.CultureInfo.InvariantCulture);

// ---------- Index lookups ----------
var tpagIndex = new Dictionary<UndertaleTexturePageItem, int>();
for (int i = 0; i < Data.TexturePageItems.Count; i++)
    tpagIndex[Data.TexturePageItems[i]] = i;

var pageIndex = new Dictionary<UndertaleEmbeddedTexture, int>();
for (int i = 0; i < Data.EmbeddedTextures.Count; i++)
    pageIndex[Data.EmbeddedTextures[i]] = i;

string TpagJson(UndertaleTexturePageItem t)
{
    if (t == null) return "null";
    int ti = tpagIndex.TryGetValue(t, out int x) ? x : -1;
    int pi = t.TexturePage != null && pageIndex.TryGetValue(t.TexturePage, out int p) ? p : -1;
    return "{\"tpagIndex\":" + ti + ",\"texturePage\":" + pi +
        ",\"sourceX\":" + t.SourceX + ",\"sourceY\":" + t.SourceY +
        ",\"sourceWidth\":" + t.SourceWidth + ",\"sourceHeight\":" + t.SourceHeight +
        ",\"targetX\":" + t.TargetX + ",\"targetY\":" + t.TargetY +
        ",\"targetWidth\":" + t.TargetWidth + ",\"targetHeight\":" + t.TargetHeight +
        ",\"boundingWidth\":" + t.BoundingWidth + ",\"boundingHeight\":" + t.BoundingHeight + "}";
}

Console.WriteLine("=== Phase 1: embedded texture pages ===");
{
    var sb = new StringBuilder();
    sb.Append("{\"count\":").Append(Data.EmbeddedTextures.Count).Append(",\"pages\":[");
    for (int i = 0; i < Data.EmbeddedTextures.Count; i++)
    {
        var tex = Data.EmbeddedTextures[i];
        string pngName = $"texture_{i:D2}.png";
        string outPath = Path.Join(texDir, pngName);
        try
        {
            using (var worker = new TextureWorker())
            using (var mi = worker.GetEmbeddedTexture(tex))
            {
                mi.Write(outPath);
            }
        }
        catch (Exception e) { errors.Add($"page {i}: {e.Message}"); }
        if (i > 0) sb.Append(',');
        sb.Append("{\"index\":").Append(i)
          .Append(",\"name\":").Append(JStr(tex.Name?.Content))
          .Append(",\"width\":").Append(tex.TextureWidth)
          .Append(",\"height\":").Append(tex.TextureHeight)
          .Append(",\"scaled\":").Append(tex.Scaled)
          .Append(",\"generatedMips\":").Append(tex.GeneratedMips)
          .Append(",\"indexInGroup\":").Append(tex.IndexInGroup)
          .Append(",\"png\":").Append(JStr(pngName)).Append('}');
        Console.WriteLine($"  page {i}: {tex.TextureWidth}x{tex.TextureHeight} '{tex.Name?.Content}'");
    }
    sb.Append("]}");
    File.WriteAllText(Path.Join(texDir, "embedded_textures.json"), sb.ToString());
}

Console.WriteLine("=== Phase 2: tilesets / backgrounds ===");
{
    int exported = 0;
    foreach (var bg in Data.Backgrounds)
    {
        string name = bg.Name?.Content ?? "unnamed";
        try
        {
            if (bg.Texture != null)
            {
                using (var worker = new TextureWorker())
                    worker.ExportAsPNG(bg.Texture, Path.Join(tlsDir, name + ".png"), null, false);
            }
            var sb = new StringBuilder();
            sb.Append("{\"name\":").Append(JStr(name))
              .Append(",\"transparent\":").Append(bg.Transparent ? "true" : "false")
              .Append(",\"smooth\":").Append(bg.Smooth ? "true" : "false")
              .Append(",\"preload\":").Append(bg.Preload ? "true" : "false")
              .Append(",\"texture\":").Append(TpagJson(bg.Texture))
              .Append(",\"isTileset\":true")
              .Append(",\"tilesetVersion\":").Append(bg.GMS2TilesetVersion)
              .Append(",\"tileWidth\":").Append(bg.GMS2TileWidth)
              .Append(",\"tileHeight\":").Append(bg.GMS2TileHeight)
              .Append(",\"outputBorderX\":").Append(bg.GMS2OutputBorderX)
              .Append(",\"outputBorderY\":").Append(bg.GMS2OutputBorderY)
              .Append(",\"tileColumns\":").Append(bg.GMS2TileColumns)
              .Append(",\"itemsPerTileCount\":").Append(bg.GMS2ItemsPerTileCount)
              .Append(",\"tileCount\":").Append(bg.GMS2TileCount)
              .Append(",\"tileSeparationX\":").Append(bg.GMS2TileSeparationX)
              .Append(",\"tileSeparationY\":").Append(bg.GMS2TileSeparationY)
              .Append(",\"frameLengthMicroseconds\":").Append(bg.GMS2FrameLength)
              .Append(",\"exportedSprite\":").Append(JStr(bg.GMS2ExportedSprite?.Name?.Content))
              .Append(",\"tileIds\":[");
            bool first = true;
            foreach (var tid in bg.GMS2TileIds)
            {
                if (!first) sb.Append(',');
                sb.Append(tid.ID);
                first = false;
            }
            sb.Append("]}");
            File.WriteAllText(Path.Join(tlsDir, name + ".json"), sb.ToString());
            exported++;
        }
        catch (Exception e) { errors.Add($"tileset {name}: {e.Message}"); }
    }
    Console.WriteLine($"  exported {exported}/{Data.Backgrounds.Count} tilesets");
}

Console.WriteLine("=== Phase 3: texture page items map ===");
{
    // owner scan: sprite frames, font textures, background textures
    var owners = new ConcurrentDictionary<UndertaleTexturePageItem, List<string>>();
    void AddOwner(UndertaleTexturePageItem t, string owner)
    {
        if (t == null) return;
        var list = owners.GetOrAdd(t, _ => new List<string>());
        lock (list) list.Add(owner);
    }
    Parallel.ForEach(Data.Sprites, spr =>
    {
        for (int i = 0; i < spr.Textures.Count; i++)
            if (spr.Textures[i]?.Texture != null)
                AddOwner(spr.Textures[i].Texture, "{\"type\":\"sprite\",\"name\":" + JStr(spr.Name.Content) + ",\"frame\":" + i + "}");
    });
    foreach (var f in Data.Fonts)
        if (f?.Texture != null)
            AddOwner(f.Texture, "{\"type\":\"font\",\"name\":" + JStr(f.Name.Content) + "}");
    foreach (var b in Data.Backgrounds)
        if (b?.Texture != null)
            AddOwner(b.Texture, "{\"type\":\"background\",\"name\":" + JStr(b.Name.Content) + "}");

    var sb = new StringBuilder(1024 * 1024);
    sb.Append("{\"count\":").Append(Data.TexturePageItems.Count)
      .Append(",\"note\":\"TPAG entries in GMS2 bytecode 17 carry no rotation field; rotation existed only in pre-GMS2 (bytecode<=15) texture packing. targetX/Y/W/H describe placement inside the untrimmed sprite frame (padding/trim offsets).\"")
      .Append(",\"items\":[");
    int owned = 0, unowned = 0;
    for (int i = 0; i < Data.TexturePageItems.Count; i++)
    {
        var t = Data.TexturePageItems[i];
        if (i > 0) sb.Append(',');
        sb.Append("{\"index\":").Append(i)
          .Append(",\"texturePage\":").Append(t.TexturePage != null && pageIndex.TryGetValue(t.TexturePage, out int p) ? p : -1)
          .Append(",\"sourceX\":").Append(t.SourceX).Append(",\"sourceY\":").Append(t.SourceY)
          .Append(",\"sourceWidth\":").Append(t.SourceWidth).Append(",\"sourceHeight\":").Append(t.SourceHeight)
          .Append(",\"targetX\":").Append(t.TargetX).Append(",\"targetY\":").Append(t.TargetY)
          .Append(",\"targetWidth\":").Append(t.TargetWidth).Append(",\"targetHeight\":").Append(t.TargetHeight)
          .Append(",\"boundingWidth\":").Append(t.BoundingWidth).Append(",\"boundingHeight\":").Append(t.BoundingHeight)
          .Append(",\"owners\":[");
        if (owners.TryGetValue(t, out var list))
        {
            lock (list)
            {
                sb.Append(string.Join(",", list));
                owned++;
            }
        }
        else unowned++;
        sb.Append("]}");
    }
    sb.Append("]}");
    File.WriteAllText(Path.Join(metaDir, "texture_page_items.json"), sb.ToString());
    Console.WriteLine($"  TPAG items: {Data.TexturePageItems.Count}, owned: {owned}, unowned: {unowned}");
}

Console.WriteLine("=== Phase 4: sprites (frames + JSON) ===");
{
    // Detect case-insensitive sprite-name folder collisions up front (macOS FS is case-insensitive).
    var lowerSeen = new Dictionary<string, string>();
    var folderName = new Dictionary<UndertaleSprite, string>();
    foreach (var spr in Data.Sprites)
    {
        string nm = spr.Name?.Content ?? "unnamed";
        string lower = nm.ToLowerInvariant();
        if (lowerSeen.TryGetValue(lower, out string other) && other != nm)
        {
            // collision: disambiguate with resource index
            int idx = Data.Sprites.IndexOf(spr);
            nm = $"{nm}__{idx}";
            errors.Add($"sprite name case collision: '{other}' vs '{spr.Name?.Content}' -> folder '{nm}'");
        }
        lowerSeen[lower] = nm;
        folderName[spr] = nm;
    }

    // Group frames by texture page for bounded-memory parallel export.
    var byPage = new ConcurrentDictionary<int, ConcurrentBag<(UndertaleTexturePageItem item, string path)>>();
    int frameTotal = 0, frameNull = 0;
    Parallel.ForEach(Data.Sprites, spr =>
    {
        string dir = Path.Join(sprRoot, folderName[spr]);
        Directory.CreateDirectory(dir);
        for (int i = 0; i < spr.Textures.Count; i++)
        {
            var t = spr.Textures[i]?.Texture;
            if (t == null) { Interlocked.Increment(ref frameNull); continue; }
            int pi = pageIndex.TryGetValue(t.TexturePage, out int p) ? p : -1;
            var bag = byPage.GetOrAdd(pi, _ => new ConcurrentBag<(UndertaleTexturePageItem, string)>());
            bag.Add((t, Path.Join(dir, i + ".png")));
            Interlocked.Increment(ref frameTotal);
        }
    });
    Console.WriteLine($"  frames to export: {frameTotal}, null texture entries: {frameNull}, pages involved: {byPage.Count}");

    int pagesDone = 0;
    int totalCores = Environment.ProcessorCount;
    int outerLimit = Math.Max(1, totalCores / 4);
    Parallel.ForEach(byPage, new ParallelOptions { MaxDegreeOfParallelism = outerLimit }, kvp =>
    {
        using (var worker = new TextureWorker())
        {
            foreach (var (item, path) in kvp.Value)
            {
                try { worker.ExportAsPNG(item, path, null, false); }
                catch (Exception e) { errors.Add($"frame export {path}: {e.Message}"); }
            }
        }
        int done = Interlocked.Increment(ref pagesDone);
        Console.WriteLine($"  page group {kvp.Key} done ({done}/{byPage.Count})");
    });

    // Per-sprite JSON metadata (fast, CPU-only).
    Parallel.ForEach(Data.Sprites, spr =>
    {
        try
        {
            string nm = folderName[spr];
            var sb = new StringBuilder(2048);
            sb.Append("{\"name\":").Append(JStr(spr.Name?.Content))
              .Append(",\"width\":").Append(spr.Width)
              .Append(",\"height\":").Append(spr.Height)
              .Append(",\"originX\":").Append(spr.OriginX)
              .Append(",\"originY\":").Append(spr.OriginY)
              .Append(",\"marginLeft\":").Append(spr.MarginLeft)
              .Append(",\"marginRight\":").Append(spr.MarginRight)
              .Append(",\"marginTop\":").Append(spr.MarginTop)
              .Append(",\"marginBottom\":").Append(spr.MarginBottom)
              .Append(",\"bboxMode\":").Append(spr.BBoxMode)
              .Append(",\"separateMasks\":").Append(JStr(spr.SepMasks.ToString()))
              .Append(",\"transparent\":").Append(spr.Transparent ? "true" : "false")
              .Append(",\"smooth\":").Append(spr.Smooth ? "true" : "false")
              .Append(",\"preload\":").Append(spr.Preload ? "true" : "false")
              .Append(",\"spriteType\":").Append(JStr(spr.SSpriteType.ToString()))
              .Append(",\"playbackSpeed\":").Append(FmtFloat(spr.GMS2PlaybackSpeed))
              .Append(",\"playbackSpeedType\":").Append(JStr(spr.GMS2PlaybackSpeedType.ToString()))
              .Append(",\"frameCount\":").Append(spr.Textures.Count)
              .Append(",\"frames\":[");
            for (int i = 0; i < spr.Textures.Count; i++)
            {
                if (i > 0) sb.Append(',');
                var t = spr.Textures[i]?.Texture;
                sb.Append("{\"index\":").Append(i)
                  .Append(",\"png\":").Append(t != null ? JStr(i + ".png") : "null")
                  .Append(",\"texture\":").Append(TpagJson(t))
                  .Append('}');
            }
            sb.Append("]}");
            File.WriteAllText(Path.Join(sprRoot, nm, nm + ".json"), sb.ToString());
        }
        catch (Exception e) { errors.Add($"sprite json {spr.Name?.Content}: {e.Message}"); }
    });
    Console.WriteLine("  sprite JSON written");
}

Console.WriteLine("=== DONE ===");
int errCount = errors.Count;
Console.WriteLine($"errors: {errCount}");
foreach (var e in errors.Take(50)) Console.WriteLine("  ERR: " + e);
