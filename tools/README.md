# tools/

Machine-local tooling for the rebuild pipeline. Nothing in here is game content;
`original/`, `decompiled/` and `spikes/` stay gitignored.

## vstool — rebuild pipeline console tool

`tools/vstool/` is the foundation tool for the canonical-tree rebuild loop. It is a
multi-command .NET 10 console app; new pipeline stages add commands to `Program.cs`.

### Dependency: UTMT CLI (machine-local, not redistributed)

vstool compiles against **UndertaleModLib.dll** and **Underanalyzer.dll** from a local
install of [UTMT CLI](https://github.com/UnderminersTeam/UndertaleModTool) **v0.9.2.0**,
expected at:

```
/Users/fabzter/tools/utmt-cli/UndertaleModLib.dll
/Users/fabzter/tools/utmt-cli/Underanalyzer.dll
```

plus its runtime dependencies (currently `ICSharpCode.SharpZipLib.dll`,
`Newtonsoft.Json.dll`) and the `GameSpecificData/` folder in the same directory —
the decompiler needs those JSON definitions for correct GML output. The csproj
references the assemblies by absolute `HintPath`; the DLLs are **not** committed.

To reproduce the install: download `UTMT_CLI_v0.9.2.0-macOS.zip` and unzip it to
`~/tools/utmt-cli/`.

### Commands

```
vstool compile-check <data.win> <outdir> [--limit N] [--strategy batch|per-entry]
```

Round-trips code entries of `data.win` entirely in memory: decompile each entry to
GML (Underanalyzer, generic gamemaker game-specific data), then compile it back with
UndertaleModLib's `CompileGroup`, recording per-entry success or the real compiler
diagnostic. Writes `<outdir>/compile-report.json`:

```json
{"total": N, "compiled": M, "failed": [{"entry": "gml_Object_...", "error": "..."}], "strategy": "batch"}
```

`<outdir>/compile-progress.ndjson` journals one line per entry as it completes, so
partial results survive unexpected termination. This is the milestone-0 feasibility
gate for the rebuild pipeline. `original/data.win` is only ever read, never written.

### Build

```
dotnet build tools/vstool
```

**Host note (macOS, memory-pressured machines):** on this workstation MSBuild is
killed erratically (SIGKILL, exit 137) under system memory pressure, so
`dotnet build` may need several retries — `dotnet restore` and `dotnet build
--no-restore` are separate kill-exposure windows. If MSBuild won't complete at
all, the tool compiles fine with Roslyn directly (this is how the binary in
`bin/csc/net10.0/` was produced):

```
REFDIR=/opt/homebrew/Cellar/dotnet/10.0.402/libexec/packs/Microsoft.NETCore.App.Ref/10.0.13/ref/net10.0
dotnet exec /opt/homebrew/Cellar/dotnet/10.0.402/libexec/sdk/10.0.402/Roslyn/bincore/csc.dll \
  -nologo -nostdlib -noconfig -target:exe -optimize+ -nullable:enable \
  -out:vstool.dll \
  -r:$REFDIR/System.Console.dll -r:$REFDIR/System.Runtime.dll -r:$REFDIR/mscorlib.dll \
  -r:$REFDIR/netstandard.dll -r:$REFDIR/System.Linq.dll -r:$REFDIR/System.Collections.dll \
  -r:$REFDIR/System.IO.dll -r:$REFDIR/System.IO.FileSystem.dll \
  -r:$REFDIR/System.Text.Json.dll -r:$REFDIR/System.Text.Encodings.Web.dll \
  -r:$REFDIR/System.ObjectModel.dll \
  -r:/Users/fabzter/tools/utmt-cli/UndertaleModLib.dll -r:/Users/fabzter/tools/utmt-cli/Underanalyzer.dll \
  Program.cs CompileHarness.cs
```

then copy the UTMT dependency DLLs next to the output and add a minimal
`vstool.runtimeconfig.json` (framework `Microsoft.NETCore.App` 10.0.x,
`rollForward: LatestMinor`).

### Running the binary

`dotnet vstool.dll` needs a `runtimeconfig.json` and the UTMT DLLs resolvable.
The csproj copies its dependencies next to the output; run from
`tools/vstool/bin/<config>/net10.0/`.

## utmt/ — spike scripts

`tools/utmt/*.csx` are UndertaleModCli C# scripts from the extraction/spike phase
(`dotnet /Users/fabzter/tools/utmt-cli/UndertaleModCli.dll run <script>` …). They are
kept for provenance of the artifacts in `decompiled/`; they are not part of the
rebuild loop.
