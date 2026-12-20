#!/usr/bin/env python3
"""System tray icon for the Fortnite highlights watcher, similar in spirit
to GPU Screen Recorder's own tray icon: a quick-access menu for the same
settings that live in config.json, plus start/stop/restart for the watcher
systemd service. It does not replace config.json as the source of truth --
every checkbox here reads and writes that same file, so hand-editing it and
using the tray menu stay in sync.
"""
from __future__ import annotations

import json
import subprocess
from pathlib import Path

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("AyatanaAppIndicator3", "0.1")
from gi.repository import AyatanaAppIndicator3 as AppIndicator3  # noqa: E402
from gi.repository import Gdk, GLib, Gtk  # noqa: E402

PROJECT_ROOT = Path(__file__).resolve().parent.parent
CONFIG_PATH = PROJECT_ROOT / "config.json"
ICONS_DIR = Path(__file__).resolve().parent / "icons"
SERVICE_NAME = "nvidia-highlights-watcher.service"
REFRESH_INTERVAL_MS = 3000

EVENT_TOGGLES = [
    ("elimination", "Elimination"),
    ("double_elimination", "Double Elimination"),
    ("triple_elimination", "Triple Elimination"),
    ("multi_elimination", "Multi Elimination"),
    ("down", "Down"),
    ("eliminated", "Eliminated"),
    ("win", "Win"),
]

# (config key, label, default, min, max)
CLIP_SETTINGS = [
    ("pre_seconds", "Pre-roll (seconds)", 10, 0, 120),
    ("post_seconds", "Post-roll (seconds)", 7, 0, 120),
    ("merge_gap_seconds", "Merge gap (seconds)", 2, 0, 60),
]

# Icon names resolve against ICONS_DIR (registered via set_icon_theme_path),
# not the system icon theme -- these are custom loot-llama silhouettes, not
# stock icons. Green = watching and capturing; gray = watcher running but
# capture.enabled is off; red = the watcher service itself isn't running.
ICON_CAPTURING = "llama-green"
ICON_PAUSED = "llama-gray"
ICON_STOPPED = "llama-red"


def load_config() -> dict:
    if not CONFIG_PATH.exists():
        return {}
    return json.loads(CONFIG_PATH.read_text())


def save_config(config: dict) -> None:
    CONFIG_PATH.write_text(json.dumps(config, indent=2) + "\n")


def watcher_is_active() -> bool:
    result = subprocess.run(
        ["systemctl", "--user", "is-active", SERVICE_NAME],
        capture_output=True, text=True,
    )
    return result.stdout.strip() == "active"


def systemctl(action: str) -> None:
    subprocess.run(["systemctl", "--user", action, SERVICE_NAME], capture_output=True, text=True)


def open_clips_folder(config: dict) -> None:
    out_dir = Path(config.get("clip", {}).get("output_dir", "clips")).expanduser()
    out_dir.mkdir(parents=True, exist_ok=True)
    subprocess.Popen(["xdg-open", str(out_dir)])


