#!/bin/sh
# Copyright (C) 2026 Enrico Miot (EndrX)
# Licensed under GNU GPL v3 or later — see the LICENSE file or <https://www.gnu.org/licenses/>
# SPDX-License-Identifier: GPL-3.0-or-later
# Build dist/sk-images_<version>_all.deb (Skorpion OS / Debian 13).
set -eu
umask 022
cd "$(dirname "$0")/.."
PKG=sk-images
VERSION=$(sed -n 's/^VERSION = "\(.*\)"/\1/p' sk_images/__init__.py)
STAGE="$PWD/build/deb/${PKG}_${VERSION}_all"
rm -rf "$STAGE"
APP="$STAGE/usr/share/sk-images"
mkdir -p "$APP/sk_images" "$STAGE/usr/bin" "$STAGE/usr/share/applications" "$STAGE/usr/lib/systemd/user" \
         "$STAGE/usr/share/skorpion-suite/apps.d"
install -m 644 main.py "$APP/"
install -m 644 sk_images/*.py "$APP/sk_images/"
install -m 644 integration/sk_images.json "$STAGE/usr/share/skorpion-suite/apps.d/"
sed 's|python3 "@MAIN@"|sk-images|' integration/skorpion-sk-images.desktop.in > "$STAGE/usr/share/applications/skorpion-sk-images.desktop"
sed 's|@MAIN@|/usr/share/sk-images/main.py|' integration/skorpion-sk-images.service.in > "$STAGE/usr/lib/systemd/user/skorpion-sk-images.service"
cat > "$STAGE/usr/bin/sk-images" <<'SH'
#!/bin/sh
exec /usr/bin/python3 /usr/share/sk-images/main.py "$@"
SH
chmod 755 "$STAGE/usr/bin/sk-images"

install -D -m 644 README.md "$STAGE/usr/share/doc/$PKG/README.md"
cat > "$STAGE/usr/share/doc/$PKG/copyright" <<TXT
Format: https://www.debian.org/doc/packaging-manuals/copyright-format/1.0/
Upstream-Name: sk_images
Upstream-Contact: Enrico Miot (EndrX)

Files: *
Copyright: 2026 Enrico Miot
License: GPL-3.0-or-later
 On Debian systems the full text is in /usr/share/common-licenses/GPL-3.
TXT
mkdir -p "$STAGE/DEBIAN"
cat > "$STAGE/DEBIAN/control" <<CTL
Package: $PKG
Version: $VERSION
Section: graphics
Priority: optional
Architecture: all
Installed-Size: $(du -sk "$STAGE/usr" | cut -f1)
Depends: python3, python3-pyside6.qtcore, python3-pyside6.qtgui, python3-pyside6.qtwidgets, libimage-exiftool-perl
Recommends: qt6-image-formats-plugins, kimageformat6-plugins, skai-manager
Maintainer: Enrico Miot (EndrX) <maintainer@localhost>
Homepage: https://github.com/Endrx2008/sk_images
Description: photo gallery that finds the pictures by what they show
 The photo gallery of Skorpion OS: groups, albums, tags and stars kept in the
 files, and a search by content that works only on this computer, with the
 vision model that SKAI Manager installs.
CTL
# byte-compile at install time (faster start), clean up before the files go
cat > "$STAGE/DEBIAN/postinst" <<'SH'
#!/bin/sh
set -e
if [ "$1" = configure ]; then
    python3 -m compileall -q /usr/share/sk-images >/dev/null 2>&1 || true
    # the indexer starts at the next login of every user
    systemctl --global enable skorpion-sk-images.service >/dev/null 2>&1 || true
fi
SH
cat > "$STAGE/DEBIAN/prerm" <<'SH'
#!/bin/sh
set -e
find /usr/share/sk-images -name __pycache__ -type d -prune -exec rm -rf {} + 2>/dev/null || true
if [ "$1" = remove ]; then
    systemctl --global disable skorpion-sk-images.service >/dev/null 2>&1 || true
fi
SH
chmod 755 "$STAGE/DEBIAN/postinst" "$STAGE/DEBIAN/prerm"
find "$STAGE" -type d -exec chmod 755 {} +
mkdir -p dist
fakeroot dpkg-deb --build -Zxz "$STAGE" "dist/${PKG}_${VERSION}_all.deb" >/dev/null
echo "built dist/${PKG}_${VERSION}_all.deb"
