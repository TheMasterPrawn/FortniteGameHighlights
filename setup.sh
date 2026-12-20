#!/usr/bin/env bash
# Sets up this checkout for a new user: checks prerequisites, builds
# replay-parser, creates config.json if missing, and installs the watcher
# systemd service + autostart entries (watcher + tray) pointed at this
# checkout's actual path, since the committed templates don't hardcode a
# specific user's home directory.
set -euo pipefail

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PYTHON3="$(command -v python3 || true)"

ok()   { echo "  [ok] $1"; }
warn() { echo "  [!!] $1"; }
die()  { echo "Error: $1" >&2; exit 1; }

echo "Checking prerequisites..."

[ -n "$PYTHON3" ] || die "python3 not found on PATH"
ok "python3: $PYTHON3"

has_ffmpeg() { command -v ffmpeg >/dev/null 2>&1 && command -v ffprobe >/dev/null 2>&1; }

if ! has_ffmpeg; then
    warn "ffmpeg/ffprobe not found (needed to cut clips)"
    PKG_INSTALL=""
    if command -v apt-get >/dev/null 2>&1; then PKG_INSTALL="sudo apt-get install -y ffmpeg"
    elif command -v dnf >/dev/null 2>&1; then PKG_INSTALL="sudo dnf install -y ffmpeg"
    elif command -v pacman >/dev/null 2>&1; then PKG_INSTALL="sudo pacman -S --noconfirm ffmpeg"
    elif command -v zypper >/dev/null 2>&1; then PKG_INSTALL="sudo zypper install -y ffmpeg"
    fi

    if [ -n "$PKG_INSTALL" ]; then
        read -rp "Install it now with: $PKG_INSTALL ? [Y/n] " CONFIRM
        if [ -z "$CONFIRM" ] || [ "${CONFIRM,,}" = "y" ]; then
            $PKG_INSTALL
        fi
    else
        warn "No supported package manager detected (apt/dnf/pacman/zypper)."
    fi

    has_ffmpeg || die "ffmpeg/ffprobe still not found. Install it manually (e.g. 'sudo apt install ffmpeg') and re-run setup.sh."
fi
ok "ffmpeg / ffprobe found"

DOTNET="$(command -v dotnet || true)"
if [ -z "$DOTNET" ] && [ -x "$HOME/.dotnet/dotnet" ]; then
    DOTNET="$HOME/.dotnet/dotnet"
fi

if [ -z "$DOTNET" ]; then
    warn ".NET SDK not found (replay-parser needs it to build)."
    command -v curl >/dev/null 2>&1 || die "curl not found -- needed to fetch Microsoft's .NET install script. Install curl, or install the .NET 10 SDK yourself (https://dotnet.microsoft.com/download), then re-run setup.sh."
    read -rp "Install it now via Microsoft's official install script, into ~/.dotnet (no sudo needed)? [Y/n] " CONFIRM
    if [ -z "$CONFIRM" ] || [ "${CONFIRM,,}" = "y" ]; then
        DOTNET_INSTALL_SCRIPT="$(mktemp)"
        curl -fsSL https://dot.net/v1/dotnet-install.sh -o "$DOTNET_INSTALL_SCRIPT"
        bash "$DOTNET_INSTALL_SCRIPT" --channel 10.0
        rm -f "$DOTNET_INSTALL_SCRIPT"
        [ -x "$HOME/.dotnet/dotnet" ] && DOTNET="$HOME/.dotnet/dotnet"
    fi
fi
[ -n "$DOTNET" ] || die ".NET SDK not found. Install the .NET 10 SDK (https://dotnet.microsoft.com/download) -- replay-parser needs it to build."
ok ".NET SDK: $DOTNET ($("$DOTNET" --version))"
if [[ "$DOTNET" == "$HOME/.dotnet/dotnet" ]] && ! command -v dotnet >/dev/null 2>&1; then
    warn "~/.dotnet isn't on your PATH -- add 'export PATH=\"\$HOME/.dotnet:\$PATH\"' to your shell rc if you want to run 'dotnet' directly outside this project."
fi

if flatpak list 2>/dev/null | grep -q com.dec05eba.gpu_screen_recorder; then
    ok "GPU Screen Recorder (flatpak) found"
else
    warn "GPU Screen Recorder flatpak not found -- install it before recording:"
    warn "  flatpak install flathub com.dec05eba.gpu_screen_recorder"
fi

if "$PYTHON3" -c "
import gi
gi.require_version('Gtk', '3.0')
gi.require_version('AyatanaAppIndicator3', '0.1')
from gi.repository import Gtk, AyatanaAppIndicator3
" >/dev/null 2>&1; then
    ok "Tray icon dependencies (PyGObject/Gtk3/AyatanaAppIndicator3) found"
    TRAY_AVAILABLE=1
