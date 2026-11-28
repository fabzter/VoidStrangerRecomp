// vstool — Void Stranger rebuild pipeline tool.
// Multi-command dispatcher; new pipeline stages add commands here.

using System;

namespace vstool
{
    public static class Program
    {
        private static int Main(string[] args)
        {
            if (args.Length == 0)
            {
                PrintUsage();
                return 2;
            }

            string command = args[0];
            string[] rest = new string[args.Length - 1];
            Array.Copy(args, 1, rest, 0, rest.Length);

            try
            {
                return command switch
                {
                    "compile-check" => CompileHarness.Run(rest),
                    "rebuild" => RebuildCommand.Run(rest),
                    "help" or "--help" or "-h" => Help(),
                    _ => Unknown(command),
                };
            }
            catch (UsageException ex)
            {
                Console.Error.WriteLine("error: " + ex.Message);
                Console.Error.WriteLine();
                PrintUsage();
                return 2;
            }
        }

        private static int Help()
        {
            PrintUsage();
            return 0;
        }

        private static int Unknown(string command)
        {
            Console.Error.WriteLine($"error: unknown command '{command}'");
            Console.Error.WriteLine();
            PrintUsage();
            return 2;
        }

        private static void PrintUsage()
        {
            Console.Error.WriteLine(
@"vstool — Void Stranger rebuild pipeline tool

usage:
  vstool compile-check <data.win> <outdir> [--limit N] [--strategy batch|per-entry]

    Decompiles every code entry in data.win, compiles it back in memory,
    and writes <outdir>/compile-report.json:
      {total, compiled, failed:[{entry, error}], strategy}

    options:
      --limit N       only process the first N code entries (in data.win order)
      --strategy      'batch' (default): compile all entries in one CompileGroup
                      'per-entry':       compile each entry in its own CompileGroup

    Progress is journaled to <outdir>/compile-progress.ndjson so partial
    results survive unexpected termination.

  vstool rebuild <donor data.win> <outdir> [--limit N] [--strategy batch|per-entry] [--no-recompile]

    Milestone-0 donor round-trip: load donor, recompile every ROOT code entry
    from its own decompilation (no edits), write <outdir>/data.win plus copied
    audiogroup/csv companions. Entries that fail keep donor bytecode
    (""bytecode-pinned""); details in <outdir>/rebuild-report.json.

    The donor (and present companions) are sha256-verified against
    SHA256SUMS.txt next to the donor BEFORE loading — verification failure
    aborts the rebuild. Use --skip-donor-verify only for experiments.

    options:
      --limit N       only recompile the first N root entries
      --strategy      'per-entry' (default): canonical UTMT pattern, one
                      CompileGroup reused across single-entry compiles,
                      recreated after any failure (contamination isolation)
                      'batch': compile all entries in one CompileGroup
      --no-recompile  pure load+save round trip (isolates IO fidelity)
      --skip-donor-verify    bypass sha256 donor verification (experiments only)
      --inject-fault-index N test hook: replace the Nth processed root entry's GML
                      with un-compilable garbage to prove the pinned-fallback
                      path (per-entry strategy only)

  vstool help

    Show this text.");
        }
    }

    internal sealed class UsageException : Exception
    {
        public UsageException(string message) : base(message) { }
    }
}
