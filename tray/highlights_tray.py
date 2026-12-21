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
import os
import subprocess
import sys
from pathlib import Path

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("AyatanaAppIndicator3", "0.1")
gi.require_version("GdkPixbuf", "2.0")
from gi.repository import AyatanaAppIndicator3 as AppIndicator3  # noqa: E402
from gi.repository import Gdk, GdkPixbuf, Gio, GLib, Gtk  # noqa: E402

PROJECT_ROOT = Path(__file__).resolve().parent.parent
CONFIG_PATH = PROJECT_ROOT / "config.json"
ICONS_DIR = Path(__file__).resolve().parent / "icons"
LOCALE_DIR = Path(__file__).resolve().parent / "locale"
LANGUAGES_PATH = LOCALE_DIR / "languages.json"
VERSION_PATH = PROJECT_ROOT / "VERSION"
PROJECT_URL = "https://github.com/TheMasterPrawn/FortniteGameHighlights"
SERVICE_NAME = "nvidia-highlights-watcher.service"
REFRESH_INTERVAL_MS = 3000
TRAY_HOST_POLL_MS = 250
TRAY_HOST_TIMEOUT_MS = 30000

VERSION = VERSION_PATH.read_text().strip() if VERSION_PATH.exists() else "unknown"

# en_GB is the source language the code's own strings are written in, so it
# has no translation file under locale/ -- lookups just fall back to the
# original (English) text, which is already correct for it.
DEFAULT_LANGUAGE = "en_GB"


def _load_available_languages() -> list[tuple[str, str]]:
    """The list of languages offered in the tray's Language menu --
    (code, display name) pairs -- lives in locale/languages.json so adding
    one doesn't need editing this file.
    """
    if not LANGUAGES_PATH.exists():
        return [(DEFAULT_LANGUAGE, "English (UK)")]
    try:
        return list(json.loads(LANGUAGES_PATH.read_text()).items())
    except (json.JSONDecodeError, OSError):
        return [(DEFAULT_LANGUAGE, "English (UK)")]


def _read_language_setting() -> str:
    if not CONFIG_PATH.exists():
        return DEFAULT_LANGUAGE
    try:
        return json.loads(CONFIG_PATH.read_text()).get("language", DEFAULT_LANGUAGE)
    except (json.JSONDecodeError, OSError):
        return DEFAULT_LANGUAGE


def _load_translations(language: str) -> dict:
    """Each language is just a flat JSON file mapping the English source
    string to its translation.
    """
    path = LOCALE_DIR / f"{language}.json"
    if not path.exists():
        return {}
    try:
        return json.loads(path.read_text())
    except (json.JSONDecodeError, OSError):
        return {}


AVAILABLE_LANGUAGES = _load_available_languages()
CURRENT_LANGUAGE = _read_language_setting()
_TRANSLATIONS = _load_translations(CURRENT_LANGUAGE)


def _(s: str) -> str:
    return _TRANSLATIONS.get(s, s)

EVENT_TOGGLES = [
    ("elimination", _("Elimination")),
    ("double_elimination", _("Double Elimination")),
    ("triple_elimination", _("Triple Elimination")),
    ("multi_elimination", _("Multi Elimination")),
    ("down", _("Down")),
    ("eliminated", _("Eliminated")),
    ("win", _("Win")),
]

