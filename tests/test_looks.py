# Copyright (C) 2026 Enrico Miot (EndrX)
# Licensed under GNU GPL v3 or later — see the LICENSE file or <https://www.gnu.org/licenses/>
# SPDX-License-Identifier: GPL-3.0-or-later
"""More than one description of a picture, and the search by meaning (no model and no Ollama needed)."""

import hashlib
import io
import os
import sys
import tarfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))

from test_sk_images import SEEN, Base, FakeModel, picture  # noqa: E402
from test_window import Window, wait  # noqa: E402

from PySide6.QtGui import QImage  # noqa: E402

from sk_images import caption, config, indexer, library, meaning, skai_settings, translate, vision, words  # noqa: E402


class Looks(Base):
    def test_the_first_of_all_before_the_second_of_any(self):
        for n in "abc":
            picture(self.root / f"{n}.jpg")
        config.change(descriptions=3)
        self.ix.scan_all()
        done = []
        while self.ix.describe_next():
            done.append(sorted(r["looks"] * r["state"] for r in self.lib.all()))
        self.assertEqual(done, [[0, 0, 1], [0, 1, 1], [1, 1, 1], [1, 1, 2], [1, 2, 2], [2, 2, 2], [2, 2, 3], [2, 3, 3],
                                [3, 3, 3]])
        row = self.lib.all()[0]
        self.assertEqual([(x["n"], x["text"]) for x in self.lib.looks(row["id"])], [(2, "Cucciolo nero")])  # no repeats
        self.assertEqual(row["caption"], "Spiaggia: cane nero, palla ×2; sereno")
        for text in ("cuccioli", "cane cucciolo", "nascosto"):
            self.assertEqual(len(self.lib.search(text)), 3, text)

    def test_more_and_less_by_hand(self):
        picture(self.root / "a.jpg")
        self.index()
        self.assertEqual((FakeModel.calls, self.lib.search("cucciolo")), (1, []))
        config.change(descriptions=2)
        self.index()
        self.assertEqual((FakeModel.calls, len(self.lib.search("cucciolo"))), (2, 1))
        config.change(descriptions=1)           # what was made stays
        self.index()
        self.assertEqual((FakeModel.calls, len(self.lib.search("cucciolo"))), (2, 1))
        self.lib.describe_again([self.lib.all()[0]["id"]])
        self.assertEqual(self.lib.search("cucciolo"), [])
        config.change(descriptions=99)
        self.assertEqual(config.load()["descriptions"], config.MOST_LOOKS)

    def test_as_many_as_the_computer_can(self):
        self.assertEqual([config.automatic_looks(s) for s in (None, 3, 14, 30, 200)], [2, 4, 3, 2, 1])
        picture(self.root / "a.jpg")
        config.change(descriptions=0)
        self.lib.set_meta("seconds mirage", "300")
        self.assertEqual(self.ix.looks(), 1)
        self.lib.set_meta("seconds mirage", "2")
        self.assertEqual(self.ix.looks(), 4)
        self.lib.set_meta("seconds mirage", "")
        self.index()                            # measured: this model takes no time
        self.assertEqual(self.lib.all()[0]["looks"], 4)
        self.assertLess(float(self.lib.get_meta("seconds mirage")), 1)

    def test_a_look_that_kills_the_model_is_left_out(self):
        picture(self.root / "a.jpg")
        self.index()
        config.change(descriptions=2)
        i = self.lib.all()[0]["id"]
        self.lib.update(i, tries=2)
        self.index()
        row = self.lib.get(i)
        self.assertEqual((row["state"], row["looks"], row["tries"], bool(row["caption"])), (library.DESCRIBED, 2, 0, True))

    def test_library_of_an_older_version(self):
        picture(self.root / "a.jpg")
        self.index()
        with self.lib.db:
            self.lib.db.execute("DROP TABLE words")
            self.lib.db.execute("ALTER TABLE images DROP COLUMN looks")
            self.lib.db.execute("CREATE VIRTUAL TABLE words USING fts5(name, caption, user_text, read_text, tags)")
        new = library.Library(self.lib.path)
        self.addCleanup(new.close)
        self.assertEqual((len(new.search("cane")), new.all()[0]["looks"]), (1, 1))

    def test_what_each_model_looks_at(self):
        self.assertEqual((len(caption.QUESTIONS), len(vision._PARTS)), (config.MOST_LOOKS,) * 2)
        self.assertEqual(caption.parse_more("1. animale, cucciolo\n")[0], "Animale, cucciolo")
        seen = []
        mirage = vision.Mirage.__new__(vision.Mirage)
        mirage.look = lambda image: seen.append((image.width(), image.height())) or SEEN
        for n in range(1, 5):
            mirage.describe(QImage(100, 50, QImage.Format.Format_RGB32), n=n)
        self.assertEqual(seen, [(100, 50), (60, 30), (60, 50), (60, 50)])


