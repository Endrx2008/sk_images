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

from sk_images import caption, config, grouping, indexer, library, metadata, pictures, skai_vision, vision  # noqa: E402
from sk_images.similar import Similarity  # noqa: E402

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


SEEN = {"scene": {"setting": "spiaggia", "weather": "sereno"},
        "objects": [{"name": "cane", "score": 0.9, "bbox": [0, 0, 500, 500], "description": {"color": "nero"}},
                    {"name": "palla", "score": 0.5, "bbox": [0, 0, 50, 50]},
                    {"name": "palla", "score": 0.5, "bbox": [90, 0, 140, 50]},
                    {"name": "drago", "score": 0.1}],
        "text": [{"string": "SEGRETO", "score": 0.9}]}


class FakeModel:
    calls = 0

    def describe(self, _image, _stop=None, n=1):
        FakeModel.calls += 1
        if n == 1:
            return caption.build(SEEN)
        return {2: ("Cucciolo nero", ["cucciolo"], "NASCOSTO"), 3: ("CUCCIOLO nero", [], "")}.get(n, ("", [], ""))

    def close(self):
        pass


class Texts(unittest.TestCase):
    def test_caption(self):
        text, tags, read = caption.build(SEEN)
        self.assertEqual(text, "Spiaggia: cane nero, palla ×2; sereno")
        self.assertEqual(tags, ["cane", "palla", "spiaggia"])
        self.assertEqual(read, "SEGRETO")
        self.assertNotIn("SEGRETO", text)

    def test_caption_never_over_30_words(self):
        many = {"scene": {"setting": "un posto molto grande"}, "objects": [
            {"name": f"cosa numero {i}", "score": 0.9, "description": {"color": "blu"}} for i in range(40)]}
        text = caption.build(many)[0]
        self.assertLessEqual(len(text.split()), 30)
        self.assertGreater(len(text.split()), 25)

    def test_caption_of_nothing(self):
        self.assertEqual(caption.build({}), ("", [], ""))

    def test_name_group(self):
        for name, group in (("IMG_2031.jpg", "IMG"), ("IMG_20260704_101112.jpg", "IMG"), ("Sea 01.png", "Sea"),
                            ("Sea (2).png", "Sea"), ("2026-07-04.jpg", "0-9"), ("gatto.jpg", "gatto")):
            self.assertEqual(library.name_group(name), group, name)


SERVER = """#!{python}
import json, os, socketserver, sys, time
from http.server import BaseHTTPRequestHandler
path = sys.argv[sys.argv.index("--host") + 1]
class H(BaseHTTPRequestHandler):
    def address_string(self): return ""
    def log_message(self, *a): pass
    def send(self, data):
        data = json.dumps(data).encode()
        self.send_response(200); self.send_header("Content-Length", str(len(data))); self.end_headers()
        self.wfile.write(data)
    def do_GET(self): self.send({{"status": "ok"}})
    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        part = body["messages"][0]["content"]
        assert part[0]["image_url"]["url"].startswith("data:image/jpeg;base64,/9j/")
        time.sleep({wait})
        self.send({{"choices": [{{"message": {{"content": "1. Un cane corre.\\n2. cane, prato\\n3. -"}}}}]}})
class S(socketserver.ThreadingMixIn, socketserver.UnixStreamServer): pass
S(path, H).serve_forever()
"""


class Writers(unittest.TestCase):
    """The models that write sentences (Qwen, Gemma)."""

    def test_parse(self):
        self.assertEqual(caption.parse("1. Un cane corre sul prato.\n2. cane, prato, Cane, palla\n3. -"),
                         ("Un cane corre sul prato.", ["cane", "prato", "palla"], ""))
        self.assertEqual(caption.parse("**Description:** un cartello\n\n**Tags:** cartello\n**Text:** STOP"),
                         ("Un cartello", ["cartello"], "STOP"))
        self.assertEqual(caption.parse("Spiaggia: due cani")[0], "Spiaggia: due cani")
        self.assertEqual(caption.parse(" \n"), ("", [], ""))

    def test_never_over_the_limit(self):
        for text in ("parola " * 60, "una frase, " * 30):
            self.assertLessEqual(len(caption.parse(text)[0].split()), config.MAX_WORDS)

    def engine(self, wait):
        tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, tmp, ignore_errors=True)
        program = tmp / "server"
        program.write_text(SERVER.format(python=sys.executable, wait=wait))
        program.chmod(0o755)
        model = vision.Llama(program, "w", "p")
        self.addCleanup(model.close)
        return model

    def test_engine(self):
        model = self.engine(0)
        image = QImage(64, 64, QImage.Format.Format_RGB32)
        image.fill(QColor("red"))
        self.assertEqual(model.describe(image), ("Un cane corre.", ["cane", "prato"], ""))
        folder = model._folder.name
        model.close()
        self.assertFalse(model.alive())
        self.assertFalse(os.path.exists(folder))

    def test_switch_stops_it_at_once(self):
        model = self.engine(30)
        image = QImage(64, 64, QImage.Format.Format_RGB32)
        started = time.time()
        with self.assertRaises(vision.Stopped):
            model.describe(image, lambda: time.time() - started > 2)
        self.assertLess(time.time() - started, 8)
        self.assertFalse(model.alive())


