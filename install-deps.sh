#!/bin/sh
# Copyright (C) 2026 Enrico Miot (EndrX)
# Licensed under GNU GPL v3 or later — see the LICENSE file or <https://www.gnu.org/licenses/>
# SPDX-License-Identifier: GPL-3.0-or-later
#
# System packages for sk_images: PySide6 (window), ExifTool (tags and stars inside the files), the Qt
# plugins for WebP, TIFF, HEIC and AVIF. apt or pacman. The model of the search by content and what it needs
# come from SKAI Manager.
set -e
if command -v apt-get >/dev/null 2>&1; then
    sudo apt-get install -y python3-pyside6.qtwidgets libimage-exiftool-perl qt6-image-formats-plugins kimageformat6-plugins
elif command -v pacman >/dev/null 2>&1; then
    sudo pacman -S --needed --noconfirm pyside6 perl-image-exiftool qt6-imageformats kimageformats
else
    echo "Neither apt nor pacman found: install PySide6, ExifTool and the Qt 6 image format plugins."
    exit 1
fi
