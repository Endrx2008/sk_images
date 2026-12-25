# Copyright (C) 2026 Enrico Miot (EndrX)
# Licensed under GNU GPL v3 or later — see the LICENSE file or <https://www.gnu.org/licenses/>
# SPDX-License-Identifier: GPL-3.0-or-later
"""The windows for the real files: organising into folders, copies, the history with its undo, export.
All of them show what would happen first, and ask before it does."""

import os
import time

from PySide6.QtCore import QSize, Qt, QThread, QTimer, Signal
from PySide6.QtGui import QIcon, QPixmap
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QFileDialog, QFormLayout, QHBoxLayout, QHeaderView,
                               QLabel, QLineEdit, QListView, QListWidget, QListWidgetItem, QMessageBox, QProgressDialog,
                               QPushButton, QSpinBox, QSplitter, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget)

from . import config, grouping, organizer, pictures, sight
from .i18n import date, t
from .library import Library
from .organizer import COPY, MOVE, OK, PROBLEM, RENAME, TRASH

MOST = 200              # files listed under a folder of the preview


class Job(QThread):
    """Work(job) in another thread; job.step(n, total) and job.stopped() are for the work."""
    done = Signal(object)
    broke = Signal(str)
    stepped = Signal(int, int)

    def __init__(self, work, parent):
        super().__init__(parent)
        # it stays a child of its parent when it is over: deleteLater() on "finished" crashes PySide,
        # which is still telling the others about that signal
        self.work = work

    def run(self):
        try:
            answer = self.work(self)
        except Exception as e:
            return self.broke.emit(str(e) or type(e).__name__)
        finally:
            self.work = None            # with the rows it holds
        if not self.isInterruptionRequested():
            self.done.emit(answer)

    def step(self, n, total):
        self.stepped.emit(n, total)

    def stopped(self):
        return self.isInterruptionRequested()


def ask(parent, title, text, verb, more=""):
    """A question whose button says what happens. The safe answer is the one that Enter gives."""
    box = QMessageBox(QMessageBox.Icon.Question, title, text, parent=parent)
    box.setTextFormat(Qt.TextFormat.PlainText)
    box.setInformativeText(more)
    yes = box.addButton(verb, QMessageBox.ButtonRole.AcceptRole)
    no = box.addButton(t("Cancel"), QMessageBox.ButtonRole.RejectRole)
    box.setDefaultButton(no)
    box.setEscapeButton(no)
    box.exec()
    return box.clickedButton() is yes


def tell(parent, title, text, more=""):
    box = QMessageBox(QMessageBox.Icon.Information, title, text, parent=parent)
    box.setTextFormat(Qt.TextFormat.PlainText)
    box.setInformativeText(more)
    box.addButton(t("Close"), QMessageBox.ButtonRole.AcceptRole)
    box.exec()


def count(n):
    return t("1 picture") if n == 1 else t("{n} pictures", n=n)


def work_on_files(parent, lib, title, work, finished, begins=lambda job: None):
    """Runs work(library, progress, cancelled) with a window that shows how far it is. "Stop" ends after
    the file that is being moved. finished(result) comes when it is over, also after a stop.
    begins(job) is called before it starts: a quick one can be over before this returns."""
    wait = QProgressDialog(title, t("Stop"), 0, 0, parent)
    wait.setWindowTitle(title)
    wait.setWindowModality(Qt.WindowModality.WindowModal)
    wait.setMinimumDuration(400)
    wait.setAutoClose(False)
    wait.setAutoReset(False)
    stop = []

    def run(job):
        own = Library(lib.path)         # a connection belongs to its thread
        try:
            return work(own, job.step, lambda: bool(stop))
        finally:
            own.close()

    def over(answer):
        wait.reset()
        wait.deleteLater()
        finished(answer)
    job = Job(run, parent)
    job.stepped.connect(lambda n, total: (wait.setMaximum(total), wait.setValue(n)) if not stop else None)
    wait.canceled.connect(lambda: stop.append(1))
    job.done.connect(over)
    job.broke.connect(lambda why: (over(None), tell(parent, title, t("It did not work."), why)))
    begins(job)
    job.start()
    return job


def result_text(result, kind):
    """(what was done, what was not)"""
    done = {MOVE: t("Moved: {n}", n=result.done), COPY: t("Copied: {n}", n=result.done),
            RENAME: t("Renamed: {n}", n=result.done), TRASH: t("Moved to the trash: {n}", n=result.done),
            "undo": t("Taken back: {n}", n=result.done)}[kind]
    if result.stopped:
        done += "  ·  " + t("stopped")
    failed = ""
    if result.failed:
        failed = t("Left as they were: {n}", n=len(result.failed)) + "\n" + "\n".join(
            f"• {os.path.basename(p)}: {why}" for p, why in result.failed[:12])
        if len(result.failed) > 12:
            failed += "\n…"
    return done, failed


