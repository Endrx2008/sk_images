# Copyright (C) 2026 Enrico Miot (EndrX)
# Licensed under GNU GPL v3 or later — see the LICENSE file or <https://www.gnu.org/licenses/>
# SPDX-License-Identifier: GPL-3.0-or-later
"""Groups, and everything that touches the real files: plan, move, copy, trash, undo."""

import errno
import os
import shutil
import sqlite3
import sys
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))

from test_sk_images import Base, picture  # noqa: E402

from sk_images import config, grouping, i18n, library, metadata, organizer  # noqa: E402
from sk_images.organizer import COPY, MOVE, OK, PROBLEM, RENAME, SKIP  # noqa: E402


def when(text):
    return time.mktime(time.strptime(text, "%Y-%m-%d %H:%M"))


class Disk(Base):
    def setUp(self):
        super().setUp()
        i18n.use("en")
        self.patch(organizer, "SYSTEM", organizer.SYSTEM - {"tmp", "var"})
        self.out = str(self.root / "sorted")
        self.shades = iter(range(1, 99))

    def put(self, name, date="2026-07-04 10:00"):
        n = next(self.shades)
        path = picture(self.root / name, colour=f"#{n * 2:02x}8040", step=20 + n)
        os.utime(path, (when(date), when(date)))
        return path

    def rows(self):
        self.ix.scan_all()
        return self.lib.all()

    def plan(self, rows=None, kind=MOVE, pattern="{year}/{month}", **more):
        return organizer.make_plan(self.rows() if rows is None else rows, kind, self.out, pattern, **more)

    def tree(self, top=None):
        top = Path(top or self.root)
        return sorted(str(p.relative_to(top)) for p in top.rglob("*") if p.is_file())


class Plans(Disk):
    def test_nothing_is_touched(self):
        self.put("a.jpg")
        before = self.tree()
        plan = self.plan()
        self.assertEqual([i.dst for i in plan.todo()], [self.out + "/2026/07/a.jpg"])
        self.assertEqual(self.tree(), before)
        self.assertFalse(os.path.exists(self.out))

    def test_same_names(self):
        self.put("x/a.jpg")
        self.put("y/a.jpg")
        self.put("z/a.jpg")
        shutil.copy2(self.root / "x/a.jpg", self.root / "w.jpg")
        os.makedirs(self.out + "/2026/07")
        shutil.copy2(self.root / "x/a.jpg", self.out + "/2026/07/a.jpg")
        rows = [r for r in self.rows() if not r["path"].startswith(self.out)]
        plan = self.plan(rows)
        self.assertEqual(sorted(os.path.basename(i.dst) for i in plan.todo()), ["a (2).jpg", "a (3).jpg", "w.jpg"])
        self.assertEqual([i.why for i in plan.items if i.state == SKIP], ["the same picture is already there"])
        plan = self.plan(rows, conflict="skip")
        self.assertEqual([os.path.basename(i.dst) for i in plan.todo()], ["w.jpg"])

    def test_wrong_patterns_and_places(self):
        self.put("a.jpg")
        rows = self.rows()
        for pattern in ("{nope}", "{year", "year}"):
            self.assertTrue(self.plan(rows, pattern=pattern).errors, pattern)
        for base in ("", "relative", "/", "/usr/share/x", "/etc", "/run/user/1000/x"):
            self.assertTrue(organizer.make_plan(rows, MOVE, base, "{year}").errors, base)
        (self.root / "p/.git").mkdir(parents=True)
        self.assertTrue(organizer.make_plan(rows, MOVE, str(self.root / "p/q"), "{year}").warnings)
        self.assertTrue(organizer.make_plan(rows, MOVE, str(self.root / ".h"), "{year}").warnings)

    def test_no_way_out_of_the_base(self):
        self.put("a.jpg")
        rows = self.rows()
        self.lib.update(rows[0]["id"], camera="../../../etc", labels=["../up"])
        for pattern in ("{camera}", "../../{content}", "/etc/{camera}", "{group}"):
            for i in self.plan(self.lib.all(), pattern=pattern, groups=[("../..", rows)]).items:
                self.assertTrue(os.path.realpath(i.dst).startswith(self.out), i.dst)

    def test_names(self):
        self.assertEqual(organizer.clean('.a:b?/"c" . '), "a-b---c-")
        self.assertLessEqual(len(organizer.clean("è" * 300).encode()), 120)
        self.put("b.jpg", "2026-07-05 10:00")
        self.put("a.JPG", "2026-07-06 10:00")
        plan = self.plan(kind=RENAME, name_pattern="sea {date} {number}")
        self.assertEqual([os.path.basename(i.dst) for i in plan.todo()],
                         ["sea 2026-07-05 001.jpg", "sea 2026-07-06 002.JPG"])

    def test_no_space(self):
        self.put("a.jpg")
        self.patch(organizer.shutil, "disk_usage", lambda _p: mock.Mock(free=10))
        self.assertFalse(self.plan().errors)            # the same disk: a move takes no space
        self.assertTrue(self.plan(kind=COPY).errors)

    def test_links_and_locked_folders(self):
        self.put("a/a.jpg")
        self.put("b/b.jpg")
        rows = self.rows()
        os.rename(self.root / "a/a.jpg", self.root / "a/real.jpg")
        os.symlink("real.jpg", self.root / "a/a.jpg")
        os.chmod(self.root / "b", 0o500)
        self.addCleanup(os.chmod, self.root / "b", 0o700)
        want = {PROBLEM} if os.getuid() else {PROBLEM, OK}
        self.assertEqual({i.state for i in self.plan(rows).items}, want)


