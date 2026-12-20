#!/usr/bin/env bash
# One-line bootstrap: clones (or updates) FortniteGameHighlights into a
# target directory and runs its setup.sh. setup.sh itself isn't
# self-contained -- it expects the rest of the repo alongside it -- so this
# exists purely to make `curl ... | bash` possible for people who don't want
# to clone by hand first.
#
# Usage:
#   bash <(curl -fsSL https://raw.githubusercontent.com/TheMasterPrawn/FortniteGameHighlights/main/install.sh) [install-dir]
#
# Prefer reviewing this script (and setup.sh) before running them blind --
# see the README for the plain `git clone` + read-it-yourself alternative.
set -euo pipefail

REPO_URL="https://github.com/TheMasterPrawn/FortniteGameHighlights.git"
INSTALL_DIR="${1:-$HOME/FortniteGameHighlights}"

command -v git >/dev/null 2>&1 || { echo "Error: git not found on PATH" >&2; exit 1; }

if [ -d "$INSTALL_DIR/.git" ]; then
    echo "Found existing checkout at $INSTALL_DIR, updating..."
    git -C "$INSTALL_DIR" pull --ff-only
elif [ -e "$INSTALL_DIR" ]; then
    echo "Error: $INSTALL_DIR already exists and isn't a git checkout -- remove it or pick another directory:" >&2
    echo "  bash <(curl -fsSL ...) /some/other/dir" >&2
    exit 1
else
    echo "Cloning into $INSTALL_DIR..."
    git clone "$REPO_URL" "$INSTALL_DIR"
fi

cd "$INSTALL_DIR"
exec ./setup.sh
