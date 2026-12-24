# Copyright (C) 2026 Enrico Miot (EndrX)
# Licensed under GNU GPL v3 or later — see the LICENSE file or <https://www.gnu.org/licenses/>
# SPDX-License-Identifier: GPL-3.0-or-later
"""The indexer: runs in the background, finds the pictures, describes them one at a time.

It looks at the whole partition the home folder is on, except system folders, hidden folders, software
projects (a folder with .git) and icons. New pictures are noticed at once in the folders already seen
(inotify) and every half an hour everywhere. Finding is quick; describing takes seconds per picture, so
it runs at the lowest priority, goes on from where it stopped, and waits while the laptop is on battery."""

import fcntl
import json
import logging
import os
import signal
import subprocess
import sys
import time

from PySide6.QtCore import QCoreApplication, QEventLoop, QFileSystemWatcher, QTimer

from . import config, grouping, meaning, metadata, pictures, skai_vision, translate, vision, words
from .library import DESCRIBED, FAILED, NEW, NOT_WRITABLE, WRITE_PENDING, WRITTEN, Library

log = logging.getLogger("sk_images")

SYSTEM = {"/" + d for d in ("bin boot dev etc lib lib32 lib64 libx32 lost+found opt proc root run sbin snap sys "
                            "tmp usr var").split()}
SKIP_NAMES = {"node_modules", "__pycache__", "site-packages", "venv", "lost+found"}
RESCAN = 30 * 60        # seconds between two looks at everything
SETTLE = 3              # a file changed less than this many seconds ago may still be being written
LOOK_SIDE = 1024        # the model looks at 512 pixels, the text reader at more


def partition_root(path):
    """The mount point of the partition `path` is on."""
    path = os.path.realpath(path)
    while not os.path.ismount(path):
        path = os.path.dirname(path)
    return path


def walk(root, skip=()):
    """(folder, [picture files]) for every folder to look at, without leaving the partition."""
    skip = set(skip)
    device = os.stat(root).st_dev
    todo = [root]
    while todo:
        folder = todo.pop()
        try:
            with os.scandir(folder) as it:
                entries = list(it)
        except OSError:
            continue
        names = {e.name for e in entries}
        if names & {".git", ".nomedia"}:
            continue
        files = []
        for e in entries:
            try:
                if e.is_symlink() or e.name.startswith("."):
                    continue
                if e.is_dir():
                    if e.name not in SKIP_NAMES and e.path not in SYSTEM and e.path not in skip \
                            and e.stat(follow_symlinks=False).st_dev == device:
                        todo.append(e.path)
                elif pictures.is_picture(e.name) and e.is_file():
                    e.path.encode("utf-8")          # a name that is not text can't be stored
                    files.append(e.path)
            except (OSError, UnicodeEncodeError):
                continue
        yield folder, files


def places(root, settings):
    """The folders to look at with all their subfolders, by the user's choice."""
    folders = [os.path.realpath(f) for f in settings["folders"]]
    if settings["where"] == "folders":
        return folders or [os.path.realpath(config.pictures_folder())]
    return [root] + folders


