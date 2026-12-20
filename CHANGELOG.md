# Changelog

All notable changes to this project are documented here. Format loosely
follows [Keep a Changelog](https://keepachangelog.com/).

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
- Localization: the tray UI is translatable via plain JSON files (no
  gettext/`.po`/compiler tooling, so it's approachable without i18n
  experience), defaulting to British English (`en_GB`, the source text) with
  an auto-generated `en_PS` pseudolocale for UI-layout QA.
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
