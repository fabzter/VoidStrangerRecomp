// ExportAllSounds.csx — hardcoded-path variant of stock UTMT "Resource Exporters/ExportAllSounds.csx"
// for Void Stranger (GameMaker Studio 2 VM build).
//
// Differences from stock:
//   - No interactive prompts (CLI mode): output paths hardcoded, groupedExport = true, copyExternalAudio = true.
//   - Null-safe audio group handling (falls back to "audiogroup_default").
//   - Per-sound error capture instead of aborting the whole export.
//   - Sniffs OGG Vorbis / RIFF WAV headers for sample rate + channels.
//   - Emits decompiled/metadata/sounds.json with per-sound metadata.
//
// Run from repo root:
//   /Users/fabzter/tools/utmt-cli/UndertaleModCli load original/data.win -s tools/utmt/ExportAllSounds.csx

using System.Text;
using System;
using System.IO;
using System.Linq;
using System.Collections.Generic;
using System.Threading;
using System.Threading.Tasks;
using System.Globalization;
using UndertaleModLib.Util;

EnsureDataLoaded();

string repoRoot = "/Users/fabzter/src/VoidStrangerRecomp";
string exportedSoundsDir = Path.Combine(repoRoot, "decompiled", "audio");
string metadataPath = Path.Combine(repoRoot, "decompiled", "metadata", "sounds.json");
Directory.CreateDirectory(exportedSoundsDir);
Directory.CreateDirectory(Path.GetDirectoryName(metadataPath));

bool copyExternalAudio = true;
bool groupedExport = true;

byte[] EMPTY_WAV_FILE_BYTES = System.Convert.FromBase64String("UklGRiQAAABXQVZFZm10IBAAAAABAAIAQB8AAAB9AAAEABAAZGF0YQAAAAA=");
string DEFAULT_AUDIOGROUP_NAME = "audiogroup_default";

int maxCount = Data.Sounds.Count;
SetProgressBar(null, "Sounds", 0, maxCount);
StartProgressBarUpdater();

var entries = new List<string>();
var groupInfos = new Dictionary<string, int>(); // group name -> exported sound count
var groupFileCounts = new Dictionary<string, int>(); // group name -> embedded audio count in .dat (if loaded)
int exportedFiles = 0;
int emptyFallbacks = 0;
int externalCopied = 0;
int externalMissing = 0;
int errorCount = 0;

await Task.Run(DumpSounds); // synchronous in practice, must load audio groups

await StopProgressBarUpdater();
HideProgressBar();

void IncProgressLocal()
{
    if (GetProgress() < maxCount)
    {
        IncrementProgress();
    }
}

Dictionary<string, IList<UndertaleEmbeddedAudio>> loadedAudioGroups = null;
IList<UndertaleEmbeddedAudio> GetAudioGroupData(UndertaleSound sound)
{
    loadedAudioGroups ??= new();

    string audioGroupName = GetGroupName(sound);
    if (loadedAudioGroups.ContainsKey(audioGroupName))
    {
        return loadedAudioGroups[audioGroupName];
    }

    string relativeAudioGroupPath;
    if (sound.AudioGroup is UndertaleAudioGroup { Path.Content: string customRelativePath })
    {
        relativeAudioGroupPath = customRelativePath;
    }
    else
    {
        relativeAudioGroupPath = $"audiogroup{sound.GroupID}.dat";
    }
    string groupFilePath = Paths.JoinVerifyWithinDirectory(Path.GetDirectoryName(FilePath), relativeAudioGroupPath);
    if (!File.Exists(groupFilePath))
    {
        return null;
    }

    try
    {
        UndertaleData data = null;
        using (var stream = new FileStream(groupFilePath, FileMode.Open, FileAccess.Read))
        {
            data = UndertaleIO.Read(stream, (warning, _) => ScriptWarning($"A warning occured while trying to load {audioGroupName}:\n{warning}"));
        }

        loadedAudioGroups[audioGroupName] = data.EmbeddedAudio;
        groupFileCounts[audioGroupName] = data.EmbeddedAudio?.Count ?? 0;
        return data.EmbeddedAudio;
    }
    catch (Exception e)
    {
        ScriptError($"An error occured while trying to load {audioGroupName}:\n{e.Message}");
        return null;
    }
}

string GetGroupName(UndertaleSound sound)
{
    try
    {
        if (sound.AudioGroup?.Name?.Content is string n && n.Length > 0)
            return n;
    }
    catch { }
    return DEFAULT_AUDIOGROUP_NAME;
}