class Indexer:
    def __init__(self, library, root=None):
        self.lib = library
        self.root = root or partition_root(os.path.expanduser("~"))
        self.model = None
        self.model_id = ""              # the model that is loaded
        self.model_timed = False        # it made a description already
        self.model_failed = None        # (id, time of its files) of a model that did not load
        self.embedder = ""              # the embedding model, looked for once a minute
        self.embedder_at = 0
        self.embedded = None            # what the library was like when every text had its vector
        self.dictionary = None          # the process that gets it
        self.dictionary_at = {}         # {language: when it was asked for}
        self.watcher = QFileSystemWatcher()
        self.watcher.directoryChanged.connect(lambda d: self.dirty.__setitem__(d, time.time()))
        self.dirty = {}
        self.min_side = config.load()["min_side"]
        self.recheck = set()            # folders with files too fresh to be read
        config.THUMBS.mkdir(parents=True, exist_ok=True)
        os.chmod(config.CACHE, 0o700)
        crashed = self.lib.get_meta("reading")
        if crashed:                     # the last run died on this file: not again
            log.warning("skipped, it stopped the indexer: %s", crashed)
            row = self.lib.by_path(crashed)
            if row:
                self.lib.update(row["id"], shown=0, width=0, height=0)
            self.lib.set_meta("reading", "")

    # ── finding ──
    def scan_all(self, between=lambda: None):
        self.lib.set_meta("status", "looking for pictures")
        settings = config.load()
        self.min_side = settings["min_side"]
        self.judge_sizes()
        seen, watch = set(), []
        for place in places(self.root, settings):
            if not os.path.isdir(place):        # a disk that is not there now
                continue
            for folder, files in walk(place, seen.union(settings["skip_folders"])):
                if folder in seen:
                    continue
                seen.add(folder)
                watch.append(folder)
                self.scan_folder(folder, files)
                between()
        gone = [r["id"] for r in self.lib.db.execute("SELECT id, path, dir FROM images WHERE missing=0")
                if r["dir"] not in seen or not os.path.exists(r["path"])]
        self.lib.set_missing(gone)
        for i in self.lib.forget_old():
            pictures.thumb_file(i).unlink(missing_ok=True)
        old = set(self.watcher.directories())
        if old - seen:
            self.watcher.removePaths(list(old - seen))
        new = [d for d in watch if d not in old]
        if new:
            self.watcher.addPaths(new)  # over the inotify limit Qt skips some: the next look finds them

    def judge_sizes(self):
        """After a change of "min_side": shows or hides the pictures that are already known."""
        for r in self.lib.db.execute("SELECT id, shown, MIN(width,height) AS side FROM images"
                                     " WHERE width>0 GROUP BY id").fetchall():
            if r["shown"] and r["side"] < self.min_side:
                self.lib.update(r["id"], shown=0)
            elif not r["shown"] and r["side"] >= self.min_side:
                self.lib.update(r["id"], mtime=0)       # read again: it has no thumbnail

    def read_details(self, between=lambda: None):
        """Camera, tags and stars of the pictures that an older version found."""
        rows = self.lib.without_details()
        for n in range(0, len(rows), 200):
            part = rows[n:n + 200]
            info = metadata.read([r["path"] for r in part])
            for r in part:
                self.lib.update(r["id"], **self.details(r, info.get(r["path"])))
            between()

    @staticmethod
    def details(row, info):
        """What the file says about a picture, for the library; what the user did there stays."""
        values = {"camera": info["camera"] if info else ""}
        if info and info["labels"]:
            old = json.loads(row["labels"])
            values["labels"] = old + [x for x in info["labels"] if x not in old]
        if info and info["rating"] and not row["rating"]:
            values["rating"] = info["rating"]
        when = info["taken"] if info else None
        if not when and abs(row["taken"] - row["mtime"] / 10**9) < 1:
            when = grouping.date_in_name(row["name"], row["taken"])
        if when:
            values["taken"] = when
        return values

    def scan_folder(self, folder, files=None):
        if files is None:               # one folder that changed: new subfolders are looked at too
            known = set(self.watcher.directories()) - {folder}
            for sub, found in walk(folder, known.union(config.load()["skip_folders"])):
                self.scan_folder(sub, found)
                if sub != folder:
                    self.watcher.addPath(sub)
            return
        rows = self.lib.in_dir(folder)
        fresh = {}                      # path -> never seen before
        for path in files:
            try:
                st = os.stat(path)
            except OSError:
                continue
            row = rows.pop(path, None)
            if row and row["size"] == st.st_size and row["mtime"] == st.st_mtime_ns:
                if row["missing"] or row["ino"] != st.st_ino:
                    self.lib.update(row["id"], missing=0, ino=st.st_ino)
                continue
            if 0 <= time.time() - st.st_mtime < SETTLE:
                self.recheck.add(folder)
                continue
            if not row:
                moved = [r for r in self.lib.same_file(st) if not os.path.exists(r["path"])]
                if moved:
                    self.lib.update(moved[0]["id"], path=path, missing=0)
                    continue
            if self.read(path, st, row):
                fresh[path] = row is None
        self.lib.set_missing([r["id"] for r in rows.values() if not os.path.exists(r["path"])])
        found = metadata.read(list(fresh))
        for path in fresh:
            row, info = self.lib.by_path(path), found.get(path)
            if not row:
                continue
            values = self.details(row, info)
            if not info:
                pass
            elif info["ours"] and info["text"]:
                if fresh[path]:         # described before, maybe on another computer
                    values.update(caption=info["text"], state=DESCRIBED, written=WRITTEN,
                                  tags=[t.split(" ×")[0].strip().lower()
                                        for t in info["text"].replace(";", ",").replace(":", ",").split(",")])
            elif info["text"] != row["user_text"]:
                values["user_text"] = info["text"]
            if values:
                self.lib.update(row["id"], **values)

    def read(self, path, st, row):
        """A new or changed file: size, thumbnail, fingerprint. True when it is a picture to show."""
        image_id = row["id"] if row else self.lib.add(path, st)
        self.lib.set_meta("reading", path)
        image, w, h = pictures.load(path, pictures.THUMB_SIDE)
        values = {"ino": st.st_ino, "size": st.st_size, "mtime": st.st_mtime_ns, "missing": 0,
                  "width": w, "height": h, "shown": int(bool(image) and min(w, h) >= self.min_side)}
        if values["shown"]:
            values["print"] = pictures.fingerprint(image)
            values["colours"] = pictures.colours(image)
            same = row and row["print"] and pictures.distance(row["print"], values["print"]) <= 2
            if not same:                # only its metadata changed: the description still holds
                values.update(taken=st.st_mtime, state=NEW, tries=0, written=WRITE_PENDING, tags=[],
                              caption="", read_text="", user_text="")
            image.save(str(pictures.thumb_file(image_id)), "JPEG", 85)
        elif not image:                 # width 0: judge_sizes() leaves it alone
            values.update(width=0, height=0)
        self.lib.update(image_id, **values)
        self.lib.set_meta("reading", "")
        return bool(values["shown"])

    # ── describing ──
    def why_not(self):
        """Why pictures are not described now, "" when they can be."""
        if not config.ai_enabled():
            return "off"
        if not config.vision_on():
            return "engine off"
        model = self.wanted()
        if not model:
            return "no model"
        if not config.load()["on_battery"] and not config.on_mains():
            return "battery"
        if self.model is None and skai_vision.uses_llama(model) and not config.memory_for(
                sum(f.stat().st_size for f in skai_vision.model_files(model)[1:])):
            return "memory"
        return ""

    def wanted(self):
        """The model chosen in SKAI Manager, else the biggest one that is installed. "" for none."""
        return skai_vision.pick(config.vision_model())

    def close_model(self):
        if self.model is not None:
            self.model.close()
        self.model = None

    def _stop(self):
        """Asked while the model works: the switches, the charger or the choice of the model changed."""
        return bool(self.why_not()) or self.wanted() != self.model_id

    def looks(self):
        """How many descriptions every picture gets: the user's choice, or what this computer can do."""
        model = self.wanted()
        if not model:
            return 1
        seconds = self.lib.get_meta("seconds " + model)
        automatic = config.automatic_looks(float(seconds) if seconds else None)
        self.lib.set_meta("automatic", str(automatic))
        looks = config.load()["descriptions"] or automatic
        self.lib.set_meta("looks", str(looks))
        return looks

    def _took(self, seconds):
        """Remembers how long a description takes here, smoothed: the computer may be busy now."""
        key = "seconds " + self.model_id
        old = self.lib.get_meta(key)
        self.lib.set_meta(key, f"{float(old) * .8 + seconds * .2 if old else seconds:.1f}")

    def describe_next(self):
        """Makes one description. False when there is none to make, or the model does not work."""
        row = self.lib.next_to_describe(self.looks())
        if not row:
            return False
        n = 1 if row["state"] == NEW else row["looks"] + 1
        wanted = self.wanted()
        if self.model_id != wanted:
            self.close_model()
        if self.model is None:
            files = skai_vision.model_files(wanted)
            if not files:
                return False
            stamp = (wanted, max(f.stat().st_mtime for f in files))
            if self.model_failed == stamp:
                return False
            try:
                self.model, self.model_id, self.model_timed = vision.open_model(wanted), wanted, False
            except Exception as e:
                log.error("the vision model does not load: %s", e)
                self.model_failed = stamp
                self.lib.set_meta("status", "model error")
                return False
        if row["tries"] >= 2:           # the process died twice on this one
            if n == 1:
                self.lib.update(row["id"], state=FAILED)
            else:
                self.lib.add_look(row["id"], n)
            return True
        self.lib.update(row["id"], tries=row["tries"] + 1)
        self.lib.set_meta("status", "describing")
        image = pictures.load(row["path"], LOOK_SIDE)[0]
        if image is None:               # deleted or being replaced: the folder scan sorts it out
            return True
        began = time.time()
        try:
            text, tags, read = self.model.describe(image, self._stop, n)
        except vision.Stopped:          # not this picture's fault
            self.lib.update(row["id"], tries=row["tries"])
            self.close_model()
            return True
        except Exception as e:
            log.warning("not described: %s (%s)", row["path"], e)
            self.close_model()          # a new one starts for the next picture
            return True
        if self.model_timed:            # the first one also waits for the weights to load
            self._took(time.time() - began)
        self.model_timed = True
        if n > 1:
            said = [row["caption"]] + [x["text"] for x in self.lib.looks(row["id"])]
            new = text.casefold() not in [x.casefold() for x in said]
            self.lib.add_look(row["id"], n, text if new else "", tags if new else (), read)
            return True
        self.lib.update(row["id"], caption=text, tags=tags, read_text=read, tries=0,
                        state=DESCRIBED if text else FAILED)
        if text:
            self.write(self.lib.get(row["id"]))
        return True

    # ── words ──
    def get_dictionary(self):
        """With a vision model comes the dictionary of the user's language: the descriptions are in
        English. In a process of its own, because the big ones take minutes; again in an hour when the
        network was not there."""
        if self.dictionary is not None and self.dictionary.poll() is None:
            return
        language = translate.language()
        if words.missing(language) and time.time() > self.dictionary_at.get(language, 0) + 3600 and config.ai_enabled() and self.wanted():
            self.dictionary_at[language] = time.time()
            main = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "main.py")
            self.dictionary = subprocess.Popen([sys.executable, main, "--words", language], stdin=subprocess.DEVNULL)

    # ── meaning ──
    def embed_some(self, least=1):
        """Turns some descriptions into vectors, when there is an embedding model and at least `least`
        descriptions wait. False when there is nothing to do."""
        if time.time() > self.embedder_at + 60:
            self.embedder_at = time.time()
            self.embedder = meaning.model()
            if self.embedder and self.lib.get_meta("embedder") != self.embedder:
                self.lib.drop_vectors()     # another model: its numbers mean other things
                self.lib.set_meta("embedder", self.embedder)
        now = (self.embedder, self.lib.version(), self.lib.db.total_changes)
        if not self.embedder or now == self.embedded:
            return False
        rows = self.lib.without_vector(meaning.BATCH)
        if len(rows) < least:
            if not rows:
                self.embedded = now
            return False
        try:
            found = meaning.vectors(self.embedder, [text for _i, _n, text in rows])
        except meaning.Unavailable as e:
            log.warning("no vectors: %s", e)
            self.embedder = ""              # asked again in a minute
            return False
        self.lib.put_vectors([(i, n, *v) for (i, n, _text), v in zip(rows, found)])
        return True

    def write(self, row):
        """The description into the file, unless a person already wrote one there."""
        if row["user_text"] or not config.load()["write_metadata"] or not metadata.available():
            return
        with config.files_lock():
            self._write(self.lib.get(row["id"]))        # the gallery may have moved it meanwhile

    def _write(self, row):
        if row is None:
            return
        path = row["path"]
        try:
            st = os.stat(path)
        except OSError:
            return
        if (st.st_size, st.st_mtime_ns) != (row["size"], row["mtime"]):
            return                      # changed meanwhile: it will be read again first
        if not metadata.can_write(path) or not metadata.write(path, row["caption"]):
            self.lib.update(row["id"], written=NOT_WRITABLE)
            return
        st = os.stat(path)
        self.lib.update(row["id"], written=WRITTEN, ino=st.st_ino, size=st.st_size, mtime=st.st_mtime_ns)

    # ── the loop ──
    def run(self, app, once=False):
        def events(ms=0):
            if ms:
                loop = QEventLoop()
                QTimer.singleShot(ms, loop.quit)
                loop.exec()
            else:
                app.processEvents()

        next_scan, seen = 0, None
        while True:
            events()
            settings = config.load()
            # looks at once when the places changed, or when the gallery asks for it
            wanted = [settings[k] for k in ("where", "folders", "skip_folders", "min_side")] + [self.lib.get_meta("look")]
            if time.time() >= next_scan or wanted != seen:
                seen = wanted
                self.scan_all(events)
                self.read_details(events)
                next_scan = time.time() + RESCAN
                if metadata.available() and config.load()["write_metadata"]:
                    for row in self.lib.to_write():      # described when ExifTool was not there
                        self.write(row)
            now = time.time()
            for folder in [d for d, t in self.dirty.items() if now - t > SETTLE]:
                del self.dirty[folder]
                if os.path.isdir(folder):
                    self.scan_folder(folder)
                else:
                    self.lib.set_missing([r["id"] for r in self.lib.in_dir(folder).values()])
            for folder in self.recheck:
                self.dirty.setdefault(folder, now)
            self.recheck.clear()
            self.get_dictionary()
            why = self.why_not()
            if why not in ("off", "battery") and self.embed_some(1 if why else meaning.BATCH):
                continue
            if why:
                self.close_model()      # frees its memory
                self.lib.set_meta("status", why)
            elif self.describe_next():
                continue
            elif self.model is not None:
                self.close_model()
                self.lib.set_meta("status", "idle")
            elif self.lib.get_meta("status") in ("looking for pictures", "off", "engine off", "no model",
                                                    "battery", "memory", "describing"):
                self.lib.set_meta("status", "idle")
            if not why and self.embed_some():
                continue
            if once and not self.dirty:
                if self.dictionary is not None:
                    self.dictionary.wait()
                return
            events(2000)


def main(once=False):
    """One indexer per user: a second one ends at once."""
    config.CACHE.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s", stream=sys.stderr)
    lock = open(config.LOCK_FILE, "w")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        return 0
    os.nice(19)
    signal.signal(signal.SIGTERM, signal.SIG_DFL)
    signal.signal(signal.SIGINT, signal.SIG_DFL)
    app = QCoreApplication.instance() or QCoreApplication(sys.argv)
    library = Library()
    Indexer(library).run(app, once)
    return 0
