# Copyright (C) 2026 Enrico Miot (EndrX)
# Licensed under GNU GPL v3 or later — see the LICENSE file or <https://www.gnu.org/licenses/>
# SPDX-License-Identifier: GPL-3.0-or-later
"""The indexer: runs in the background, finds the pictures, looks at them one at a time.

It looks at the whole partition the home folder is on, except system folders, hidden folders, software
projects (a folder with .git) and icons. New pictures are noticed at once in the folders already seen
(inotify) and every half an hour everywhere. Finding is quick; looking takes a second per picture, so
it runs at the lowest priority, goes on from where it stopped, and waits while the laptop is on battery."""

import fcntl
import json
import logging
import os
import signal
import sys
import time

from PySide6.QtCore import QCoreApplication, QEventLoop, QFileSystemWatcher, QTimer

from . import config, grouping, metadata, pictures, sight
from .library import UNSEEN, Library

log = logging.getLogger("sk_images")

SYSTEM = {"/" + d for d in ("bin boot dev etc lib lib32 lib64 libx32 lost+found opt proc root run sbin snap sys "
                            "tmp usr var").split()}
SKIP_NAMES = {"node_modules", "__pycache__", "site-packages", "venv", "lost+found"}
RESCAN = 30 * 60        # seconds between two looks at everything
SETTLE = 3              # a file changed less than this many seconds ago may still be being written
BATCH = 8               # pictures looked at before it is written down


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
        self.eye = None
        self.failed = False             # the model does not load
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
                    rows.pop(moved[0]["path"], None)        # renamed in its folder: it is not gone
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
            elif not info["ours"] and info["text"] != row["user_text"]:    # ours: made by an older version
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
            if not same:                # else only its metadata changed: what was seen still holds
                values.update(taken=st.st_mtime, seen=UNSEEN, user_text="")
            image.save(str(pictures.thumb_file(image_id)), "JPEG", 85)
        elif not image:                 # width 0: judge_sizes() leaves it alone
            values.update(width=0, height=0)
        self.lib.update(image_id, **values)
        self.lib.set_meta("reading", "")
        return bool(values["shown"])

    # ── looking ──
    def why_not(self):
        """Why pictures are not looked at now, "" when they can be."""
        if not config.ai_enabled():
            return "off"
        if not config.load()["content"]:
            return "not wanted"
        if not sight.engine():
            return "no engine"
        if not sight.installed():
            self.failed = False
            return "no model"
        if self.failed:
            return "model error"
        if not config.load()["on_battery"] and not config.on_mains():
            return "battery"
        if self.eye is None and not config.memory_for(sight.MEMORY):
            return "memory"
        return ""

    def look_at_some(self):
        """Looks at some pictures. False when there are none left, or the model does not work."""
        rows = self.lib.unseen(BATCH)
        if not rows:
            return False
        if self.eye is None:
            try:
                self.eye = sight.Eye()
            except Exception as e:
                log.error("the model does not load: %s", e)
                self.failed = True
                return False
        self.lib.set_meta("status", "looking")
        found, unreadable = {}, []
        for r in rows:                  # the file itself: with the saved thumbnail it makes more mistakes
            image = pictures.load(r["path"], pictures.THUMB_SIDE)[0]
            if image is None and not os.path.exists(r["path"]):
                self.lib.set_missing([r["id"]])
            elif image is None:
                unreadable.append(r["id"])
            else:
                found[r["id"]] = self.eye.look(image)
        self.lib.set_seen(found, unreadable)
        return True

    def check_numbers(self):
        """The numbers of another model, or a lost file: every picture is looked at again."""
        if self.lib.get_meta("model") != sight.NAME or not self.lib.sight.path.exists():
            self.lib.see_again()
            self.lib.sight.path.unlink(missing_ok=True)
            self.lib.sight.path.touch(0o600)
            self.lib.set_meta("model", sight.NAME)

    # ── the loop ──
    def run(self, app, once=False):
        def events(ms=0):
            if ms:
                loop = QEventLoop()
                QTimer.singleShot(ms, loop.quit)
                loop.exec()
            else:
                app.processEvents()

        self.check_numbers()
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
            why = self.why_not()
            if why:
                self.eye = None         # frees its memory
                self.lib.set_meta("status", why)
            elif self.look_at_some():
                continue
            else:
                self.eye = None
                self.lib.set_meta("status", "model error" if self.failed else "idle")
            if once and not self.dirty:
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
