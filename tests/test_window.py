# Copyright (C) 2026 Enrico Miot (EndrX)
# Licensed under GNU GPL v3 or later — see the LICENSE file or <https://www.gnu.org/licenses/>
# SPDX-License-Identifier: GPL-3.0-or-later
"""The window, without a screen: what the user does, with the answers to its questions given here."""

import ast
import json
import os
import re
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))

from test_organizer import Disk  # noqa: E402

from PySide6.QtCore import QEvent, QEventLoop, QItemSelectionModel, QPoint, QPointF, Qt, QThreadPool, QTimer  # noqa: E402
from PySide6.QtGui import QKeyEvent, QMouseEvent  # noqa: E402
from PySide6.QtWidgets import QApplication, QMessageBox  # noqa: E402

from sk_images import config, dialogs, gallery, grouping, i18n, metadata, organizer, settings_ui, theme  # noqa: E402

SELECT = QItemSelectionModel.SelectionFlag.Select


def wait(until, ms=8000):
    loop, timer = QEventLoop(), QTimer()
    timer.timeout.connect(lambda: loop.quit() if until() else None)
    timer.start(10)
    QTimer.singleShot(ms, loop.quit)
    loop.exec()
    timer.stop()
    assert until(), "it takes too long"


def click(widget, pos, keys=Qt.KeyboardModifier.NoModifier, twice=False):
    T, left, none = QEvent.Type, Qt.MouseButton.LeftButton, Qt.MouseButton.NoButton
    steps = [(T.MouseButtonPress, left), (T.MouseButtonRelease, none)]
    for kind, down in steps + ([(T.MouseButtonDblClick, left), (T.MouseButtonRelease, none)] if twice else []):
        QApplication.sendEvent(widget, QMouseEvent(kind, QPointF(pos), QPointF(widget.mapToGlobal(pos)), left, down, keys))


def press(widget, key):
    for kind in (QEvent.Type.KeyPress, QEvent.Type.KeyRelease):
        QApplication.sendEvent(widget, QKeyEvent(kind, key, Qt.KeyboardModifier.NoModifier))


class Texts(unittest.TestCase):
    def test_every_text_has_its_italian(self):
        used = set()
        for f in Path(gallery.__file__).parent.glob("*.py"):
            for n in ast.walk(ast.parse(f.read_text())):
                if isinstance(n, ast.Call) and getattr(n.func, "id", "") == "t" and n.args:
                    self.assertIsInstance(n.args[0], ast.Constant, f"{f.name}:{n.lineno}")
                    used.add(n.args[0].value)
        self.assertEqual(used - set(i18n.IT), set())
        self.assertEqual(set(i18n.IT) - used, set())
        for en, it in i18n.IT.items():
            self.assertEqual(sorted(re.findall(r"\{\w+\}", en)), sorted(re.findall(r"\{\w+\}", it)), en)


class Window(Disk):
    def setUp(self):
        super().setUp()
        self.patch(theme, "THEME_DIR", self.tmp / "theme")
        self.patch(theme, "THEME_FILE", self.tmp / "theme/theme.json")
        self.told, self.real_ask = [], dialogs.ask
        for owner in (gallery, dialogs, settings_ui):
            if owner is not settings_ui:
                self.patch(owner, "tell", lambda *a: self.told.append(a[2:]))
            self.patch(owner, "ask", lambda *a: self.answer)
        self.answer = True
        for n, date in (("sea 1.jpg", "2026-07-04 10:00"), ("sea 2.jpg", "2026-07-04 11:00"), ("dog 1.jpg", "2025-01-01 10:00"),
                        ("dog 2.jpg", "2025-01-01 11:00"), ("moon.png", "2024-01-01 10:00")):
            self.put("in/" + n, date)
        self.rows()
        self.lib.set_meta("status", "idle")

    def window(self):
        g = gallery.Gallery(self.lib)
        g.show()
        self.addCleanup(self.shut, g)
        wait(lambda: g.list.viewport().width() > 300)
        return g

    def shut(self, g):
        g.close()
        g._timer.stop()
        g.deleteLater()
        QThreadPool.globalInstance().waitForDone()

    def select(self, g, *numbers):
        for n in numbers:
            g.list.selectionModel().select(g.grid.index(n), SELECT)

    def shown(self, g):
        return [r["name"] for r in g.grid.items]


