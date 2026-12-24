# Copyright (C) 2026 Enrico Miot (EndrX)
# Licensed under GNU GPL v3 or later — see the LICENSE file or <https://www.gnu.org/licenses/>
# SPDX-License-Identifier: GPL-3.0-or-later
"""The library: every known picture, its description, the albums. One SQLite file, written by the
indexer (pictures) and by the gallery (albums); albums hold pictures by id, so they survive a move."""

import json
import os
import re
import sqlite3
import time

from . import translate
from .config import DB_FILE

NEW, DESCRIBED, FAILED = 0, 1, 2       # images.state
WRITE_PENDING, WRITTEN, NOT_WRITABLE = 0, 1, 2   # images.written

_SCHEMA = """
CREATE TABLE IF NOT EXISTS images(
    id INTEGER PRIMARY KEY, path TEXT UNIQUE NOT NULL, dir TEXT NOT NULL, name TEXT NOT NULL,
    ino INTEGER, size INTEGER, mtime INTEGER, width INTEGER DEFAULT 0, height INTEGER DEFAULT 0,
    taken REAL DEFAULT 0, shown INTEGER DEFAULT 1, missing REAL DEFAULT 0,
    print TEXT DEFAULT '', colours BLOB DEFAULT x'', caption TEXT DEFAULT '', user_text TEXT DEFAULT '',
    read_text TEXT DEFAULT '', tags TEXT DEFAULT '[]', state INTEGER DEFAULT 0, tries INTEGER DEFAULT 0,
    written INTEGER DEFAULT 0);
CREATE INDEX IF NOT EXISTS images_dir ON images(dir);
CREATE INDEX IF NOT EXISTS images_ino ON images(ino);
CREATE TABLE IF NOT EXISTS albums(id INTEGER PRIMARY KEY, name TEXT UNIQUE NOT NULL);
CREATE TABLE IF NOT EXISTS album_items(
    album INTEGER NOT NULL REFERENCES albums(id) ON DELETE CASCADE,
    image INTEGER NOT NULL REFERENCES images(id) ON DELETE CASCADE,
    pos INTEGER NOT NULL, PRIMARY KEY(album, image));
CREATE TABLE IF NOT EXISTS smart(id INTEGER PRIMARY KEY, name TEXT UNIQUE NOT NULL, query TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS looks(
    image INTEGER NOT NULL REFERENCES images(id) ON DELETE CASCADE, n INTEGER NOT NULL,
    text TEXT NOT NULL, tags TEXT DEFAULT '[]', read_text TEXT DEFAULT '', PRIMARY KEY(image, n));
CREATE TABLE IF NOT EXISTS vectors(
    image INTEGER NOT NULL REFERENCES images(id) ON DELETE CASCADE, n INTEGER NOT NULL,
    data BLOB NOT NULL, scale REAL NOT NULL, PRIMARY KEY(image, n));
CREATE TABLE IF NOT EXISTS operations(
    id INTEGER PRIMARY KEY, time REAL NOT NULL, kind TEXT NOT NULL, title TEXT NOT NULL,
    state TEXT NOT NULL, folders TEXT DEFAULT '[]');
CREATE TABLE IF NOT EXISTS moves(
    op INTEGER NOT NULL REFERENCES operations(id) ON DELETE CASCADE, n INTEGER NOT NULL,
    image INTEGER, src TEXT NOT NULL, dst TEXT NOT NULL, state TEXT NOT NULL, why TEXT DEFAULT '',
    PRIMARY KEY(op, n));
CREATE TABLE IF NOT EXISTS meta(key TEXT PRIMARY KEY, value TEXT);
"""
# images.caption is the first description, the one that is shown; `looks` has the others, from 2 on.
# vectors: of the user's words (n 0), of the first description (1) and of the others
_WORDS = """CREATE VIRTUAL TABLE IF NOT EXISTS words USING fts5(
    name, caption, user_text, read_text, tags, more, tokenize="unicode61 remove_diacritics 2")"""
# added after 1.0: put into older libraries when they are opened. camera NULL = its file was not asked yet
_NEW_COLUMNS = {"favourite": "INTEGER DEFAULT 0", "rating": "INTEGER DEFAULT 0", "labels": "TEXT DEFAULT '[]'",
                "camera": "TEXT", "hidden": "INTEGER DEFAULT 0", "looks": "INTEGER DEFAULT 1"}
