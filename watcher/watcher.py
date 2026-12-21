#!/usr/bin/env python3
"""Watches FortniteGame.log for match-end events and auto-cuts elimination
clips out of the still-running continuous GSR recording.

Design (see project memory / spec.md for the full history of why):
  - Per-event live triggering doesn't work here: eliminations are only known
    once a match's .replay file is parsed, which only happens after the
    match ends, by which point any live replay-buffer would have long since
    overwritten an early-match kill. So this watches for match END, not
    individual kills.
  - GSR must already be running in full continuous-recording mode (not the
    30s replay buffer) for this to have anything to cut from. The watcher
    does not start/stop GSR itself.
  - A replay file is "encrypted but not yet marked as completed" for a
    short window after StopDemo fires, so finalization is retried briefly
    rather than treated as a hard failure.
  - Moments the game doesn't log (a funny emote, say) are marked by hand:
    `watcher.py --mark`, bound to a desktop hotkey, drops a small timestamp
    file that the running watcher picks up and cuts a clip around.
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent

EPIC_SAVED_DIR = (
    Path.home() / ".local/share/com.epicgames.eglv2/compat/compatdata/Fortnite/pfx"
    "/drive_c/users/steamuser/AppData/Local/FortniteGame/Saved"
)
LOG_PATH = EPIC_SAVED_DIR / "Logs" / "FortniteGame.log"
DEMOS_DIR = EPIC_SAVED_DIR / "Demos"
CLIP_SCRIPT = PROJECT_ROOT / "replay-clip" / "clip_from_replay.py"
CONFIG_PATH = PROJECT_ROOT / "config.json"
STATE_PATH = Path.home() / ".local" / "share" / "nvidia-highlights" / "watcher-state.json"
MOMENTS_DIR = STATE_PATH.parent / "moments"
DEFAULT_CLIPS_DIR = Path.home() / "Videos" / "Fortnite"

POLL_INTERVAL_S = 2.0
FINALIZE_RETRY_S = 1.0
FINALIZE_MAX_WAIT_S = 20.0
# Extra wait after a moment's post-roll, so the recorder has flushed it to disk.
MOMENT_FLUSH_S = 5.0
# Presses this close together (e.g. key repeat) count as one moment.
MOMENT_DEBOUNCE_S = 2.0
# A recording untouched for this long isn't being written to any more.
RECORDING_STALE_S = 30.0


def log(msg: str) -> None:
    print(f"[watcher] {msg}", flush=True)


def find_gsr_video_path() -> Path | None:
    """Finds the file the currently-running gpu-screen-recorder process is
    writing to, by reading its -o argument off the live process."""
    result = subprocess.run(
        ["pgrep", "-f", "^gpu-screen-recorder "], capture_output=True, text=True
    )
    for pid in result.stdout.split():
        # Read the arguments from /proc rather than splitting a command line
        # on whitespace, so paths containing spaces survive.
        try:
            parts = Path(f"/proc/{pid}/cmdline").read_text(errors="replace").split("\0")
        except OSError:
            continue  # exited in the meantime
        if "-o" not in parts:
            continue
        o_path = Path(parts[parts.index("-o") + 1])
        if o_path.is_dir():
            candidates = sorted(
                o_path.glob("*.mp4"), key=lambda p: p.stat().st_mtime, reverse=True
            )
            return candidates[0] if candidates else None
        return o_path
    return None


def latest_replay_path() -> Path | None:
    replays = sorted(
        DEMOS_DIR.glob("*.replay"), key=lambda p: p.stat().st_mtime, reverse=True
    )
    return replays[0] if replays else None


def load_state() -> dict:
    if STATE_PATH.exists():
        return json.loads(STATE_PATH.read_text())
    return {}


def save_state(state: dict) -> None:
    STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
    STATE_PATH.write_text(json.dumps(state))


def process_match_end(state: dict) -> None:
    replay = latest_replay_path()
    if replay is None:
        log("StopDemo seen but no .replay file found in Demos dir")
        return

    if state.get("last_replay") == str(replay):
        return

    video = find_gsr_video_path()
    if video is None:
        log("StopDemo seen but no running gpu-screen-recorder process found; "
            "is continuous recording on? skipping")
        return

    deadline = time.monotonic() + FINALIZE_MAX_WAIT_S
    while True:
        result = subprocess.run(
            [sys.executable, str(CLIP_SCRIPT),
             "--video", str(video),
             "--replay", str(replay)],
            capture_output=True, text=True,
        )
        if result.returncode == 0:
            for line in result.stdout.splitlines():
                log(line)
            state["last_replay"] = str(replay)
            save_state(state)
            return

        if "not yet marked as completed" in result.stderr and time.monotonic() < deadline:
            time.sleep(FINALIZE_RETRY_S)
            continue

        log(f"clip_from_replay failed for {replay.name}: {result.stderr.strip()}")
        return


def notify(msg: str) -> None:
    try:
        subprocess.run(["notify-send", "Fortnite Highlights", msg], capture_output=True)
    except FileNotFoundError:
        pass


def mark_moment() -> int:
    """Records "now" as a moment to clip. Runs as its own short-lived process
    from a hotkey. The recording's path is saved too, so the clip can still be
    cut if recording stops before the watcher gets to it. Only problems raise
    a notification: a success popup would end up in the recording.
    """
    now = time.time()
    video = find_gsr_video_path()
    if video is None or not video.exists() or now - video.stat().st_mtime > RECORDING_STALE_S:
        log("moment not marked: no continuous recording is running")
        notify("Moment not saved: no continuous recording is running")
        return 1

    MOMENTS_DIR.mkdir(parents=True, exist_ok=True)
    if any(abs(now - float(p.stem)) < MOMENT_DEBOUNCE_S for p in MOMENTS_DIR.glob("*.json")):
        return 0

    # Write then rename, so the watcher never sees a half-written file.
    path = MOMENTS_DIR / f"{now:.3f}.json"
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps({"time": now, "video": str(video)}))
    tmp.rename(path)
    log(f"moment marked in {video.name}")
    return 0


def process_moments() -> None:
    """Cuts a clip for each marked moment whose post-roll has been recorded."""
    pending = sorted(MOMENTS_DIR.glob("*.json"))
    if not pending:
        return
    config = json.loads(CONFIG_PATH.read_text()) if CONFIG_PATH.exists() else {}
    post_seconds = config.get("clip", {}).get("post_seconds", 7)

    for path in pending:
        moment = json.loads(path.read_text())
        if time.time() < moment["time"] + post_seconds + MOMENT_FLUSH_S:
            continue
        result = subprocess.run(
            [sys.executable, str(CLIP_SCRIPT),
             "--video", moment["video"],
             "--moment", str(moment["time"])],
            capture_output=True, text=True,
        )
        if result.returncode == 0:
            for line in result.stdout.splitlines():
                log(line)
        else:
            log(f"clip failed for moment {moment['time']} in {moment['video']}: {result.stderr.strip()}")
            notify("Could not save a clip for a marked moment; see the watcher log")
        path.unlink()


def tail_log_for_stop_demo(state: dict) -> None:
    pos = LOG_PATH.stat().st_size if LOG_PATH.exists() else 0
    log(f"watching {LOG_PATH} from offset {pos}")

    while True:
        process_moments()

        if not LOG_PATH.exists():
            time.sleep(POLL_INTERVAL_S)
            continue

        size = LOG_PATH.stat().st_size
        if size < pos:
            # Fortnite truncates/overwrites this file at the start of each
            # session (old content moves to a FortniteGame-backup-*.log) --
            # a smaller size than last seen means a new session started.
            pos = 0

        if size > pos:
            with LOG_PATH.open("r", errors="replace") as f:
                f.seek(pos)
                new_lines = f.read()
                pos = f.tell()

            if "LogDemo: StopDemo" in new_lines:
                log("match end detected")
                process_match_end(state)

        time.sleep(POLL_INTERVAL_S)


def ensure_clips_dir() -> None:
    """Falls back to ~/Videos/Fortnite (creating it if needed) if the
    configured clip.output_dir doesn't exist -- e.g. an external drive that's
    unplugged this session -- rather than silently failing every clip cut
    for the rest of the run. Persists the fallback to config.json so the
    tray icon's display stays in sync with what's actually being used.
    """
    if not CONFIG_PATH.exists():
        return
    config = json.loads(CONFIG_PATH.read_text())
    clip_cfg = config.setdefault("clip", {})
    configured_dir = Path(clip_cfg.get("output_dir", "clips")).expanduser()

    if configured_dir.is_dir():
        return

    log(f"configured clips folder {configured_dir} not found; "
        f"falling back to {DEFAULT_CLIPS_DIR}")
    DEFAULT_CLIPS_DIR.mkdir(parents=True, exist_ok=True)
    clip_cfg["output_dir"] = str(DEFAULT_CLIPS_DIR)
    CONFIG_PATH.write_text(json.dumps(config, indent=2) + "\n")


def main() -> int:
    parser = argparse.ArgumentParser(description="Cuts Fortnite highlight clips from a running recording.")
    parser.add_argument("--mark", action="store_true",
                        help="mark this moment for the running watcher to clip, then exit (bind to a hotkey)")
    if parser.parse_args().mark:
        return mark_moment()

    ensure_clips_dir()
    state = load_state()
    try:
        tail_log_for_stop_demo(state)
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