TEI = """<TEI xmlns="http://www.tei-c.org/ns/1.0"><text><body>%s</body></text></TEI>"""
ENTRY = "<entry><form><orth>%s</orth></form><sense>%s</sense></entry>"
QUOTE = '<cit type="trans"><quote>%s</quote></cit>'
THERE = {"cane": ["hammer", "dog"], "gatto": ["cat"], "spiaggia": ["beach"], "luna di miele": ["honeymoon"], "luna": ["moon"],
         "fragola": ["strawberry"], "bambino": ["child", "kid"], "macchina": ["machine", "car"], "pane": ["bread"], "la": ["there"],
         "nero": ["bitch", "black"]}
BACK = {"dog": ["cane"], "hammer": ["martello", "maglio", "cane"], "car": ["macchina", "auto"], "machine": ["congegno", "macchina"]}


def archive(folder, pair, entries):
    """A dictionary as FreeDict has it, and its entry in words.SOURCES."""
    text = TEI % "".join(ENTRY % (w, "".join(QUOTE % x for x in found)) for w, found in entries.items())
    path = folder / f"{pair}.tar.xz"
    with tarfile.open(path, "w:xz") as tar:
        info = tarfile.TarInfo(f"{pair}/{pair}.tei")
        info.size = len(text.encode())
        tar.addfile(info, io.BytesIO(text.encode()))
    return pair, path.as_uri(), path.stat().st_size, hashlib.sha256(path.read_bytes()).hexdigest()


