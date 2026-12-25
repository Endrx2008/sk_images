# Copyright (C) 2026 Enrico Miot (EndrX)
# Licensed under GNU GPL v3 or later — see the LICENSE file or <https://www.gnu.org/licenses/>
# SPDX-License-Identifier: GPL-3.0-or-later

"""Search by content: the model's files, the numbers of the pictures, the search, the albums."""

import os
import sqlite3
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))

from test_sk_images import Base, FakeEye, picture  # noqa: E402
from test_window import Window, wait  # noqa: E402

from sk_images import config, dialogs, gallery, grouping, indexer, library, sight  # noqa: E402
from sk_images.similar import Similarity  # noqa: E402

NUMPY = sight.engine()


class FakeReader:
    colours = {"rosso": (1, 0, 0), "blu": (0, 0, 1)}

    def read(self, text):
        import numpy as np
        v = np.zeros(sight.WIDTH, np.float32)
        v[:3] = self.colours.get(text.lower(), (0, 0, 0))
        return v


@unittest.skipUnless(NUMPY, "NumPy and ONNX Runtime are not installed")
class Numbers(Base):
    def setUp(self):
        super().setUp()
        self.patch(sight, "reader", FakeReader)

    def ids(self):
        return {r["name"]: r["id"] for r in self.lib.all()}

    def find(self, text, sure=.02):
        found = self.lib.sight.search(sight.reader().read(text), sure)
        return [r["name"] for r in self.lib.some([i for i, _s in found], seen=True)]

    def test_every_picture_once(self):
        a = picture(self.root / "a.jpg", "red")
        picture(self.root / "b.jpg", "blue")
        self.index()
        self.index()
        self.assertEqual((FakeEye.calls, self.lib.counts()), (2, (2, 0)))
        self.assertEqual((self.find("rosso"), self.find("blu")), (["a.jpg"], ["b.jpg"]))
        os.rename(a, self.root / "z.jpg")           # the numbers follow the file
        self.index()
        self.assertEqual((FakeEye.calls, self.find("rosso")), (2, ["z.jpg"]))
        picture(self.root / "b.jpg", "red", step=100)       # another picture under the same name
        os.utime(self.root / "b.jpg", (5000, 5000))
        self.ix.scan_all()
        self.assertEqual(self.find("blu"), [])      # not even before it is looked at again
        self.index()
        self.assertEqual((FakeEye.calls, sorted(self.find("rosso"))), (3, ["b.jpg", "z.jpg"]))
        os.remove(self.root / "z.jpg")
        self.index()
        self.assertEqual(self.find("rosso"), ["b.jpg"])

    def test_nothing_is_opened_by_a_search(self):
        picture(self.root / "a.jpg", "red")
        self.index()
        with mock.patch.object(indexer.pictures, "load", side_effect=AssertionError):
            self.assertEqual(self.find("rosso"), ["a.jpg"])

    def test_a_lost_file_or_another_model(self):
        picture(self.root / "a.jpg", "red")
        self.ix.check_numbers()
        self.index()
        self.ix.check_numbers()
        self.assertEqual(self.lib.counts(), (1, 0))
        self.lib.sight.path.unlink()
        self.ix.check_numbers()
        self.assertEqual(self.lib.counts(), (1, 1))
        self.index()
        self.lib.set_meta("model", "older")
        self.ix.check_numbers()
        self.assertEqual((self.lib.counts(), self.find("rosso")), ((1, 1), []))

    def test_a_file_that_is_gone_does_not_stop_it(self):
        path = picture(self.root / "a.jpg", "red")
        self.ix.scan_all()
        os.remove(path)
        self.index_only()
        self.assertEqual((FakeEye.calls, self.lib.all()), (0, []))
        picture(self.root / "a.jpg", "red")         # it comes back
        self.index()
        self.assertEqual((FakeEye.calls, self.find("rosso")), (1, ["a.jpg"]))

    def index_only(self):
        while self.ix.look_at_some():
            pass

    def test_one_byte_each_is_enough(self):
        import numpy as np
        rng = np.random.default_rng(1)
        v = rng.normal(size=(20000, sight.WIDTH)).astype(np.float32)
        v /= np.linalg.norm(v, axis=1, keepdims=True)
        self.lib.sight.put({n: x for n, x in enumerate(v[:300], 5)})
        s = self.lib.sight.scores(v[7])
        self.assertEqual((len(s), int(s.argmax())), (305, 12))
        self.assertLess(abs(s[5:] - v[:300] @ v[7]).max(), .01)
        self.assertEqual(self.lib.sight.get([12, -1, 9999]).any(axis=1).tolist(), [True, False, False])

    def test_similar(self):
        for name, colour, step in (("a", "red", 40), ("b", "#f01010", 90), ("c", "blue", 60), ("d", "blue", 130), ("e", "lime", 75)):
            picture(self.root / f"{name}.jpg", colour, step=step)
        self.index()
        rows = sorted(self.lib.all(), key=lambda r: r["name"])
        groups = Similarity(rows, self.lib.sight).groups()
        self.assertEqual(sorted([r["name"][0] for r in g] for _t, g in groups), [["a", "b"], ["c", "d"]])
        self.assertEqual([r["name"] for r in Similarity(rows, self.lib.sight).like(rows[0]["id"])], ["b.jpg"])

    def test_albums(self):
        for name, colour in (("a", "red"), ("b", "blue"), ("c", "magenta")):
            picture(self.root / f"{name}.jpg", colour)
        self.index()
        self.lib.update(self.ids()["b.jpg"], labels=["rosso"])      # the user's tag counts more
        names = lambda found: {k: sorted(r["name"][0] for r in v) for k, v in found.items()}  # noqa: E731
        self.assertEqual(names(sight.albums(self.lib, ["rosso", "blu"], .02)), {"rosso": ["a", "b", "c"], "blu": ["b", "c"]})
        once = names(sight.albums(self.lib, ["rosso", "blu"], .02, one=True))
        self.assertEqual((once["rosso"][:2], len(once["rosso"]) + len(once["blu"])), (["a", "b"], 3))


