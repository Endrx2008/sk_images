# Copyright (C) 2026 Enrico Miot (EndrX)
# Licensed under GNU GPL v3 or later — see the LICENSE file or <https://www.gnu.org/licenses/>
# SPDX-License-Identifier: GPL-3.0-or-later
"""Moving, copying, renaming and trashing the real files. Always in this order:

1. make_plan(): where every file would go, and what speaks against it. Nothing is touched.
2. The user looks at the plan and confirms (organize_ui.py).
3. run(): every file is checked again, written down in the library, then moved. It never writes over a file.
4. undo(): takes everything back, also after a crash in the middle.

No file is ever deleted here: what goes away goes to the trash of the system."""

import ctypes
import errno
import hashlib
import json
import os
import re
import shutil
import stat
import time
from dataclasses import dataclass, field

from . import config, grouping, pictures
from .i18n import t

MOVE, COPY, RENAME, TRASH = "move", "copy", "rename", "trash"
OK, SKIP, PROBLEM = "ok", "skip", "problem"
RAW = {".cr2", ".cr3", ".nef", ".arw", ".dng", ".orf", ".rw2", ".raf", ".pef", ".srw"}
COMPANIONS = RAW | {".xmp", ".aae", ".thm", ".mov", ".mp4"}
RESERVE = 200 * 10**6           # bytes to leave free on the disk that receives copies
SYSTEM = {"bin", "boot", "dev", "etc", "lib", "lib32", "lib64", "libx32", "lost+found", "opt", "proc", "root",
          "sbin", "snap", "sys", "tmp", "usr", "var"}
_BAD = re.compile(r'[\x00-\x1f\x7f<>:"\\|?*]')          # also what Windows disks do not accept
_TOKEN = re.compile(r"\{(\w+)\}")
FOLDER_TOKENS = ("year", "month", "day", "event", "name", "content", "camera", "type", "format", "group")
NAME_TOKENS = ("original", "date", "time", "number", "name", "camera", "content")


@dataclass
class Item:
    image: int                  # id in the library, 0 = not in it
    src: str
    dst: str
    folder: str                 # the folder of the pattern, before the user renamed it
    size: int
    mtime: int                  # seconds
    state: str = OK
    why: str = ""
    extra: list = field(default_factory=list)       # [(from, to)] files that go along

    def files(self):
        return [(self.image or None, self.src, self.dst)] + [(None, a, b) for a, b in self.extra]


@dataclass
class Plan:
    kind: str
    base: str
    items: list = field(default_factory=list)
    errors: list = field(default_factory=list)      # reasons why nothing can be done
    warnings: list = field(default_factory=list)

    def todo(self):
        return [i for i in self.items if i.state == OK]

    def folders(self):
        """{folder: [items]} in the order of their names."""
        out = {}
        for i in sorted(self.items, key=lambda i: (i.folder.casefold(), i.src.casefold())):
            out.setdefault(i.folder, []).append(i)
        return out


# ── names ──
def clean(text, limit=120):
    """A name that every disk accepts; "" when nothing is left."""
    text = _BAD.sub("-", str(text).replace("/", "-")).strip().lstrip(".").strip().rstrip(". ")
    while len(text.encode()) > limit:
        text = text[:-1]
    return text.rstrip(". ")


def clean_path(text):
    """A folder below the base: the parts cleaned, no way up."""
    return "/".join(p for p in (clean(p) for p in str(text).split("/")) if p)


def bad_pattern(pattern, allowed):
    """What is wrong with a pattern, "" when nothing is."""
    unknown = [m for m in _TOKEN.findall(pattern) if m not in allowed]
    if unknown:
        return t("Unknown word in the pattern: {word}", word="{" + unknown[0] + "}")
    if "{" in _TOKEN.sub("", pattern) or "}" in _TOKEN.sub("", pattern):
        return t("A bracket is not closed in the pattern")
    return ""


def facts(rows, needed, groups=None, hours=6):
    """{id(row): {token: text}} for the tokens that are needed."""
    out = {}
    for r in rows:
        when = time.localtime(r["taken"])
        out[id(r)] = {"year": time.strftime("%Y", when), "month": time.strftime("%m", when),
                      "day": time.strftime("%d", when), "date": time.strftime("%Y-%m-%d", when),
                      "time": time.strftime("%H%M%S", when), "camera": r["camera"] or t("Unknown camera"),
                      "type": grouping.kind_title(grouping.kind(r)), "format": grouping.file_format(r),
                      "name": grouping.name_group(r["name"]), "group": t("Other"),
                      "original": os.path.splitext(r["name"])[0]}
    if "event" in needed:
        for first, last, rs in grouping.events(rows, hours):
            for r in rs:
                out[id(r)]["event"] = grouping.event_title(first, last)
    if "content" in needed:
        for title, rs in grouping.by_content(rows, once=True):
            for r in rs:
                out[id(r)]["content"] = title
    if "group" in needed:
        by_path = {r["path"]: r for r in rows}
        for title, rs in reversed(groups or []):        # in more groups: the first one counts
            for r in rs:
                if r["path"] in by_path:
                    out[id(by_path[r["path"]])]["group"] = title.replace("/", "-")
    return out