class Browsing(Window):
    def test_places_groups_filters(self):
        g = self.window()
        self.assertEqual(self.shown(g), ["sea 2.jpg", "sea 1.jpg", "dog 2.jpg", "dog 1.jpg", "moon.png"])
        self.assertEqual([n for _t, n in g.grid.heads], [2, 2, 1])
        g._go(("view", "groups"))
        for rule in grouping.RULES:
            g.by.setCurrentIndex(g.by.findData(rule))
            wait(lambda: g.job is None)
            self.assertTrue(g.grid.grouped, rule)
        g.by.setCurrentIndex(g.by.findData("name"))
        self.assertEqual([t for t, _r in g.grid.items], ["dog", "M…", "sea"])
        g._open(0)
        self.assertEqual(sorted(self.shown(g)), ["dog 1.jpg", "dog 2.jpg"])
        g._leave()
        self.assertTrue(g.grid.grouped)
        g._go(("folder", str(self.root / "in")))
        self.assertEqual(len(g.grid.items), 5)
        g._filter("year", "2025")
        self.assertEqual(self.shown(g), ["dog 2.jpg", "dog 1.jpg"])
        with mock.patch.object(gallery.QInputDialog, "getText", lambda *a, **k: ("Dogs of 2025", True)):
            g._save_smart()
        self.assertEqual((g.view[0], self.shown(g)), ("smart", ["dog 2.jpg", "dog 1.jpg"]))
        g.search.setText("sea")
        wait(lambda: len(g.grid.items) == 2 and "sea 1.jpg" in self.shown(g))
        for menu in (g._filter_menu, g._sort_menu, g._main_menu):
            menu(gallery.QMenu(g))

    def test_mouse_and_keys(self):
        g = self.window()
        view = g.list
        middle = lambda n: view.visualRect(g.grid.index(n)).center()  # noqa: E731
        click(view.viewport(), middle(0))
        self.assertEqual([r["name"] for r in view.chosen()], ["sea 2.jpg"])
        click(view.viewport(), middle(1), Qt.KeyboardModifier.ControlModifier)
        self.assertEqual(len(view.chosen()), 2)
        click(view.viewport(), view.visualRect(g.grid.index(2)).topLeft() + QPoint(12, 12))
        self.assertEqual(len(view.chosen()), 3)                 # the corner adds without a key
        click(view.viewport(), middle(0))
        with mock.patch.object(gallery.QApplication, "keyboardModifiers", lambda: Qt.KeyboardModifier.ShiftModifier):
            click(view.viewport(), middle(3), Qt.KeyboardModifier.ShiftModifier)
        self.assertEqual(len(view.chosen()), 4)
        view.setFocus()
        view.clearSelection()
        view.setCurrentIndex(g.grid.index(0))
        press(view, Qt.Key.Key_Down)
        self.assertEqual(view.currentIndex().row(), 2)          # the first of the next day
        press(view, Qt.Key.Key_Right)
        self.assertEqual(view.currentIndex().row(), 3)
        press(view, Qt.Key.Key_Return)
        self.assertEqual((g.pages.currentIndex(), g.viewer.row()["name"]), (1, "dog 1.jpg"))
        g.viewer.step(-1)
        g._escape()
        self.assertEqual((g.pages.currentIndex(), view.currentIndex().row()), (0, 2))
        click(view.viewport(), middle(1), twice=True)
        self.assertEqual(g.viewer.row()["name"], "sea 1.jpg")

    def test_viewer(self):
        g = self.window()
        g._view(g.grid.items, 0)
        c = g.viewer.canvas
        c.real_size()
        c.zoom(4)
        self.assertGreater(c.percent(), 300)
        c.zoom(0.001)
        self.assertEqual(c.scale, 0)
        g._favour()
        g._rate(3)
        self.assertEqual((self.lib.by_path(str(self.root / "in/sea 2.jpg"))["favourite"], g.viewer.row()["rating"]), (1, 3))
        g._toggle_info()
        g.info.labels.setText("sea, Rome , sea")
        g.info.text.setPlainText("My\nholiday")
        g.viewer.step(1)                                        # what was written is not lost
        row = self.lib.by_path(str(self.root / "in/sea 2.jpg"))
        self.assertEqual((json.loads(row["labels"]), row["user_text"]), (["sea", "Rome"], "My holiday"))
        self.assertEqual(self.lib.by_path(str(self.root / "in/sea 1.jpg"))["user_text"], "")
        self.assertEqual(len(self.lib.search("rome holiday")), 1)
        g.viewer.play()
        self.assertTrue(g.viewer.playing())
        g._escape()
        g._escape()
        self.assertFalse(g.viewer.playing())
        self.assertEqual(g.pages.currentIndex(), 0)
        g.open_file(str(self.root / "in/moon.png"))
        self.assertEqual((g.viewer.row()["name"], len(g.viewer.rows)), ("moon.png", 5))
        g.open_file("/nowhere/at all.png")


    @unittest.skipUnless(metadata.available(), "ExifTool is not installed")
    def test_words_reach_the_file_in_order(self):
        g = self.window()
        g._view(g.grid.items, 0)
        for n in (5, 1, 4, 2):
            g._rate(n)
        g.close()                                               # waits for what is still to write
        path = str(self.root / "in/sea 2.jpg")
        self.assertEqual(metadata.read([path])[path]["rating"], 2)