class EventSettingsWindow(Gtk.Window):
    """A real window, not menu items, for the event-type checkboxes -- an
    AppIndicator menu closes after every single item activation, so a menu
    full of checkboxes could only ever have one changed per click before
    having to reopen the tray. A window has no such limit.
    """

    def __init__(self, on_event_change, on_clip_change) -> None:
        super().__init__(title="Fortnite Highlights -- Capture Settings")
        self.on_event_change = on_event_change
        self.on_clip_change = on_clip_change
        self.set_border_width(12)
        self.set_resizable(False)
        self.connect("delete-event", lambda *_: self.hide_on_delete())

        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        self.add(box)

        self.check_buttons: dict[str, Gtk.CheckButton] = {}
        for key, label in EVENT_TOGGLES:
            check = Gtk.CheckButton(label=label)
            check.connect("toggled", self.on_toggled, key)
            box.pack_start(check, False, False, 0)
            self.check_buttons[key] = check

        box.pack_start(Gtk.Separator(orientation=Gtk.Orientation.HORIZONTAL), False, False, 6)

        self.spin_buttons: dict[str, Gtk.SpinButton] = {}
        for key, label, default, lower, upper in CLIP_SETTINGS:
            row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
            row.pack_start(Gtk.Label(label=label, xalign=0), True, True, 0)
            adjustment = Gtk.Adjustment(value=default, lower=lower, upper=upper, step_increment=1, page_increment=5)
            spin = Gtk.SpinButton(adjustment=adjustment, numeric=True)
            spin.set_digits(0)
            spin.connect("value-changed", self.on_spin_changed, key)
            row.pack_start(spin, False, False, 0)
            box.pack_start(row, False, False, 0)
            self.spin_buttons[key] = spin

        close_button = Gtk.Button(label="Close")
        close_button.connect("clicked", lambda *_: self.hide())
        box.pack_start(close_button, False, False, 6)

        self._suppress = False

    def refresh(self, events: dict, clip_cfg: dict) -> None:
        self._suppress = True
        for key, check in self.check_buttons.items():
            check.set_active(bool(events.get(key, False)))
        for key, _label, default, _lower, _upper in CLIP_SETTINGS:
            self.spin_buttons[key].set_value(clip_cfg.get(key, default))
        self._suppress = False

    def on_toggled(self, check: Gtk.CheckButton, key: str) -> None:
        if self._suppress:
            return
        self.on_event_change(key, check.get_active())

    def on_spin_changed(self, spin: Gtk.SpinButton, key: str) -> None:
        if self._suppress:
            return
        self.on_clip_change(key, spin.get_value_as_int())