_VISIBLE = "shown=1 AND missing=0 AND hidden=0"
_VOWELS = "aeiou"


_PLURALS = {"man": "men", "woman": "women", "child": "children", "person": "people", "foot": "feet", "tooth": "teeth",
            "leaf": "leaves", "knife": "knives", "wolf": "wolves", "mouse": "mice", "goose": "geese", "shelf": "shelves"}


def _english(text):
    """The forms of an English translation: "strawberry" also finds "strawberries"."""
    before, last = text.replace("-", " ").replace("'", " ").rpartition(" ")[::2]
    forms = [last, _PLURALS.get(last) or (last[:-1] + "ies" if last[-1:] == "y" else last + "s"), last + "es"]
    if last[-1:] == "s" and last[-2:] != "ss":
        forms.append(last[:-1])
    return [f'"{(before + " " + f).strip()}"' for f in forms]


def match_expression(text):
    """What the user typed -> an FTS5 query: every word must be there, as it was written or in English
    (translate.py). The last word may be unfinished; singular and plural of the languages that change
    the last vowel (or add an s) match each other: "gatti" finds "gatto"."""
    words = translate.words(text)
    out = []
    for i, (w, found) in enumerate(words):
        if " " in w:                    # words that mean something together: "luna di miele"
            out.append("(" + " OR ".join([f'"{w}"'] + [f for x in found for f in _english(x)]) + ")")
            continue
        forms = [f'"{w}"*' if i == len(words) - 1 or len(w) > 4 else f'"{w}"']
        if found:                       # "pane" is not the beginning of the English "panel"
            forms = [f'"{w}"', "{name user_text} : " + forms[0]]
        if len(w) >= 4 and w.isalpha():
            stem = w[:-1]
            if w[-1] in _VOWELS:
                forms += [f'"{stem}{v}"' for v in _VOWELS if v != w[-1]] + [f'"{w}s"']
            elif w[-1] == "s":
                forms.append(f'"{stem}"')
        forms += [f for x in found for f in _english(x)]
        out.append("(" + " OR ".join(forms) + ")")
    return " AND ".join(out)


def name_group(name):
    """The common part of file names of a series: IMG_2031.jpg and IMG_2032.jpg -> "IMG",
    "Sea 01.png" and "Sea (2).png" -> "Sea"."""
    stem = name.rsplit(".", 1)[0]
    base = re.sub(r"[\s_\-.()\[\]]*(\d[\d\s_\-.:()\[\]]*)+$", "", stem)
    base = re.sub(r"[\s_\-.]*\((copy|copia|\d+)\)$", "", base, flags=re.I).strip(" _-.")
    return base or "0-9"


