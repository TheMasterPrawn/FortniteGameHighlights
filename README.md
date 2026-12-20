# nvidia-highlights

A Linux equivalent of NVIDIA Highlights for Fortnite: automatic, event-triggered
elimination clips, built as an external watcher outside the EAC-protected game
process. Works with GPU Screen Recorder (GSR) as the recording backend, on
both NVIDIA and AMD. Background and design history: [spec.md](spec.md).

## How it works

1. **GPU Screen Recorder** runs in full continuous-recording mode (not its
   30s replay buffer) for the whole play session, spanning multiple matches.
2. **`watcher/watcher.py`** tails `FortniteGame.log` for `LogDemo: StopDemo`
   (match end) and, on each one:
   - finds the freshly-finalized `.replay` file in Fortnite's `Saved/Demos/`
   - runs it through **`replay-parser`** (C#/.NET), which parses the replay's
     elimination events (eliminator/eliminated GUIDs, weapon, timestamp)
   - hands off to **`replay-clip/clip_from_replay.py`**, which filters to the
     configured player's own eliminations, correlates the match's wall-clock
     start time against the still-growing continuous recording, and cuts a
     clip around each elimination (or a merged clip for rapid-fire kills)
     with `ffmpeg -c copy`

No OCR, no touching the Fortnite/EAC process, no injected DLLs — detection is
log-line + replay-file based, and GSR is driven only via its documented
signal/CLI interface.

## Components

- `replay-parser/` — .NET 10 CLI, parses a `.replay` file to JSON
  (eliminations with `time_s`, GUIDs, weapon, etc). See its `--help`.
- `replay-clip/clip_from_replay.py` — cuts clips from a recording around one
  player's eliminations, given a replay's parsed output.
- `watcher/watcher.py` — long-running daemon tying the above two together
  automatically per match. Tracks last-processed replay in
  `~/.local/share/nvidia-highlights/watcher-state.json` so restarts don't
  re-cut old matches.
- `config.json` — `player_guid`, the Epic account GUID to filter eliminations
  by (visible in Fortnite's own launch args / `FortniteGame.log` auth lines).
- `clips/` — output directory for auto-cut clips (gitignored).
- `systemd/`, `autostart/` — systemd user service + desktop-autostart entry
  for running the watcher automatically at login (see "Running it" below).

## Running it

Start GSR in full continuous-recording mode, then run the watcher either
ad hoc or as a systemd user service (recommended).

### Ad hoc

```
python3 watcher/watcher.py
```

It logs to stdout; run it under a terminal, `nohup`, or `screen`/`tmux`.

### As a systemd user service (autostart at login)

Follows `gsrsetup`'s pattern: a systemd unit for the long-running process,
paired with a Cinnamon `.desktop` autostart entry, since a bare
`systemctl --user enable` doesn't reliably autostart at login on this
machine — the desktop entry is what actually triggers the start.

```
mkdir -p ~/.config/systemd/user ~/.config/autostart
cp systemd/nvidia-highlights-watcher.service ~/.config/systemd/user/
cp autostart/nvidia-highlights-watcher.desktop ~/.config/autostart/
systemctl --user daemon-reload
systemctl --user enable --now nvidia-highlights-watcher.service
```

Check status / logs:

```
systemctl --user status nvidia-highlights-watcher.service
journalctl --user -u nvidia-highlights-watcher.service -f
```

Each tool can also be run standalone for manual/offline use — see
`replay-parser --help` and `clip_from_replay.py --help`.

## Related projects

- `clipmaker` — OCR-based post-hoc clip extraction (predates this project's
  replay-file approach; still useful as an independent calibration/fallback
  path).
- `gsrsetup` — GSR audio-loopback setup and the systemd/autostart pattern
  referenced above.