class HighlightsTray:
    def __init__(self) -> None:
        self.indicator = AppIndicator3.Indicator.new(
            "nvidia-highlights",
            ICON_STOPPED,
            AppIndicator3.IndicatorCategory.APPLICATION_STATUS,
        )
        self.indicator.set_icon_theme_path(str(ICONS_DIR))
        self.indicator.set_status(AppIndicator3.IndicatorStatus.ACTIVE)

        self.settings_window = EventSettingsWindow(self.on_event_changed, self.on_clip_changed)

        self._suppress_toggle_signals = False
        self.menu = Gtk.Menu()

        self.status_item = Gtk.MenuItem(label="")
        self.status_item.set_sensitive(False)
        self.menu.append(self.status_item)
        self.menu.append(Gtk.SeparatorMenuItem())

        self.capture_item = Gtk.CheckMenuItem(label="Capture enabled")
        self.capture_item.connect("toggled", self.on_capture_toggled)
        self.menu.append(self.capture_item)

        self.settings_item = Gtk.MenuItem(label="Event settings...")
        self.settings_item.connect("activate", self.on_open_settings)
        self.menu.append(self.settings_item)

        self.menu.append(Gtk.SeparatorMenuItem())

        clips_item = Gtk.MenuItem(label="Open clips folder")
        clips_item.connect("activate", self.on_open_clips)
        self.menu.append(clips_item)

        change_clips_item = Gtk.MenuItem(label="Change clips folder...")
        change_clips_item.connect("activate", self.on_change_clips_folder)
        self.menu.append(change_clips_item)

        self.menu.append(Gtk.SeparatorMenuItem())

        self.start_item = Gtk.MenuItem(label="Start watcher")
        self.start_item.connect("activate", lambda *_: self.on_service_action("start"))
        self.menu.append(self.start_item)

        self.stop_item = Gtk.MenuItem(label="Stop watcher")
        self.stop_item.connect("activate", lambda *_: self.on_service_action("stop"))
        self.menu.append(self.stop_item)

        restart_item = Gtk.MenuItem(label="Restart watcher")
        restart_item.connect("activate", lambda *_: self.on_service_action("restart"))
        self.menu.append(restart_item)

        self.menu.append(Gtk.SeparatorMenuItem())

        quit_item = Gtk.MenuItem(label="Quit tray icon")
        quit_item.connect("activate", lambda *_: Gtk.main_quit())
        self.menu.append(quit_item)

        self.menu.show_all()
        self.indicator.set_menu(self.menu)

        self.refresh()
        GLib.timeout_add(REFRESH_INTERVAL_MS, self.refresh)

    def refresh(self) -> bool:
        config = load_config()
        active = watcher_is_active()
        capture_enabled = config.get("capture", {}).get("enabled", True)
        events = config.get("capture", {}).get("events", {})
        clip_cfg = config.get("clip", {})

        self._suppress_toggle_signals = True
        self.capture_item.set_active(capture_enabled)
        self._suppress_toggle_signals = False
        self.settings_window.refresh(events, clip_cfg)

        self.capture_item.set_sensitive(active)
        self.settings_item.set_sensitive(active and capture_enabled)
        self.start_item.set_sensitive(not active)
        self.stop_item.set_sensitive(active)

        if not active:
            icon, status = ICON_STOPPED, "Watcher: stopped"
        elif not capture_enabled:
            icon, status = ICON_PAUSED, "Watcher: running, capture off"
        else:
            icon, status = ICON_CAPTURING, "Watcher: running, capturing"
        self.indicator.set_icon_full(icon, status)
        self.status_item.set_label(status)

        return True  # keep the GLib timeout running

    def on_capture_toggled(self, item: Gtk.CheckMenuItem) -> None:
        if self._suppress_toggle_signals:
            return
        config = load_config()
        config.setdefault("capture", {})["enabled"] = item.get_active()
        save_config(config)
        self.refresh()

    def on_open_settings(self, *_args) -> None:
        self.settings_window.show_all()
        self.settings_window.present()
        GLib.idle_add(self._position_settings_window_above_pointer)

    def _position_settings_window_above_pointer(self) -> bool:
        """AppIndicator/StatusNotifierItem gives no way to ask the panel where
        the tray icon actually is on screen, so this uses the pointer position
        at the moment the menu item was clicked as a stand-in -- it's right
        next to the icon's popup menu, which is a good enough proxy. Placed
        above (not centered on) the pointer since this machine's panels sit
        at the bottom of the screen.
        """
        seat = Gdk.Display.get_default().get_default_seat()
        _screen, px, py = seat.get_pointer().get_position()
        width, height = self.settings_window.get_size()

        monitor = Gdk.Display.get_default().get_monitor_at_point(px, py)
        geo = monitor.get_geometry()

        x = min(max(px - width // 2, geo.x), geo.x + geo.width - width)
        y = max(py - height - 12, geo.y)
        self.settings_window.move(x, y)
        return False

    def on_event_changed(self, key: str, value: bool) -> None:
        config = load_config()
        events = config.setdefault("capture", {}).setdefault("events", {})
        events[key] = value
        save_config(config)
        self.refresh()

    def on_clip_changed(self, key: str, value: int) -> None:
        config = load_config()
        config.setdefault("clip", {})[key] = value
        save_config(config)
        self.refresh()

    def on_open_clips(self, *_args) -> None:
        open_clips_folder(load_config())

    def on_change_clips_folder(self, *_args) -> None:
        config = load_config()
        current_dir = Path(config.get("clip", {}).get("output_dir", "clips")).expanduser()

        dialog = Gtk.FileChooserDialog(
            title="Choose clips folder",
            action=Gtk.FileChooserAction.SELECT_FOLDER,
        )
        dialog.add_buttons("_Cancel", Gtk.ResponseType.CANCEL, "_Select", Gtk.ResponseType.OK)
        dialog.set_current_folder(str(current_dir if current_dir.exists() else Path.home()))

        if dialog.run() == Gtk.ResponseType.OK:
            new_dir = dialog.get_filename()
            config.setdefault("clip", {})["output_dir"] = new_dir
            save_config(config)
        dialog.destroy()

    def on_service_action(self, action: str) -> None:
        systemctl(action)
        GLib.timeout_add(500, lambda: (self.refresh(), False)[1])


def main() -> int:
    HighlightsTray()
    Gtk.main()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
