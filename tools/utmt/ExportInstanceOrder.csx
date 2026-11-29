// ExportInstanceOrder.csx — dump every room's flat serialized GameObjects
// order (instance ids) as-authored in the data file, PLUS the layer-flat
// order for comparison. Same script reads original data.win and compiled
// game.ios.
// Run:
//   INSTORDER_OUT=/abs/out.json UndertaleModCli load <data.win|game.ios> -s ExportInstanceOrder.csx
using System;
using System.IO;
using System.Linq;
using System.Collections.Generic;
using System.Text.Json;
using LT = UndertaleModLib.Models.UndertaleRoom.LayerType;

EnsureDataLoaded();

string outPath = Environment.GetEnvironmentVariable("INSTORDER_OUT");
if (string.IsNullOrEmpty(outPath))
    outPath = Path.Combine(Path.GetDirectoryName(FilePath) ?? ".", "instance-order.json");
Directory.CreateDirectory(Path.GetDirectoryName(Path.GetFullPath(outPath)) ?? ".");

string N(UndertaleModLib.Models.UndertaleString s) => s?.Content;

var rooms = new List<object>();
foreach (var room in Data.Rooms)
{
    // flat serialized GameObjects order — the authored creation order
    var flat = room.GameObjects.Select(g => (int)g.InstanceID).ToList();
    var flatObjs = room.GameObjects.Select(g => N(g.ObjectDefinition?.Name)).ToList();
    // layer-concatenated order for comparison
    var layerFlat = new List<int>();
    foreach (var layer in room.Layers)
    {
        if (layer.LayerType == LT.Instances && layer.InstancesData != null)
            foreach (var inst in layer.InstancesData.Instances)
                layerFlat.Add((int)inst.InstanceID);
    }
    rooms.Add(new
    {
        name = N(room.Name),
        gameObjectOrder = flat,
        gameObjectObjects = flatObjs,
        layerFlatOrder = layerFlat,
        divergent = !flat.SequenceEqual(layerFlat)
    });
}

File.WriteAllText(outPath, JsonSerializer.Serialize(new
{
    source = Path.GetFileName(FilePath),
    roomCount = rooms.Count,
    rooms
}, new JsonSerializerOptions { WriteIndented = false }));
Console.WriteLine("ExportInstanceOrder: wrote " + outPath + " rooms=" + rooms.Count);
