# Changelog

All notable changes to this project are documented here. Format loosely
follows [Keep a Changelog](https://keepachangelog.com/).

## [1.0.4] - 2026-12-23

### Fixed

- Your own elimination was merged into the clip of a kill just before it and
  named `..._elimination.mp4`, so it looked like it hadn't been captured. It
  now always gets its own `..._eliminated.mp4` clip.

## [1.0.3] - 2026-12-21

### Fixed

- Win clips showed the results screen instead of the win, because they were
  timed to when you left the match. They're now timed to the match's last
  elimination, and a clip containing a win is always named `..._win.mp4`.

## [1.0.2] - 2026-12-21

### Added

- Mark a moment by hand: bind `watcher/watcher.py --mark` to a hotkey, and
  the watcher cuts a clip around each press within seconds. For things
  Fortnite doesn't log, like emotes.

### Fixed

- The watcher couldn't find the recording if its path contained spaces.

- Two tray icons could appear after login when the tray started before the
  panel's tray service was ready. It now waits (up to 30 seconds) for the
  service before adding its icon.

## [1.0.1] - 2026-12-20

### Fixed

- `config.json` was being tracked in git, which meant an upgrade
  (`install.sh`'s `git pull`) could conflict with or overwrite a user's own
  settings -- player GUID, language, capture toggles, clip timing -- and
  exposed those settings (including the player's Epic account GUID) in the
  repo's public history. It's now gitignored and will never be touched by
  `setup.sh`/`install.sh` on upgrade; `config.example.json` (tracked, with
  placeholder values) documents the schema instead.

### Added

- A German translation (`tray/locale/de_DE.json`), complete across all UI
  strings.

### Changed

- The list of languages offered in the tray's Language menu moved out of
  `highlights_tray.py` and into `tray/locale/languages.json` -- adding a
  language no longer requires editing any Python file, just JSON.
- Dropped remaining technical tooling references (gettext/`.po`/`.mo`/`.pot`)
  from the docs and code comments now that localization is pure JSON
  end-to-end, to keep it approachable for contributors without i18n
  tooling experience.

### Known issues

- Whether Fortnite's own display language affects anything the pipeline
  depends on (the `.replay` file's binary data, or the `LogDemo: StopDemo` /
  `LogEOSAuth` log lines the watcher matches against) is believed not to be
  a problem -- those are Unreal Engine internals, not player-facing
  localized text -- but hasn't been empirically confirmed against a
  non-English Fortnite client. Parked pending a native speaker of a
  non-English Fortnite locale to verify. Unrelated to the tray's own
  language setting, which only affects this tool's UI text.

## [1.0.0] - 2026-12-20

First complete, cross-machine-verified release.

### Added

- Core pipeline: GPU Screen Recorder continuous recording, Fortnite replay
  parsing (`replay-parser`, .NET), and automatic clip cutting
  (`replay-clip/clip_from_replay.py`) driven by `watcher/watcher.py` tailing
  `FortniteGame.log` for match end.
- Config-driven capture settings in `config.json`: a master capture on/off
  switch, and seven independently-toggleable event types (Elimination,
  Double/Triple/Multi Elimination, Down, Eliminated, Win), each a genuine
  separate toggle rather than automatic labelling.
- Victory Royale (Win) detection, reading each player's final match
  placement from the replay data.
- Configurable clip timing (`pre_seconds`/`post_seconds`/`merge_gap_seconds`)
  and output directory, with an automatic fallback to `~/Videos/Fortnite`
  if the configured folder doesn't exist at startup.
- `nvidia-highlights-watcher.service` systemd user service, paired with a
  desktop autostart entry, so the watcher runs automatically at login.
- A system tray icon (`tray/highlights_tray.py`) with a status-colored
  loot-llama indicator (green/grey/red for capturing/paused/stopped), a
  quick capture toggle, a persistent Event Settings window for all seven
  event toggles plus clip-timing spin boxes (with explanatory tooltips), a
  clips-folder shortcut and picker, service start/stop/restart, a language
  selector, and an About dialog with the version and project link.
- Localization: the tray UI is translatable, kept deliberately simple as
  flat JSON files, defaulting to British English (`en_GB`, the source text)
  with an auto-generated `en_PS` pseudolocale for UI-layout QA. The list of
  offered languages lives in `tray/locale/languages.json`.
  `tray/locale/build_locales.py` regenerates
  both from the source whenever translatable strings change.
- `setup.sh`: checks and (with confirmation) installs prerequisites
  (`ffmpeg` via the system package manager, the .NET SDK via Microsoft's
  official installer), builds `replay-parser`, auto-detects the player's
  Epic account GUID from Fortnite's own logs, and installs/starts the
  systemd service and autostart entries. Safe to re-run.
- `install.sh`: a one-line `curl | bash`-style bootstrap that clones (or
  updates) the repo and hands off to `setup.sh`.
- All paths generalized for any user/machine (no more hardcoded home
  directory), and verified end-to-end on a second machine (NVIDIA RTX
  2060 Ti + AMD Ryzen 5900X) via the `setup.sh`/`install.sh` flow.
