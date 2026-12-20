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
"""
from __future__ import annotations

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
DEFAULT_CLIPS_DIR = Path.home() / "Videos" / "Fortnite"

POLL_INTERVAL_S = 2.0
FINALIZE_RETRY_S = 1.0
FINALIZE_MAX_WAIT_S = 20.0


def log(msg: str) -> None:
    print(f"[watcher] {msg}", flush=True)


def find_gsr_video_path() -> Path | None:
    """Finds the file the currently-running gpu-screen-recorder process is
    writing to, by reading its -o argument off the live process."""
    result = subprocess.run(
        ["pgrep", "-af", "^gpu-screen-recorder "], capture_output=True, text=True
    )
    for line in result.stdout.splitlines():
        parts = line.split()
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


def tail_log_for_stop_demo(state: dict) -> None:
    pos = LOG_PATH.stat().st_size if LOG_PATH.exists() else 0
    log(f"watching {LOG_PATH} from offset {pos}")

    while True:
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
    ensure_clips_dir()
    state = load_state()
    try:
        tail_log_for_stop_demo(state)
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
