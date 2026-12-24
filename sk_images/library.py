# Copyright (C) 2026 Enrico Miot (EndrX)
# Licensed under GNU GPL v3 or later — see the LICENSE file or <https://www.gnu.org/licenses/>
# SPDX-License-Identifier: GPL-3.0-or-later
"""The library: every known picture, its description, the albums. One SQLite file, written by the
indexer (pictures) and by the gallery (albums); albums hold pictures by id, so they survive a move."""

import json
import re
import sqlite3
import time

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
CREATE TABLE IF NOT EXISTS meta(key TEXT PRIMARY KEY, value TEXT);
CREATE VIRTUAL TABLE IF NOT EXISTS words USING fts5(
    name, caption, user_text, read_text, tags, tokenize="unicode61 remove_diacritics 2");
"""
_VISIBLE = "shown=1 AND missing=0"
_VOWELS = "aeiou"


def match_expression(text):
    """What the user typed -> an FTS5 query: every word must be there. The last word may be
    unfinished; singular and plural of the languages that change the last vowel (or add an s) match
    each other: "gatti" finds "gatto"."""
    words = re.findall(r"[^\W_]+", text.lower())
    out = []
    for i, w in enumerate(words):
        forms = [f'"{w}"*' if i == len(words) - 1 or len(w) > 4 else f'"{w}"']
        if len(w) >= 4 and w.isalpha():
            stem = w[:-1]
            if w[-1] in _VOWELS:
                forms += [f'"{stem}{v}"' for v in _VOWELS if v != w[-1]] + [f'"{w}s"']
            elif w[-1] == "s":
                forms.append(f'"{stem}"')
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
        path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(path, timeout=20)
        path.chmod(0o600)               # what is in the photos concerns only their owner
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.execute("PRAGMA synchronous=NORMAL")
        self.db.execute("PRAGMA foreign_keys=ON")
        self.db.executescript(_SCHEMA)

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
        if "tags" in values:
            values["tags"] = json.dumps(values["tags"], ensure_ascii=False)
        with self.db:
            self.db.execute(f"UPDATE images SET {','.join(k + '=?' for k in values)} WHERE id=?",
                            (*values.values(), image_id))
            r = self.get(image_id)
            self.db.execute("DELETE FROM words WHERE rowid=?", (image_id,))
            if r["shown"]:
                self.db.execute("INSERT INTO words(rowid,name,caption,user_text,read_text,tags) VALUES(?,?,?,?,?,?)",
                                (image_id, r["name"], r["caption"], r["user_text"], r["read_text"],
                                 " ".join(json.loads(r["tags"]))))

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

    def next_to_describe(self):
        return self.db.execute(f"SELECT * FROM images WHERE {_VISIBLE} AND state=? ORDER BY taken DESC LIMIT 1",
                               (NEW,)).fetchone()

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
            " ORDER BY bm25(words, 2, 4, 4, 1, 3), taken DESC", (query,)).fetchall()

    def by_name(self):
        """[(common name, [rows])] sorted by name; a name used by one picture only goes in a group
        with its first letter, or there would be a group per picture."""
        groups = {}
        for r in self.db.execute(f"SELECT * FROM images WHERE {_VISIBLE} ORDER BY name COLLATE NOCASE, path"):
            groups.setdefault(name_group(r["name"]).casefold(), []).append(r)
        out = {}
        for rows in groups.values():
            title = name_group(rows[0]["name"])
            if len(rows) == 1:
                title = title[0].upper() + "…"
            out.setdefault(title, []).extend(rows)
        return sorted(out.items(), key=lambda kv: kv[0].casefold())

    # ── albums ──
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
