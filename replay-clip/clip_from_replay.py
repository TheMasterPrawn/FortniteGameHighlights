from __future__ import annotations

import argparse
import datetime
import json
import subprocess
import time
from dataclasses import dataclass, field
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent

DEFAULT_CONFIG = PROJECT_ROOT / "config.json"
DEFAULT_DOTNET = Path.home() / ".dotnet" / "dotnet"
DEFAULT_REPLAY_PARSER = PROJECT_ROOT / "replay-parser" / "bin" / "publish" / "replay-parser.dll"


@dataclass
class Event:
    id: str
    label: str
    start_s: float


EVENT_LABELS = {
    "elimination": "Elimination",
    "double_elimination": "Double Elimination",
    "triple_elimination": "Triple Elimination",
    "multi_elimination": "Multi Elimination",
    "down": "Down",
    "eliminated": "Eliminated",
    "win": "Win",
    "moment": "Moment",
}

# How long before the end of the replay the deciding elimination can be. The
# replay keeps running through the victory and results screens until the player
# leaves the match.
WIN_MAX_LINGER_S = 60.0

STREAK_EVENT_IDS = {1: "elimination", 2: "double_elimination", 3: "triple_elimination"}


def streak_event_id(kill_count: int) -> str:
    return STREAK_EVENT_IDS.get(kill_count, "multi_elimination")


@dataclass
class ClipWindow:
    start_s: float
    end_s: float
    events: list[Event] = field(default_factory=list)

    @property
    def label(self) -> str:
        labels = []
        for e in self.events:
            if e.label not in labels:
                labels.append(e.label)
        return " + ".join(labels)

    @property
    def primary_event_id(self) -> str:
        # A win names the clip even when it's merged with earlier events.
        if any(e.id == "win" for e in self.events):
            return "win"
        return self.events[0].id if self.events else "event"


def build_clip_windows(
    events: list[Event], pre_seconds: float, post_seconds: float, merge_gap_seconds: float, duration_s: float
) -> list[ClipWindow]:
    """Computes [start-pre, start+post] for each event, clamps to video
    bounds, and merges windows that overlap or sit within merge_gap_seconds
    of each other so rapid-fire kills don't produce duplicate/overlapping
    clips. Ported from clipmaker/clipper.py's build_clip_windows, except that
    the player's own deaths are never merged: each always gets its own clip,
    even if that overlaps the clip of the fight before it.
    """
    raw = []
    for e in sorted(events, key=lambda e: e.start_s):
        start = max(0.0, e.start_s - pre_seconds)
        end = min(duration_s, e.start_s + post_seconds)
        raw.append((start, end, e))

    windows: list[ClipWindow] = []
    deaths: list[ClipWindow] = []
    for start, end, event in raw:
        if event.id == "eliminated":
            deaths.append(ClipWindow(start_s=start, end_s=end, events=[event]))
        elif windows and start <= windows[-1].end_s + merge_gap_seconds:
            prev = windows[-1]
            prev.end_s = max(prev.end_s, end)
            prev.events.append(event)
        else:
            windows.append(ClipWindow(start_s=start, end_s=end, events=[event]))

    return sorted(windows + deaths, key=lambda w: w.start_s)


def _format_ts(seconds: float) -> str:
    total_ms = int(round(seconds * 1000))
    h, rem = divmod(total_ms, 3_600_000)
    m, rem = divmod(rem, 60_000)
    s, _ms = divmod(rem, 1000)
    return f"{h:02d}-{m:02d}-{s:02d}"


def output_filename(video_path: str, window: ClipWindow) -> str:
    stem = Path(video_path).stem
    ts = _format_ts(window.events[0].start_s if window.events else window.start_s)
    return f"{stem}_{ts}_{window.primary_event_id}.mp4"


def extract_clip(video_path: str, window: ClipWindow, out_dir: str) -> str:
    """Cuts [window.start_s, window.end_s] from video_path with ffmpeg
    stream-copy (fast, no re-encode, but keyframe-snapped rather than
    frame-accurate -- an explicitly accepted tradeoff, matching
    clipmaker/clipper.py's extract_clip).
    """
    Path(out_dir).mkdir(parents=True, exist_ok=True)
    out_path = str(Path(out_dir) / output_filename(video_path, window))

    cmd = [
        "ffmpeg", "-y",
        "-ss", f"{window.start_s:.3f}",
        "-to", f"{window.end_s:.3f}",
        "-i", video_path,
        "-c", "copy",
        "-avoid_negative_ts", "make_zero",
        out_path,
    ]
    subprocess.run(cmd, check=True, capture_output=True, text=True)
    return out_path