byte[] GetSoundData(UndertaleSound sound, out bool fellBackToEmpty)
{
    fellBackToEmpty = false;
    if (sound.AudioFile is not null)
    {
        return sound.AudioFile.Data;
    }

    if (sound.GroupID > Data.GetBuiltinSoundGroupID())
    {
        IList<UndertaleEmbeddedAudio> audioGroup = GetAudioGroupData(sound);
        if (audioGroup is not null && sound.AudioID >= 0 && sound.AudioID < audioGroup.Count)
        {
            return audioGroup[sound.AudioID].Data;
        }
    }

    fellBackToEmpty = true;
    return EMPTY_WAV_FILE_BYTES;
}

// ---- header sniffing ----

int IndexOfBytes(byte[] hay, byte[] needle, int start, int end)
{
    for (int i = start; i + needle.Length <= end; i++)
    {
        bool match = true;
        for (int j = 0; j < needle.Length; j++)
        {
            if (hay[i + j] != needle[j]) { match = false; break; }
        }
        if (match) return i;
    }
    return -1;
}

// Returns json fragment fields for format/rate/channels, or nulls.
(string format, int? rate, int? channels) SniffAudio(byte[] data)
{
    if (data is null || data.Length < 16)
        return (null, null, null);

    // OGG container
    if (data[0] == 'O' && data[1] == 'g' && data[2] == 'g' && data[3] == 'S')
    {
        // Vorbis identification header: byte 0x01 followed by "vorbis"
        byte[] pat = new byte[] { 0x01, (byte)'v', (byte)'o', (byte)'r', (byte)'b', (byte)'i', (byte)'s' };
        int idx = IndexOfBytes(data, pat, 0, Math.Min(data.Length, 8192));
        if (idx >= 0 && idx + 16 < data.Length)
        {
            // layout after pattern: u32 version(0) | u8 channels | u32 sample_rate (LE)
            int ch = data[idx + 11];
            int rate = data[idx + 12] | (data[idx + 13] << 8) | (data[idx + 14] << 16) | (data[idx + 15] << 24);
            return ("ogg-vorbis", rate, ch);
        }
        // Opus?
        byte[] opusPat = new byte[] { (byte)'O', (byte)'p', (byte)'u', (byte)'s', (byte)'H', (byte)'e', (byte)'a', (byte)'d' };
        if (IndexOfBytes(data, opusPat, 0, Math.Min(data.Length, 8192)) >= 0)
            return ("ogg-opus", null, null);
        return ("ogg-unknown", null, null);
    }

    // RIFF WAVE
    if (data[0] == 'R' && data[1] == 'I' && data[2] == 'F' && data[3] == 'F' &&
        data[8] == 'W' && data[9] == 'A' && data[10] == 'V' && data[11] == 'E')
    {
        int pos = 12;
        while (pos + 8 <= data.Length)
        {
            string chunkId = Encoding.ASCII.GetString(data, pos, 4);
            int chunkSize = data[pos + 4] | (data[pos + 5] << 8) | (data[pos + 6] << 16) | (data[pos + 7] << 24);
            if (chunkId == "fmt " && pos + 8 + 8 <= data.Length)
            {
                int ch = data[pos + 8 + 2] | (data[pos + 8 + 3] << 8);
                int rate = data[pos + 8 + 4] | (data[pos + 8 + 5] << 8) | (data[pos + 8 + 6] << 16) | (data[pos + 8 + 7] << 24);
                return ("wav", rate, ch);
            }
            pos += 8 + chunkSize + (chunkSize & 1);
        }
        return ("wav-noformat", null, null);
    }

    return ("unknown", null, null);
}

// ---- JSON helpers ----

string JsonEscape(string s)
{
    if (s is null) return null;
    var sb = new StringBuilder(s.Length + 8);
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
                if (c < 0x20) sb.Append("\\u" + ((int)c).ToString("x4"));
                else sb.Append(c);
                break;
        }
    }
    return sb.ToString();
}

string JsonStr(string s) => s is null ? "null" : "\"" + JsonEscape(s) + "\"";
string JsonNum(double? v) => v.HasValue ? v.Value.ToString("R", CultureInfo.InvariantCulture) : "null";
string JsonInt(int? v) => v.HasValue ? v.Value.ToString(CultureInfo.InvariantCulture) : "null";
string JsonBool(bool b) => b ? "true" : "false";

void DumpSounds()
{
    foreach (UndertaleSound sound in Data.Sounds)
    {
        if (sound is not null)
        {
            DumpSound(sound);
        }
        else
        {
            IncProgressLocal();
        }
    }
}

