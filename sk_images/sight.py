# Copyright (C) 2026 Enrico Miot (EndrX)
# Licensed under GNU GPL v3 or later — see the LICENSE file or <https://www.gnu.org/licenses/>
# SPDX-License-Identifier: GPL-3.0-or-later
"""Search by what is in the pictures, with one model for everything: SigLIP 2, which turns pictures and
words of many languages into numbers that can be compared. Every picture is looked at once, by the
indexer; a search turns only the words into numbers and compares them with those that are there.

The numbers are not in the picture files: they are in library.sight, next to the library. Picture 12 of
the library has place 12 there, and images.seen says whether its numbers are good."""

import importlib.util
import os
import re
import sqlite3
import threading
import unicodedata
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QImage

from . import config

# The ID in skai_vision.py of skai_manager. It is in library.meta: with another one the pictures are looked at again
NAME = "siglip2-b32-256"
SIDE, WIDTH, LONGEST = 256, 768, 64
SCALE = 400                     # of the numbers, kept in one byte each
MEMORY = 900 * 10**6            # that looking at pictures needs
# A picture is found when its score is over half of the best one plus this: words differ in how high they
# score. Tried on 160 photos and 91 Italian searches; nothing at all is found when the best one is low
SURE, NORMAL, WIDE = 0.026, 0.017, 0.009
ALIKE = 0.62                    # two pictures


def engine():
    """Whether the programs that run the model are installed (SKAI Manager installs them with it)."""
    importlib.invalidate_caches()       # they may have come while the indexer runs
    return all(importlib.util.find_spec(m) for m in ("numpy", "onnxruntime"))


def folder():
    """Where the setup wizard, SKAI Manager or a package put the model, None when it is not there. The gallery
    itself downloads and removes nothing."""
    data = os.environ.get("XDG_DATA_DIRS") or "/usr/local/share:/usr/share"
    for base in (config.DATA.parent, *(Path(d) for d in data.split(":") if d)):
        place = base / "skorpion-suite/vision" / NAME
        if (place / "ready").is_file():
            return place
    return None


def installed():
    return folder() is not None


def ready():
    return installed() and engine()


# ── the model ──
_loading = threading.Lock()


def _session(part, threads, **more):
    with _loading:
        quiet, real = os.open(os.devnull, os.O_WRONLY), os.dup(2)
        os.dup2(quiet, 2)               # Debian's onnxruntime writes a thousand harmless lines here
        try:
            import onnxruntime
            options = onnxruntime.SessionOptions()
            options.intra_op_num_threads = threads
            options.log_severity_level = 3
            options.enable_cpu_mem_arena = False
            for key, value in more.items():
                options.add_session_config_entry("session." + key, value)
            return onnxruntime.InferenceSession(str(folder() / part / "graph.onnx"), options,
                                                providers=["CPUExecutionProvider"])
        finally:
            os.dup2(real, 2)
            os.close(real)
            os.close(quiet)


def _unit(v):
    import numpy as np
    return v / (np.linalg.norm(v, axis=-1, keepdims=True) + 1e-9)


class Eye:
    """Looks at pictures (indexer)."""

    def __init__(self):
        self.model = _session("visual", min(4, os.cpu_count() or 1))
        self.name = self.model.get_inputs()[0].name

    def look(self, image):
        import numpy as np
        image = image.convertToFormat(QImage.Format.Format_RGB888).scaled(
            SIDE, SIDE, Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation)
        a = np.frombuffer(image.constBits(), np.uint8).reshape(SIDE, image.bytesPerLine())[:, :SIDE * 3]
        a = (a.reshape(SIDE, SIDE, 3).astype(np.float32) / 127.5 - 1).transpose(2, 0, 1)
        return _unit(self.model.run(None, {self.name: a[None]})[0][0])


