// ExportTileGrids.csx — dump every room's tile layers (decoded grids) plus the
// tileset (UndertaleBackground) metadata blob to JSON, for cross-generation
// semantic comparison. The SAME script reads both the original data.win and
// the 2024.14-compiled game.ios — UndertaleModLib abstracts the serialization
// generation, so decoded-array equality is generation-independent.
//
// Run:
//   TILEGRID_OUT=/abs/out.json UndertaleModCli load <data.win|game.ios> \
//       -s tools/utmt/ExportTileGrids.csx
using System;
using System.IO;
using System.Linq;
using System.Collections.Generic;
using System.Text.Json;
using System.Text.Json.Serialization;
using LT = UndertaleModLib.Models.UndertaleRoom.LayerType;

EnsureDataLoaded();

string outPath = Environment.GetEnvironmentVariable("TILEGRID_OUT");
if (string.IsNullOrEmpty(outPath))
    outPath = Path.Combine(Path.GetDirectoryName(FilePath) ?? ".", "tilegrids.json");
Directory.CreateDirectory(Path.GetDirectoryName(Path.GetFullPath(outPath)) ?? ".");

var jsonOpts = new JsonSerializerOptions
{
    WriteIndented = false,
    DefaultIgnoreCondition = JsonIgnoreCondition.WhenWritingNull,
    IncludeFields = true
};

string N(UndertaleModLib.Models.UndertaleString s) => s?.Content;

// ---------- tilesets (GMS2 tilesets are UndertaleBackground resources) ----------
var tilesets = new List<object>();
foreach (var bg in Data.Backgrounds)
{
    if (bg.GMS2TilesetVersion < 2)
        continue;
    tilesets.Add(new
    {
        name = N(bg.Name),
        tileWidth = bg.GMS2TileWidth,
        tileHeight = bg.GMS2TileHeight,
        outputBorderX = bg.GMS2OutputBorderX,
        outputBorderY = bg.GMS2OutputBorderY,
        tileColumns = bg.GMS2TileColumns,
        itemsPerTileCount = bg.GMS2ItemsPerTileCount,
        tileCount = bg.GMS2TileCount,
        frameLengthMicroseconds = bg.GMS2FrameLength,
        tileIds = bg.GMS2TileIds.Select(t => t.ID).ToList()
    });
}

// ---------- rooms ----------
var rooms = new List<object>();
foreach (var room in Data.Rooms)
{
    var layers = new List<object>();
    foreach (var layer in room.Layers)
    {
        if (layer.LayerType != LT.Tiles || layer.TilesData == null)
            continue;
        var td = layer.TilesData;
        layers.Add(new
        {
            name = N(layer.LayerName),
            depth = layer.LayerDepth,
            tileset = td.Background?.Name?.Content,
            tilesWide = td.TilesX,
            tilesHigh = td.TilesY,
            tileData = td.TileData.Select(row => row.ToList()).ToList()
        });
    }
    rooms.Add(new { name = N(room.Name), tileLayers = layers });
}

File.WriteAllText(outPath, JsonSerializer.Serialize(new
{
    source = Path.GetFileName(FilePath),
    roomCount = rooms.Count,
    tilesetCount = tilesets.Count,
    tilesets,
    rooms
}, jsonOpts));
Console.WriteLine("ExportTileGrids: wrote " + outPath + " rooms=" + rooms.Count +
                  " tilesets=" + tilesets.Count);