def build_arg_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        description="Cut clips around a player's eliminations from a recorded "
        "video, using exact timestamps from the match's .replay file instead of OCR.",
    )
    p.add_argument("--video", required=True, help="Path to the recorded video file")
    p.add_argument("--replay", help="Path to a specific .replay file (default: newest in the Fortnite Demos folder)")
    p.add_argument("--moment", type=float, metavar="EPOCH",
                   help="Cut one clip around this wall-clock time (Unix seconds) instead of reading a replay")
    p.add_argument("--player-guid", help="Epic account GUID to filter eliminations by (default: config.json)")
    p.add_argument("--pre-seconds", type=float, help="Seconds of clip before the event (default: config.json clip.pre_seconds, else 10)")
    p.add_argument("--post-seconds", type=float, help="Seconds of clip after the event (default: config.json clip.post_seconds, else 7)")
    p.add_argument("--merge-gap-seconds", type=float, help="Merge clip windows within this many seconds of each other (default: config.json clip.merge_gap_seconds, else 2)")
    p.add_argument("--out", help="Output directory for extracted clips (default: config.json clip.output_dir, else ./clips)")
    p.add_argument("--manifest", help="Optional path to write a JSON manifest of clips/events")
    p.add_argument("--dry-run", action="store_true", help="Compute clip windows only; skip ffmpeg extraction")
    p.add_argument("--dotnet", default=str(DEFAULT_DOTNET), help="Path to the dotnet executable")
    p.add_argument("--replay-parser", default=str(DEFAULT_REPLAY_PARSER), help="Path to the published replay-parser.dll")
    p.add_argument("--config", default=str(DEFAULT_CONFIG), help="Path to config.json (for player_guid)")
    return p


def load_config(config_path: str) -> dict:
    path = Path(config_path)
    return json.loads(path.read_text()) if path.exists() else {}


def load_player_guid(args: argparse.Namespace, config: dict) -> str:
    if args.player_guid:
        return args.player_guid.lower()

    guid = config.get("player_guid")
    if not guid:
        raise SystemExit(f"No --player-guid given and config.json at {args.config} has no 'player_guid' key")
    return guid.lower()


def run_replay_parser(args: argparse.Namespace) -> dict:
    cmd = [args.dotnet, args.replay_parser]
    if args.replay:
        cmd.append(args.replay)

    result = subprocess.run(cmd, capture_output=True, text=True)
    if result.returncode != 0:
        raise SystemExit(f"replay-parser failed: {result.stderr.strip()}")
    return json.loads(result.stdout)


def ffprobe_duration_s(video_path: str) -> float:
    cmd = [
        "ffprobe", "-v", "error",
        "-show_entries", "format=duration",
        "-of", "csv=p=0",
        video_path,
    ]
    result = subprocess.run(cmd, capture_output=True, text=True, check=True)
    return float(result.stdout.strip())


def video_start_epoch(video_path: str) -> float:
    """Approximates the video's recording-start wall clock time as its last
    modification time minus its duration -- there's no event ID shared
    between a GSR recording and a .replay file, so this mtime-based estimate
    is the correlation anchor between the two.
    """
    mtime = Path(video_path).stat().st_mtime
    duration = ffprobe_duration_s(video_path)
    return mtime - duration


def match_start_epoch(match_start: str) -> float:
    dt = datetime.datetime.strptime(match_start, "%Y-%m-%dT%H:%M:%S")
    return time.mktime(dt.timetuple())


def win_time_s(eliminations: list[dict], match_length_s: float) -> float:
    """When a won match was decided, in seconds from match start: the last
    elimination in the whole lobby, whoever got it. Falls back to the end of
    the replay if there wasn't one near the end (e.g. the last opponent left).
    """
    last = max((e["time_s"] for e in eliminations if not e.get("knocked", False)), default=None)
    if last is None or match_length_s - last > WIN_MAX_LINGER_S:
        return match_length_s
    return last