class Moving(Disk):
    def test_move_and_undo(self):
        for n in "ab":
            self.put(f"in/{n}.jpg")
        (self.root / "in/a.xmp").write_text("edits")
        (self.root / "in/b.jpg.xmp").write_text("edits")
        rows = self.rows()
        album = self.lib.create_album("Sea")
        self.lib.add_to_album(album, [r["id"] for r in rows])
        before = self.tree()
        plan = self.plan()
        result = organizer.run(self.lib, plan, "test", remove_empty=True)
        self.assertEqual((result.done, result.failed), (2, []))
        self.assertEqual(self.tree(), ["sorted/2026/07/a.jpg", "sorted/2026/07/a.xmp", "sorted/2026/07/b.jpg",
                                       "sorted/2026/07/b.jpg.xmp"])
        self.assertFalse((self.root / "in").exists())
        self.assertEqual({r["dir"] for r in self.lib.album(album)}, {self.out + "/2026/07"})
        self.ix.scan_all()                      # the indexer finds nothing new
        self.assertEqual({r["id"] for r in self.lib.all()}, {r["id"] for r in rows})
        back = organizer.undo(self.lib, result.op)
        self.assertEqual((back.done, back.failed), (4, []))
        self.assertEqual(self.tree(), before)
        self.assertFalse(os.path.exists(self.out))
        self.assertEqual({r["dir"] for r in self.lib.album(album)}, {str(self.root / "in")})
        self.assertEqual(self.lib.operation(result.op)["state"], "undone")
        self.assertEqual(organizer.undo(self.lib, result.op).done, 0)

    def test_never_over_a_file(self):
        a = self.put("a.jpg")
        plan = self.plan()
        dst = Path(plan.todo()[0].dst)
        dst.parent.mkdir(parents=True)
        dst.write_text("appeared after the plan")
        result = organizer.run(self.lib, plan, "test")
        self.assertEqual((result.done, len(result.failed)), (0, 1))
        self.assertEqual(dst.read_text(), "appeared after the plan")
        self.assertTrue(os.path.exists(a))
        with mock.patch.object(organizer, "_libc", mock.Mock(spec=[])):     # without renameat2
            with self.assertRaises(FileExistsError):
                organizer.rename_new(a, str(dst))

    def test_changed_after_the_plan(self):
        a = self.put("a.jpg")
        plan = self.plan()
        os.utime(a, (5, 5))
        self.assertEqual(len(organizer.run(self.lib, plan, "test").failed), 1)
        self.assertTrue(os.path.exists(a))

    def test_other_disk(self):
        a = self.put("a.jpg")
        data, real = Path(a).read_bytes(), organizer.rename_new

        def rename(src, dst):
            if os.path.dirname(src) != os.path.dirname(dst):
                raise OSError(errno.EXDEV, "other disk")
            real(src, dst)
        plan = self.plan()
        with mock.patch.object(organizer, "rename_new", rename):
            result = organizer.run(self.lib, plan, "test")
            self.assertEqual(result.done, 1)
            self.assertEqual(self.tree(), ["sorted/2026/07/a.jpg"])
            self.assertEqual(Path(plan.todo()[0].dst).read_bytes(), data)
            self.assertEqual(int(os.stat(plan.todo()[0].dst).st_mtime), int(when("2026-07-04 10:00")))
            self.ix.scan_all()
            self.assertEqual(len(self.lib.all()), 1)
            organizer.undo(self.lib, result.op)
            self.assertEqual(self.tree(), ["a.jpg"])
            with mock.patch.object(organizer, "digest", lambda _p: "different"):    # a disk that lies
                plan = self.plan()
                self.assertEqual(len(organizer.run(self.lib, plan, "test").failed), 1)
        self.assertEqual(self.tree(), ["a.jpg"])

    def test_stop_and_crash(self):
        for n in "abc":
            self.put(f"{n}.jpg")
        plan, seen = self.plan(), []
        result = organizer.run(self.lib, plan, "test", cancelled=lambda: len(seen) >= 1 or seen.append(1))
        self.assertEqual((result.done, result.stopped), (1, True))
        organizer.undo(self.lib, result.op)
        self.assertEqual(self.tree(), ["a.jpg", "b.jpg", "c.jpg"])

        with mock.patch.object(self.lib, "moved", side_effect=KeyboardInterrupt):   # dies after the first move
            with self.assertRaises(KeyboardInterrupt):
                organizer.run(self.lib, self.plan(), "crash")
        op = self.lib.operations()[0]["id"]
        self.lib.set_operation(op, time=5)
        organizer.close_interrupted(self.lib)
        self.assertEqual(self.lib.operation(op)["state"], "interrupted")
        organizer.undo(self.lib, op)
        self.assertEqual(self.tree(), ["a.jpg", "b.jpg", "c.jpg"])

    def test_undo_when_the_place_is_taken(self):
        a = self.put("a.jpg")
        result = organizer.run(self.lib, self.plan(), "test")
        Path(a).write_text("new")
        back = organizer.undo(self.lib, result.op)
        self.assertEqual((back.done, len(back.failed)), (0, 1))
        self.assertEqual(Path(a).read_text(), "new")
        self.assertEqual(self.lib.operation(result.op)["state"], "partly undone")
        os.remove(a)
        self.assertEqual(organizer.undo(self.lib, result.op).done, 1)

    def test_copy_and_import(self):
        self.put("a.jpg")
        result = organizer.run(self.lib, self.plan(kind=COPY), "test")
        self.assertEqual(self.tree(), ["a.jpg", "sorted/2026/07/a.jpg"])
        self.assertEqual(self.lib.all()[0]["path"], str(self.root / "a.jpg"))
        stick = self.tmp / "stick"
        shutil.copytree(self.root, stick / "DCIM")
        self.put("../stick/DCIM/IMG_20250102_101500.jpg", "2026-01-01 10:00")
        known = {}
        for r in self.lib.all():
            known.setdefault(r["size"], []).append(r["path"])
        plan = organizer.make_plan(organizer.rows_of_folder(str(stick)), COPY, self.out, "{year}", known=known)
        self.assertEqual([i.dst for i in plan.todo()], [self.out + "/2025/IMG_20250102_101500.jpg"])
        self.assertEqual(len(plan.items), 3)
        self.assertTrue(result.op)

    def test_trash_and_back(self):
        a = self.put("a.jpg")
        home = self.tmp / "home"            # the real trash of Qt, in a home folder of its own
        home.mkdir()
        with mock.patch.dict(os.environ, {"XDG_DATA_HOME": str(home)}):
            result = organizer.trash(self.lib, self.rows(), "test")
        self.assertEqual((result.done, len(self.lib.all()), os.path.exists(a)), (1, 0, False))
        where = self.lib.moves(result.op)[0]["dst"]
        self.assertTrue(where.startswith(str(home)) and os.path.exists(where), where)
        organizer.undo(self.lib, result.op)
        self.assertTrue(os.path.exists(a))
        self.assertEqual(len(self.lib.all()), 1)
        self.assertEqual([p for p in home.rglob("*") if p.is_file()], [])       # no note left behind

    def test_old_row_at_the_destination(self):
        old = self.put("sorted/2026/07/a.jpg")
        self.rows()
        os.remove(old)
        self.ix.scan_all()
        self.put("a.jpg")
        result = organizer.run(self.lib, self.plan(), "test")
        self.assertEqual((result.done, self.names()), (1, ["a.jpg"]))


