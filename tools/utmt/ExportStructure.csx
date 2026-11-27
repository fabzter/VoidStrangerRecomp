// ExportStructure.csx — dump complete structural metadata of data.win to JSON.
// Run: UndertaleModCli load original/data.win -s tools/utmt/ExportStructure.csx
// Output: decompiled/metadata/*.json — objects, rooms, scripts, shaders, paths,
// extensions, texture groups, general info. This is the machine-readable
// reconstruction substrate for rebuilding an editable project.
using System;
using System.IO;
using System.Linq;
using System.Collections.Generic;
using System.Text.Json;
using System.Text.Json.Serialization;
using LT = UndertaleModLib.Models.UndertaleRoom.LayerType;

EnsureDataLoaded();

string outDir = Path.GetFullPath(Path.Combine(Path.GetDirectoryName(FilePath), "..", "decompiled", "metadata"));
Directory.CreateDirectory(outDir);
string roomsDir = Path.Combine(outDir, "rooms");
Directory.CreateDirectory(roomsDir);

var jsonOpts = new JsonSerializerOptions
{
    WriteIndented = false,
    DefaultIgnoreCondition = JsonIgnoreCondition.WhenWritingNull,
    IncludeFields = true
};

int written = 0;
void WriteJson(string relPath, object data)
{
    string p = Path.Combine(outDir, relPath);
    Directory.CreateDirectory(Path.GetDirectoryName(p));
    File.WriteAllText(p, JsonSerializer.Serialize(data, jsonOpts));
    written++;
}
string N(UndertaleModLib.Models.UndertaleString s) => s?.Content;

// ---------- general info ----------
var g = Data.GeneralInfo;
WriteJson("general.json", new
{
    name = N(g.Name),
    displayName = N(g.DisplayName),
    major = g.Major, minor = g.Minor, release = g.Release, build = g.Build,
    bytecodeVersion = g.BytecodeVersion,
    defaultWindowWidth = g.DefaultWindowWidth,
    defaultWindowHeight = g.DefaultWindowHeight,
    infoFlags = g.Info.ToString(),
    gms2fps = g.GMS2FPS,
    gameId = g.GameID,
    steamAppId = g.SteamAppID,
    branch = g.Branch.ToString(),
    lastObj = g.LastObj, lastTile = g.LastTile,
    isYYC = Data.IsYYC(),
    roomOrder = g.RoomOrder.Select((r, i) => new { index = i, cachedId = r.CachedId, name = r.Resource?.Name?.Content }).ToList(),
    functionCount = Data.Functions.Count,
    constants = Data.Options.Constants.Select(c => new { name = N(c.Name), value = N(c.Value) }).ToList()
});

// ---------- scripts & functions ----------
WriteJson("scripts.json", Data.Scripts.Select(s => new
{
    name = N(s.Name),
    codeEntry = s.Code?.Name?.Content,
    isConstructor = s.IsConstructor
}).ToList());

WriteJson("functions.json", Data.Functions.Select(f => new
{
    name = N(f.Name),
    nameStringID = f.NameStringID
}).ToList());

// ---------- shaders ----------
WriteJson("shaders.json", Data.Shaders.Select(sh => new
{
    name = N(sh.Name),
    glslVertex = N(sh.GLSL_Vertex),
    glslFragment = N(sh.GLSL_Fragment),
    type = sh.Type.ToString()
}).ToList());

// ---------- paths ----------
WriteJson("paths.json", Data.Paths.Select(p => new
{
    name = N(p.Name),
    isClosed = p.IsClosed,
    isSmooth = p.IsSmooth,
    precision = p.Precision,
    points = p.Points.Select(pt => new { x = pt.X, y = pt.Y, speed = pt.Speed }).ToList()
}).ToList());

// ---------- extensions ----------
WriteJson("extensions.json", Data.Extensions.Select(e => new
{
    name = N(e.Name),
    folderName = N(e.FolderName),
    files = e.Files.Select(f => new
    {
        filename = N(f.Filename),
        kind = f.Kind.ToString(),
        initScript = N(f.InitScript),
        cleanupScript = N(f.CleanupScript),
        functions = f.Functions.Select(fn => new
        {
            id = fn.ID,
            name = N(fn.Name),
            extName = N(fn.ExtName),
            argumentCount = fn.Arguments.Count
        }).ToList()
    }).ToList()
}).ToList());

