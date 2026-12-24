#!/bin/sh
# Copyright (C) 2026 Enrico Miot (EndrX)
# Licensed under GNU GPL v3 or later — see the LICENSE file or <https://www.gnu.org/licenses/>
# SPDX-License-Identifier: GPL-3.0-or-later
#
# Puts the gallery into the applications menu and starts the indexer (a user service) at every login.
#   sh install.sh                  for you only (~/.local/share, ~/.config/systemd/user)
#   sudo sh install.sh --system    for every user (/usr/share; keep this folder root-owned, e.g. /usr/lib/sk_images)
#   sh install.sh --remove         (add --system to remove the system-wide copy); photos, descriptions, albums stay
set -e
HERE=$(cd "$(dirname "$0")" && pwd)
DATA="${XDG_DATA_HOME:-$HOME/.local/share}"
UNITS="${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user"
SCOPE=--user
REMOVE=0
for a in "$@"; do
    case "$a" in
        --system) DATA=/usr/share; UNITS=/usr/lib/systemd/user; SCOPE=--global ;;
        --remove) REMOVE=1 ;;
        *) echo "unknown option: $a"; exit 2 ;;
    esac
done
APPS="$DATA/applications"
SKAI_APPS="$DATA/skorpion-suite/apps.d"   # descriptor that lists sk_images in SKAI Manager
UNIT=skorpion-sk-images.service
# what sk_files, the Nemo panel this repository held before, had installed
rm -f "$DATA/nemo-python/extensions/sk_files_nemo.py" "$APPS/sk-files.desktop" "$SKAI_APPS/sk_files.json"
if [ "$REMOVE" = 1 ]; then
    if [ "$SCOPE" = --user ]; then systemctl --user disable --now "$UNIT" 2>/dev/null || true
    else systemctl --global disable "$UNIT" 2>/dev/null || true; fi
    rm -f "$APPS/skorpion-sk-images.desktop" "$SKAI_APPS/sk_images.json" "$UNITS/$UNIT"
    echo "Removed from $DATA. Your photos, their descriptions and the albums are still there."
    exit 0
fi
mkdir -p "$APPS" "$SKAI_APPS" "$UNITS"
cp "$HERE/integration/sk_images.json" "$SKAI_APPS/sk_images.json"
sed "s|@MAIN@|$HERE/main.py|g" "$HERE/integration/skorpion-sk-images.desktop.in" > "$APPS/skorpion-sk-images.desktop"
sed "s|@MAIN@|$HERE/main.py|g" "$HERE/integration/skorpion-sk-images.service.in" > "$UNITS/$UNIT"
command -v update-desktop-database >/dev/null 2>&1 && update-desktop-database "$APPS" 2>/dev/null || true
if [ "$SCOPE" = --user ]; then
    systemctl --user daemon-reload && systemctl --user enable --now "$UNIT" \
        || echo "The user service did not start: the gallery starts the indexer when you open it."
else
    systemctl --global enable "$UNIT"
    echo "The indexer starts at the next login of every user."
fi
echo "Installed: $APPS/skorpion-sk-images.desktop"
echo "           $SKAI_APPS/sk_images.json"
echo "           $UNITS/$UNIT"
echo "The descriptions need the vision model: SKAI Manager (Alt + F9), MODELS tab."