class Models(unittest.TestCase):
    """skai_vision.py: what is installed and which one is used."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        p = mock.patch.dict(os.environ, {"XDG_DATA_HOME": str(self.tmp), "XDG_DATA_DIRS": str(self.tmp / "none")})
        p.start()
        self.addCleanup(p.stop)

    def put(self, model, whole=True):
        folder = skai_vision.user_dir() / model
        folder.mkdir(parents=True)
        for name, (_url, size, _sha) in skai_vision.MODELS[model]["files"].items():
            with open(folder / name, "wb") as f:
                f.truncate(size if whole else size - 1)      # sparse: takes no space
        if not skai_vision.uses_llama(model):
            (folder / skai_vision.CACTUS_LIB).write_bytes(b"x")

    def test_pick(self):
        self.assertEqual(skai_vision.pick(), "")
        self.put("mirage")
        self.assertEqual(skai_vision.pick("qwen3.5-4b"), "mirage")
        self.put("qwen3.5-4b")
        self.assertEqual(skai_vision.installed(), ["mirage"])         # no engine yet
        engine = skai_vision.user_dir() / "engine"
        engine.mkdir()
        (engine / "llama-server").write_bytes(b"x")
        self.assertEqual(skai_vision.pick(), "qwen3.5-4b")
        self.assertEqual(skai_vision.pick("mirage"), "mirage")
        self.put("gemma4-e2b", whole=False)
        self.assertNotIn("gemma4-e2b", skai_vision.installed())
        skai_vision.remove("mirage")
        self.assertTrue(engine.exists())
        skai_vision.remove("qwen3.5-4b")                              # the last one takes the engine away
        self.assertFalse(engine.exists())

    def test_every_model_is_pinned(self):
        for model, d in skai_vision.MODELS.items():
            self.assertIn(d["family"], [f[0] for f in skai_vision.FAMILIES], model)
            for url, size, sha in d["files"].values():
                self.assertRegex(url, r"/resolve/[0-9a-f]{40}/")
                self.assertRegex(sha, r"^[0-9a-f]{64}$")
                self.assertGreater(size, 0)


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.root = self.tmp / "disk"
        self.root.mkdir()
        FakeModel.calls = 0
        for target, value in (("DATA", self.tmp / "data"), ("CACHE", self.tmp / "cache"), ("CONFIG", self.tmp / "conf"),
                              ("THUMBS", self.tmp / "cache/thumbs"), ("SETTINGS_FILE", self.tmp / "conf/settings.json")):
            self.patch(config, target, value)
        self.patch(pictures, "THUMBS", self.tmp / "cache/thumbs")
        self.lib = library.Library(self.tmp / "data/library.db")
        self.addCleanup(self.lib.close)
        self.patch(indexer.vision, "open_model", lambda _model: FakeModel())
        self.patch(indexer.skai_vision, "pick", lambda *_: "mirage")
        self.patch(indexer.skai_vision, "model_files", lambda *_: [Path(__file__), Path(__file__)])
        config.change(descriptions=1)
        self.patch(indexer.meaning, "model", lambda: "")
        self.patch(indexer.translate, "language", lambda: "en")
        self.ix = indexer.Indexer(self.lib, str(self.root))

    def patch(self, owner, name, value):
        p = mock.patch.object(owner, name, value)
        p.start()
        self.addCleanup(p.stop)

    def index(self):
        self.ix.scan_all()
        while self.ix.describe_next():
            pass

    def names(self, rows=None):
        return sorted(r["name"] for r in (self.lib.all() if rows is None else rows))


class Finding(Base):
    def test_engine_switch_and_describe_again(self):
        path = picture(self.root / "a.jpg")
        self.patch(config, "on_mains", lambda: True)
        self.index()
        self.assertEqual(FakeModel.calls, 1)
        self.lib.describe_again([self.lib.by_path(path)["id"]])
        self.patch(config, "vision_on", lambda: False)
        self.assertEqual(self.ix.why_not(), "engine off")
        self.assertTrue(self.ix._stop())
        self.patch(config, "vision_on", lambda: True)
        self.assertEqual(self.ix.why_not(), "")
        self.index()
        self.assertEqual(FakeModel.calls, 2)

    def test_stopped_picture_is_not_a_failed_one(self):
        path = picture(self.root / "a.jpg")
        self.ix.scan_all()

        class Busy(FakeModel):
            def describe(self, *_):
                raise vision.Stopped
        self.patch(indexer.vision, "open_model", lambda _m: Busy())
        for _ in range(3):
            self.ix.describe_next()
        row = self.lib.by_path(path)
        self.assertEqual((row["state"], row["tries"]), (library.NEW, 0))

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

    def test_moved_file_keeps_album_and_description(self):
        path = picture(self.root / "a/sea.jpg")
        self.index()
        album = self.lib.create_album("Summer")
        self.lib.add_to_album(album, [self.lib.all()[0]["id"]])
        (self.root / "z").mkdir()
        os.rename(path, self.root / "z/new name.jpg")
        self.index()
        self.assertEqual(self.names(self.lib.album(album)), ["new name.jpg"])
        self.assertEqual(FakeModel.calls, 1)

    def test_deleted_and_changed(self):
        a, b = picture(self.root / "a.jpg"), picture(self.root / "b.jpg", "blue", step=80)
        self.index()
        os.remove(a)
        picture(Path(b), "green", step=20)
        os.utime(b, (5000, 5000))
        self.index()
        self.assertEqual(self.names(), ["b.jpg"])
        self.assertEqual(FakeModel.calls, 3)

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

    def test_model_that_dies_on_a_picture(self):
        picture(self.root / "bad.jpg")
        self.ix.scan_all()
        self.lib.update(self.lib.all()[0]["id"], tries=2)
        self.index()
        self.assertEqual((FakeModel.calls, self.lib.all()[0]["state"]), (0, library.FAILED))


class Searching(Base):
    def test_search(self):
        picture(self.root / "IMG_1.jpg")
        self.index()
        for text in ("cane", "cani", "CAN", "palla spiag", "img", "sereno cane", "segreto"):
            self.assertEqual(len(self.lib.search(text)), 1, text)
        for text in ("gatto", "cane gatto", "", '"', "* OR", "drago"):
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

    def test_similar(self):
        def row(i, tags, bits, colours=bytes(12)):
            return {"id": i, "tags": library.json.dumps(tags), "print": f"{bits:016x}", "colours": colours}
        rows = [row(1, ["cane", "prato"], 0), row(2, ["cane", "prato"], 2 ** 64 - 1), row(3, ["auto", "strada"], 0xFFFF),
                row(4, [], 0xF0F0F0F0F0F0F0F0), row(5, [], 0xF0F0F0F0F0F0F0F1), row(6, ["casa"], 0xFF00FF00FF)]
        groups = Similarity(rows).groups()
        self.assertEqual(sorted((t, [r["id"] for r in g]) for t, g in groups),
                         [("Copies", [4, 5]), ("cane, prato", [1, 2])])
        self.assertEqual([r["id"] for r in Similarity(rows).like(1)], [2])


@unittest.skipUnless(metadata.available(), "ExifTool is not installed")
class InTheFile(Base):
    def test_written_and_read_back(self):
        for ext in ("jpg", "png", "webp", "tif"):
            path = picture(self.root / f"x.{ext}")
            before, pixels = os.stat(path), QImage(path)
            self.index()
            info = metadata.read([path])[path]
            self.assertEqual((info["text"], info["ours"]), ("Spiaggia: cane nero, palla ×2; sereno", True), ext)
            self.assertEqual(os.stat(path).st_mtime_ns // 10 ** 9, before.st_mtime_ns // 10 ** 9)
            self.assertEqual(QImage(path), pixels)
            os.remove(path)

    def test_own_write_is_not_a_change(self):
        picture(self.root / "x.jpg")
        self.index()
        self.index()
        self.assertEqual(FakeModel.calls, 1)

    def test_copy_is_not_described_again(self):
        path = picture(self.root / "x.jpg")
        self.index()
        shutil.copy2(path, self.root / "y.jpg")
        self.index()
        self.assertEqual((FakeModel.calls, len(self.lib.search("cane"))), (1, 2))

    def test_words_of_a_person_are_kept(self):
        path = picture(self.root / "x.jpg")
        metadata._run(["-overwrite_original", "-XMP-dc:Description=Il mio cane Fido", path], 60)
        os.utime(path, (1000, 1000))
        self.index()
        info = metadata.read([path])[path]
        self.assertEqual((info["text"], info["ours"]), ("Il mio cane Fido", False))
        self.assertEqual(len(self.lib.search("fido spiaggia")), 1)

    def test_not_written_when_it_must_not(self):
        path = picture(self.root / "x.jpg")
        os.link(path, self.root / "x.keep")
        picture(self.root / "y.bmp")
        self.index()
        self.assertEqual({r["written"] for r in self.lib.all()}, {library.NOT_WRITABLE})
        config.save({"write_metadata": False})
        z = picture(self.root / "z.jpg")
        self.index()
        self.assertEqual(metadata.read([z])[z]["text"], "")


if __name__ == "__main__":
    unittest.main()