// ---------- texture groups ----------
WriteJson("texture_groups.json", Data.TextureGroupInfo.Select(tg => new
{
    name = N(tg.Name),
    sprites = tg.Sprites?.Select(x => x.Resource?.Name?.Content).ToList(),
    fonts = tg.Fonts?.Select(x => x.Resource?.Name?.Content).ToList(),
    tilesets = tg.Tilesets?.Select(x => x.Resource?.Name?.Content).ToList(),
    texturePages = tg.TexturePages?.Select(x => x.CachedId).ToList()
}).ToList());

// ---------- audio groups ----------
WriteJson("audio_groups.json", Data.AudioGroups.Select(ag => new
{
    name = N(ag.Name),
    path = N(ag.Path)
}).ToList());

// ---------- objects ----------
var objList = new List<object>();
foreach (var obj in Data.GameObjects)
{
    var events = new List<object>();
    for (int et = 0; et < obj.Events.Count; et++)
    {
        foreach (var ev in obj.Events[et])
        {
            events.Add(new
            {
                eventType = et,
                eventTypeName = Enum.GetName(typeof(EventType), et) ?? et.ToString(),
                subtype = Convert.ToInt32(ev.EventSubtype),
                codeEntry = ev.Actions.Count > 0 ? ev.Actions[0].CodeId?.Name?.Content : null,
                actionCount = ev.Actions.Count
            });
        }
    }
    objList.Add(new
    {
        name = N(obj.Name),
        sprite = obj.Sprite?.Name?.Content,
        visible = obj.Visible,
        solid = obj.Solid,
        managed = obj.Managed,
        depth = obj.Depth,
        persistent = obj.Persistent,
        parent = obj.ParentId?.Name?.Content,
        textureMask = obj.TextureMaskId?.Name?.Content,
        usesPhysics = obj.UsesPhysics,
        isSensor = obj.IsSensor,
        collisionShape = obj.CollisionShape.ToString(),
        density = obj.Density,
        restitution = obj.Restitution,
        friction = obj.Friction,
        linearDamping = obj.LinearDamping,
        angularDamping = obj.AngularDamping,
        events = events,
        eventsCount = events.Count
    });
}
WriteJson("objects.json", objList);