class Copies(Base):
    def test_without_the_model(self):
        self.patch(sight, "engine", lambda: False)
        rows = [{"id": i, "seen": 0, "name": str(i), "print": f"{bits:016x}"} for i, bits in ((1, 0), (2, 1), (3, 2 ** 64 - 1))]
        self.assertEqual([[r["id"] for r in g] for _t, g in Similarity(rows).groups()], [[1, 2]])
        self.assertEqual([r["id"] for r in Similarity(rows).like(1)], [2])
        self.assertEqual(len(grouping.group(rows, "similar")), 1)


class OlderLibrary(Base):
    def test_it_opens(self):
        path = self.tmp / "old.db"
        db = sqlite3.connect(path)
        with db:
            db.execute("CREATE TABLE images(id INTEGER PRIMARY KEY, path TEXT UNIQUE NOT NULL, dir TEXT NOT NULL, name TEXT NOT NULL,"
                       "ino INTEGER, size INTEGER, mtime INTEGER, width INTEGER DEFAULT 0, height INTEGER DEFAULT 0, taken REAL DEFAULT 0,"
                       "shown INTEGER DEFAULT 1, missing REAL DEFAULT 0, print TEXT DEFAULT '', colours BLOB DEFAULT x'', caption TEXT"
                       " DEFAULT '', user_text TEXT DEFAULT '', read_text TEXT DEFAULT '', tags TEXT DEFAULT '[]', state INTEGER DEFAULT 0)")
            db.execute("INSERT INTO images(path,dir,name,caption,user_text,state) VALUES('/x/a.jpg','/x','a.jpg','Black dog','Fido',1)")
            db.execute("CREATE VIRTUAL TABLE words USING fts5(name, caption, user_text, read_text, tags, more)")
        db.close()
        lib = library.Library(path)
        self.addCleanup(lib.close)
        self.assertEqual([len(lib.search(x)) for x in ("fido", "dog", "a.jpg")], [1, 0, 1])
        self.assertEqual(lib.counts(), (1, 1))
        self.assertEqual(lib.all()[0]["caption"], "Black dog")      # nothing is thrown away


