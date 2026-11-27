using System;
using System.IO;
using UndertaleModLib.Util;

EnsureDataLoaded();

string outDir = "/Users/fabzter/src/VoidStrangerRecomp/decompiled/smoke";
Directory.CreateDirectory(outDir);

Console.WriteLine($"Sprites={Data.Sprites.Count} BGs={Data.Backgrounds.Count} Fonts={Data.Fonts.Count} TPAG={Data.TexturePageItems.Count} EmbeddedTextures={Data.EmbeddedTextures.Count}");

// Sprite type distribution
var typeCounts = new System.Collections.Generic.Dictionary<string, int>();
int emptyTex = 0, totalFrames = 0;
foreach (var s in Data.Sprites)
{
    string k = s.SSpriteType.ToString();
    typeCounts[k] = typeCounts.TryGetValue(k, out int c) ? c + 1 : 1;
    if (s.Textures.Count == 0) emptyTex++;
    totalFrames += s.Textures.Count;
}
foreach (var kv in typeCounts) Console.WriteLine($"  spriteType {kv.Key}: {kv.Value}");
Console.WriteLine($"  sprites with zero textures: {emptyTex}, total frames: {totalFrames}");

// Test 1: export one sprite frame
using (var worker = new TextureWorker())
{
    var spr = Data.Sprites[0];
    if (spr.Textures.Count > 0 && spr.Textures[0]?.Texture != null)
    {
        string p = Path.Join(outDir, "test_frame.png");
        worker.ExportAsPNG(spr.Textures[0].Texture, p, null, false);
        Console.WriteLine($"frame export: {p} exists={File.Exists(p)} size={(File.Exists(p) ? new FileInfo(p).Length : 0)}");
    }

    // Test 2: export one embedded texture page
    var tex = Data.EmbeddedTextures[0];
    string tp = Path.Join(outDir, "test_page.png");
    using (var mi = worker.GetEmbeddedTexture(tex))
    {
        mi.Write(tp);
    }
    Console.WriteLine($"page export: {tp} exists={File.Exists(tp)} size={(File.Exists(tp) ? new FileInfo(tp).Length : 0)} pageW={tex.TextureWidth} pageH={tex.TextureHeight} name='{tex.Name?.Content}'");
}
Console.WriteLine("SMOKE OK");