else
    warn "Tray icon dependencies missing -- the watcher still works, but the"
    warn "tray icon (tray/highlights_tray.py) won't run. On Debian/Ubuntu/Mint:"
    warn "  sudo apt install python3-gi gir1.2-gtk-3.0 gir1.2-ayatanaappindicator3-0.1"
    TRAY_AVAILABLE=0
fi

echo
echo "Building replay-parser..."
( cd "$REPO_DIR/replay-parser" && "$DOTNET" publish -c Release -o bin/publish >/dev/null )
ok "replay-parser built -> replay-parser/bin/publish/"

# Looks for the player's Epic account GUID in Fortnite's own logs, where it
# appears as a launch argument Fortnite records for its own deep-link
# handling: `-named_pipe=<32 hex chars>\Fortnite`. Checks the live log first,
# then backups newest-first, so this works whether or not Fortnite is
# currently running -- it just needs to have been launched at least once.
detect_player_guid() {
    local logdir="$HOME/.local/share/com.epicgames.eglv2/compat/compatdata/Fortnite/pfx/drive_c/users/steamuser/AppData/Local/FortniteGame/Saved/Logs"
    local f guid
    for f in "$logdir/FortniteGame.log" $(ls -t "$logdir"/FortniteGame-backup-*.log 2>/dev/null); do
        [ -f "$f" ] || continue
        guid=$(grep -ohP -- '-named_pipe=\K[0-9a-fA-F]{32}(?=\\Fortnite)' "$f" 2>/dev/null | tail -1)
        if [ -n "$guid" ]; then
            echo "$guid"
            return 0
        fi
    done
    return 1
}

echo
CONFIG_PATH="$REPO_DIR/config.json"
if [ -f "$CONFIG_PATH" ]; then
    echo "config.json already exists, leaving it alone."
else
    echo "Setting up config.json..."
    PLAYER_GUID=""
    DETECTED_GUID="$(detect_player_guid || true)"
    if [ -n "$DETECTED_GUID" ]; then
        read -rp "Detected your Epic account GUID from Fortnite's logs: $DETECTED_GUID -- use this? [Y/n] " CONFIRM
        if [ -z "$CONFIRM" ] || [ "${CONFIRM,,}" = "y" ]; then
            PLAYER_GUID="$DETECTED_GUID"
        fi
    fi
    if [ -z "$PLAYER_GUID" ]; then
        echo "Couldn't auto-detect your GUID (or you said no) -- Fortnite needs to have"
        echo "been launched at least once on this machine for that to work."
        echo "You can find it by hand in FortniteGame.log: look for a line like"
        echo '  LogEOSAuth: EOS_Auth_Login succeeded ... AccountId=<32 hex chars>'
        read -rp "Enter your Epic account GUID: " PLAYER_GUID
        [ -n "$PLAYER_GUID" ] || die "No GUID entered -- re-run setup.sh once you have it, or create config.json by hand."
    fi

    cat > "$CONFIG_PATH" <<EOF
{
  "player_guid": "$(echo "$PLAYER_GUID" | tr '[:upper:]' '[:lower:]')",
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
EOF
    ok "Wrote config.json"
fi

echo
echo "Installing systemd service + autostart entries..."
mkdir -p "$HOME/.config/systemd/user" "$HOME/.config/autostart"

sed -e "s#@REPO_DIR@#$REPO_DIR#g" -e "s#@PYTHON3@#$PYTHON3#g" \
    "$REPO_DIR/systemd/nvidia-highlights-watcher.service" \
    > "$HOME/.config/systemd/user/nvidia-highlights-watcher.service"
cp "$REPO_DIR/autostart/nvidia-highlights-watcher.desktop" "$HOME/.config/autostart/"
ok "Installed watcher service + autostart entry"

if [ "$TRAY_AVAILABLE" = "1" ]; then
    sed -e "s#@REPO_DIR@#$REPO_DIR#g" -e "s#@PYTHON3@#$PYTHON3#g" \
        "$REPO_DIR/autostart/nvidia-highlights-tray.desktop" \
        > "$HOME/.config/autostart/nvidia-highlights-tray.desktop"
    ok "Installed tray autostart entry"
fi

systemctl --user daemon-reload
systemctl --user enable --now nvidia-highlights-watcher.service
ok "watcher service enabled and started"

echo
echo "Setup complete. Before you play:"
echo "  1. In Fortnite's settings, enable Match Replay."
echo "  2. Start GPU Screen Recorder in full continuous-recording mode (not"
echo "     its replay-buffer mode) -- the watcher needs the whole session"
echo "     recorded, not just a rolling buffer."
if [ "$TRAY_AVAILABLE" = "1" ]; then
    echo "  3. Log out/in once to get the tray icon autostarted, or run it now:"
    echo "       python3 $REPO_DIR/tray/highlights_tray.py &"
fi
echo
echo "Check watcher status any time with:"
echo "  systemctl --user status nvidia-highlights-watcher.service"
echo "  journalctl --user -u nvidia-highlights-watcher.service -f"