# (config key, label, default, min, max, tooltip)
CLIP_SETTINGS = [
    ("pre_seconds", _("Pre-roll (seconds)"), 10, 0, 120,
     _("How many seconds of video to keep before the event.")),
    ("post_seconds", _("Post-roll (seconds)"), 7, 0, 120,
     _("How many seconds of video to keep after the event.")),
    ("merge_gap_seconds", _("Merge gap (seconds)"), 2, 0, 60,
     _("Two of your kills within this many seconds of each other count as one "
       "streak (Double/Triple/Multi Elimination) instead of separate single "
       "eliminations.\n\n"
       "Also controls whether two nearby events share one clip instead of "
       "two: because of the pre/post-roll padding above, two events can "
       "actually be up to pre-roll + post-roll + this value apart in-game "
       "and still end up merged into a single (correspondingly longer) clip.")),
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
        super().__init__(title=_("Fortnite Highlights -- Capture Settings"))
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
        for key, label, default, lower, upper, tooltip in CLIP_SETTINGS:
            row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
            label_widget = Gtk.Label(label=label, xalign=0)
            label_widget.set_tooltip_text(tooltip)
            row.pack_start(label_widget, True, True, 0)
            adjustment = Gtk.Adjustment(value=default, lower=lower, upper=upper, step_increment=1, page_increment=5)
            spin = Gtk.SpinButton(adjustment=adjustment, numeric=True)
            spin.set_digits(0)
            spin.set_tooltip_text(tooltip)
            spin.connect("value-changed", self.on_spin_changed, key)
            row.pack_start(spin, False, False, 0)
            box.pack_start(row, False, False, 0)
            self.spin_buttons[key] = spin

        close_button = Gtk.Button(label=_("Close"))
        close_button.connect("clicked", lambda *_: self.hide())
        box.pack_start(close_button, False, False, 6)

        self._suppress = False

    def refresh(self, events: dict, clip_cfg: dict) -> None:
        self._suppress = True
        for key, check in self.check_buttons.items():
            check.set_active(bool(events.get(key, False)))
        for key, _label, default, _lower, _upper, _tooltip in CLIP_SETTINGS:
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

        self.capture_item = Gtk.CheckMenuItem(label=_("Capture enabled"))
        self.capture_item.connect("toggled", self.on_capture_toggled)
        self.menu.append(self.capture_item)

        self.settings_item = Gtk.MenuItem(label=_("Event settings..."))
        self.settings_item.connect("activate", self.on_open_settings)
        self.menu.append(self.settings_item)

        self.menu.append(Gtk.SeparatorMenuItem())

        clips_item = Gtk.MenuItem(label=_("Open clips folder"))
        clips_item.connect("activate", self.on_open_clips)
        self.menu.append(clips_item)

        change_clips_item = Gtk.MenuItem(label=_("Change clips folder..."))
        change_clips_item.connect("activate", self.on_change_clips_folder)
        self.menu.append(change_clips_item)

        self.menu.append(Gtk.SeparatorMenuItem())

        language_item = Gtk.MenuItem(label=_("Language"))
        language_item.set_submenu(self._build_language_submenu())
        self.menu.append(language_item)

        self.menu.append(Gtk.SeparatorMenuItem())

        self.start_item = Gtk.MenuItem(label=_("Start watcher"))
        self.start_item.connect("activate", lambda *_: self.on_service_action("start"))
        self.menu.append(self.start_item)

        self.stop_item = Gtk.MenuItem(label=_("Stop watcher"))
        self.stop_item.connect("activate", lambda *_: self.on_service_action("stop"))
        self.menu.append(self.stop_item)

        restart_item = Gtk.MenuItem(label=_("Restart watcher"))
        restart_item.connect("activate", lambda *_: self.on_service_action("restart"))
        self.menu.append(restart_item)

        self.menu.append(Gtk.SeparatorMenuItem())

        about_item = Gtk.MenuItem(label=_("About..."))
        about_item.connect("activate", self.on_about)
        self.menu.append(about_item)

        quit_item = Gtk.MenuItem(label=_("Quit tray icon"))
        quit_item.connect("activate", lambda *_: Gtk.main_quit())
        self.menu.append(quit_item)

        self.menu.show_all()
        self.indicator.set_menu(self.menu)

        self.refresh()
        GLib.timeout_add(REFRESH_INTERVAL_MS, self.refresh)

    def _build_language_submenu(self) -> Gtk.Menu:
        submenu = Gtk.Menu()
        group = None
        for code, display_name in AVAILABLE_LANGUAGES:
            item = Gtk.RadioMenuItem.new_with_label(group, display_name)
            if group is None:
                group = item.get_group()
            if code == CURRENT_LANGUAGE:
                item.set_active(True)
            item.connect("toggled", self.on_language_toggled, code)
            submenu.append(item)
        submenu.show_all()
        return submenu

    def on_language_toggled(self, item: Gtk.RadioMenuItem, code: str) -> None:
        if not item.get_active() or code == CURRENT_LANGUAGE:
            return
        config = load_config()
        config["language"] = code
        save_config(config)
        # Translated strings are only looked up once, at module import time,
        # so switching languages needs a fresh process rather than re-walking
        # every widget to re-set its label.
        os.execv(sys.executable, [sys.executable] + sys.argv)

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
            icon, status = ICON_STOPPED, _("Watcher: stopped")
        elif not capture_enabled:
            icon, status = ICON_PAUSED, _("Watcher: running, capture off")
        else:
            icon, status = ICON_CAPTURING, _("Watcher: running, capturing")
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
            title=_("Choose clips folder"),
            action=Gtk.FileChooserAction.SELECT_FOLDER,
        )
        dialog.add_buttons(_("_Cancel"), Gtk.ResponseType.CANCEL, _("_Select"), Gtk.ResponseType.OK)
        dialog.set_current_folder(str(current_dir if current_dir.exists() else Path.home()))

        if dialog.run() == Gtk.ResponseType.OK:
            new_dir = dialog.get_filename()
            config.setdefault("clip", {})["output_dir"] = new_dir
            save_config(config)
        dialog.destroy()

    def on_service_action(self, action: str) -> None:
        systemctl(action)
        GLib.timeout_add(500, lambda: (self.refresh(), False)[1])

    def on_about(self, *_args) -> None:
        dialog = Gtk.AboutDialog()
        dialog.set_program_name(_("Fortnite Highlights"))
        dialog.set_version(VERSION)
        dialog.set_comments(_("Automatic, event-triggered Fortnite highlight clips for Linux."))
        dialog.set_website(PROJECT_URL)
        dialog.set_website_label(_("View on GitHub"))
        logo_path = ICONS_DIR / f"{ICON_CAPTURING}.svg"
        if logo_path.exists():
            dialog.set_logo(GdkPixbuf.Pixbuf.new_from_file_at_scale(str(logo_path), 96, 96, True))
        dialog.run()
        dialog.destroy()