class Groups(Disk):
    def test_dates_in_names(self):
        for name, date in (("IMG_20260704_101112.jpg", "2026-07-04 10:11"), ("2026-07-04.png", "2026-07-04 12:00"),
                           ("Screenshot from 2026-07-04 10-11-12.png", "2026-07-04 10:11"),
                           ("IMG-20260704-WA0001.jpg", "2026-07-04 12:00"), ("Schermata del 2026-07-04 10-11-12.png",
                                                                             "2026-07-04 10:11")):
            self.assertEqual(int(grouping.date_in_name(name)) // 60, int(when(date)) // 60, name)
        for name in ("IMG_2031.jpg", "20261345.jpg", "20260231.jpg", "1234202607041.jpg", "5551234567.jpg", "x.jpg"):
            self.assertIsNone(grouping.date_in_name(name), name)

    def test_rules(self):
        self.put("Screenshot 1.png", "2026-07-01 10:00")
        self.put("IMG-20260701-WA0003.jpg", "2026-07-01 13:00")
        self.put("sea 1.jpg", "2026-08-01 23:00")
        self.put("sea 2.jpg", "2026-08-02 02:00")
        rows = self.rows()
        got = {r: [(t, len(g)) for t, g in grouping.group(rows, r)] for r in grouping.RULES}
        self.assertEqual(got["event"], [("2026-08-01 - 2026-08-02", 2), ("2026-07-01", 2)])
        self.assertEqual(got["month"], [("2026-08", 2), ("2026-07", 2)])
        self.assertEqual(sorted(got["type"]), [("From chats", 1), ("Other pictures", 2), ("Screenshots", 1)])
        self.assertEqual(sorted(got["format"]), [("JPEG", 3), ("PNG", 1)])
        self.assertIn(("sea", 2), got["name"])

    def test_content_once(self):
        rows = [{"labels": a, "tags": b} for a, b in (("[]", '["dog","sea"]'), ("[]", '["dog"]'),
                                                      ('["sea"]', '["dog"]'), ("[]", "[]"))]
        self.assertEqual([(t, len(g)) for t, g in grouping.by_content(rows)], [("dog", 3), ("sea", 2)])
        self.assertEqual([(t, len(g)) for t, g in grouping.by_content(rows, once=True)],
                         [("dog", 2), ("sea", 1), ("Other", 1)])

    def test_filters(self):
        self.put("a.jpg")
        self.put("b.png", "2025-07-04 10:00")
        rows = self.rows()
        self.lib.mark([rows[0]["id"]], favourite=1, rating=4)
        rows = self.lib.all()
        for f, names in (({}, 2), ({"favourite": True}, 1), ({"rating": 5}, 0), ({"rating": 4}, 1), ({"year": "2025"}, 1),
                         ({"format": "PNG"}, 1), ({"shape": "square"}, 2), ({"shape": "wide"}, 0)):
            self.assertEqual(sum(grouping.matches(r, f) for r in rows), names, f)


class Libraries(Disk):
    def test_library_of_the_first_version(self):
        path = self.tmp / "old.db"
        db = sqlite3.connect(path)
        db.executescript(library._SCHEMA)
        db.execute("INSERT INTO images(path,dir,name) VALUES('/a/b.jpg','/a','b.jpg')")
        db.commit()
        db.close()
        for _ in range(2):
            lib = library.Library(path)
            self.assertEqual((lib.all()[0]["favourite"], lib.all()[0]["camera"]), (0, None))
            lib.close()

    def test_places(self):
        self.put("a/a.jpg")
        self.put("b/b.jpg")
        other = self.tmp / "other"
        self.put("../other/c.jpg")
        config.change(folders=[str(other), str(self.root / "a")])
        self.assertEqual([r["name"] for r in sorted(self.rows(), key=lambda r: r["name"])], ["a.jpg", "b.jpg", "c.jpg"])
        config.change(where="folders")
        self.rows()
        self.assertEqual(self.names(), ["a.jpg", "c.jpg"])

    def test_smallest_side(self):
        picture(self.root / "small.jpg", side=200)
        picture(self.root / "big.jpg", side=400)
        for side, names in ((300, ["big.jpg"]), (100, ["big.jpg", "small.jpg"])):
            config.change(min_side=side)
            self.rows()
            self.assertEqual(self.names(), names)

    def test_settings_that_make_no_sense(self):
        config.save({"tile": "big", "sort": "random", "folders": ["relative", 3], "on_battery": True, "mine": 1})
        s = config.load()
        self.assertEqual((s["tile"], s["sort"], s["folders"], s["on_battery"], s["mine"]), (180, "newest", [], True, 1))


@unittest.skipUnless(metadata.available(), "ExifTool is not installed")
class Person(Disk):
    def test_written_by_a_person(self):
        path = self.put("a.jpg")
        self.index()
        metadata._run(["-overwrite_original", "-XMP-dc:Subject=theirs", "-EXIF:Make=Canon", "-EXIF:Model=Canon R5", path], 60)
        self.assertTrue(metadata.write_person(path, "Fido\n-delete", 4, ["dog", "sea"], []))
        self.assertTrue(metadata.write_person(path, None, None, ["dog"], ["sea"]))
        info = metadata.read([path])[path]
        self.assertEqual((info["text"], info["ours"], info["labels"], info["rating"], info["camera"]),
                         ("Fido -delete", False, ["theirs", "dog"], 4, "Canon R5"))
        self.lib.db.execute("UPDATE images SET camera=NULL")
        self.ix.read_details()
        row = self.lib.all()[0]
        self.assertEqual((row["camera"], row["rating"], row["labels"]), ("Canon R5", 4, '["theirs", "dog"]'))

    def test_turn(self):
        from sk_images import pictures
        path = picture(self.root / "a.jpg")
        before = pictures.load(path, 400)[0]
        self.assertTrue(metadata.turn(path, True))
        self.assertNotEqual(pictures.fingerprint(pictures.load(path, 400)[0]), pictures.fingerprint(before))
        self.assertTrue(metadata.turn(path, False))
        self.assertEqual(pictures.fingerprint(pictures.load(path, 400)[0]), pictures.fingerprint(before))


if __name__ == "__main__":
    unittest.main()
