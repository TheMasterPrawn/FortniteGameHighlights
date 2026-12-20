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
- `config.json` — settings, including where clips get written (see
  "Configuring" below).
- `systemd/`, `autostart/` — systemd user service + desktop-autostart entry
  for running the watcher automatically at login (see "Running it" below).

## Why .NET for the replay parser

Everything else here is plain Python, so `replay-parser/` being .NET is a
deliberate outlier, not a language preference. Fortnite's `.replay` file is
a binary-serialized Unreal Engine replay format, undocumented and
Oodle-compressed. The only maintained, working parser for it is
[`MoreFortniteReplayDecompression`](https://www.nuget.org/packages/MoreFortniteReplayDecompression)
(plus its `OozSharp` companion for the compression), both .NET-only NuGet
packages — there's no equivalent Python/stdlib library, and reverse-engineering
Epic's binary replay/netfield protocol from scratch would dwarf the rest of
this project. So `replay-parser/` is a thin CLI wrapper around that library,
whose only job is to turn a `.replay` file into JSON (eliminations with
timestamps and participant GUIDs). The Python side (`watcher.py`,
`clip_from_replay.py`) talks to it over a subprocess + JSON boundary, so the
.NET dependency stays contained to that one piece.

## Running it

Start GSR in full continuous-recording mode, then run the watcher either
ad hoc or as a systemd user service (recommended).

### Ad hoc

```
python3 watcher/watcher.py
```

It logs to stdout; run it under a terminal, `nohup`, or `screen`/`tmux`.

### As a systemd user service (autostart at login)

A systemd unit for the long-running process, paired with a Cinnamon
`.desktop` autostart entry, since a bare `systemctl --user enable` doesn't
reliably autostart at login on this machine — the desktop entry is what
actually triggers the start.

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

## Configuring

Settings live in `config.json` — no GUI, just edit the file directly. Changes
take effect on the next match (the watcher re-reads it each time, no restart
needed). Roughly equivalent to NVIDIA Highlights' per-game settings panel:

```json
{
  "player_guid": "...",
  "capture": {
    "enabled": true,
    "events": {
      "elimination": true,
      "down": false,
      "eliminated": false
    }
  },
  "clip": {
    "pre_seconds": 10,
    "post_seconds": 7,
    "merge_gap_seconds": 2,
    "output_dir": "~/Videos/Fortnite"
  }
}
```

- `player_guid` — your Epic account GUID, used to tell your own eliminations
  apart from the rest of the lobby (visible in Fortnite's own launch args /
  `FortniteGame.log` auth lines).
- `capture.enabled` — master on/off switch (NVIDIA's "Capture highlights"
  toggle). Set `false` to stop cutting clips without stopping the service.
- `capture.events` — which event types to capture:
  - `elimination` — you got a kill. Multi-kills within `merge_gap_seconds`
    of each other are automatically merged into one clip and labeled
    "Double/Triple/Multi Elimination", matching NVIDIA's separate toggles
    for those without needing separate settings.
  - `down` — you knocked an opponent without finishing them.
  - `eliminated` — you died.
  - There's no `win` (Victory Royale) event yet — match placement isn't
    wired up from the replay data.
- `clip.pre_seconds` / `clip.post_seconds` — how much video to keep before
  and after each event (NVIDIA's "Configure video capture" length setting).
  Overridable per-run with `clip_from_replay.py --pre-seconds/--post-seconds`.
- `clip.merge_gap_seconds` — how close together two events need to be to
  land in the same clip instead of two separate ones.
- `clip.output_dir` — where clips get written (`~` expands to your home
  directory).

Output format isn't configurable — clips are always stream-copied to `.mp4`
via `ffmpeg -c copy` (fast, no re-encode) to match the source recording.