class Organize(QDialog):
    """Rule, destination, and the preview of every folder. The folders can be renamed or left out."""
    over = Signal(object, str)          # the result, what was done

    def __init__(self, parent, lib, rows=(), kind=MOVE, groups=None, source="", base="", one_folder=False):
        """groups: what the gallery shows now, [(title, [rows])], to make folders like them.
        source: a folder to import from; its pictures are read here."""
        super().__init__(parent)
        self.lib, self.rows, self.groups, self.source = lib, list(rows), groups, source
        self.plan, self.job, self.left_out, self.renamed = None, None, set(), {}
        self.known = None
        s = config.load()
        self.setWindowTitle(t("Import pictures") if source else t("Organise the files"))
        self.resize(1020, 660)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(18, 16, 18, 16)
        outer.setSpacing(12)
        self.title = QLabel()
        self.title.setObjectName("big")
        outer.addWidget(self.title)
        body = QHBoxLayout()
        body.setSpacing(18)
        outer.addLayout(body, 1)

        left = QWidget()
        left.setFixedWidth(350)
        form = QVBoxLayout(left)
        form.setContentsMargins(0, 0, 0, 0)
        form.setSpacing(6)

        def field(text, widget):
            label = QLabel(text)
            label.setObjectName("section")
            form.addWidget(label)
            form.addWidget(widget)
            return label
        self.kind = QComboBox()
        self.kind.addItem(t("Move the files"), MOVE)
        self.kind.addItem(t("Copy them, the originals stay"), COPY)
        if not source:
            self.kind.addItem(t("Only rename, each in its folder"), RENAME)
        self.kind.setCurrentIndex(max(0, self.kind.findData(COPY if source else kind)))
        field(t("What to do"), self.kind)

        self.rule = QComboBox()
        rules = [(t("One folder per year and month"), "{year}/{year}-{month}"), (t("One folder per year"), "{year}"),
                 (t("One folder per day"), "{year}/{year}-{month}-{day}"),
                 (t("One folder per event"), "{year}/{event}"), (t("By file name (series)"), "{name}"),
                 (t("By what is in them"), "{content}"), (t("By camera"), "{camera}"),
                 (t("By type (screenshots, chats…)"), "{type}"), (t("All in the destination folder"), "")]
        if groups:
            rules.insert(0, (t("Like the groups of the gallery"), "{group}"))
        for title, pattern in rules:
            self.rule.addItem(title, pattern)
        self.rule.addItem(t("My own rule…"), None)
        self.rule_label = field(t("Folders"), self.rule)
        self.pattern = QLineEdit(s["folder_pattern"])
        self.pattern.setToolTip(t("Words you can use: {words}", words=" ".join("{%s}" % w for w in organizer.FOLDER_TOKENS)))
        form.addWidget(self.pattern)
        wanted = "{group}" if groups else "" if one_folder else s["folder_pattern"]
        at = self.rule.findData(wanted)
        self.rule.setCurrentIndex(at if at >= 0 else self.rule.count() - 1)

        where = QWidget()
        line = QHBoxLayout(where)
        line.setContentsMargins(0, 0, 0, 0)
        self.base = QLineEdit(base or s["destination"] or config.pictures_folder())
        browse = QPushButton(t("Choose…"))
        browse.setAutoDefault(False)
        browse.clicked.connect(self._browse)
        line.addWidget(self.base, 1)
        line.addWidget(browse)
        self.where = where
        self.where_label = field(t("Destination"), where)

        self.naming = QComboBox()
        for title, pattern in ((t("Keep the file names"), "{original}"), (t("Date and time"), "{date} {time}"),
                               (t("Date and present name"), "{date} {original}"),
                               (t("Date and number"), "{date} {number}"), (t("My own rule…"), None)):
            self.naming.addItem(title, pattern)
        field(t("File names"), self.naming)
        self.name_pattern = QLineEdit(s["name_pattern"])
        self.name_pattern.setToolTip(t("Words you can use: {words}", words=" ".join("{%s}" % w for w in organizer.NAME_TOKENS)))
        form.addWidget(self.name_pattern)
        at = self.naming.findData("{date} {number}" if kind == RENAME else s["name_pattern"])
        self.naming.setCurrentIndex(at if at >= 0 else self.naming.count() - 1)

        self.conflict = QComboBox()
        self.conflict.addItem(t("Add a number to the new one"), "number")
        self.conflict.addItem(t("Leave the new one where it is"), "skip")
        self.conflict.setCurrentIndex(self.conflict.findData(s["conflict"]))
        field(t("If a different file has that name already"), self.conflict)
        self.companions = QCheckBox(t("Files that belong to a picture go along"))
        self.companions.setToolTip(t("Edits (.xmp), raw files and videos of live photos with the same name"))
        self.companions.setChecked(s["companions"])
        self.remove_empty = QCheckBox(t("Take away the folders left empty"))
        self.remove_empty.setChecked(s["remove_empty"])
        form.addSpacing(6)
        form.addWidget(self.companions)
        form.addWidget(self.remove_empty)
        form.addStretch()
        body.addWidget(left)

        right = QVBoxLayout()
        hint = QLabel(t("This is a preview: nothing has been touched yet. Untick a folder to leave it out, "
                        "double click it to change its name."))
        hint.setObjectName("muted")
        hint.setWordWrap(True)
        right.addWidget(hint)
        self.tree = QTreeWidget()
        self.tree.setHeaderLabels([t("New folder and name"), t("Now"), t("Notes")])
        self.tree.setUniformRowHeights(True)
        self.tree.setEditTriggers(QTreeWidget.EditTrigger.NoEditTriggers)
        self.tree.setExpandsOnDoubleClick(False)
        self.tree.itemDoubleClicked.connect(self._edit)
        self.tree.itemChanged.connect(self._changed)
        head = self.tree.header()
        head.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        head.resizeSection(1, 190)
        head.resizeSection(2, 170)
        head.setStretchLastSection(False)
        right.addWidget(self.tree, 1)
        self.notes = QLabel()
        self.notes.setWordWrap(True)
        self.notes.setObjectName("warning")
        self.notes.setTextFormat(Qt.TextFormat.PlainText)
        right.addWidget(self.notes)
        body.addLayout(right, 1)

        foot = QHBoxLayout()
        self.summary = QLabel()
        self.summary.setObjectName("muted")
        self.summary.setWordWrap(True)
        foot.addWidget(self.summary, 1)
        cancel = QPushButton(t("Cancel"))
        cancel.clicked.connect(self.reject)
        self.go = QPushButton()
        self.go.setObjectName("primary")
        self.go.setAutoDefault(False)
        self.go.clicked.connect(self._confirm)
        foot.addWidget(cancel)
        foot.addWidget(self.go)
        outer.addLayout(foot)

        self._soon = QTimer(self, singleShot=True, interval=250)
        self._soon.timeout.connect(self._replan)
        for combo in (self.kind, self.rule, self.naming, self.conflict):
            combo.currentIndexChanged.connect(self._options)
        for edit in (self.pattern, self.base, self.name_pattern):
            edit.textChanged.connect(self._options)
        self.companions.toggled.connect(self._options)
        self._options()

    # ── options ──
    def _browse(self):
        folder = QFileDialog.getExistingDirectory(self, t("Destination"), self.base.text())
        if folder:
            self.base.setText(folder)

    def _folder_pattern(self):
        data = self.rule.currentData()
        return self.pattern.text() if data is None else data

    def _name_pattern(self):
        data = self.naming.currentData()
        return self.name_pattern.text() if data is None else data

    def _options(self, *_):
        kind = self.kind.currentData()
        for w in (self.rule, self.rule_label, self.where, self.where_label):
            w.setVisible(kind != RENAME)
        self.pattern.setVisible(kind != RENAME and self.rule.currentData() is None)
        self.name_pattern.setVisible(self.naming.currentData() is None)
        self.remove_empty.setVisible(kind == MOVE)
        if self.sender() in (self.kind, self.rule, self.pattern):       # other folders: other choices
            self.left_out, self.renamed = set(), {}
        self.go.setEnabled(False)
        self.summary.setText(t("Checking…"))
        self._soon.start()

    # ── preview ──
    def _replan(self):
        if self.job is not None:
            self.job.requestInterruption()
        options = dict(kind=self.kind.currentData(), base=os.path.expanduser(self.base.text().strip()),
                       folder_pattern=self._folder_pattern(), name_pattern=self._name_pattern(),
                       conflict=self.conflict.currentData(), companions=self.companions.isChecked(),
                       groups=self.groups, hours=config.load()["event_hours"], renamed=dict(self.renamed))

        def work(job):
            if self.source and self.known is None:
                rows = organizer.rows_of_folder(self.source, job.stopped)
                own, known = Library(self.lib.path), {}
                for r in own.all():
                    known.setdefault(r["size"], []).append(r["path"])
                own.close()
                if job.stopped():
                    return None
                self.rows, self.known = rows, known
            return organizer.make_plan(self.rows, known=self.known, cancelled=job.stopped, **options)
        self.job = job = Job(work, self)
        job.done.connect(self._planned)
        job.broke.connect(lambda why: (self.summary.setText(""), self.notes.setText(why)))
        job.finished.connect(lambda: setattr(self, "job", None) if self.job is job else None)
        job.start()

    def _planned(self, plan):
        self.plan = plan
        self.title.setText(count(len(self.rows)) + (f"  ·  {self.source}" if self.source else ""))
        self.tree.blockSignals(True)
        self.tree.clear()
        for folder, items in plan.folders().items():
            shown = self.renamed.get(folder, folder) if plan.kind != RENAME else folder
            top = QTreeWidgetItem([shown or plan.base, "", self._folder_note(items)])
            top.setData(0, Qt.ItemDataRole.UserRole, folder)
            flags = top.flags() | Qt.ItemFlag.ItemIsUserCheckable
            top.setFlags(flags | Qt.ItemFlag.ItemIsEditable if folder and plan.kind != RENAME else flags)
            top.setCheckState(0, Qt.CheckState.Unchecked if folder in self.left_out else Qt.CheckState.Checked)
            for i in items[:MOST]:
                child = QTreeWidgetItem([os.path.basename(i.dst), os.path.basename(i.src),
                                         i.why or (t("+ {n} files with it", n=len(i.extra)) if i.extra else "")])
                child.setToolTip(0, i.dst)
                child.setToolTip(1, i.src)
                child.setToolTip(2, i.why)
                child.setDisabled(i.state != OK)
                top.addChild(child)
            if len(items) > MOST:
                top.addChild(QTreeWidgetItem([t("… and {n} more", n=len(items) - MOST)]))
            self.tree.addTopLevelItem(top)
        if self.tree.topLevelItemCount() <= 3:
            self.tree.expandAll()
        self.tree.blockSignals(False)
        self._sum()

    @staticmethod
    def _folder_note(items):
        go = sum(i.state == OK for i in items)
        return count(go) if go == len(items) else t("{n} of {total} pictures", n=go, total=len(items))

    def _edit(self, item, column):
        if item.parent() is None and item.flags() & Qt.ItemFlag.ItemIsEditable:
            self.tree.editItem(item, 0)
        elif item.parent() is None:
            item.setExpanded(not item.isExpanded())

    def _changed(self, item, _column):
        folder = item.data(0, Qt.ItemDataRole.UserRole)
        if item.parent() is not None or folder is None:
            return
        if item.checkState(0) == Qt.CheckState.Unchecked:
            self.left_out.add(folder)
        else:
            self.left_out.discard(folder)
        new = organizer.clean_path(item.text(0))
        if self.plan.kind != RENAME and folder and new != self.renamed.get(folder, folder):
            if new:
                self.renamed[folder] = new
            self.go.setEnabled(False)
            self._soon.start()          # the names in the new folder have to be checked
            return
        self._sum()

    def _todo(self):
        return [i for i in self.plan.todo() if i.folder not in self.left_out]

    def _sum(self):
        plan, todo = self.plan, self._todo()
        bad = sum(i.state == PROBLEM for i in plan.items)
        stay = len(plan.items) - len(todo)
        self.notes.setText("\n".join(plan.errors + plan.warnings))
        self.notes.setVisible(bool(self.notes.text()))
        parts = [t("{size} in all", size=pictures.human(sum(i.size for i in todo)))] if todo else [t("Nothing to do")]
        if stay:
            parts.append(t("{n} stay as they are", n=stay))
        if bad:
            parts.append(t("{n} with a problem", n=bad))
        self.summary.setText("  ·  ".join(parts))
        verb = {MOVE: t("Move {what}…", what=count(len(todo))), COPY: t("Copy {what}…", what=count(len(todo))),
                RENAME: t("Rename {what}…", what=count(len(todo)))}[plan.kind]
        self.go.setText(verb)
        self.go.setEnabled(bool(todo) and not plan.errors)

    # ── doing it ──
    def _confirm(self):
        if self._soon.isActive() or self.job is not None:
            return                      # the preview is not the present one
        plan, todo = self.plan, self._todo()
        folders = {os.path.dirname(i.dst) for i in todo}
        what = count(len(todo))
        if plan.kind == RENAME:
            text = t("Rename {what}?", what=what)
        else:
            where = t("1 folder") if len(folders) == 1 else t("{n} folders", n=len(folders))
            text = (t("Move {what} into {where}?", what=what, where=where) if plan.kind == MOVE
                    else t("Copy {what} into {where}?", what=what, where=where)) + "\n\n" + (
                        folders.pop() if len(folders) == 1 else plan.base)
        more = [t("No file is overwritten."), t("You can undo it: Ctrl + Z, or File operations in the menu.")]
        along = sum(len(i.extra) for i in todo)
        if along:
            more.insert(0, t("{n} files that belong to them go along.", n=along))
        if len(plan.items) > len(todo):
            more.insert(0, t("{n} stay as they are", n=len(plan.items) - len(todo)) + ".")
        verb = {MOVE: t("Move"), COPY: t("Copy"), RENAME: t("Rename")}[plan.kind]
        if not ask(self, self.windowTitle(), text, verb, "\n".join(more + plan.warnings)):
            return
        plan.items = todo
        if not self.source and plan.kind != RENAME:
            config.change(conflict=self.conflict.currentData(), companions=self.companions.isChecked(),
                          remove_empty=self.remove_empty.isChecked())
        title = what if plan.kind == RENAME else f"{what} → {plan.base}"
        empty = self.remove_empty.isChecked()
        self.setEnabled(False)

        def finished(result):
            self.setEnabled(True)
            self.accept()
            if result is not None:
                self.over.emit(result, plan.kind)
            self.plan = None
        self.running = work_on_files(self, self.lib, verb, lambda lib, step, stop: organizer.run(
            lib, plan, title, empty, step, stop), finished)

    def reject(self):
        if not self.isEnabled():
            return                      # files are moving
        if self.job is not None:
            self.job.requestInterruption()
            self.job.wait()
        super().reject()

    def done(self, code):
        super().done(code)
        self.tree.clear()
        self.rows, self.groups, self.known = [], None, None

    def closeEvent(self, event):
        if not self.isEnabled():
            return event.ignore()
        super().closeEvent(event)