class InEnglish(Base):
    """The descriptions are in English, the searches in the user's language."""
    def setUp(self):
        super().setUp()
        self.patch(words, "FOLDER", self.tmp / "words")
        many = {f"parola{a}{b}": ["word"] for a in "abcdefghijklmnopqrstuvwxyzèé" for b in "abcdefghijklmnopqrstuvwxyzèéòàùìçñöüß"}
        self.sources = {"it": [archive(self.tmp, "ita-eng", {**THERE, **many}), archive(self.tmp, "eng-ita", BACK)],
                        "de": [archive(self.tmp, "deu-eng", {"hund": ["dog"], "strand": ["beach"], **many})]}
        self.patch(words, "SOURCES", self.sources)
        self.speak("it")
        words.install("it")

    def speak(self, language):
        self.patch(translate, "language", lambda: language)

    def told(self, *captions):
        for n, text in enumerate(captions):
            path = picture(self.root / f"{n}.jpg")
            self.lib.update(self.lib.add(path, os.stat(path)), caption=text, state=1, width=400, height=400)

    def found(self, text):
        return sorted(r["caption"] for r in self.lib.search(text))

    def test_words(self):
        def first(text):
            return [(w, found[:1]) for w, found in translate.words(text)]
        self.assertEqual(first("cane sulla spiaggia"), [("cane", ["dog"]), ("spiaggia", ["beach"])])    # not the hammer
        self.assertEqual(first("i gatti"), [("gatti", ["cat"])])
        self.assertEqual(first("luna di miele"), [("luna di miele", ["honeymoon"])])
        self.assertEqual(first("la"), [("la", ["there"])])              # alone it is what is looked for
        self.assertEqual(first("img 2031 xyzzy"), [("img", []), ("2031", []), ("xyzzy", [])])
        self.assertEqual(translate.sentence("cani nella macchina"), "dog, hammer car, machine")
        self.assertEqual(translate._dictionary("it")["nero"], "black")  # no insults
        self.speak("en")
        self.assertEqual(translate.words("cane"), [("cane", [])])
        self.speak("de")                                                # its dictionary is not there yet
        self.assertEqual((translate.words("hund"), translate.ready(), words.missing("de")), ([("hund", [])], False, True))

    def test_only_the_language_of_the_user(self):
        self.speak("de")
        words.install("de")
        self.assertEqual([p.name for p in words.FOLDER.iterdir()], ["de.gz"])
        self.assertEqual(translate.sentence("Hunde am Strand"), "dog beach")

    def test_a_download_that_is_not_the_right_one(self):
        pair, url, size, _sha = self.sources["de"][0]
        self.sources["de"][0] = pair, url, size, "0" * 64
        with self.assertRaises(OSError):
            words.install("de")
        self.assertEqual([p.name for p in words.FOLDER.iterdir()], ["it.gz"])     # what was there still works

    def test_it_comes_with_the_model(self):
        asked = []

        class Process:
            def __init__(self, command, **_k):
                asked.append(command[-1])

            def poll(self):
                return 1
        self.patch(indexer.subprocess, "Popen", Process)
        self.ix.get_dictionary()
        self.assertEqual(asked, [])             # it is there
        self.speak("de")
        self.patch(indexer.skai_vision, "pick", lambda *_: "")
        self.ix.get_dictionary()
        self.assertEqual(asked, [])             # no vision model
        self.patch(indexer.skai_vision, "pick", lambda *_: "mirage")
        self.ix.get_dictionary()
        self.ix.get_dictionary()                # it failed: not again before an hour
        self.speak("xx")
        self.ix.get_dictionary()                # no such dictionary
        self.assertEqual(asked, ["de"])

    def test_search(self):
        self.told("Beach: dog black", "Strawberries red, stem green", "Panel white", "Garage: vintage car", "Children, snow")
        self.assertEqual(self.found("cane"), ["Beach: dog black"])
        self.assertEqual(self.found("cani sulla spiaggia"), ["Beach: dog black"])
        self.assertEqual(self.found("fragola"), ["Strawberries red, stem green"])
        self.assertEqual(self.found("bambino"), ["Children, snow"])
        self.assertEqual(self.found("macchina"), ["Garage: vintage car"])
        self.assertEqual(self.found("dog"), ["Beach: dog black"])
        self.assertEqual(self.found("cane macchina"), [])
        self.assertEqual(self.found("pane"), [])                        # it is not the beginning of "panel"

    def test_words_of_the_user_stay_as_they_are(self):
        self.told("Dog black")
        i = self.lib.all()[0]["id"]
        self.lib.update(i, user_text="La mia macchina", labels=["Pordenone"])
        for text in ("macchina", "macchine", "pordenone", "porden", "cane macchina"):
            self.assertEqual(len(self.lib.search(text)), 1, text)

    def test_every_dictionary_is_pinned(self):
        from importlib import reload
        for language, sources in reload(words).SOURCES.items():
            for pair, url, size, sha256 in sources:
                self.assertTrue(url.startswith("https://download.freedict.org/") and pair in url and size > 10**5, language)
                self.assertRegex(sha256, "^[0-9a-f]{64}$")


