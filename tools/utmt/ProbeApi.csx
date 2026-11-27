using System;
using System.Reflection;

void Dump(Type t)
{
    Console.WriteLine("=== " + t.FullName);
    foreach (var p in t.GetProperties(BindingFlags.Public | BindingFlags.Instance | BindingFlags.DeclaredOnly))
        Console.WriteLine($"  prop {p.PropertyType.Name} {p.Name}");
    foreach (var f in t.GetFields(BindingFlags.Public | BindingFlags.Instance | BindingFlags.DeclaredOnly))
        Console.WriteLine($"  field {f.FieldType.Name} {f.Name}");
    foreach (var nt in t.GetNestedTypes())
        Console.WriteLine($"  nested type {nt.Name} (enum: {nt.IsEnum})");
}

Dump(typeof(UndertaleModLib.Models.UndertaleSprite));
Dump(typeof(UndertaleModLib.Models.UndertaleSprite.TextureEntry));
Dump(typeof(UndertaleModLib.Models.UndertaleTexturePageItem));
Dump(typeof(UndertaleModLib.Models.UndertaleBackground));
Dump(typeof(UndertaleModLib.Models.UndertaleEmbeddedTexture));
Dump(typeof(UndertaleModLib.Models.UndertaleFont));
foreach (var nt in typeof(UndertaleModLib.Models.UndertaleFont).GetNestedTypes())
    if (nt.Name == "Glyph") Dump(nt);
foreach (var m in typeof(UndertaleModLib.Util.TextureWorker).GetMethods(BindingFlags.Public | BindingFlags.Instance | BindingFlags.DeclaredOnly))
    Console.WriteLine("TextureWorker method: " + m);