class Copies(QDialog):
    """Which copies go to the trash. Ticked at the start are only files equal to the last byte."""
    chosen = Signal(list)
    LIMIT = 300

    def __init__(self, parent, groups):
        super().__init__(parent)
        self.groups = groups[:self.LIMIT]
        self.setWindowTitle(t("Copies"))
        self.resize(900, 640)
        col = QVBoxLayout(self)
        col.setContentsMargins(18, 16, 18, 16)
        hint = QLabel(t("Ticked files go to the trash; at least one of every group stays. Files that are equal to "
                        "the last byte are ticked already. The others only look alike: check them yourself."))
        hint.setWordWrap(True)
        col.addWidget(hint)
        self.tree = QTreeWidget()
        self.tree.setIconSize(QSize(56, 56))
        self.tree.setHeaderLabels([t("Picture"), t("Size"), t("Folder"), t("Notes")])
        self.tree.itemChanged.connect(self._changed)
        head = self.tree.header()
        head.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        for n, w in ((0, 300), (1, 150), (3, 150)):
            head.resizeSection(n, w)
        head.setStretchLastSection(False)
        col.addWidget(self.tree, 1)
        foot = QHBoxLayout()
        self.summary = QLabel(t("Comparing the files…"))
        self.summary.setObjectName("muted")
        foot.addWidget(self.summary, 1)
        cancel = QPushButton(t("Cancel"))
        cancel.clicked.connect(self.reject)
        self.go = QPushButton(t("Move to the trash…"))
        self.go.setObjectName("primary")
        self.go.setAutoDefault(False)
        self.go.setEnabled(False)
        self.go.clicked.connect(self._confirm)
        foot.addWidget(cancel)
        foot.addWidget(self.go)
        col.addLayout(foot)

        def work(job):
            out = []
            for _title, rows in self.groups:
                if job.stopped():
                    return None
                best = grouping.best_of(rows)
                out.append([(r, r is not best and organizer.same_content(best["path"], r["path"]))
                            for r in [best] + [r for r in rows if r is not best]])
            return out
        self.job = Job(work, self)
        self.job.finished.connect(lambda: setattr(self, "job", None))
        self.job.done.connect(self._compared)
        self.job.start()

    def _compared(self, groups):
        self.tree.blockSignals(True)
        for rows in groups:
            top = QTreeWidgetItem([rows[0][0]["name"], count(len(rows))])
            top.setFirstColumnSpanned(False)
            self.tree.addTopLevelItem(top)
            for n, (r, equal) in enumerate(rows):
                note = t("the best one") if n == 0 else t("the same file") if equal else t("looks alike")
                item = QTreeWidgetItem([r["name"], f"{r['width']}×{r['height']}  {pictures.human(r['size'])}", r["dir"], note])
                item.setIcon(0, QIcon(QPixmap(str(pictures.thumb_file(r["id"])))))
                item.setToolTip(2, r["path"])
                item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                item.setCheckState(0, Qt.CheckState.Checked if equal else Qt.CheckState.Unchecked)
                item.setData(0, Qt.ItemDataRole.UserRole, r["id"])
                top.addChild(item)
        self.tree.expandAll()
        self.tree.blockSignals(False)
        self._sum()

    def _changed(self, item, _column):
        top = item.parent()
        if top is not None and all(top.child(n).checkState(0) == Qt.CheckState.Checked for n in range(top.childCount())):
            self.tree.blockSignals(True)
            item.setCheckState(0, Qt.CheckState.Unchecked)      # one stays, always
            self.tree.blockSignals(False)
        self._sum()

    def rows(self):
        out, known = [], {r["id"]: r for _t, rows in self.groups for r in rows}
        for g in range(self.tree.topLevelItemCount()):
            top = self.tree.topLevelItem(g)
            out += [known[top.child(n).data(0, Qt.ItemDataRole.UserRole)] for n in range(top.childCount())
                    if top.child(n).checkState(0) == Qt.CheckState.Checked]
        return out

    def _sum(self):
        rows = self.rows()
        self.summary.setText(t("{what} to the trash, {size}", what=count(len(rows)),
                               size=pictures.human(sum(r["size"] for r in rows))))
        self.go.setEnabled(bool(rows))

    def _confirm(self):
        rows = self.rows()
        if ask(self, self.windowTitle(), t("Move {what} to the trash?", what=count(len(rows))), t("Move to the trash"),
               t("You can undo it: Ctrl + Z, or File operations in the menu.")):
            self.accept()
            self.chosen.emit(rows)

    def done(self, code):
        if self.job is not None:
            self.job.requestInterruption()
            self.job.wait()
        super().done(code)