class Files(Window):
    def organize(self, g, act, change=lambda d: None):
        """Runs the dialog that act() opens, as a user who confirms at the end."""
        def use(dialog):
            wait(lambda: dialog.plan is not None and dialog.job is None and not dialog._soon.isActive())
            change(dialog)
            wait(lambda: dialog.job is None and not dialog._soon.isActive())
            self.assertTrue(dialog.go.isEnabled(), dialog.notes.text())
            dialog._confirm()
            wait(lambda: dialog.isEnabled())
        with mock.patch.object(gallery.Organize, "exec", use):
            act()

    def test_groups_become_folders_and_back(self):
        config.change(destination=self.out)
        g = self.window()
        g._go(("view", "groups"))
        before = self.tree()

        def change(d):
            top = {d.tree.topLevelItem(n).text(0): d.tree.topLevelItem(n) for n in range(d.tree.topLevelItemCount())}
            self.assertEqual(sorted(top), ["M…", "dog", "sea"])
            top["M…"].setCheckState(0, Qt.CheckState.Unchecked)
            top["sea"].setText(0, "Holiday/Sea")
        self.organize(g, g._organize_view, change)
        self.assertEqual(self.tree(), ["in/moon.png", "sorted/Holiday/Sea/sea 1.jpg", "sorted/Holiday/Sea/sea 2.jpg",
                                       "sorted/dog/dog 1.jpg", "sorted/dog/dog 2.jpg"])
        self.assertEqual(self.told, [])
        g._undo_last()
        wait(lambda: self.tree() == before and not g.works)
        g._history_test = dialogs.History(g, self.lib)
        self.assertEqual(g._history_test.tree.topLevelItemCount(), 1)

    def test_with_the_real_windows(self):
        """Nothing is replaced here but the clicks: threads and nested windows end in their real order."""
        config.change(destination=self.out)
        g = self.window()
        clicks = []

        def click_on():
            if not over:
                QTimer.singleShot(50, click_on)     # first, because a click can open a window that waits
            w = QApplication.activeModalWidget()
            if isinstance(w, dialogs.Organize) and w.go.isEnabled() and w.job is None and w.isEnabled():
                w.go.click()
            elif isinstance(w, QMessageBox):
                clicks.append(w.text())
                next(b for b in w.buttons() if b.text() in ("Move", "Undo", "Move to the trash")).click()
        over = []
        self.addCleanup(over.append, True)
        QTimer.singleShot(50, click_on)
        self.patch(dialogs, "ask", self.real_ask)
        self.patch(gallery, "ask", self.real_ask)
        before = self.tree()
        for _ in range(3):
            g._organize_view()
            self.assertEqual(len([p for p in self.tree() if p.startswith("sorted/")]), 5)
            g._undo_last()
            wait(lambda: self.tree() == before and not g.works)
        self.assertEqual(len(clicks), 6)

    def test_a_very_quick_operation(self):
        """Over before the gallery goes on: its end is not missed, or nothing would be shown again."""
        class Quick(dialogs.Job):
            def start(self):
                super().start()
                self.wait()
        self.patch(dialogs, "Job", Quick)
        g = self.window()
        self.select(g, 0)
        with mock.patch.object(gallery.organizer, "trash", lambda *_a: organizer.Result()):
            g._trash()
            wait(lambda: not g.works)

    def test_no_means_no(self):
        config.change(destination=self.out)
        g, self.answer = self.window(), False
        before = self.tree()
        self.organize(g, g._organize_view)
        self.select(g, 0, 1)
        g._trash()
        self.assertEqual(self.tree(), before)
        self.assertEqual(self.lib.operations(), [])

    def test_drop_on_a_folder(self):
        (self.root / "other").mkdir()
        g = self.window()
        self.organize(g, lambda: g._dropped("folder", str(self.root / "other"), [g.grid.items[0]["id"]]))
        self.assertIn("other/sea 2.jpg", self.tree())

    def test_rename(self):
        g = self.window()
        self.select(g, 0)
        with mock.patch.object(gallery.QInputDialog, "getText", lambda *a, **k: ("a {date} name", True)):
            g._rename()
        self.assertIn("in/a {date} name.jpg", self.tree())
        g.list.clearSelection()
        self.select(g, 0)
        with mock.patch.object(gallery.QInputDialog, "getText", lambda *a, **k: ("sea 1", True)):
            g._rename()
        self.assertEqual(len(self.told), 1)
        self.assertIn("in/a {date} name.jpg", self.tree())

    def test_import(self):
        config.change(destination=self.out)
        g = self.window()
        self.put("../stick/DCIM/IMG_20250607_101500.jpg")
        self.organize(g, lambda: g._organize([], source=str(self.tmp / "stick")))
        self.assertIn("sorted/2025/2025-06/IMG_20250607_101500.jpg", self.tree())
        self.assertTrue((self.tmp / "stick/DCIM/IMG_20250607_101500.jpg").exists())

    def test_copies(self):
        import shutil
        shutil.copy2(self.root / "in/sea 1.jpg", self.root / "in/sea 1 (copy).jpg")
        self.rows()
        g = self.window()
        g._go(("view", "copies"))
        wait(lambda: g.grid.items)
        self.assertEqual([len(rows) for _t, rows in g.grid.items], [2])
        d = dialogs.Copies(g, g._groups)
        wait(lambda: d.job is None and d.tree.topLevelItemCount())
        self.assertEqual([r["name"] for r in d.rows()], ["sea 1 (copy).jpg"])
        top = d.tree.topLevelItem(0)
        for n in range(top.childCount()):
            top.child(n).setCheckState(0, Qt.CheckState.Checked)
        self.assertEqual(len(d.rows()), 1)                      # never all of them
        d.reject()

    def test_export_leaves_the_words_out(self):
        out = self.tmp / "out"
        out.mkdir()
        for _ in range(2):
            self.assertEqual(dialogs.export_one(str(self.root / "in/sea 1.jpg"), str(out), 100, "JPEG"), "")
        self.assertEqual(sorted(os.listdir(out)), ["sea 1 (2).jpg", "sea 1.jpg"])
        self.assertTrue(dialogs.export_one("/nowhere.jpg", str(out), 100, "JPEG"))

    def test_settings(self):
        from sk_images.settings_ui import Settings
        g = self.window()
        s = Settings(g)
        s.changed.connect(g._setting_changed)
        s._set("show_names", True)
        self.assertTrue(g.list.names and config.load()["show_names"])
        s._reset()
        self.assertFalse(config.load()["show_names"])
        s.accept()


if __name__ == "__main__":
    unittest.main()