def tray_host_ready() -> bool:
    """Whether the desktop's tray service is up and has a panel attached."""
    try:
        bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
        reply = bus.call_sync(
            "org.kde.StatusNotifierWatcher", "/StatusNotifierWatcher",
            "org.freedesktop.DBus.Properties", "Get",
            GLib.Variant("(ss)", ("org.kde.StatusNotifierWatcher", "IsStatusNotifierHostRegistered")),
            GLib.VariantType("(v)"), Gio.DBusCallFlags.NO_AUTO_START, 1000, None,
        )
    except GLib.Error:
        return False
    return bool(reply.unpack()[0])


def start_tray_when_ready() -> None:
    """At login this can start before the panel's tray service is ready. The
    AppIndicator library then adds a legacy fallback icon, which can stay
    alongside the real one -- two tray icons from one process. So hold off
    creating the indicator until the service is ready, giving up after a
    timeout so desktops with only a legacy tray still get the fallback.
    """
    deadline = GLib.get_monotonic_time() + TRAY_HOST_TIMEOUT_MS * 1000

    def attempt() -> bool:
        if not tray_host_ready() and GLib.get_monotonic_time() < deadline:
            return True  # keep polling
        HighlightsTray()
        return False

    if attempt():
        GLib.timeout_add(TRAY_HOST_POLL_MS, attempt)


def main() -> int:
    start_tray_when_ready()
    Gtk.main()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