class Albums(QDialog):
    """Albums by what is in the pictures: the user writes their names, looks at what the gallery proposes
    and unticks what is wrong. `answer`: [(name, [ids])]. No file moves."""

    def __init__(self, parent, lib):
        super().__init__(parent)
        self.lib, self.job, self.found, self.out, self.answer = lib, None, {}, {}, []
        self.setWindowTitle(t("Albums by content"))
        self.resize(940, 660)
        col = QVBoxLayout(self)
        col.setContentsMargins(18, 16, 18, 16)
        hint = QLabel(t("Write the albums you want, separated by commas. The gallery proposes the pictures of each one: "
                        "untick those that do not belong there. The files stay where they are."))
        hint.setWordWrap(True)
        col.addWidget(hint)
        line = QHBoxLayout()
        self.names = QLineEdit()
        self.names.setPlaceholderText(t("sea, mountains, dogs, birthday cake"))
        self.names.returnPressed.connect(self._look)
        line.addWidget(self.names, 1)
        self.sure = QComboBox()
        for text, value in ((t("Only the surest"), sight.SURE), (t("Normal"), sight.NORMAL), (t("More pictures, more mistakes"), sight.WIDE)):
            self.sure.addItem(text, value)
        self.sure.setCurrentIndex(1)
        line.addWidget(self.sure)
        self.search = QPushButton(t("Propose"))
        self.search.setAutoDefault(False)
        self.search.clicked.connect(self._look)
        line.addWidget(self.search)
        col.addLayout(line)
        self.one = QCheckBox(t("Every picture only in the album it fits best"))
        col.addWidget(self.one)
        both = QSplitter()
        self.list = QListWidget()
        self.list.currentRowChanged.connect(self._show)
        self.list.itemChanged.connect(lambda _i: self._sum())
        both.addWidget(self.list)
        self.pictures = QListWidget()
        self.pictures.setViewMode(QListView.ViewMode.IconMode)
        self.pictures.setResizeMode(QListView.ResizeMode.Adjust)
        self.pictures.setMovement(QListView.Movement.Static)
        self.pictures.setIconSize(QSize(130, 130))
        self.pictures.setSpacing(6)
        self.pictures.itemChanged.connect(self._ticked)
        both.addWidget(self.pictures)
        both.setSizes([230, 680])
        col.addWidget(both, 1)
        foot = QHBoxLayout()
        self.summary = QLabel()
        self.summary.setObjectName("muted")
        foot.addWidget(self.summary, 1)
        cancel = QPushButton(t("Cancel"))
        cancel.setAutoDefault(False)
        cancel.clicked.connect(self.reject)
        self.go = QPushButton(t("Make the albums"))
        self.go.setObjectName("primary")
        self.go.setAutoDefault(False)
        self.go.setEnabled(False)
        self.go.clicked.connect(self._make)
        foot.addWidget(cancel)
        foot.addWidget(self.go)
        col.addLayout(foot)

    def _look(self):
        names = list({x.casefold(): x for x in (" ".join(x.split()) for x in self.names.text().split(",")) if x}.values())
        if not names or self.job is not None:
            return
        self.search.setEnabled(False)
        self.summary.setText(t("Comparing the pictures…"))
        path, sure, one = self.lib.path, self.sure.currentData(), self.one.isChecked()

        def work(_job):
            lib = Library(path)
            try:
                return sight.albums(lib, names, sure, one)
            finally:
                lib.close()
        self.job = Job(work, self)
        self.job.finished.connect(lambda: (setattr(self, "job", None), self.search.setEnabled(True)))
        self.job.done.connect(self._proposed)
        self.job.broke.connect(self.summary.setText)
        self.job.start()

    def _proposed(self, found):
        self.found, self.out = found, {name: set() for name in found}
        self.list.blockSignals(True)
        self.list.clear()
        for name, rows in found.items():
            item = QListWidgetItem(f"{name}  {len(rows)}")
            item.setData(Qt.ItemDataRole.UserRole, name)
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(Qt.CheckState.Checked if rows else Qt.CheckState.Unchecked)
            self.list.addItem(item)
        self.list.blockSignals(False)
        self.list.setCurrentRow(0)
        self._show(0)
        self._sum()

    def _name(self):
        item = self.list.currentItem()
        return item.data(Qt.ItemDataRole.UserRole) if item else None

    def _show(self, _row):
        name = self._name()
        self.pictures.blockSignals(True)
        self.pictures.clear()
        for r in self.found.get(name, ())[:MOST]:
            item = QListWidgetItem(QIcon(QPixmap(str(pictures.thumb_file(r["id"])))), "")
            item.setToolTip(r["name"])
            item.setData(Qt.ItemDataRole.UserRole, r["id"])
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(Qt.CheckState.Unchecked if r["id"] in self.out[name] else Qt.CheckState.Checked)
            self.pictures.addItem(item)
        self.pictures.blockSignals(False)

    def _ticked(self, item):
        out, i = self.out[self._name()], item.data(Qt.ItemDataRole.UserRole)
        out.discard(i) if item.checkState() == Qt.CheckState.Checked else out.add(i)
        self._sum()

    def _chosen(self):
        names = [self.list.item(n).data(Qt.ItemDataRole.UserRole) for n in range(self.list.count())
                 if self.list.item(n).checkState() == Qt.CheckState.Checked]
        found = [(name, [r["id"] for r in self.found[name] if r["id"] not in self.out[name]]) for name in names]
        return [(name, ids) for name, ids in found if ids]

    def _sum(self):
        chosen = self._chosen()
        more = [n for n, rows in self.found.items() if len(rows) > MOST]
        self.summary.setText(t("Albums: {n}, with {what}", n=len(chosen), what=count(len({i for _n, ids in chosen for i in ids})))
                             + ("  ·  " + t("only the first {n} of an album are shown, all go into it", n=MOST) if more else ""))
        self.go.setEnabled(bool(chosen))

    def _make(self):
        self.answer = self._chosen()
        self.accept()

    def done(self, code):
        if self.job is not None:
            self.job.requestInterruption()
            self.job.wait()
        super().done(code)