void DumpSound(UndertaleSound sound)
{
    string soundName = sound.Name?.Content ?? "unnamed";
    string groupName = GetGroupName(sound);
    string error = null;
    string outputRel = null;
    int? byteSize = null;
    string format = null;
    int? sampleRate = null;
    int? channels = null;
    bool isExternal = false;
    bool externalCopyOk = false;
    bool fellBackToEmpty = false;

    // flags
    bool flagCompressed = sound.Flags.HasFlag(UndertaleSound.AudioEntryFlags.IsCompressed);
    bool flagEmbedded = sound.Flags.HasFlag(UndertaleSound.AudioEntryFlags.IsEmbedded);
    bool flagDecompressedOnLoad = sound.Flags.HasFlag(UndertaleSound.AudioEntryFlags.IsDecompressedOnLoad);
    bool flagRegular = sound.Flags.HasFlag(UndertaleSound.AudioEntryFlags.Regular);

    try
    {
        string soundFilePath;
        if (groupedExport)
        {
            soundFilePath = Paths.JoinVerifyWithinDirectory(exportedSoundsDir, groupName, soundName);
            Directory.CreateDirectory(Paths.JoinVerifyWithinDirectory(exportedSoundsDir, groupName));
        }
        else
        {
            soundFilePath = Paths.JoinVerifyWithinDirectory(exportedSoundsDir, soundName);
        }

        string audioExt = ".ogg";
        bool isEmbedded = true;
        if (flagEmbedded && !flagCompressed)
        {
            audioExt = ".wav";
        }
        else if (flagCompressed && !flagEmbedded)
        {
            audioExt = ".ogg";
        }
        else if (flagCompressed && flagEmbedded)
        {
            audioExt = ".ogg";
        }
        else if (!flagCompressed && !flagEmbedded)
        {
            // Regular: OGG, external.
            isEmbedded = false;
            isExternal = true;
            audioExt = ".ogg";

            if (copyExternalAudio)
            {
                string externalFilename = sound.File?.Content;
                if (externalFilename is not null)
                {
                    if (!externalFilename.Contains('.'))
                        externalFilename += ".ogg";
                    string sourcePath = Paths.JoinVerifyWithinDirectory(Path.GetDirectoryName(FilePath), externalFilename);
                    string destPath;
                    if (groupedExport)
                    {
                        destPath = Paths.JoinVerifyWithinDirectory(exportedSoundsDir, groupName, "external", soundName + audioExt);
                        Directory.CreateDirectory(Paths.JoinVerifyWithinDirectory(exportedSoundsDir, groupName, "external"));
                    }
                    else
                    {
                        destPath = Paths.JoinVerifyWithinDirectory(exportedSoundsDir, "external", soundName + audioExt);
                        Directory.CreateDirectory(Paths.JoinVerifyWithinDirectory(exportedSoundsDir, "external"));
                    }
                    if (File.Exists(sourcePath))
                    {
                        File.Copy(sourcePath, destPath, true);
                        externalCopyOk = true;
                        externalCopied++;
                        outputRel = Path.GetRelativePath(exportedSoundsDir, destPath);
                        var b = File.ReadAllBytes(destPath);
                        byteSize = b.Length;
                        (format, sampleRate, channels) = SniffAudio(b);
                    }
                    else
                    {
                        externalMissing++;
                        error = "external file missing: " + externalFilename;
                    }
                }
                else
                {
                    error = "external sound with null File";
                }
            }
        }
        if (isEmbedded)
        {
            byte[] sndData = GetSoundData(sound, out fellBackToEmpty);
            string outPath = soundFilePath + audioExt;
            File.WriteAllBytes(outPath, sndData);
            exportedFiles++;
            if (fellBackToEmpty) emptyFallbacks++;
            outputRel = Path.GetRelativePath(exportedSoundsDir, outPath);
            byteSize = sndData.Length;
            (format, sampleRate, channels) = SniffAudio(sndData);
        }

        groupInfos[groupName] = groupInfos.TryGetValue(groupName, out int c) ? c + 1 : 1;
    }
    catch (Exception e)
    {
        errorCount++;
        error = (error is null ? "" : error + "; ") + "exception: " + e.Message;
    }

    // metadata entry
    double? audioLen = null;
    try { audioLen = sound.AudioLength; } catch { }

    var sb = new StringBuilder();
    sb.Append("    {\n");
    sb.Append("      \"name\": ").Append(JsonStr(soundName)).Append(",\n");
    sb.Append("      \"group\": ").Append(JsonStr(groupName)).Append(",\n");
    sb.Append("      \"group_id\": ").Append(sound.GroupID.ToString(CultureInfo.InvariantCulture)).Append(",\n");
    sb.Append("      \"audio_id\": ").Append(sound.AudioID.ToString(CultureInfo.InvariantCulture)).Append(",\n");
    sb.Append("      \"flags_raw\": ").Append(((int)sound.Flags).ToString(CultureInfo.InvariantCulture)).Append(",\n");
    sb.Append("      \"flags\": {\n");
    sb.Append("        \"compressed\": ").Append(JsonBool(flagCompressed)).Append(",\n");
    sb.Append("        \"embedded\": ").Append(JsonBool(flagEmbedded)).Append(",\n");
    sb.Append("        \"decompressed_on_load\": ").Append(JsonBool(flagDecompressedOnLoad)).Append(",\n");
    sb.Append("        \"regular_new_audio_system\": ").Append(JsonBool(flagRegular)).Append("\n");
    sb.Append("      },\n");
    sb.Append("      \"type\": ").Append(JsonStr(sound.Type?.Content)).Append(",\n");
    sb.Append("      \"file\": ").Append(JsonStr(sound.File?.Content)).Append(",\n");
    sb.Append("      \"volume\": ").Append(JsonNum(sound.Volume)).Append(",\n");
    sb.Append("      \"pitch\": ").Append(JsonNum(sound.Pitch)).Append(",\n");
    sb.Append("      \"preload\": ").Append(JsonBool(sound.Preload)).Append(",\n");
    sb.Append("      \"effects\": ").Append(JsonStr(sound.Effects.ToString())).Append(",\n");
    sb.Append("      \"audio_length_ms\": ").Append(JsonNum(audioLen)).Append(",\n");
    sb.Append("      \"external\": ").Append(JsonBool(isExternal)).Append(",\n");
    sb.Append("      \"external_copy_ok\": ").Append(JsonBool(externalCopyOk)).Append(",\n");
    sb.Append("      \"fell_back_to_empty_wav\": ").Append(JsonBool(fellBackToEmpty)).Append(",\n");
    sb.Append("      \"format_detected\": ").Append(JsonStr(format)).Append(",\n");
    sb.Append("      \"sample_rate\": ").Append(JsonInt(sampleRate)).Append(",\n");
    sb.Append("      \"channels\": ").Append(JsonInt(channels)).Append(",\n");
    sb.Append("      \"byte_size\": ").Append(JsonInt(byteSize)).Append(",\n");
    sb.Append("      \"output_file\": ").Append(JsonStr(outputRel)).Append(",\n");
    sb.Append("      \"error\": ").Append(JsonStr(error)).Append("\n");
    sb.Append("    }");
    entries.Add(sb.ToString());

    IncProgressLocal();
}

