# Copyright (C) 2026 Enrico Miot (EndrX)
# Licensed under GNU GPL v3 or later — see the LICENSE file or <https://www.gnu.org/licenses/>
# SPDX-License-Identifier: GPL-3.0-or-later
"""python3 -m unittest discover tests      (no model and no network needed; ExifTool is optional)"""

import os
import shutil
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from PySide6.QtGui import QColor, QImage, QPainter  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from sk_images import config, grouping, indexer, library, metadata, pictures, sight  # noqa: E402

APP = QApplication.instance() or QApplication([])


def picture(path, colour="red", side=400, step=40):
    image = QImage(side, side, QImage.Format.Format_RGB32)
    image.fill(QColor(colour))
    p = QPainter(image)
    for i in range(0, side, step):
        p.fillRect(i, (i * 7) % side, step // 2, step, QColor("white"))
    p.end()
    path.parent.mkdir(parents=True, exist_ok=True)
    assert image.save(str(path))
    old = time.time() - 100
    os.utime(path, (old, old))
    return str(path)


class FakeEye:
    """What it sees is the colour of the first pixel."""
    calls = 0

    def look(self, image):
        import numpy as np
        FakeEye.calls += 1
        c = image.pixelColor(image.width() // 2, 1)
        v = np.zeros(sight.WIDTH, np.float32)
        v[:3] = c.redF(), c.greenF(), c.blueF()
        return v / (np.linalg.norm(v) or 1)


class Texts(unittest.TestCase):
    def test_name_group(self):
        for name, group in (("IMG_2031.jpg", "IMG"), ("IMG_20260704_101112.jpg", "IMG"), ("Sea 01.png", "Sea"),
                            ("Sea (2).png", "Sea"), ("2026-07-04.jpg", "0-9"), ("gatto.jpg", "gatto")):
            self.assertEqual(library.name_group(name), group, name)


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.root = self.tmp / "disk"
        self.root.mkdir()
        FakeEye.calls = 0
        for target, value in (("DATA", self.tmp / "data"), ("CACHE", self.tmp / "cache"), ("CONFIG", self.tmp / "conf"),
                              ("THUMBS", self.tmp / "cache/thumbs"), ("SETTINGS_FILE", self.tmp / "conf/settings.json")):
            self.patch(config, target, value)
        self.patch(pictures, "THUMBS", self.tmp / "cache/thumbs")
        self.lib = library.Library(self.tmp / "data/library.db")
        self.addCleanup(self.lib.close)
        for name, value in (("Eye", FakeEye), ("engine", lambda: True), ("installed", lambda: True)):
            self.patch(sight, name, value)
        config.change(content=True)
        self.ix = indexer.Indexer(self.lib, str(self.root))

    def patch(self, owner, name, value):
        p = mock.patch.object(owner, name, value)
        p.start()
        self.addCleanup(p.stop)

    def index(self):
        self.ix.scan_all()
        while self.ix.look_at_some():
            pass

    def names(self, rows=None):
        return sorted(r["name"] for r in (self.lib.all() if rows is None else rows))


class Finding(Base):
    def test_why_it_waits(self):
        picture(self.root / "a.jpg")
        self.patch(config, "on_mains", lambda: False)
        self.assertEqual(self.ix.why_not(), "battery")
        config.change(on_battery=True)
        self.patch(config, "memory_for", lambda _n: False)
        self.assertEqual(self.ix.why_not(), "memory")
        self.patch(config, "memory_for", lambda _n: True)
        self.assertEqual(self.ix.why_not(), "")
        self.patch(sight, "installed", lambda: False)
        self.assertEqual(self.ix.why_not(), "no model")
        config.change(content=False)
        self.assertEqual(self.ix.why_not(), "not wanted")

    def test_what_is_looked_at(self):
        picture(self.root / "a/sea.jpg")
        picture(self.root / "b c/è.png")
        picture(self.root / ".cache/no.jpg")
        picture(self.root / "project/no.jpg")
        (self.root / "project/.git").mkdir()
        picture(self.root / "node_modules/no.jpg")
        picture(self.root / "icon.png", side=48, step=8)
        (self.root / "broken.jpg").write_bytes(b"not a picture")
        os.utime(self.root / "broken.jpg", (1, 1))
        (self.root / "link.jpg").symlink_to(self.root / "a/sea.jpg")
        self.ix.scan_all()
        self.assertEqual(self.names(), ["sea.jpg", "è.png"])

    def test_system_folders_are_skipped(self):
        self.patch(indexer, "SYSTEM", {str(self.root / "usr")})
        picture(self.root / "usr/share/no.jpg")
        picture(self.root / "srv/yes.jpg")
        self.ix.scan_all()
        self.assertEqual(self.names(), ["yes.jpg"])

    def test_moved_file_keeps_album_and_numbers(self):
        path = picture(self.root / "a/sea.jpg")
        self.index()
        album = self.lib.create_album("Summer")
        self.lib.add_to_album(album, [self.lib.all()[0]["id"]])
        (self.root / "z").mkdir()
        os.rename(path, self.root / "z/new name.jpg")
        self.index()
        self.assertEqual(self.names(self.lib.album(album)), ["new name.jpg"])
        self.assertEqual(FakeEye.calls, 1)

    def test_deleted_and_changed(self):
        a, b = picture(self.root / "a.jpg"), picture(self.root / "b.jpg", "blue", step=80)
        self.index()
        os.remove(a)
        picture(Path(b), "green", step=20)
        os.utime(b, (5000, 5000))
        self.index()
        self.assertEqual(self.names(), ["b.jpg"])
        self.assertEqual(FakeEye.calls, 3)

    def test_one_changed_folder(self):
        picture(self.root / "a/one.jpg")
        self.ix.scan_all()
        picture(self.root / "a/two.jpg")
        picture(self.root / "a/sub/three.jpg")
        self.ix.scan_folder(str(self.root / "a"))
        self.assertEqual(self.names(), ["one.jpg", "three.jpg", "two.jpg"])

    def test_file_that_crashed_the_indexer(self):
        path = picture(self.root / "bad.jpg")
        self.ix.scan_all()
        self.lib.set_meta("reading", path)
        self.ix = indexer.Indexer(self.lib, str(self.root))
        self.ix.scan_all()
        self.assertEqual(self.names(), [])


class Searching(Base):
    def test_search(self):
        row = self.lib.by_path(picture(self.root / "IMG_1.jpg")) or (self.index(), self.lib.all()[0])[1]
        self.lib.update(row["id"], labels=["cane", "Fido"], user_text="Una giornata in spiaggia")
        for text in ("cane", "cani", "CAN", "giornata spiag", "img", "fido cane"):
            self.assertEqual(len(self.lib.search(text)), 1, text)
        for text in ("gatto", "cane gatto", "", '"', "* OR"):
            self.assertEqual(len(self.lib.search(text)), 0, text)

    def test_by_name_across_folders(self):
        for p in ("a/Sea 1.jpg", "b/Sea 2.jpg", "b/moon.jpg"):
            picture(self.root / p)
        self.ix.scan_all()
        self.assertEqual([(t, len(r)) for t, r in grouping.by_name(self.lib.all())], [("M…", 1), ("Sea", 2)])

    def test_album_order(self):
        for n in "abcd":
            picture(self.root / f"{n}.jpg")
        self.ix.scan_all()
        ids = {r["name"][0]: r["id"] for r in self.lib.all()}
        album = self.lib.create_album("X")
        self.assertIsNone(self.lib.create_album(" X "))
        self.lib.add_to_album(album, [ids[c] for c in "abcd"])
        order = lambda: "".join(r["name"][0] for r in self.lib.album(album))  # noqa: E731
        self.lib.arrange_album(album, [ids["d"]], ids["b"])
        self.assertEqual(order(), "adbc")
        self.lib.arrange_album(album, [ids["a"], ids["d"]], None)
        self.assertEqual(order(), "bcad")
        self.lib.arrange_album(album, [ids["c"], ids["a"]], ids["c"])
        self.assertEqual(order(), "bcad")


@unittest.skipUnless(metadata.available(), "ExifTool is not installed")
class InTheFile(Base):
    def test_words_of_a_person(self):
        path = picture(self.root / "x.jpg")
        metadata._run(["-overwrite_original", "-XMP-dc:Description=Il mio cane Fido", path], 60)
        os.utime(path, (1000, 1000))
        self.index()
        self.assertEqual(self.lib.all()[0]["user_text"], "Il mio cane Fido")
        self.assertEqual(len(self.lib.search("fido")), 1)

    def test_words_of_an_older_version_are_not_taken(self):
        path = picture(self.root / "x.jpg")
        metadata._run(["-overwrite_original", "-XMP-dc:Description=Beach: black dog",
                       f"-XMP-photoshop:CaptionWriter={metadata.WRITER}", path], 60)
        os.utime(path, (1000, 1000))
        self.index()
        self.assertEqual(self.lib.all()[0]["user_text"], "")

    def test_a_tag_in_the_file_does_not_ask_for_another_look(self):
        path = picture(self.root / "x.jpg")
        self.index()
        self.assertTrue(metadata.write_person(path, add=["mare"]))
        self.index()
        self.assertEqual((FakeEye.calls, len(self.lib.search("mare"))), (1, 1))

    def test_nothing_of_the_search_is_in_the_file(self):
        path = picture(self.root / "x.jpg")
        before = Path(path).read_bytes()
        self.index()
        self.assertEqual(Path(path).read_bytes(), before)


if __name__ == "__main__":
    unittest.main()