class Meaning(Base):
    """An Ollama that knows four things: a text is as near to each as it has of its words."""
    AXES = (("auto", "macchina"), ("cane", "cucciolo", "animale"), ("spiaggia", "mare"), ("torta", "dolce"))

    def setUp(self):
        super().setUp()
        self.asked = []
        self.model = "embeddinggemma:latest"
        self.patch(meaning, "model", lambda: self.model)
        self.patch(meaning, "_ask", self.answer)

    def answer(self, _path, body=None, _timeout=0):
        self.asked += body["input"]
        return {"embeddings": [[float(any(w in x.lower() for w in axis)) for axis in self.AXES] + [.3]
                               for x in body["input"]]}

    def embed(self):
        self.ix.embedder_at = 0
        while self.ix.embed_some():
            pass

    def find(self, text):
        name = self.lib.get_meta("embedder")
        return meaning.nearest(name, meaning.vectors(name, [text], True)[0], self.lib.vectors())

    def test_every_text_once_and_again_when_it_changes(self):
        picture(self.root / "a.jpg")
        config.change(descriptions=2)
        self.index()
        i = self.lib.all()[0]["id"]
        self.embed()
        self.assertEqual(self.asked, ["title: none | text: Spiaggia: cane nero, palla ×2; sereno",
                                      "title: none | text: Cucciolo nero"])     # and not what is written in the picture
        self.embed()
        self.assertEqual(len(self.asked), 2)
        self.lib.update(i, user_text="La mia torta", labels=["festa"])
        self.assertEqual(self.find("dolce"), [])
        self.asked.clear()
        self.embed()
        self.assertEqual(self.asked, ["title: none | text: La mia torta, festa"])
        self.assertEqual((self.find("dolce"), self.find("animale"), self.find("macchina")), ([i], [i], []))
        self.model = "bge-m3:latest"
        self.asked.clear()
        self.embed()
        self.assertEqual(len(self.asked), 3)

    def test_ollama_that_goes_away(self):
        picture(self.root / "a.jpg")
        self.index()

        def gone(*_a, **_k):
            raise meaning.Unavailable("no")
        self.patch(meaning, "_ask", gone)
        self.embed()
        self.assertEqual(self.lib.vectors(), [])
        self.assertEqual(len(self.lib.search("cane")), 1)

    def test_numbers(self):
        a, b = [.1, -.7, .3, 0], [.2, -.1, .9, -.4]
        true = sum(x * y for x, y in zip(a, b)) / (sum(x * x for x in a) * sum(x * x for x in b)) ** .5
        self.assertAlmostEqual(meaning.alike(meaning.pack(a), meaning.pack(b)), true, delta=.01)
        self.assertEqual(meaning.alike(meaning.pack([0, 0]), meaning.pack([1, 0])), 0)


class WhichModel(unittest.TestCase):
    def test_which_one(self):
        names = ["qwen3.5:4b", "all-minilm:latest", "nomic-embed-text:latest"]
        chosen = {"enabled": True, "embed_model": "", "host": "127.0.0.1:1"}

        def pick(ready, *more, **values):
            models = {"models": [{"name": n, "size": k} for k, n in enumerate(names + list(more))]}
            with mock.patch.object(skai_settings, "app_config", lambda *_a: {**chosen, **values}), \
                    mock.patch.object(translate, "ready", lambda: ready), \
                    mock.patch.object(meaning, "_ask", lambda *_a: models):
                return meaning.model()
        self.assertEqual(pick(True), "nomic-embed-text:latest")
        self.assertEqual(pick(False), "")                        # those want searches in English
        self.assertEqual(pick(False, "embeddinggemma:latest"), "embeddinggemma:latest")
        self.assertEqual(pick(False, embed_model="all-minilm"), "all-minilm:latest")     # the user's own choice
        self.assertEqual(pick(True, embed_model="off"), "")
        self.assertEqual(pick(True, enabled=False), "")
        with mock.patch.object(skai_settings, "app_config", lambda *_a: chosen):
            self.assertEqual(meaning.model(), "")               # nobody answers there


class InTheWindow(Window):
    def test_words_first_then_meaning(self):
        ids = {r["name"]: r["id"] for r in self.lib.all()}
        self.lib.update(ids["dog 1.jpg"], caption="Cane nero", state=1)
        self.lib.add_look(ids["dog 1.jpg"], 2, "Animale domestico")
        self.lib.update(ids["dog 2.jpg"], caption="Cucciolo", state=1)
        self.lib.set_meta("embedder", "m")
        self.lib.put_vectors([(ids["dog 1.jpg"], 1, *meaning.pack([1, 0])), (ids["dog 2.jpg"], 1, *meaning.pack([1, .1])),
                              (ids["moon.png"], 0, *meaning.pack([0, 1]))])
        self.patch(meaning, "model", lambda: "m")
        self.patch(meaning, "vectors", lambda _m, texts, _searching: [meaning.pack([1, 0]) for _ in texts])
        self.patch(meaning, "_KINDS", [("m", "", "", .5)])
        g = self.window()
        g.search.setText("cane")
        g._searched()
        self.assertEqual(self.shown(g), ["dog 1.jpg"])
        wait(lambda: g.meaning_job is None)
        self.assertEqual(self.shown(g), ["dog 1.jpg", "dog 2.jpg"])
        self.assertEqual([h[1] for h in g.grid.heads], [1, 1])
        g.info.show()
        self.select(g, 0)
        self.assertEqual(g.info.others.text(), "Animale domestico")
        g.search.setText("")
        g._searched()
        self.assertEqual(len(self.shown(g)), 5)