// ---- write metadata JSON ----
{
    var json = new StringBuilder();
    json.Append("{\n");
    json.Append("  \"game\": \"Void Stranger\",\n");
    json.Append("  \"source_datawin\": ").Append(JsonStr(FilePath)).Append(",\n");
    json.Append("  \"sound_count_in_datawin\": ").Append(Data.Sounds.Count.ToString(CultureInfo.InvariantCulture)).Append(",\n");
    json.Append("  \"builtin_sound_group_id\": ").Append(Data.GetBuiltinSoundGroupID().ToString(CultureInfo.InvariantCulture)).Append(",\n");
    json.Append("  \"audio_groups_in_datawin\": [\n");
    var agLines = new List<string>();
    foreach (var ag in Data.AudioGroups)
    {
        agLines.Add("    { \"name\": " + JsonStr(ag.Name?.Content) + ", \"path\": " + JsonStr(ag.Path?.Content) + " }");
    }
    json.Append(string.Join(",\n", agLines));
    if (agLines.Count > 0) json.Append('\n');
    json.Append("  ],\n");
    json.Append("  \"audio_group_embedded_counts\": {");
    json.Append(string.Join(", ", groupFileCounts.Select(kv => JsonStr(kv.Key) + ": " + kv.Value)));
    json.Append("},\n");
    json.Append("  \"export_stats\": {\n");
    json.Append("    \"embedded_files_written\": ").Append(exportedFiles).Append(",\n");
    json.Append("    \"external_files_copied\": ").Append(externalCopied).Append(",\n");
    json.Append("    \"external_files_missing\": ").Append(externalMissing).Append(",\n");
    json.Append("    \"empty_wav_fallbacks\": ").Append(emptyFallbacks).Append(",\n");
    json.Append("    \"errors\": ").Append(errorCount).Append(",\n");
    json.Append("    \"per_group_counts\": {");
    json.Append(string.Join(", ", groupInfos.OrderBy(kv => kv.Key).Select(kv => JsonStr(kv.Key) + ": " + kv.Value)));
    json.Append("}\n");
    json.Append("  },\n");
    json.Append("  \"sounds\": [\n");
    json.Append(string.Join(",\n", entries));
    json.Append("\n  ]\n");
    json.Append("}\n");
    File.WriteAllText(metadataPath, json.ToString());
}

Console.WriteLine($"ExportAllSounds done: {exportedFiles} embedded written, {externalCopied} external copied, {externalMissing} external missing, {emptyFallbacks} empty-wav fallbacks, {errorCount} errors. Metadata at {metadataPath}");
