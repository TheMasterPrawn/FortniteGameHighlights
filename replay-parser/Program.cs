using System.Text.Json;
using System.Text.Json.Serialization;
using System.Text.RegularExpressions;
using FortniteReplayReader;
using Microsoft.Extensions.Logging.Abstractions;
using OozSharp;
using Unreal.Core.Models.Enums;

namespace ReplayParser;

internal static class Program
{
    private const string DefaultDemosDir =
        "/home/rob/.local/share/com.epicgames.eglv2/compat/compatdata/Fortnite/pfx/drive_c/users/steamuser/AppData/Local/FortniteGame/Saved/Demos";

    private static readonly Regex MatchStartPattern = new(
        @"(\d{4})\.(\d{2})\.(\d{2})-(\d{2})\.(\d{2})\.(\d{2})",
        RegexOptions.Compiled);

    private static int Main(string[] args)
    {
        string? demosDir = null;
        string? explicitPath = null;

        for (var i = 0; i < args.Length; i++)
        {
            switch (args[i])
            {
                case "--latest":
                    // No-op: finding the latest replay is already the default
                    // when no explicit path is given. Kept as an accepted flag
                    // so callers can be explicit about intent.
                    break;
                case "--demos-dir":
                    if (i + 1 >= args.Length)
                    {
                        Console.Error.WriteLine("--demos-dir requires a value");
                        return 1;
                    }
                    demosDir = args[++i];
                    break;
                case "-h":
                case "--help":
                    PrintUsage();
                    return 0;
                default:
                    explicitPath = args[i];
                    break;
            }
        }

        string replayPath;
        if (explicitPath != null)
        {
            replayPath = explicitPath;
        }
        else
        {
            var dir = demosDir ?? DefaultDemosDir;
            var latest = FindLatestReplay(dir);
            if (latest == null)
            {
                Console.Error.WriteLine($"No .replay files found in {dir}");
                return 1;
            }
            replayPath = latest;
        }

        if (!File.Exists(replayPath))
        {
            Console.Error.WriteLine($"Replay file not found: {replayPath}");
            return 1;
        }

        ReplayParseResult result;
        try
        {
            result = ParseReplay(replayPath);
        }
        catch (Exception ex)
        {
            Console.Error.WriteLine($"Failed to parse replay '{replayPath}': {ex.Message}");
            return 1;
        }

        var json = JsonSerializer.Serialize(result, JsonOptions);
        Console.WriteLine(json);
        return 0;
    }

    private static string? FindLatestReplay(string dir)
    {
        if (!Directory.Exists(dir))
        {
            return null;
        }

        return Directory.EnumerateFiles(dir, "*.replay")
            .OrderByDescending(File.GetLastWriteTimeUtc)
            .FirstOrDefault();
    }

    private static ReplayParseResult ParseReplay(string replayPath)
    {
        OozSharpDecompressor.Use();

        var reader = new FortniteReplayReader.ReplayReader(NullLogger.Instance, ParseMode.EventsOnly);
        var replay = reader.ReadReplay(replayPath);

        var eliminations = (replay.Eliminations ?? [])
            .Select(elim => new EliminationEvent(
                TimeS: ParseElapsedSeconds(elim.Time),
                Eliminator: elim.Eliminator,
                Eliminated: elim.Eliminated,
                Gun: elim.GunType.ToString(),
                Knocked: elim.Knocked,
                IsSelfElimination: elim.IsSelfElimination))
            .OrderBy(e => e.TimeS)
            .ToList();

        return new ReplayParseResult(
            ReplayPath: Path.GetFullPath(replayPath),
            MatchStart: ParseMatchStart(replayPath),
            EliminationCount: eliminations.Count,
            Eliminations: eliminations);
    }

    private static float ParseElapsedSeconds(string mmSs) =>
        TimeSpan.TryParseExact(mmSs, @"mm\:ss", null, out var elapsed)
            ? (float)elapsed.TotalSeconds
            : float.NaN;

    private static string? ParseMatchStart(string replayPath)
    {
        var match = MatchStartPattern.Match(Path.GetFileName(replayPath));
        if (!match.Success)
        {
            return null;
        }

        var year = int.Parse(match.Groups[1].Value);
        var month = int.Parse(match.Groups[2].Value);
        var day = int.Parse(match.Groups[3].Value);
        var hour = int.Parse(match.Groups[4].Value);
        var minute = int.Parse(match.Groups[5].Value);
        var second = int.Parse(match.Groups[6].Value);

        // Encoded as the machine's local wall-clock time at match start, not UTC;
        // DateTimeKind.Unspecified preserves that rather than silently mislabeling it.
        var matchStart = new DateTime(year, month, day, hour, minute, second, DateTimeKind.Unspecified);
        return matchStart.ToString("yyyy-MM-ddTHH:mm:ss");
    }

    private static void PrintUsage()
    {
        Console.WriteLine("""
            Usage: replay-parser [path-to-replay] [--latest] [--demos-dir DIR]

              path-to-replay   Parse this specific .replay file.
              --latest         Parse the most recently written .replay file in DIR
                                (default DIR is the Fortnite Demos folder in the
                                Epic Linux launcher's Proton prefix).
              --demos-dir DIR  Override the directory --latest searches.

            With no arguments, behaves as if --latest was passed.
            Emits a single JSON object with elimination events to stdout.
            """);
    }

    private static readonly JsonSerializerOptions JsonOptions = new()
    {
        WriteIndented = true,
        PropertyNamingPolicy = JsonNamingPolicy.SnakeCaseLower,
    };
}

internal sealed record EliminationEvent(
    [property: JsonPropertyName("time_s")] float TimeS,
    string? Eliminator,
    string? Eliminated,
    string Gun,
    bool Knocked,
    [property: JsonPropertyName("is_self_elimination")] bool IsSelfElimination);

internal sealed record ReplayParseResult(
    [property: JsonPropertyName("replay_path")] string ReplayPath,
    [property: JsonPropertyName("match_start")] string? MatchStart,
    [property: JsonPropertyName("elimination_count")] int EliminationCount,
    List<EliminationEvent> Eliminations);
