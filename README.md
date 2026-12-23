# FortniteGameHighlights

A Linux equivalent of NVIDIA Highlights for Fortnite: automatic, event-triggered
elimination clips, built as an external watcher outside the EAC-protected game
process. Works with GPU Screen Recorder (GSR) as the recording backend, on
both NVIDIA and AMD. Background and design history: [spec.md](spec.md).
Current version: see [`VERSION`](VERSION); release notes: [CHANGELOG.md](CHANGELOG.md).

## How it works

1. **GPU Screen Recorder** runs in full continuous-recording mode (not its
   30s replay buffer) for the whole play session, spanning multiple matches.
2. **`watcher/watcher.py`** tails `FortniteGame.log` for `LogDemo: StopDemo`
   (match end) and, on each one:
   - finds the freshly-finalized `.replay` file in Fortnite's `Saved/Demos/`
   - runs it through **`replay-parser`** (C#/.NET), which parses the replay's
     elimination events (eliminator/eliminated GUIDs, weapon, timestamp) and
     final match placement per player
   - hands off to **`replay-clip/clip_from_replay.py`**, which filters to the
     configured player's own events, correlates the match's wall-clock start
     time against the still-growing continuous recording, and cuts a clip
     around each one (merging rapid-fire kills into a single clip) with
     `ffmpeg -c copy`

No OCR, no touching the Fortnite/EAC process, no injected DLLs — detection is
log-line + replay-file based, and GSR is driven only via its documented
signal/CLI interface.

## Setup

**Recommended — clone it yourself and read `setup.sh` before running it:**

```
git clone https://github.com/TheMasterPrawn/FortniteGameHighlights.git
cd FortniteGameHighlights
./setup.sh
```

**One-liner**, if you'd rather skip the manual clone — this fetches and runs
[`install.sh`](install.sh), which clones the repo into `~/FortniteGameHighlights`
(or a directory you pass as an argument) and hands off to `setup.sh`:

```
bash <(curl -fsSL https://raw.githubusercontent.com/TheMasterPrawn/FortniteGameHighlights/main/install.sh)
```

Piping a script straight from the internet into a shell means you're trusting
it sight-unseen — reasonable for a quick setup, but there's no downside to
reading `install.sh` and `setup.sh` first if you'd rather not. Re-running
either way is safe, including to upgrade to a newer version: `install.sh`
updates an existing checkout (`git pull`) instead of re-cloning, and
`setup.sh` won't touch an existing `config.json`. Your settings — player
GUID, language, capture toggles, clip timing, everything — live in
`config.json`, which is gitignored specifically so an upgrade can never
overwrite or merge-conflict with it, no matter what you've changed via the
tray or by hand.

`setup.sh` checks prerequisites (`python3`, `ffmpeg`/`ffprobe`, the .NET SDK,
GPU Screen Recorder, and the tray icon's GTK dependencies), builds
`replay-parser`, creates `config.json` on first run (auto-detecting your Epic
account GUID from Fortnite's own logs), and installs + starts the watcher as
a systemd user service, plus autostart entries for the watcher and tray icon.
If `ffmpeg`/`ffprobe` are missing, it offers to install them itself via
whichever of apt/dnf/pacman/zypper is on the system (asks first, since that
needs `sudo`).

Prerequisites it won't install for you:
- **.NET 10 SDK** — https://dotnet.microsoft.com/download
- **GPU Screen Recorder** — `flatpak install flathub com.dec05eba.gpu_screen_recorder`
- **Tray icon GTK deps** (optional — the watcher works without these, just no
  tray icon) — on Debian/Ubuntu/Mint: `sudo apt install python3-gi gir1.2-gtk-3.0 gir1.2-ayatanaappindicator3-0.1`

Before playing: enable **Match Replay** in Fortnite's settings, and start GSR
in full continuous-recording mode (not its replay-buffer mode).

## Components

- `replay-parser/` — .NET 10 CLI, parses a `.replay` file to JSON
  (eliminations with `time_s`, GUIDs, weapon, etc, plus per-player match
  placement). See its `--help`.
- `replay-clip/clip_from_replay.py` — cuts clips from a recording around one
  player's events, given a replay's parsed output.
- `watcher/watcher.py` — long-running daemon tying the above two together
  automatically per match. Tracks last-processed replay in
  `~/.local/share/nvidia-highlights/watcher-state.json` so restarts don't
  re-cut old matches.
- `tray/highlights_tray.py` — system tray icon for quick control (see "Tray
  icon" below).
- `config.json` — your settings, including where clips get written (see
  "Configuring" below). Gitignored — it's user-specific (your Epic GUID,
  preferences), created by `setup.sh` on first run, and never touched by it
  or `install.sh` afterwards, including on upgrade. `config.example.json`
  (tracked, with placeholder values) documents the schema.
- `systemd/`, `autostart/` — templates `setup.sh` installs for running the
  watcher (and tray icon) automatically at login.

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
whose only job is to turn a `.replay` file into JSON (eliminations and match
placement). The Python side (`watcher.py`, `clip_from_replay.py`) talks to it
over a subprocess + JSON boundary, so the .NET dependency stays contained to
that one piece.

## Tray icon

`tray/highlights_tray.py` is a system tray/AppIndicator icon, similar in
spirit to GPU Screen Recorder's own tray icon — a quick-access front end for
the same settings in `config.json`, not a separate config store. Hand-editing
`config.json` and using the tray stay in sync either way.

The icon itself is a loot-llama silhouette whose color reflects status at a
glance:
- **Green** — watcher running, capture enabled
- **Gray** — watcher running, capture disabled (`capture.enabled: false`)
- **Red** — watcher service isn't running

Its menu has:
- **Capture enabled** — the master on/off switch
- **Event settings...** — opens a small window with checkboxes for all 7
  event types, plus spin boxes for `clip.pre_seconds`/`post_seconds`/
  `merge_gap_seconds` (see "Configuring"). This is a real window rather than
  more menu items because an AppIndicator menu closes after any single item
  is clicked, so a menu full of checkboxes could only ever have one changed
  per click before needing to reopen it — a window has no such limit.
- **Open clips folder** — opens `clip.output_dir` in your file manager
- **Language** — see "Localization" below
- **Start / Stop / Restart watcher** — controls the systemd service directly
- **About...** — version (from [`VERSION`](VERSION)) and a link to this repo
- **Quit tray icon** — exits the tray process only, not the watcher service

If run via `setup.sh`, it autostarts at login (a Cinnamon/XApp-style `.desktop`
autostart entry, same mechanism as the watcher — see below). You can also run
it ad hoc: `python3 tray/highlights_tray.py &`.

### Localization

The tray's UI text is translatable, kept deliberately simple: each language
is just a flat JSON file under `tray/locale/` mapping the English source
string to its translation, e.g.:

```json
{
  "Capture enabled": "Capture activée",
  "Open clips folder": "Ouvrir le dossier des clips"
}
```

A string with no entry (or a language with no file at all) just falls back
to the English text, so a translation never has to be complete to be useful.
Default/source language is British English (`en_GB`) — that's the literal
text written in the code, so it has no file of its own. There's also an
`en_PS` **pseudolocale**: a QA tool (not a real language) that brackets,
pads, and accents every string (`"Elimination"` → `"[~~Èĺìmìñàţìòñ~~]"`) to
surface UI-layout bugs — truncation, unexpected wrapping, encoding issues —
that plain English text wouldn't expose. Switch between languages from the
tray menu's **Language** submenu, or by setting `"language"` in
`config.json` directly. Either way, switching restarts the tray process to
apply it (translations are only looked up once, at startup).

If you add or change a translatable string in `highlights_tray.py` (every
user-facing string is wrapped in `_("...")`), regenerate `template.json` and
the pseudolocale with:

```
python3 tray/locale/build_locales.py
```

This re-extracts every `_("...")` string directly from the source (so it's
always accurate, not hand-transcribed) and rewrites `tray/locale/template.json`
(English → English, ready to translate) and `tray/locale/en_PS.json`. No
other tools needed — it's plain Python and JSON throughout.

#### Adding a language

1. Make sure `template.json` is current (run `build_locales.py` above if
   you've changed any UI strings since it was last generated).
2. Copy it to your language code (e.g. `fr_FR` for French):
   ```
   cp tray/locale/template.json tray/locale/fr_FR.json
   ```
3. Open `fr_FR.json` and replace each **value** with your translation,
   leaving the **key** (the English original) untouched — that's how the
   app matches a string back to its translation:
   ```json
   {
     "Capture enabled": "Capture activée",
     "Close": "Fermer"
   }
   ```
   You don't have to translate every line — anything left in English (or
   simply deleted from the file) just displays in English.
4. Add it to `tray/locale/languages.json`, the list of languages offered in
   the tray's Language menu:
   ```json
   {
     "en_GB": "English (UK)",
     "en_PS": "Pseudo (en-PS)",
     "fr_FR": "Français"
   }
   ```
5. Restart the tray (or pick it from the Language menu) to see it applied.

If UI strings change later, re-running `build_locales.py` only touches
`template.json` and `en_PS.json` — it won't update other languages' files
for you. Diff the regenerated `template.json` against your language's file
to find new or changed strings that need translating.

## Running it manually

`setup.sh` handles this, but if you'd rather do it by hand:

### Ad hoc

```
python3 watcher/watcher.py
```

It logs to stdout; run it under a terminal, `nohup`, or `screen`/`tmux`.

### As a systemd user service (autostart at login)

A systemd unit for the long-running process, paired with a desktop
autostart entry, since a bare `systemctl --user enable` doesn't reliably
autostart at login on every setup — the desktop entry is what actually
triggers the start on affected machines (Cinnamon in particular).

```
REPO_DIR="$(pwd)"
mkdir -p ~/.config/systemd/user ~/.config/autostart
sed -e "s#@REPO_DIR@#$REPO_DIR#g" -e "s#@PYTHON3@#$(command -v python3)#g" \
    systemd/nvidia-highlights-watcher.service > ~/.config/systemd/user/nvidia-highlights-watcher.service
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

## Marking a moment by hand

Some things worth keeping (a funny emote, say) never show up in Fortnite's
replay data. To clip those too, bind this command to a key in your desktop's
keyboard settings, using the full path to your checkout:

```
python3 /path/to/FortniteGameHighlights/watcher/watcher.py --mark
```

Each press saves the current time, and the watcher cuts a clip around it a few
seconds after the post-roll ends, named `..._moment.mp4`. It uses the same
`pre_seconds`/`post_seconds` as other clips and works outside matches too.
Automatic clips still get cut at match end, so a moment close to an
elimination can appear in both clips.

It needs a continuous recording to be running, and you get a notification if
there isn't one. A successful press shows nothing, since a popup would end up
in the recording. `capture.enabled: false` turns these clips off as well.

## Configuring

Settings live in `config.json` — edit the file directly, or use the tray
icon's "Event settings..." window for the event toggles. Changes take effect
on the next match (the watcher re-reads the file each time, no restart
needed). Roughly equivalent to NVIDIA Highlights' per-game settings panel:

```json
{
  "player_guid": "...",
  "language": "en_GB",
  "capture": {
    "enabled": true,
    "events": {
      "elimination": true,
      "double_elimination": true,
      "triple_elimination": true,
      "multi_elimination": true,
      "down": false,
      "eliminated": false,
      "win": true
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

- `player_guid` — your Epic account GUID, used to tell your own events apart
  from the rest of the lobby. `setup.sh` auto-detects this on first run from
  Fortnite's own logs (the `-named_pipe=<guid>\Fortnite` launch argument it
  records) and asks you to confirm it — Fortnite just needs to have been
  launched at least once. Falls back to asking you to paste it by hand
  (findable in `FortniteGame.log`'s `AccountId=` auth line) if detection
  fails.
- `language` — tray UI language: `en_GB` (default) or `en_PS` (pseudolocale,
  see "Localization" above). Also settable from the tray's Language menu.
- `capture.enabled` — master on/off switch (NVIDIA's "Capture highlights"
  toggle). Set `false` to stop cutting clips without stopping the service.
- `capture.events` — which event types to capture, each independently
  toggleable (matching NVIDIA's separate checkboxes exactly — enabling
  `elimination` does **not** implicitly enable `double_elimination`, etc.):
  - `elimination` / `double_elimination` / `triple_elimination` /
    `multi_elimination` — your own kills, classified by how many landed
    within `merge_gap_seconds` of each other (1, 2, 3, or 4+). A streak only
    produces a clip if its specific size's toggle is on — e.g. with
    `elimination: true` and `double_elimination: false`, two kills seconds
    apart produce no clip at all (not two single-elimination clips).
  - `down` — you knocked an opponent without finishing them.
  - `eliminated` — you died. Always gets its own `..._eliminated.mp4` clip,
    never merged with other events, so it can overlap the clip of a kill just
    before it.
  - `win` — you placed #1 (Victory Royale), read from the replay's match
    placement data. The clip is timed to the last elimination of the match,
    whoever got it, so if you got the winning kill it shares one clip with the
    win, named `..._win.mp4`. If there was no elimination in the last 60
    seconds of the replay, the end of the replay is used instead.
- `clip.pre_seconds` / `clip.post_seconds` — how much video to keep before
  and after each event (NVIDIA's "Configure video capture" length setting).
  Overridable per-run with `clip_from_replay.py --pre-seconds/--post-seconds`.
- `clip.merge_gap_seconds` — how close together two events need to be to
  land in the same clip instead of two separate ones (`eliminated` is never
  merged). Note this applies
  fairly generously: two events can be up to
  `pre_seconds + post_seconds + merge_gap_seconds` apart in-game and still
  share one (correspondingly longer) clip, so a drawn-out fight with several
  of your kills can produce one clip well over a minute long rather than
  several short ones.
- `clip.output_dir` — where clips get written (`~` expands to your home
  directory). If this folder doesn't exist when the watcher starts (e.g. it
  pointed at an external drive that's unplugged), it falls back to
  `~/Videos/Fortnite`, creates it, and persists the fallback back into
  `config.json`.

Output format isn't configurable — clips are always stream-copied to `.mp4`
via `ffmpeg -c copy` (fast, no re-encode) to match the source recording.