// ---------- rooms ----------
foreach (var room in Data.Rooms)
{
    var layers = new List<object>();
    foreach (var layer in room.Layers)
    {
        var ld = new Dictionary<string, object>
        {
            ["name"] = N(layer.LayerName),
            ["id"] = layer.LayerId,
            ["type"] = layer.LayerType.ToString(),
            ["depth"] = layer.LayerDepth,
            ["xoffset"] = layer.XOffset,
            ["yoffset"] = layer.YOffset,
            ["hspeed"] = layer.HSpeed,
            ["vspeed"] = layer.VSpeed,
            ["visible"] = layer.IsVisible
        };
        if (layer.LayerType == LT.Instances && layer.InstancesData != null)
        {
            ld["instances"] = layer.InstancesData.Instances.Select(inst => new
            {
                x = inst.X, y = inst.Y,
                objectName = inst.ObjectDefinition?.Name?.Content,
                instanceId = inst.InstanceID,
                creationCode = inst.CreationCode?.Name?.Content,
                preCreateCode = inst.PreCreateCode?.Name?.Content,
                scaleX = inst.ScaleX, scaleY = inst.ScaleY,
                rotation = inst.Rotation,
                imageSpeed = inst.ImageSpeed,
                imageIndex = inst.ImageIndex,
                color = inst.Color
            }).ToList();
        }
        else if (layer.LayerType == LT.Tiles && layer.TilesData != null)
        {
            var td = layer.TilesData;
            ld["tileset"] = td.Background?.Name?.Content;
            ld["tilesWide"] = td.TilesX;
            ld["tilesHigh"] = td.TilesY;
            // Raw jagged rows, full fidelity; GMS2 high bits carry mirror/rotate/flip flags.
            ld["tileData"] = td.TileData.Select(row => row.ToList()).ToList();
        }
        else if (layer.LayerType == LT.Background && layer.BackgroundData != null)
        {
            var bd = layer.BackgroundData;
            ld["background"] = new
            {
                sprite = bd.Sprite?.Name?.Content,
                visible = bd.Visible,
                foreground = bd.Foreground,
                xoffset = bd.XOffset, yoffset = bd.YOffset,
                tiledHorizontally = bd.TiledHorizontally,
                tiledVertically = bd.TiledVertically,
                stretch = bd.Stretch,
                color = bd.Color,
                firstFrame = bd.FirstFrame,
                animationSpeed = bd.AnimationSpeed,
                animationSpeedType = bd.AnimationSpeedType.ToString()
            };
        }
        else if (layer.LayerType == LT.Assets && layer.AssetsData != null)
        {
            var ad = layer.AssetsData;
            ld["sprites"] = ad.Sprites?.Select(si => new
            {
                name = N(si.Name),
                sprite = si.Sprite?.Name?.Content,
                x = si.X, y = si.Y,
                scaleX = si.ScaleX, scaleY = si.ScaleY,
                rotation = si.Rotation,
                animationSpeed = si.AnimationSpeed,
                animationSpeedType = si.AnimationSpeedType.ToString(),
                frameIndex = si.FrameIndex,
                color = si.Color
            }).ToList();
            ld["sequences"] = ad.Sequences?.Select(sq => new
            {
                name = N(sq.Name),
                sequence = sq.Sequence?.Name?.Content,
                x = sq.X, y = sq.Y,
                scaleX = sq.ScaleX, scaleY = sq.ScaleY,
                rotation = sq.Rotation,
                animationSpeed = sq.AnimationSpeed,
                animationSpeedType = sq.AnimationSpeedType.ToString(),
                frameIndex = sq.FrameIndex,
                color = sq.Color
            }).ToList();
            ld["textItems"] = ad.TextItems?.Select(ti => new
            {
                name = N(ti.Name),
                x = ti.X, y = ti.Y,
                font = ti.Font?.Name?.Content,
                scaleX = ti.ScaleX, scaleY = ti.ScaleY,
                rotation = ti.Rotation,
                color = ti.Color,
                text = N(ti.Text),
                alignment = ti.Alignment,
                charSpacing = ti.CharSpacing,
                lineSpacing = ti.LineSpacing,
                frameWidth = ti.FrameWidth,
                frameHeight = ti.FrameHeight,
                wrap = ti.Wrap,
                paragraphSpacing = ti.ParagraphSpacing
            }).ToList();
        }
        else if (layer.LayerType == LT.Effect && layer.EffectData != null)
        {
            ld["effectType"] = N(layer.EffectData.EffectType);
            ld["effectProperties"] = layer.EffectData.Properties?.Select(p => new
            {
                name = N(p.Name),
                kind = p.Kind.ToString(),
                value = N(p.Value)
            }).ToList();
        }
        layers.Add(ld);
    }

    WriteJson("rooms/" + N(room.Name) + ".json", new
    {
        name = N(room.Name),
        caption = N(room.Caption),
        width = room.Width, height = room.Height,
        speed = room.Speed,
        persistent = room.Persistent,
        backgroundColor = room.BackgroundColor,
        drawBackgroundColor = room.DrawBackgroundColor,
        creationCode = room.CreationCodeId?.Name?.Content,
        flags = room.Flags.ToString(),
        gridWidth = room.GridWidth, gridHeight = room.GridHeight,
        views = room.Views.Select(v => new
        {
            enabled = v.Enabled,
            viewX = v.ViewX, viewY = v.ViewY,
            viewWidth = v.ViewWidth, viewHeight = v.ViewHeight,
            portX = v.PortX, portY = v.PortY,
            portWidth = v.PortWidth, portHeight = v.PortHeight,
            borderX = v.BorderX, borderY = v.BorderY,
            speedX = v.SpeedX, speedY = v.SpeedY,
            objectFollowing = v.ObjectId?.Name?.Content
        }).ToList(),
        layers = layers
    });
}

