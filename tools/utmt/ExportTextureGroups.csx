// ExportTextureGroups.csx — dump the TGIN chunk (texture group inventory) to
// JSON for cross-generation semantic comparison (F1 texture groups).
// The SAME script reads the original data.win and the 2024.14-compiled
// game.ios — UndertaleModLib abstracts the serialization generation, so
// decoded-content equality is generation-independent.
//
// Per group: name, sprite/font/tileset membership (resource names, in chunk
// order), texture page cached ids, and the group's chunk index (order within
// Data.TextureGroupInfo — the serialized order).
//
// Output shape is byte-compatible with the texture_groups.json section of
// ExportStructure.csx PLUS the index field, so the comparator can consume a
// historical ExportStructure dump for the donor without re-running UTMT.
//
// Run:
//   TGIN_OUT=/abs/out.json UndertaleModCli load <data.win|game.ios> \
//       -s tools/utmt/ExportTextureGroups.csx
using System;
using System.IO;
using System.Linq;
using System.Collections.Generic;
using System.Text.Json;
using System.Text.Json.Serialization;

EnsureDataLoaded();

string outPath = Environment.GetEnvironmentVariable("TGIN_OUT");
if (string.IsNullOrEmpty(outPath))
    outPath = Path.Combine(Path.GetDirectoryName(FilePath) ?? ".", "texture_groups_dump.json");
Directory.CreateDirectory(Path.GetDirectoryName(Path.GetFullPath(outPath)) ?? ".");

var jsonOpts = new JsonSerializerOptions
{
    WriteIndented = false,
    DefaultIgnoreCondition = JsonIgnoreCondition.WhenWritingNull,
    IncludeFields = true
};

string N(UndertaleModLib.Models.UndertaleString s) => s?.Content;

var groups = new List<object>();
int idx = 0;
foreach (var tg in Data.TextureGroupInfo)
{
    groups.Add(new
    {
        index = idx,
        name = N(tg.Name),
        sprites = tg.Sprites?.Select(x => x.Resource?.Name?.Content).ToList(),
        fonts = tg.Fonts?.Select(x => x.Resource?.Name?.Content).ToList(),
        tilesets = tg.Tilesets?.Select(x => x.Resource?.Name?.Content).ToList(),
        texturePages = tg.TexturePages?.Select(x => x.CachedId).ToList()
    });
    idx++;
}

var result = new
{
    file = FilePath,
    groupCount = groups.Count,
    groups = groups
};

File.WriteAllText(outPath, JsonSerializer.Serialize(result, jsonOpts) + "\n");
Console.WriteLine("texture groups written: " + outPath + " groups=" + groups.Count);