# ── the plan ──
def digest(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while block := f.read(1 << 20):
            h.update(block)
    return h.hexdigest()


def same_content(a, b):
    try:
        return os.path.getsize(a) == os.path.getsize(b) and digest(a) == digest(b)
    except OSError:
        return False


def _existing(path):
    while not os.path.isdir(path):
        path = os.path.dirname(path)
    return path


def bad_destination(base):
    """(error, warning) about a folder that should receive pictures."""
    if not os.path.isabs(base):
        return t("Choose a destination folder"), ""
    real = os.path.realpath(base)
    parts = real.split("/")[1:]
    if parts[0] in SYSTEM or parts[0] == "run" and parts[1:2] != ["media"] or real == "/":
        return t("{folder} belongs to the system: choose another folder", folder=base), ""
    there = _existing(real)
    if os.path.lexists(real) and not os.path.isdir(real):
        return t("{folder} is not a folder", folder=base), ""
    if not os.access(there, os.W_OK | os.X_OK):
        return t("You can't write in {folder}", folder=there), ""
    if any(p.startswith(".") for p in parts):
        return "", t("The destination is hidden: the gallery does not look there")
    up = there
    while up != "/":
        if os.path.lexists(os.path.join(up, ".git")) or os.path.lexists(os.path.join(up, ".nomedia")):
            return "", t("The gallery does not look into {folder} (a software project, or .nomedia)", folder=up)
        up = os.path.dirname(up)
    return "", ""


def _companions(path, cache, pictures_moving):
    folder, name = os.path.split(path)
    if folder not in cache:
        names = {}
        try:
            for n in os.listdir(folder):
                stem, ext = os.path.splitext(n)
                if ext.lower() in COMPANIONS:
                    names.setdefault(stem, []).append(n)
        except OSError:
            pass
        cache[folder] = names
    stem = os.path.splitext(name)[0]
    found = [(n, stem) for n in cache[folder].get(stem, [])] + [
        (n, name) for n in cache[folder].get(name, []) if n.lower().endswith(".xmp")]
    return [(os.path.join(folder, n), n[len(s):], s == name) for n, s in found
            if os.path.join(folder, n) not in pictures_moving]


def make_plan(rows, kind, base="", folder_pattern="", name_pattern="{original}", conflict="number", companions=True,
              groups=None, hours=6, renamed=None, known=None, name="", cancelled=lambda: False):
    """Where every picture goes. kind RENAME: every one stays in its folder.
    renamed: {folder of the pattern: name the user gave it}; known: {size: [paths]} of pictures the
    library has already (an import leaves them out); name: the new name of a single picture, as it is."""
    base = os.path.normpath(base) if base else ""
    plan = Plan(kind, base)
    wrong = bad_pattern(name_pattern, NAME_TOKENS)
    if kind != RENAME:
        wrong = wrong or bad_pattern(folder_pattern, FOLDER_TOKENS)
        error, warning = bad_destination(base)
        plan.errors += [error] if error else []
        plan.warnings += [warning] if warning else []
    if wrong:
        plan.errors.append(wrong)
    if plan.errors:
        return plan
    renamed = renamed or {}
    needed = set(_TOKEN.findall(folder_pattern + name_pattern))
    about = facts(rows, needed, groups, hours)
    taken, cache, numbers = set(), {}, {}
    moving = {r["path"] for r in rows}
    space = {}

    def fill(pattern, r):
        return _TOKEN.sub(lambda m: str(about[id(r)].get(m[1], "")).replace("/", "-"), pattern)

    for r in sorted(rows, key=lambda r: (r["taken"], r["name"])):
        if cancelled():
            return plan
        src = r["path"]
        here = os.path.dirname(src)
        folder = here if kind == RENAME else clean_path(fill(folder_pattern, r))
        target = here if kind == RENAME else os.path.join(base, clean_path(renamed.get(folder, folder)))
        ext = os.path.splitext(r["name"])[1]
        numbers[target] = numbers.get(target, 0) + 1
        about[id(r)]["number"] = f"{numbers[target]:03d}"
        # an unchanged name stays exactly as it is, even one that Windows would not accept
        stem = name or (os.path.splitext(r["name"])[0] if name_pattern == "{original}"
                else clean(fill(name_pattern, r).replace("/", "-"), 180) or os.path.splitext(r["name"])[0])
        item = Item(r["id"], src, os.path.join(target, stem + ext), folder, r["size"], r["mtime"] // 10**9)
        plan.items.append(item)
        try:
            st = os.lstat(src)
        except OSError:
            item.state, item.why = PROBLEM, t("the file is not there any more")
            continue
        item.size, item.mtime = st.st_size, st.st_mtime_ns // 10**9
        if not stat.S_ISREG(st.st_mode):
            item.state, item.why = PROBLEM, t("it is a link, not a file")
        elif kind == COPY and not os.access(src, os.R_OK):
            item.state, item.why = PROBLEM, t("you can't read it")
        elif kind != COPY and not os.access(here, os.W_OK | os.X_OK):
            item.state, item.why = PROBLEM, t("you can't take files out of its folder")
        elif item.dst == src:
            item.state, item.why = SKIP, t("already in its place")
            taken.add(src.casefold())
        elif known is not None and any(same_content(src, p) for p in known.get(st.st_size, ()) if p != src):
            item.state, item.why = SKIP, t("already in the gallery")
        if item.state != OK:
            continue
        beside = _companions(src, cache, moving) if companions else []
        root, n = os.path.join(target, stem), 1
        while True:
            now = root if n == 1 else f"{root} ({n})"
            goes = [(src, now + ext)] + [(a, now + (ext if whole else "") + tail) for a, tail, whole in beside]
            busy = [b for a, b in goes if b.casefold() in taken or b != a and os.path.lexists(b)
                    and not (b.casefold() == a.casefold() and os.path.samefile(a, b))]
            if now + ext == src:
                item.state, item.why = SKIP, t("already in its place")
                break
            if not busy:
                break
            if n == 1 and os.path.isfile(now + ext) and same_content(src, now + ext):
                item.state, item.why = SKIP, t("the same picture is already there")
                break
            if conflict == "skip":
                item.state, item.why = SKIP, t("another file there has the same name")
                break
            n += 1
        if item.state != OK:
            continue
        item.dst, item.extra = goes[0][1], goes[1:]
        if len(os.path.basename(item.dst).encode()) > 250:
            item.state, item.why = PROBLEM, t("the new name is too long")
            continue
        for _a, b in goes:
            taken.add(b.casefold())
        for a, _b in item.extra:                # used once: IMG_1.jpg and IMG_1.heic share one .xmp
            moving.add(a)
        if kind == COPY or os.stat(here).st_dev != os.stat(_existing(target)).st_dev:
            try:
                size = sum(os.path.getsize(a) for a, _b in goes)
            except OSError:
                size = item.size
            space[_existing(target)] = space.get(_existing(target), 0) + size
    need = {}
    for where, size in space.items():
        device = os.stat(where).st_dev
        need[device] = (where, need.get(device, (where, 0))[1] + size)
    for where, size in need.values():
        if shutil.disk_usage(where).free < size + RESERVE:
            plan.errors.append(t("Not enough free space in {folder}: {size} are needed", folder=where,
                                 size=pictures.human(size)))
    return plan


def rows_of_folder(folder, cancelled=lambda: False):
    """The pictures of a folder that is not in the library (a camera, a phone, a USB stick), as rows
    that make_plan() takes."""
    from . import metadata
    from .indexer import walk
    rows = []
    for where, files in walk(folder):
        if cancelled():
            return []
        for path in files:
            st = os.stat(path)
            name = os.path.basename(path)
            rows.append({"id": 0, "path": path, "dir": where, "name": name, "size": st.st_size,
                         "mtime": st.st_mtime_ns, "camera": "", "labels": "[]", "tags": "[]",
                         "taken": grouping.date_in_name(name, st.st_mtime) or st.st_mtime})
    info = metadata.read([r["path"] for r in rows])
    for r in rows:
        found = info.get(r["path"])
        if found:
            r.update(camera=found["camera"], taken=found["taken"] or r["taken"], labels=json.dumps(found["labels"]))
    return rows


# ── one file ──
_libc = ctypes.CDLL(None, use_errno=True)


def rename_new(src, dst):
    """Renames, and fails when dst exists (os.rename would write over it)."""
    try:
        call = _libc.renameat2
    except AttributeError:
        call = None
    if call is not None:
        if call(-100, os.fsencode(src), -100, os.fsencode(dst), 1) == 0:     # AT_FDCWD, RENAME_NOREPLACE
            return
        e = ctypes.get_errno()
        if e not in (errno.ENOSYS, errno.EINVAL):
            raise OSError(e, os.strerror(e), dst)
    if os.path.lexists(dst):                    # a file system that does not know the flag
        raise FileExistsError(errno.EEXIST, os.strerror(errno.EEXIST), dst)
    os.rename(src, dst)


def _part(dst):
    folder, name = os.path.split(dst)
    return os.path.join(folder, ".sk-" + hashlib.sha1(os.fsencode(name)).hexdigest()[:16] + ".part")


def copy_new(src, dst):
    """Copies under a hidden name, reads the copy back and compares it, then gives it its name."""
    part = _part(dst)
    if os.path.lexists(part):                   # left by a crash
        os.unlink(part)
    try:
        h = hashlib.sha256()
        with open(src, "rb") as a, open(part, "xb") as b:
            while block := a.read(1 << 20):
                h.update(block)
                b.write(block)
            b.flush()
            os.fsync(b.fileno())
            if hasattr(os, "posix_fadvise"):    # read it back from the disk, not from the memory
                os.posix_fadvise(b.fileno(), 0, 0, os.POSIX_FADV_DONTNEED)
        if digest(part) != h.hexdigest():
            raise OSError(errno.EIO, t("the copy is not equal to the original"), dst)
        try:
            shutil.copystat(src, part)
        except OSError:
            st = os.stat(src)
            os.utime(part, ns=(st.st_atime_ns, st.st_mtime_ns))
        rename_new(part, dst)
    except BaseException:
        if os.path.lexists(part):
            os.unlink(part)
        raise


def move_new(src, dst):
    try:
        rename_new(src, dst)
    except OSError as e:
        if e.errno != errno.EXDEV:
            raise
        copy_new(src, dst)                      # another disk
        try:
            os.unlink(src)
        except OSError:
            os.unlink(dst)                      # the original can't go away: then no copy either
            raise


def make_folders(path):
    """Like makedirs; returns the folders that were not there, the outer ones first."""
    made = []
    while not os.path.isdir(path):
        made.insert(0, path)
        path = os.path.dirname(path)
    for p in made:
        os.mkdir(p)
    return made


# ── doing it ──
@dataclass
class Result:
    op: int
    done: int = 0
    failed: list = field(default_factory=list)      # [(path, why)]
    stopped: bool = False


def _reason(e):
    return e.strerror or str(e) if isinstance(e, OSError) else str(e)


def _finish(lib, op, result):
    state = "done" if result.done else "nothing"
    lib.set_operation(op, state=state)
    return result


def run(lib, plan, title, remove_empty=False, progress=lambda n, total: None, cancelled=lambda: False):
    """Does what the plan says. A file that changed since the plan was made is left alone. When a
    picture fails, the files that go along with it stay too."""
    if plan.errors:
        raise ValueError(plan.errors[0])
    todo = plan.todo()
    moves = [(f, n) for i in todo for n, f in enumerate(i.files())]
    op = lib.begin_operation(plan.kind, title, [f for f, _n in moves])
    result, made, at = Result(op), [], 0
    do = copy_new if plan.kind == COPY else move_new
    for count, item in enumerate(todo):
        progress(count, len(todo))
        first, at = at, at + 1 + len(item.extra)
        if cancelled():
            result.stopped = True
            break
        try:
            with config.files_lock():
                st = os.lstat(item.src)
                if not stat.S_ISREG(st.st_mode) or st.st_mtime_ns // 10**9 != item.mtime:
                    raise OSError(errno.ESTALE, t("it changed in the meantime"))
                new = make_folders(os.path.dirname(item.dst))
                if new:
                    made += new
                    lib.set_operation(op, folders=made)
                lib.set_move(op, first, state="doing")
                do(item.src, item.dst)
                lib.set_move(op, first, state="done")
                if item.image and plan.kind != COPY:
                    lib.moved(item.image, item.dst)
            result.done += 1
        except OSError as e:
            lib.set_move(op, first, state="failed", why=_reason(e))
            result.failed.append((item.src, _reason(e)))
            continue
        for n, (src, dst) in enumerate(item.extra, first + 1):
            try:
                lib.set_move(op, n, state="doing")
                do(src, dst)
                lib.set_move(op, n, state="done")
            except OSError as e:
                lib.set_move(op, n, state="failed", why=_reason(e))
                result.failed.append((src, _reason(e)))
    progress(len(todo), len(todo))
    if remove_empty and plan.kind == MOVE:
        _remove_empty({os.path.dirname(i.src) for i in todo})
    return _finish(lib, op, result)


def _remove_empty(folders):
    from PySide6.QtCore import QStandardPaths
    keep = {os.path.expanduser("~")} | {
        os.path.normpath(p) for where in QStandardPaths.StandardLocation for p in QStandardPaths.standardLocations(where)}
    for folder in sorted(folders, key=len, reverse=True):
        if folder not in keep and not os.path.ismount(folder):
            try:
                os.rmdir(folder)                # the system refuses when anything is in it
            except OSError:
                pass


def to_trash(path):
    """Where the file is in the trash; None when the trash did not take it."""
    from PySide6.QtCore import QFile
    f = QFile(path)                     # the static moveToTrash() of PySide does not say where it went
    if not os.path.lexists(path) or not f.moveToTrash():
        return None
    return f.fileName() if f.fileName() != path else ""


def trash(lib, rows, title, progress=lambda n, total: None, cancelled=lambda: False):
    """To the trash of the system, from where they come back with undo() or with the file manager."""
    op = lib.begin_operation(TRASH, title, [(r["id"] or None, r["path"], "") for r in rows])
    result = Result(op)
    for n, r in enumerate(rows):
        progress(n, len(rows))
        if cancelled():
            result.stopped = True
            break
        with config.files_lock():
            where = to_trash(r["path"])
        if where is not None:
            lib.set_move(op, n, state="done", dst=where)
            if r["id"]:
                lib.set_missing([r["id"]])
            result.done += 1
        else:
            why = t("the trash did not take it")
            lib.set_move(op, n, state="failed", why=why)
            result.failed.append((r["path"], why))
    progress(len(rows), len(rows))
    return _finish(lib, op, result)


def undo(lib, op, progress=lambda n, total: None):
    """Takes an operation back, the last file first. What can't go back stays where it is."""
    info = lib.operation(op)
    rows = [m for m in lib.moves(op) if m["state"] in ("done", "doing")]
    result = Result(op)
    for n, m in enumerate(reversed(rows)):
        progress(n, len(rows))
        src, dst = m["src"], m["dst"]
        try:
            with config.files_lock():
                if dst and os.path.lexists(_part(dst)):
                    os.unlink(_part(dst))
                if m["state"] == "doing" and not (os.path.lexists(dst) and not os.path.lexists(src)):
                    lib.set_move(op, m["n"], state="undone")     # it had not begun
                    continue
                if info["kind"] == COPY:
                    _drop_copy(src, dst)
                else:
                    if not dst or not os.path.lexists(dst):
                        raise OSError(errno.ENOENT, t("it is not there any more"))
                    if os.path.lexists(src):
                        raise OSError(errno.EEXIST, t("another file took its place"))
                    make_folders(os.path.dirname(src))
                    move_new(dst, src)
                    if info["kind"] == TRASH:
                        _forget_trashed(dst)
                    if m["image"] and lib.get(m["image"]):
                        lib.moved(m["image"], src)
            lib.set_move(op, m["n"], state="undone")
            result.done += 1
        except OSError as e:
            lib.set_move(op, m["n"], why=_reason(e))
            result.failed.append((dst or src, _reason(e)))
    progress(len(rows), len(rows))
    for folder in reversed(json.loads(info["folders"])):
        try:
            os.rmdir(folder)
        except OSError:
            pass
    lib.set_operation(op, state="partly undone" if result.failed else "undone")
    return result


def _drop_copy(src, dst):
    """The copy goes to the trash, when it still is only a copy."""
    if not os.path.lexists(dst):
        return
    if not same_content(src, dst):
        raise OSError(errno.ESTALE, t("the copy or the original changed: the copy stays"))
    if to_trash(dst) is None:
        raise OSError(errno.EIO, t("the trash did not take it"))


def _forget_trashed(path):
    """The note about a file that came back from the trash (…/Trash/files/x -> …/Trash/info/x.trashinfo)."""
    files, name = os.path.split(path)
    if os.path.basename(files) == "files":
        try:
            os.unlink(os.path.join(os.path.dirname(files), "info", name + ".trashinfo"))
        except OSError:
            pass


def close_interrupted(lib):
    """At start: an operation that a crash cut is marked, so the history offers to undo it."""
    for o in lib.operations():
        if o["state"] == "running" and time.time() - o["time"] > 5:
            lib.set_operation(o["id"], state="interrupted")