class History(QDialog):
    """What the gallery did to the files, and back."""
    undo_asked = Signal(int)

    def __init__(self, parent, lib):
        super().__init__(parent)
        self.lib = lib
        self.setWindowTitle(t("File operations"))
        self.resize(820, 520)
        col = QVBoxLayout(self)
        col.setContentsMargins(18, 16, 18, 16)
        self.tree = QTreeWidget()
        self.tree.setHeaderLabels([t("When"), t("What"), t("Files"), t("State")])
        self.tree.header().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self.tree.header().setStretchLastSection(False)
        self.tree.header().resizeSection(0, 190)
        names = {MOVE: t("Move"), COPY: t("Copy"), RENAME: t("Rename"), TRASH: t("Trash")}
        states = {"undone": t("undone"), "partly undone": t("partly undone"), "interrupted": t("interrupted"),
                  "running": t("running"), "nothing": t("nothing done")}
        self.ops = {o["id"]: o for o in lib.operations()}
        for o in self.ops.values():
            item = QTreeWidgetItem([date(o["time"], "d MMM yyyy") + time.strftime("  %H:%M", time.localtime(o["time"])),
                                    f"{names[o['kind']]}: {o['title']}", str(o["files"]), states.get(o["state"], "")])
            item.setData(0, Qt.ItemDataRole.UserRole, o["id"])
            item.setChildIndicatorPolicy(QTreeWidgetItem.ChildIndicatorPolicy.ShowIndicator)
            self.tree.addTopLevelItem(item)
        self.tree.itemExpanded.connect(self._files)
        self.tree.currentItemChanged.connect(self._picked)
        col.addWidget(self.tree, 1)
        foot = QHBoxLayout()
        foot.addStretch()
        close = QPushButton(t("Close"))
        close.clicked.connect(self.reject)
        self.go = QPushButton(t("Undo…"))
        self.go.setObjectName("primary")
        self.go.setAutoDefault(False)
        self.go.setEnabled(False)
        self.go.clicked.connect(lambda: (self.accept(), self.undo_asked.emit(self._op()["id"])))
        foot.addWidget(close)
        foot.addWidget(self.go)
        col.addLayout(foot)
        if self.tree.topLevelItemCount():
            self.tree.setCurrentItem(self.tree.topLevelItem(0))

    def _files(self, item):
        if item.childCount() or item.parent():
            return
        for m in self.lib.moves(item.data(0, Qt.ItemDataRole.UserRole))[:500]:
            child = QTreeWidgetItem(["", f"{m['src']}  →  {m['dst'] or t('trash')}", "", m["why"]])
            child.setToolTip(1, child.text(1))
            item.addChild(child)

    def _op(self):
        item = self.tree.currentItem()
        while item is not None and item.parent():
            item = item.parent()
        return self.ops[item.data(0, Qt.ItemDataRole.UserRole)] if item else None

    def _picked(self, *_):
        o = self._op()
        self.go.setEnabled(bool(o) and o["files"] > 0 and o["state"] != "running")