class Reader:
    """Reads what is searched (gallery)."""

    def __init__(self):
        self.model = _session("textual", min(4, os.cpu_count() or 1), disable_prepacking="1")
        self.name, self.kind = (lambda i: (i.name, "int32" if "int32" in i.type else "int64"))(self.model.get_inputs()[0])
        self.db = sqlite3.connect(f"file:{folder() / 'words' / 'words.db'}?mode=ro", uri=True, check_same_thread=False)
        self.lock = threading.Lock()
        self.known = {}

    def pieces(self, text):
        """The numbers of the pieces of a text: letters joined two by two, the most usual pairs first."""
        text = re.sub(r"[^\w\s]", " ", unicodedata.normalize("NFC", text).lower())
        parts = list("▁".join(text.split()))
        while len(parts) > 1:
            found = [self.db.execute("SELECT rank FROM pairs WHERE a=? AND b=?", p).fetchone() for p in zip(parts, parts[1:])]
            rank, n = min(((r[0], n) for n, r in enumerate(found) if r), default=(None, 0))
            if rank is None:
                break
            parts[n:n + 2] = [parts[n] + parts[n + 1]]
        out = []
        for p in parts:
            for x in [p] if self._id(p) is not None else [f"<0x{b:02X}>" for b in p.encode()]:
                out.append(self._id(x))
        return out[:LONGEST - 1] + [1]          # 1: the end

    def _id(self, piece):
        row = self.db.execute("SELECT id FROM pieces WHERE piece=?", (piece,)).fetchone()
        return row[0] if row else None

    def read(self, text):
        import numpy as np
        with self.lock:
            if text not in self.known:
                ids = self.pieces(text)
                ids = np.array([ids + [0] * (LONGEST - len(ids))], self.kind)
                self.known[text] = _unit(self.model.run(None, {self.name: ids})[0][0])
            return self.known[text]


@lru_cache(1)
def _reader():
    return Reader()


_one = threading.Lock()


def reader():
    """The one of this program; the first time it takes a moment, so not in the window's thread."""
    with _one:
        return _reader()


def readable(text):
    """Whether a search can be about what a picture shows: "IMG_2031" is only a name."""
    return re.search(r"(?<!\S)[^\W\d_]{2,}(?!\S)", text) is not None


# ── the numbers of the pictures ──
class Store:
    """The file with the numbers. Nobody has to load it: the system keeps in the memory what fits."""
    PART = 8192                 # pictures compared at a time

    def __init__(self, path):
        self.path = path

    def _open(self):
        import numpy as np
        n = self.path.stat().st_size // WIDTH if self.path.exists() else 0
        return np.memmap(self.path, np.int8, "r", shape=(n, WIDTH)) if n else np.zeros((0, WIDTH), np.int8)

    def put(self, found):
        """{picture: its numbers}"""
        import numpy as np
        with open(os.open(self.path, os.O_RDWR | os.O_CREAT, 0o600), "r+b") as f:
            for i, v in found.items():
                f.seek(i * WIDTH)
                f.write(np.clip(np.round(v * SCALE), -127, 127).astype(np.int8).tobytes())
            f.flush()
            os.fsync(f.fileno())        # the library says "seen" only after this

    def get(self, ids):
        """The numbers of these pictures, one row each; nothing but zeros for those that have none (-1)."""
        import numpy as np
        data, ids = self._open(), np.asarray(ids, np.int64)
        out, there = np.zeros((len(ids), WIDTH), np.float32), (ids >= 0) & (ids < len(data))
        out[there] = data[ids[there]]
        return _unit(out)

    def scores(self, vector):
        """How well every place matches, all of them compared."""
        import numpy as np
        data, vector = self._open(), vector.astype(np.float32) / SCALE
        with ThreadPoolExecutor(min(4, os.cpu_count() or 1)) as pool:
            parts = list(pool.map(lambda n: data[n:n + self.PART].astype(np.float32) @ vector,
                                  range(0, len(data), self.PART)))
        return np.concatenate(parts) if parts else np.zeros(0, np.float32)

    def search(self, vector, sure=NORMAL, most=2000):
        """[(picture, score)], best first."""
        import numpy as np
        s = self.scores(vector)
        ids = np.nonzero(s >= s.max(initial=0) / 2 + sure)[0]
        ids = ids[np.argsort(-s[ids], kind="stable")][:most]
        return [(int(i), float(s[i])) for i in ids]


def albums(lib, names, sure=NORMAL, one=False):
    """{name: [pictures]}: which pictures would go in each album. First those the user tagged or named so,
    then those that show it. one: every picture only in the album it fits best."""
    best, out = {}, {}
    for name in names:
        found = {r["id"]: 1.0 for r in lib.search(name)}
        if readable(name):
            scores = dict(lib.sight.search(reader().read(name), sure))
            for r in lib.some(scores, seen=True):
                found.setdefault(r["id"], scores[r["id"]])
        out[name] = found
        for i, score in found.items():
            if score > best.get(i, (0, ""))[0]:
                best[i] = score, name
    return {name: lib.some([i for i in found if not one or best[i][1] == name]) for name, found in out.items()}