// ---------- asset index tables (bytecode references assets by raw index) ----------
WriteJson("asset_indices.json", new
{
    sprites = Data.Sprites.Select((x, i) => new { index = i, name = N(x.Name) }).ToList(),
    sounds = Data.Sounds.Select((x, i) => new { index = i, name = N(x.Name) }).ToList(),
    objects = Data.GameObjects.Select((x, i) => new { index = i, name = N(x.Name) }).ToList(),
    rooms = Data.Rooms.Select((x, i) => new { index = i, name = N(x.Name) }).ToList(),
    backgrounds = Data.Backgrounds.Select((x, i) => new { index = i, name = N(x.Name) }).ToList(),
    fonts = Data.Fonts.Select((x, i) => new { index = i, name = N(x.Name) }).ToList(),
    paths = Data.Paths.Select((x, i) => new { index = i, name = N(x.Name) }).ToList(),
    shaders = Data.Shaders.Select((x, i) => new { index = i, name = N(x.Name) }).ToList(),
    scripts = Data.Scripts.Select((x, i) => new { index = i, name = N(x.Name) }).ToList(),
    strings = Data.Strings.Count
});

// ---------- sprite definitions (dimensions, playback, collision, texture refs) ----------
WriteJson("sprites.json", Data.Sprites.Select((sp, i) => new
{
    index = i,
    name = N(sp.Name),
    width = sp.Width,
    height = sp.Height,
    originX = sp.OriginX,
    originY = sp.OriginY,
    marginLeft = sp.MarginLeft,
    marginRight = sp.MarginRight,
    marginBottom = sp.MarginBottom,
    marginTop = sp.MarginTop,
    transparent = sp.Transparent,
    smooth = sp.Smooth,
    preload = sp.Preload,
    bboxMode = sp.BBoxMode,
    sepMasks = sp.SepMasks.ToString(),
    playbackSpeed = sp.GMS2PlaybackSpeed,
    playbackSpeedType = sp.GMS2PlaybackSpeedType.ToString(),
    frameCount = sp.Textures.Count,
    isSpecialType = sp.IsSpecialType,
    specialType = sp.SSpriteType.ToString(),
    spineJson = sp.IsSpineSprite,
    spriteTypeDetail = sp.SSpriteType.ToString()
}).ToList());

// ---------- background/tileset definitions ----------
WriteJson("backgrounds.json", Data.Backgrounds.Select((bg, i) => new
{
    index = i,
    name = N(bg.Name),
    transparent = bg.Transparent,
    smooth = bg.Smooth,
    preload = bg.Preload,
    gms2TileWidth = bg.GMS2TileWidth,
    gms2TileHeight = bg.GMS2TileHeight,
    gms2OutputBorderX = bg.GMS2OutputBorderX,
    gms2OutputBorderY = bg.GMS2OutputBorderY,
    gms2TileColumns = bg.GMS2TileColumns,
    gms2TileCount = bg.GMS2TileCount,
    gms2TileSeparationX = bg.GMS2TileSeparationX,
    gms2TileSeparationY = bg.GMS2TileSeparationY,
    gms2ItemsPerTileCount = bg.GMS2ItemsPerTileCount,
    gms2FrameLength = bg.GMS2FrameLength,
    isTileset = bg.GMS2TileWidth > 0 && bg.GMS2TileHeight > 0
}).ToList());

WriteJson("_summary.json", new
{
    generatedAt = DateTime.UtcNow.ToString("o"),
    objects = Data.GameObjects.Count,
    rooms = Data.Rooms.Count,
    scripts = Data.Scripts.Count,
    sprites = Data.Sprites.Count,
    sounds = Data.Sounds.Count,
    backgrounds = Data.Backgrounds.Count,
    fonts = Data.Fonts.Count,
    paths = Data.Paths.Count,
    shaders = Data.Shaders.Count,
    sequences = Data.Sequences?.Count ?? 0,
    extensions = Data.Extensions.Count,
    filesWritten = written + 1
});

Console.WriteLine("ExportStructure done, files written: " + written);