class Export(QDialog):
    """Copies to give away: smaller if wanted, and without what is written inside the file."""

    def __init__(self, parent, rows):
        super().__init__(parent)
        self.rows = rows
        self.setWindowTitle(t("Export copies"))
        col = QVBoxLayout(self)
        col.setContentsMargins(18, 16, 18, 16)
        hint = QLabel(t("Makes new files without descriptions, tags, place and camera data. The originals do not change."))
        hint.setWordWrap(True)
        col.addWidget(hint)
        form = QFormLayout()
        self.side = QComboBox()
        for title, side in ((t("Original size"), 0), (t("Large (2560 pixels)"), 2560), (t("Medium (1600 pixels)"), 1600),
                            (t("Small (1024 pixels)"), 1024)):
            self.side.addItem(title, side)
        self.side.setCurrentIndex(1)
        self.format = QComboBox()
        self.format.addItems(["JPEG", "PNG", "WebP"])
        self.quality = QSpinBox()
        self.quality.setRange(40, 100)
        self.quality.setValue(88)
        self.format.currentTextChanged.connect(lambda f: self.quality.setEnabled(f != "PNG"))
        form.addRow(t("Size"), self.side)
        form.addRow(t("Format"), self.format)
        form.addRow(t("Quality"), self.quality)
        col.addLayout(form)
        foot = QHBoxLayout()
        foot.addStretch()
        cancel = QPushButton(t("Cancel"))
        cancel.clicked.connect(self.reject)
        go = QPushButton(t("Export {what}…", what=count(len(rows))))
        go.setObjectName("primary")
        go.clicked.connect(self._go)
        foot.addWidget(cancel)
        foot.addWidget(go)
        col.addLayout(foot)

    def _go(self):
        folder = QFileDialog.getExistingDirectory(self, t("Where to put the copies"), config.pictures_folder())
        if not folder:
            return
        side, form, quality, rows = self.side.currentData() or 30000, self.format.currentText(), self.quality.value(), self.rows
        self.setEnabled(False)

        def work(_lib, step, stop):
            result = organizer.Result(0)
            for n, r in enumerate(rows):
                step(n, len(rows))
                if stop():
                    result.stopped = True
                    break
                why = export_one(r["path"], folder, side, form, quality)
                if why:
                    result.failed.append((r["path"], why))
                else:
                    result.done += 1
            return result

        def finished(result):
            self.setEnabled(True)
            self.accept()
            if result is not None:
                tell(self.parent(), self.windowTitle(), *result_text(result, COPY))
        self.running = work_on_files(self, self.parent().lib, self.windowTitle(), work, finished)


def export_one(path, folder, side, form, quality=88):
    """"" when it worked, else why not."""
    from PySide6.QtGui import QImage, QPainter
    image = pictures.load(path, side)[0]
    if image is None:
        return t("This picture can't be read")
    bare = QImage(image.size(), QImage.Format.Format_RGB32)     # a new one: texts of the file stay behind
    p = QPainter(bare)
    p.drawImage(0, 0, image)
    p.end()
    stem, ext, n = os.path.splitext(os.path.basename(path))[0], {"JPEG": ".jpg", "PNG": ".png", "WebP": ".webp"}[form], 1
    while True:
        out = os.path.join(folder, stem + (f" ({n})" if n > 1 else "") + ext)
        try:
            os.close(os.open(out, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644))
            break
        except FileExistsError:
            n += 1
        except OSError as e:
            return e.strerror
    if not bare.save(out, form, -1 if form == "PNG" else quality):
        os.unlink(out)
        return t("The file can't be written")
    return ""