def run(args: argparse.Namespace) -> int:
    config = load_config(args.config)

    capture_cfg = config.get("capture", {})
    if not capture_cfg.get("enabled", True):
        print("Capture is disabled in config.json (capture.enabled=false); skipping")
        return 0
    event_toggles = capture_cfg.get("events", {})

    clip_cfg = config.get("clip", {})
    pre_seconds = args.pre_seconds if args.pre_seconds is not None else clip_cfg.get("pre_seconds", 10.0)
    post_seconds = args.post_seconds if args.post_seconds is not None else clip_cfg.get("post_seconds", 7.0)
    merge_gap_seconds = args.merge_gap_seconds if args.merge_gap_seconds is not None else clip_cfg.get("merge_gap_seconds", 2.0)
    out_dir = args.out if args.out is not None else str(Path(clip_cfg.get("output_dir", "clips")).expanduser())

    if args.moment is not None:
        duration = ffprobe_duration_s(args.video)
        start_s = args.moment - video_start_epoch(args.video)
        if not 0 <= start_s <= duration:
            raise SystemExit(f"Moment at {start_s:.1f}s is outside this {duration:.1f}s recording")
        events = [Event(id="moment", label=EVENT_LABELS["moment"], start_s=start_s)]
        return write_clips(args, events, pre_seconds, post_seconds, merge_gap_seconds, duration, out_dir)

    player_guid = load_player_guid(args, config)
    replay_result = run_replay_parser(args)

    duration = ffprobe_duration_s(args.video)
    video_start = video_start_epoch(args.video)
    match_start = replay_result.get("match_start")
    if not match_start:
        raise SystemExit(f"Replay has no parseable match_start in its filename: {replay_result['replay_path']}")

    offset = match_start_epoch(match_start) - video_start

    events: list[Event] = []
    skipped_out_of_range = 0

    def add_event(event_id: str, start_s: float) -> None:
        nonlocal skipped_out_of_range
        if start_s < 0 or start_s > duration:
            skipped_out_of_range += 1
            return
        events.append(Event(id=event_id, label=EVENT_LABELS[event_id], start_s=start_s))

    # Own kills (not knocks) are grouped into streaks by proximity first, so a
    # burst of N kills within merge_gap_seconds is classified and toggled as a
    # single Double/Triple/Multi Elimination rather than N separate Eliminations.
    own_kill_times = sorted(
        offset + elim["time_s"]
        for elim in replay_result["eliminations"]
        if (elim.get("eliminator") or "").lower() == player_guid and not elim.get("knocked", False)
    )
    streaks: list[list[float]] = []
    for t in own_kill_times:
        if streaks and t - streaks[-1][-1] <= merge_gap_seconds:
            streaks[-1].append(t)
        else:
            streaks.append([t])
    for streak in streaks:
        event_id = streak_event_id(len(streak))
        if event_toggles.get(event_id, event_id == "elimination"):
            for t in streak:
                add_event(event_id, t)

    for elim in replay_result["eliminations"]:
        eliminator = (elim.get("eliminator") or "").lower()
        eliminated = (elim.get("eliminated") or "").lower()
        knocked = elim.get("knocked", False)

        if eliminator == player_guid and knocked and event_toggles.get("down", False):
            add_event("down", offset + elim["time_s"])
        elif eliminated == player_guid and not knocked and event_toggles.get("eliminated", False):
            add_event("eliminated", offset + elim["time_s"])

    if event_toggles.get("win", False):
        own_placement = next(
            (p.get("placement") for p in replay_result.get("players", [])
             if (p.get("epic_id") or "").lower() == player_guid),
            None,
        )
        match_length_s = replay_result.get("match_length_s")
        if own_placement == 1 and match_length_s is not None:
            add_event("win", offset + win_time_s(replay_result["eliminations"], match_length_s))

    print(f"Replay: {replay_result['replay_path']}")
    print(f"Match start: {match_start}  Video/replay offset: {offset:+.2f}s")
    print(f"{len(events)} of your events in range"
          + (f" ({skipped_out_of_range} outside this recording)" if skipped_out_of_range else ""))

    return write_clips(args, events, pre_seconds, post_seconds, merge_gap_seconds, duration, out_dir)


def write_clips(
    args: argparse.Namespace, events: list[Event], pre_seconds: float, post_seconds: float,
    merge_gap_seconds: float, duration: float, out_dir: str,
) -> int:
    windows = build_clip_windows(events, pre_seconds, post_seconds, merge_gap_seconds, duration)

    print(f"{len(windows)} clip window(s):")
    for w in windows:
        print(f"  [{w.start_s:7.2f}s - {w.end_s:7.2f}s] {w.label}")

    manifest_entries = []
    for w in windows:
        if args.dry_run:
            clip_path = str(Path(out_dir) / output_filename(args.video, w))
        else:
            clip_path = extract_clip(args.video, w, out_dir)
            print(f"  wrote {clip_path}")

        manifest_entries.append({
            "clip": clip_path,
            "start_s": w.start_s,
            "end_s": w.end_s,
            "events": [{"id": e.id, "label": e.label, "start_s": e.start_s} for e in w.events],
        })

    if args.manifest:
        Path(args.manifest).parent.mkdir(parents=True, exist_ok=True)
        Path(args.manifest).write_text(json.dumps(manifest_entries, indent=2))
        print(f"Wrote manifest to {args.manifest}")

    return 0


def main(argv: list[str] | None = None) -> int:
    parser = build_arg_parser()
    args = parser.parse_args(argv)
    return run(args)


if __name__ == "__main__":
    raise SystemExit(main())
