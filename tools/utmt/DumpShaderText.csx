// DumpShaderText.csx — dump full GLSL ES vertex+fragment text of every shader
// into a directory (task 6 round-trip analysis — the 2024.14 compiler rewrites
// sources; fidelity evidence is content-inclusion, not verbatim hash).
//
// Run:
//   SHADERDUMP_DIR=/abs/dir UndertaleModCli load <game.ios> -s tools/utmt/DumpShaderText.csx
using System;
using System.IO;

EnsureDataLoaded();

string dir = Environment.GetEnvironmentVariable("SHADERDUMP_DIR");
if (string.IsNullOrEmpty(dir))
    dir = Path.Combine(Path.GetDirectoryName(FilePath) ?? ".", "shaderdump");
Directory.CreateDirectory(dir);

foreach (var shader in Data.Shaders)
{
    if (shader == null) continue;
    string name = shader.Name?.Content ?? "unnamed";
    File.WriteAllText(Path.Combine(dir, name + ".fsh.compiled"), shader.GLSL_ES_Fragment?.Content ?? "");
    File.WriteAllText(Path.Combine(dir, name + ".vsh.compiled"), shader.GLSL_ES_Vertex?.Content ?? "");
}
Console.WriteLine("shader text dumped: " + dir);