class Library:
    def __init__(self, path=DB_FILE):
        self.path = path
        path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(path, timeout=20)
        path.chmod(0o600)               # what is in the photos concerns only their owner
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.execute("PRAGMA synchronous=NORMAL")
        self.db.execute("PRAGMA foreign_keys=ON")
        self.db.executescript(_SCHEMA)
        there = {r["name"] for r in self.db.execute("PRAGMA table_info(images)")}
        for name, kind in _NEW_COLUMNS.items():
            if name not in there:
                try:
                    self.db.execute(f"ALTER TABLE images ADD COLUMN {name} {kind}")
                except sqlite3.OperationalError as e:       # the indexer did it in this moment
                    if "duplicate" not in str(e):
                        raise
        self._words_table()

    def _words_table(self):
        """Makes the table of the words, again when it is the one of an older version."""
        def ready():
            return "more" in {r["name"] for r in self.db.execute("PRAGMA table_info(words)")}
        if ready():
            return
        self.db.execute("BEGIN IMMEDIATE")
        with self.db:
            if ready():                 # the indexer did it in this moment
                return
            self.db.execute("DROP TABLE IF EXISTS words")
            self.db.execute(_WORDS)
            for r in self.db.execute("SELECT * FROM images WHERE shown=1").fetchall():
                self._put_words(r)

    def _put_words(self, r):
        more = self.looks(r["id"])
        self.db.execute("INSERT INTO words(rowid,name,caption,user_text,read_text,tags,more) VALUES(?,?,?,?,?,?,?)",
                        (r["id"], r["name"], r["caption"], r["user_text"],
                         " ".join([r["read_text"]] + [x["read_text"] for x in more]),
                         " ".join(json.loads(r["tags"]) + json.loads(r["labels"])),
                         "\n".join(x["text"] + " " + " ".join(json.loads(x["tags"])) for x in more)))

    def close(self):
        self.db.close()

    def version(self):
        """Changes when another program (the indexer) wrote something."""
        return self.db.execute("PRAGMA data_version").fetchone()[0]

    def get_meta(self, key, default=""):
        row = self.db.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
        return row[0] if row else default

    def set_meta(self, key, value):
        if self.get_meta(key, None) != value:
            with self.db:
                self.db.execute("INSERT OR REPLACE INTO meta VALUES(?,?)", (key, value))

    # ── pictures (indexer) ──
    def add(self, path, st):
        folder, name = path.rsplit("/", 1)
        with self.db:
            return self.db.execute(
                "INSERT INTO images(path,dir,name,ino,size,mtime) VALUES(?,?,?,?,?,?)",
                (path, folder or "/", name, st.st_ino, st.st_size, st.st_mtime_ns)).lastrowid

    def update(self, image_id, **values):
        if "path" in values:
            folder, values["name"] = values["path"].rsplit("/", 1)
            values["dir"] = folder or "/"
        for key in ("tags", "labels"):
            if key in values:
                values[key] = json.dumps(values[key], ensure_ascii=False)
        with self.db:
            self.db.execute(f"UPDATE images SET {','.join(k + '=?' for k in values)} WHERE id=?",
                            (*values.values(), image_id))
            if "state" in values:       # another first description: the others go with the old one
                self.db.execute("UPDATE images SET looks=1 WHERE id=?", (image_id,))
                self.db.execute("DELETE FROM looks WHERE image=?", (image_id,))
                self.db.execute("DELETE FROM vectors WHERE image=? AND n>0", (image_id,))
            if "caption" in values:
                self.db.execute("DELETE FROM vectors WHERE image=? AND n=1", (image_id,))
            if "user_text" in values or "labels" in values:
                self.db.execute("DELETE FROM vectors WHERE image=? AND n=0", (image_id,))
            self._words_again(image_id)

    def _words_again(self, image_id):
        self.db.execute("DELETE FROM words WHERE rowid=?", (image_id,))
        r = self.get(image_id)
        if r["shown"]:
            self._put_words(r)

    # ── the other descriptions, and what they mean ──
    def looks(self, image_id):
        return self.db.execute("SELECT * FROM looks WHERE image=? ORDER BY n", (image_id,)).fetchall()

    def add_look(self, image_id, n, text="", tags=(), read_text=""):
        """Description n (from 2 on); without text it only counts as done."""
        with self.db:
            if text or read_text:
                self.db.execute("INSERT OR REPLACE INTO looks VALUES(?,?,?,?,?)",
                                (image_id, n, text, json.dumps(list(tags), ensure_ascii=False), read_text))
                self.db.execute("DELETE FROM vectors WHERE image=? AND n=?", (image_id, n))
            self.db.execute("UPDATE images SET looks=?, tries=0 WHERE id=?", (n, image_id))
            self._words_again(image_id)

    def without_vector(self, most):
        """[(picture, n, text)] to be turned into vectors. The text that was read in a picture may be
        private: it is not among them."""
        rows = self.db.execute(f"""
            SELECT id, n, text, labels FROM (
                SELECT id, 0 AS n, user_text AS text, labels FROM images
                    WHERE {_VISIBLE} AND (user_text<>'' OR labels<>'[]')
                UNION ALL SELECT id, 1, caption, '[]' FROM images WHERE {_VISIBLE} AND caption<>''
                UNION ALL SELECT id, looks.n, looks.text, '[]' FROM looks JOIN images ON images.id=looks.image
                    WHERE {_VISIBLE} AND looks.text<>'') AS said
            WHERE NOT EXISTS (SELECT 1 FROM vectors WHERE vectors.image=said.id AND vectors.n=said.n) LIMIT ?""",
                               (most,)).fetchall()
        return [(r["id"], r["n"], ", ".join(x for x in [r["text"]] + json.loads(r["labels"]) if x)) for r in rows]

    def put_vectors(self, rows):
        """[(picture, n, bytes, scale)]"""
        with self.db:
            self.db.executemany("INSERT OR REPLACE INTO vectors SELECT ?,?,?,? WHERE EXISTS"
                                " (SELECT 1 FROM images WHERE id=?)", [(*r, r[0]) for r in rows])

    def vectors(self):
        """[(picture, bytes, scale)]"""
        return [tuple(r) for r in self.db.execute("SELECT image, data, scale FROM vectors JOIN images ON"
                                                  f" images.id=vectors.image WHERE {_VISIBLE}")]

    def drop_vectors(self):
        with self.db:
            self.db.execute("DELETE FROM vectors")

    def some(self, ids):
        """The visible pictures among `ids`, in that order."""
        rows = (self.get(i) for i in ids)
        return [r for r in rows if r and r["shown"] and not r["missing"] and not r["hidden"]]

    def get(self, image_id):
        return self.db.execute("SELECT * FROM images WHERE id=?", (image_id,)).fetchone()

    def by_path(self, path):
        return self.db.execute("SELECT * FROM images WHERE path=?", (path,)).fetchone()

    def in_dir(self, folder):
        return {r["path"]: r for r in self.db.execute("SELECT * FROM images WHERE dir=?", (folder,))}

    def same_file(self, st):
        """Rows of a file that was moved or renamed: same inode, size and time."""
        return self.db.execute("SELECT * FROM images WHERE ino=? AND size=? AND mtime=?",
                               (st.st_ino, st.st_size, st.st_mtime_ns)).fetchall()

    def set_missing(self, ids):
        with self.db:
            self.db.executemany("UPDATE images SET missing=? WHERE id=? AND missing=0",
                                [(time.time(), i) for i in ids])

    def forget_old(self, days=60):
        """Pictures that disappeared long ago (a disk that comes back keeps its albums until then).
        Returns their ids."""
        ids = [r[0] for r in self.db.execute("SELECT id FROM images WHERE missing>0 AND missing<?",
                                             (time.time() - days * 86400,))]
        with self.db:
            self.db.executemany("DELETE FROM words WHERE rowid=?", [(i,) for i in ids])
            self.db.executemany("DELETE FROM images WHERE id=?", [(i,) for i in ids])
        return ids

    def next_to_describe(self, looks=1):
        """Every picture gets its first description before any gets its second."""
        return (self.db.execute(f"SELECT * FROM images WHERE {_VISIBLE} AND state=? ORDER BY taken DESC LIMIT 1",
                                (NEW,)).fetchone()
                or self.db.execute(f"SELECT * FROM images WHERE {_VISIBLE} AND state=? AND looks<?"
                                   " ORDER BY looks, taken DESC LIMIT 1", (DESCRIBED, looks)).fetchone())

    def to_look_again(self, looks):
        """How many pictures have less than `looks` descriptions."""
        return self.db.execute(f"SELECT COUNT(*) FROM images WHERE {_VISIBLE} AND state=? AND looks<?",
                               (DESCRIBED, looks)).fetchone()[0]

    def describe_again(self, ids):
        """The next run of the indexer makes new descriptions (after a change of model)."""
        for i in ids:
            self.update(i, state=NEW, tries=0, written=WRITE_PENDING)

    def to_write(self):
        return self.db.execute(f"SELECT * FROM images WHERE {_VISIBLE} AND state=? AND written=? AND caption<>''"
                               " AND user_text=''", (DESCRIBED, WRITE_PENDING)).fetchall()

    def counts(self):
        """(pictures, still to describe)"""
        return tuple(self.db.execute(f"SELECT COUNT(*), COALESCE(SUM(state={NEW}),0) FROM images WHERE {_VISIBLE}")
                     .fetchone())

    # ── pictures (gallery) ──
    def all(self):
        return self.db.execute(f"SELECT * FROM images WHERE {_VISIBLE} ORDER BY taken DESC, id DESC").fetchall()

    def search(self, text):
        query = match_expression(text)
        if not query:
            return []
        # best match first; a word of the description counts more than one of the file name
        return self.db.execute(
            f"SELECT images.* FROM words JOIN images ON images.id=words.rowid WHERE words MATCH ? AND {_VISIBLE}"
            " ORDER BY bm25(words, 2, 4, 4, 1, 3, 1.5), taken DESC", (query,)).fetchall()

    def hidden(self):
        return self.db.execute("SELECT * FROM images WHERE shown=1 AND missing=0 AND hidden=1"
                               " ORDER BY taken DESC, id DESC").fetchall()

    def folders(self):
        """[(folder, how many pictures are directly in it)]"""
        return [tuple(r) for r in self.db.execute(f"SELECT dir, COUNT(*) FROM images WHERE {_VISIBLE} GROUP BY dir")]

    def below(self, folder):
        """The pictures of a folder and of its subfolders."""
        start = folder.rstrip("/") + "/"
        return self.db.execute(f"SELECT * FROM images WHERE {_VISIBLE} AND (dir=? OR substr(dir,1,?)=?)"
                               " ORDER BY taken DESC, id DESC", (folder, len(start), start)).fetchall()

    def mark(self, ids, **values):
        """favourite, rating or hidden of many pictures."""
        with self.db:
            for key, value in values.items():
                assert key in ("favourite", "rating", "hidden")
                self.db.executemany(f"UPDATE images SET {key}=? WHERE id=?", [(value, i) for i in ids])

    def labels(self):
        """The tags the user gave, the most used first."""
        count = {}
        for (text,) in self.db.execute(f"SELECT labels FROM images WHERE {_VISIBLE} AND labels<>'[]'"):
            for t in json.loads(text):
                count[t] = count.get(t, 0) + 1
        return sorted(count, key=lambda t: (-count[t], t.casefold()))

    def without_details(self):
        """Pictures whose camera, tags and stars were not read yet (found by an older version)."""
        return self.db.execute("SELECT * FROM images WHERE shown=1 AND missing=0 AND camera IS NULL").fetchall()

    def moved(self, image_id, path):
        """The file of a picture is now at `path`. A row that is already there is an old one of a file
        that is gone, or one the indexer made in this moment for the same file."""
        st = os.stat(path)
        for attempt in range(3):
            other = self.by_path(path)
            if other and other["id"] != image_id:
                if other["missing"]:
                    self.update(other["id"], path=f"{path}#{other['id']}")
                else:
                    with self.db:
                        self.db.execute("DELETE FROM words WHERE rowid=?", (other["id"],))
                        self.db.execute("DELETE FROM images WHERE id=?", (other["id"],))
            try:
                return self.update(image_id, path=path, missing=0, ino=st.st_ino, size=st.st_size,
                                   mtime=st.st_mtime_ns)
            except sqlite3.IntegrityError:
                if attempt == 2:
                    raise

    # ── what was done to the files ──
    def begin_operation(self, kind, title, moves):
        """Written down before anything moves, so that it can be undone even after a crash.
        moves: [(picture id or None, from, to)]"""
        with self.db:
            op = self.db.execute("INSERT INTO operations(time,kind,title,state) VALUES(?,?,?,'running')",
                                 (time.time(), kind, title)).lastrowid
            self.db.executemany("INSERT INTO moves(op,n,image,src,dst,state) VALUES(?,?,?,?,?,'planned')",
                                [(op, n, *m) for n, m in enumerate(moves)])
        return op

    def set_operation(self, op, **values):
        if "folders" in values:
            values["folders"] = json.dumps(values["folders"], ensure_ascii=False)
        with self.db:
            self.db.execute(f"UPDATE operations SET {','.join(k + '=?' for k in values)} WHERE id=?",
                            (*values.values(), op))

    def set_move(self, op, n, **values):
        with self.db:
            self.db.execute(f"UPDATE moves SET {','.join(k + '=?' for k in values)} WHERE op=? AND n=?",
                            (*values.values(), op, n))

    def operation(self, op):
        return self.db.execute("SELECT * FROM operations WHERE id=?", (op,)).fetchone()

    def moves(self, op):
        return self.db.execute("SELECT * FROM moves WHERE op=? ORDER BY n", (op,)).fetchall()

    def operations(self, limit=200):
        return self.db.execute(
            "SELECT operations.*, (SELECT COUNT(*) FROM moves WHERE op=operations.id AND state IN ('done','doing'))"
            " AS files FROM operations ORDER BY id DESC LIMIT ?", (limit,)).fetchall()

    # ── albums that fill themselves: a saved search with its filters ──
    def smart_albums(self):
        return [(r["id"], r["name"], json.loads(r["query"])) for r in
                self.db.execute("SELECT * FROM smart ORDER BY name COLLATE NOCASE")]

    def create_smart(self, name, query):
        name = " ".join(name.split())
        if not name:
            return None
        try:
            with self.db:
                return self.db.execute("INSERT INTO smart(name,query) VALUES(?,?)",
                                       (name, json.dumps(query, ensure_ascii=False))).lastrowid
        except sqlite3.IntegrityError:
            return None

    def delete_smart(self, smart_id):
        with self.db:
            self.db.execute("DELETE FROM smart WHERE id=?", (smart_id,))

    # ── albums ──
    def albums_of(self, image_id):
        return [r[0] for r in self.db.execute("SELECT name FROM albums JOIN album_items ON album=albums.id"
                                              " WHERE image=? ORDER BY name COLLATE NOCASE", (image_id,))]

    def albums(self):
        """[(id, name, how many visible pictures)]"""
        return [tuple(r) for r in self.db.execute(
            f"SELECT albums.id, albums.name, COUNT(images.id) FROM albums LEFT JOIN album_items ON album=albums.id"
            f" LEFT JOIN images ON images.id=image AND {_VISIBLE} GROUP BY albums.id ORDER BY albums.name COLLATE NOCASE")]

    def album(self, album_id):
        return self.db.execute(f"SELECT images.* FROM album_items JOIN images ON images.id=image"
                               f" WHERE album=? AND {_VISIBLE} ORDER BY pos", (album_id,)).fetchall()

    def create_album(self, name):
        """The id, None when the name is empty or already used."""
        name = " ".join(name.split())
        if not name:
            return None
        try:
            with self.db:
                return self.db.execute("INSERT INTO albums(name) VALUES(?)", (name,)).lastrowid
        except sqlite3.IntegrityError:
            return None

    def rename_album(self, album_id, name):
        name = " ".join(name.split())
        try:
            with self.db:
                self.db.execute("UPDATE albums SET name=? WHERE id=?", (name, album_id))
            return bool(name)
        except sqlite3.IntegrityError:
            return False

    def delete_album(self, album_id):
        with self.db:
            self.db.execute("DELETE FROM albums WHERE id=?", (album_id,))

    def add_to_album(self, album_id, ids):
        with self.db:
            last = self.db.execute("SELECT COALESCE(MAX(pos),0) FROM album_items WHERE album=?",
                                   (album_id,)).fetchone()[0]
            self.db.executemany("INSERT OR IGNORE INTO album_items VALUES(?,?,?)",
                                [(album_id, i, last + n) for n, i in enumerate(ids, 1)])

    def remove_from_album(self, album_id, ids):
        with self.db:
            self.db.executemany("DELETE FROM album_items WHERE album=? AND image=?", [(album_id, i) for i in ids])

    def arrange_album(self, album_id, ids, before):
        """Moves the pictures `ids` in front of the picture `before` (None = to the end)."""
        order = [r[0] for r in self.db.execute("SELECT image FROM album_items WHERE album=? ORDER BY pos", (album_id,))]
        moved = [i for i in ids if i in order]
        while before in moved:          # dropped on one of themselves: the next one that stays
            after = order[order.index(before) + 1:]
            before = after[0] if after else None
        rest = [i for i in order if i not in moved]
        at = rest.index(before) if before in rest else len(rest)
        order = rest[:at] + moved + rest[at:]
        with self.db:
            self.db.executemany("UPDATE album_items SET pos=? WHERE album=? AND image=?",
                                [(n, album_id, i) for n, i in enumerate(order, 1)])
