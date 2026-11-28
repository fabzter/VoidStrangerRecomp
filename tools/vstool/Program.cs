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

  vstool help

    Show this text.");
        }
    }

    internal sealed class UsageException : Exception
    {
        public UsageException(string message) : base(message) { }
    }
}
