#!/usr/bin/env python3
# Copyright (C) 2026 Enrico Miot (EndrX)
# Licensed under GNU GPL v3 or later — see the LICENSE file or <https://www.gnu.org/licenses/>
# SPDX-License-Identifier: GPL-3.0-or-later
"""sk_images: the photo gallery of Skorpion OS.

    python3 main.py [PICTURE]     the gallery (or that picture)
    python3 main.py --index       the indexer, in the background (what the user service runs)
    python3 main.py --index-once  the indexer until every picture is described, then it ends
    python3 main.py --words LANG  gets the dictionary that turns searches into English (the indexer does it)"""

import sys
from pathlib import Path
from urllib.parse import unquote, urlparse

from sk_images import APP_ID, APP_NAME, skai_settings


def main() -> int:
    skai_settings.register_app(APP_NAME, "SKAI for Images",
                               "Photo gallery: describes the pictures and finds them by content", ("vision", "embedding"))
    if "--index" in sys.argv or "--index-once" in sys.argv:
        from sk_images import indexer
        return indexer.main(once="--index-once" in sys.argv)

    if sys.argv[1:2] == ["--words"] and len(sys.argv) == 3:
        from sk_images import words
        try:
            print(words.install(sys.argv[2]), "words")
        except (OSError, KeyError, SyntaxError, EOFError) as e:     # no network, no such language, broken file
            print(f"no dictionary: {e!r}", file=sys.stderr)
            return 1
        return 0

    from PySide6.QtGui import QIcon
    from PySide6.QtWidgets import QApplication
    from sk_images import config, i18n
    from sk_images.gallery import Gallery, start_indexer
    app = QApplication(sys.argv[:1])
    app.setApplicationName(APP_NAME)
    app.setDesktopFileName(APP_ID)      # Wayland app_id; X11 takes the class from argv[0]
    app.setWindowIcon(QIcon.fromTheme("multimedia-photo-viewer", QIcon.fromTheme("image-x-generic")))
    i18n.use(config.load()["language"])
    window = Gallery()
    if len(sys.argv) > 1:
        arg = sys.argv[1]
        window.open_file(unquote(urlparse(arg).path) if arg.startswith("file://") else arg)
    window.show()
    start_indexer(Path(__file__).resolve())
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