class Words(Base):
    def test_what_is_a_search_by_content(self):
        for text, yes in (("cane", 1), ("cena al mare", 1), ("IMG_2031", 0), ("2031", 0), ("a", 0), ("", 0), ("foto.jpg", 0), ("è notte", 1)):
            self.assertEqual(sight.readable(text), bool(yes), text)

    def test_the_model_is_only_looked_for(self):
        self.assertIsNone(sight.folder())
        place = self.tmp / "skorpion-suite/vision" / sight.NAME
        place.mkdir(parents=True)
        self.assertIsNone(sight.folder())           # not whole
        (place / "ready").touch()
        self.assertEqual(sight.folder(), place)

    def test_pieces(self):
        db = sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        db.execute("CREATE TABLE pieces(piece TEXT PRIMARY KEY, id INTEGER)")
        db.execute("CREATE TABLE pairs(a TEXT, b TEXT, rank INTEGER, PRIMARY KEY(a, b))")
        db.executemany("INSERT INTO pieces VALUES(?,?)", {"▁": 5, "c": 6, "a": 7, "n": 8, "e": 9, "ca": 10, "ne": 11, "cane": 12,
                                                          "<0xC3>": 13, "<0xA8>": 14}.items())
        db.executemany("INSERT INTO pairs VALUES(?,?,?)", [("c", "a", 0), ("n", "e", 1), ("ca", "ne", 2)])
        r = sight.Reader.__new__(sight.Reader)
        r.db = db
        self.assertEqual([r.pieces(x) for x in ("Cane!", "a cane", "è")], [[12, 1], [7, 5, 12, 1], [13, 14, 1]])


class InTheWindow(Window):
    def setUp(self):
        super().setUp()
        self.patch(sight, "reader", FakeReader)

    def test_why_nothing_was_found(self):
        g = self.window()

        def said(content, seen):
            g._keep(content=content)
            self.lib.db.execute("UPDATE images SET seen=?", (seen,))
            self.lib.db.commit()
            g.search.setText("IMG_999")
            g._searched()
            return g.list.empty_text
        self.assertIn("still to be looked at", said(True, 0))
        self.assertIn("is off", said(False, 0))
        self.assertFalse(g.btn_content.isHidden())
        self.assertEqual(said(True, 1), "Nothing found")
        self.assertTrue(g.btn_content.isHidden())

    def test_the_model_comes_from_skai_manager(self):
        self.patch(sight, "installed", lambda: False)
        opened = []
        self.patch(gallery, "open_skai_manager", lambda: opened.append(1) or True)
        g = self.window()
        self.assertFalse(g.btn_content.isHidden())
        for self.answer in (False, True):
            g._make_albums()
        self.assertEqual(opened, [1])

    @unittest.skipUnless(NUMPY, "NumPy and ONNX Runtime are not installed")
    def test_words_first_then_what_they_show(self):
        import numpy as np
        ids = {r["name"]: r["id"] for r in self.lib.all()}
        red, blue = np.eye(sight.WIDTH, dtype=np.float32)[[0, 2]] * .3
        self.lib.set_seen({ids["dog 1.jpg"]: red, ids["dog 2.jpg"]: red, ids["moon.png"]: blue})
        self.lib.update(ids["dog 1.jpg"], labels=["rosso"])
        g = self.window()
        g.search.setText("rosso")
        g._searched()
        self.assertEqual(self.shown(g), ["dog 1.jpg"])
        wait(lambda: g.sight_job is None)
        self.assertEqual(self.shown(g), ["dog 1.jpg", "dog 2.jpg"])
        self.assertEqual([h[1] for h in g.grid.heads], [1, 1])

    @unittest.skipUnless(NUMPY, "NumPy and ONNX Runtime are not installed")
    def test_albums(self):
        import numpy as np
        ids = {r["name"]: r["id"] for r in self.lib.all()}
        red, blue = np.eye(sight.WIDTH, dtype=np.float32)[[0, 2]] * .3
        self.lib.set_seen({ids["dog 1.jpg"]: red, ids["dog 2.jpg"]: red, ids["moon.png"]: blue})
        g = self.window()
        old = self.lib.create_album("blu")
        self.lib.add_to_album(old, [ids["sea 1.jpg"]])

        class Quick(dialogs.Albums):
            def exec(self):
                self.names.setText("rosso, blu, Rosso , verde")
                self._look()
                wait(lambda: self.job is None and self.list.count() == 3)
                self.pictures.item(0).setCheckState(gallery.Qt.CheckState.Unchecked)
                self._make()
                return self.result()
        with mock.patch.object(gallery, "Albums", Quick):
            g._make_albums()
        albums = {n: sorted(r["name"] for r in self.lib.album(i)) for i, n, _c in self.lib.albums()}
        self.assertEqual({k: len(v) for k, v in albums.items()}, {"blu": 2, "Rosso": 1})
        self.assertEqual(albums["blu"], ["moon.png", "sea 1.jpg"])


if __name__ == "__main__":
    unittest.main()
