# Copyright (C) 2026 Enrico Miot (EndrX)
# Licensed under GNU GPL v3 or later — see the LICENSE file or <https://www.gnu.org/licenses/>
# SPDX-License-Identifier: GPL-3.0-or-later
"""The settings window. Every change is saved and used at once."""

import os
import shutil

from PySide6.QtCore import QProcess, Qt, Signal
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QFileDialog, QFormLayout, QHBoxLayout, QLabel, QLineEdit,
                               QListWidget, QPushButton, QSpinBox, QStackedWidget, QVBoxLayout, QWidget)

from . import VERSION, config, metadata, organizer, theme, translate, words
from .dialogs import ask
from .i18n import LANGUAGES, t


class Settings(QDialog):
    changed = Signal(str)               # the key
    look_asked = Signal()

    def __init__(self, parent, facts=None):
        """facts: what the indexer knows: looks (descriptions it makes by itself), seconds, embedder."""
        super().__init__(parent)
        self.facts = facts or {}
        self.setWindowTitle(t("Settings"))
        self.resize(800, 560)
        self.values = config.load()
        row = QHBoxLayout(self)
        row.setContentsMargins(16, 16, 16, 16)
        row.setSpacing(18)
        self.names = QListWidget()
        self.names.setFixedWidth(180)
        self.pages = QStackedWidget()
        row.addWidget(self.names)
        col = QVBoxLayout()
        col.addWidget(self.pages, 1)
        foot = QHBoxLayout()
        reset = QPushButton(t("Default values…"))
        reset.setAutoDefault(False)
        reset.clicked.connect(self._reset)
        version = QLabel(f"sk_images {VERSION}")
        version.setObjectName("muted")
        close = QPushButton(t("Close"))
        close.clicked.connect(self.accept)
        foot.addWidget(reset)
        foot.addWidget(version)
        foot.addStretch()
        foot.addWidget(close)
        col.addLayout(foot)
        row.addLayout(col, 1)
        self.names.currentRowChanged.connect(self.pages.setCurrentIndex)
        self._fill()

    def _fill(self):
        at = max(0, self.names.currentRow())
        self.names.clear()
        while self.pages.count():
            self.pages.removeWidget(self.pages.widget(0))
        for title, build in ((t("Appearance"), self._appearance), (t("Library"), self._library),
                             (t("Open pictures"), self._viewer), (t("Files on the disk"), self._files),
                             (t("Descriptions"), self._descriptions)):
            page = QWidget()
            self.form = QFormLayout(page)
            self.form.setVerticalSpacing(12)
            self.form.setHorizontalSpacing(16)
            self.form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
            build()
            self.names.addItem(title)
            self.pages.addWidget(page)
        self.names.setCurrentRow(at)

    def _set(self, key, value):
        if self.values[key] != value:
            self.values = config.change(**{key: value})
            self.changed.emit(key)

    # ── kinds of rows ──
    def _choice(self, title, key, options):
        box = QComboBox()
        for text, value in options:
            box.addItem(text, value)
        box.setCurrentIndex(max(0, box.findData(self.values[key])))
        box.currentIndexChanged.connect(lambda _n: self._set(key, box.currentData()))
        self.form.addRow(title, box)
        return box

    def _switch(self, title, key):
        box = QCheckBox(title)
        box.setChecked(self.values[key])
        box.toggled.connect(lambda on: self._set(key, on))
        self.form.addRow(box)
        return box

    def _number(self, title, key, low, high, unit, step=1):
        box = QSpinBox()
        box.setRange(low, high)
        box.setSingleStep(step)
        box.setSuffix(" " + unit)
        box.setKeyboardTracking(False)
        box.setValue(self.values[key])
        box.valueChanged.connect(lambda n: self._set(key, n))
        self.form.addRow(title, box)

    def _note(self, text):
        label = QLabel(text)
        label.setWordWrap(True)
        label.setObjectName("muted")
        self.form.addRow(label)
        return label

    def _text(self, title, key, hint="", check=None):
        """check(text) -> what is wrong; a wrong text is not saved."""
        edit, wrong = QLineEdit(self.values[key]), QLabel()
        edit.setPlaceholderText(hint)
        wrong.setObjectName("warning")
        wrong.setWordWrap(True)
        wrong.hide()

        def save():
            text = edit.text().strip()
            why = check(text) if check else ""
            wrong.setText(why)
            wrong.setVisible(bool(why))
            if not why:
                self._set(key, text)
        edit.editingFinished.connect(save)
        self.form.addRow(title, edit)
        self.form.addRow("", wrong)
        return edit, save

    def _folders(self, title, key, add=True):
        box = QWidget()
        col = QVBoxLayout(box)
        col.setContentsMargins(0, 0, 0, 0)
        items = QListWidget()
        items.setMaximumHeight(110)
        items.addItems(self.values[key])
        col.addWidget(items)
        line = QHBoxLayout()

        def put():
            folder = QFileDialog.getExistingDirectory(self, title, os.path.expanduser("~"))
            if folder and folder not in self.values[key]:
                self._set(key, sorted([*self.values[key], folder]))
                items.clear()
                items.addItems(self.values[key])

        def take():
            chosen = [i.text() for i in items.selectedItems()]
            self._set(key, [f for f in self.values[key] if f not in chosen])
            items.clear()
            items.addItems(self.values[key])
        for text, slot in ((t("Add…"), put), (t("Remove"), take)):
            b = QPushButton(text)
            b.setAutoDefault(False)
            b.clicked.connect(slot)
            line.addWidget(b)
        line.addStretch()
        col.addLayout(line)
        self.form.addRow(title, box)

    # ── pages ──
    def _appearance(self):
        look = QComboBox()
        for text, value in ((t("Dark"), "dark"), (t("Light"), "light")):
            look.addItem(text, value)
        look.setCurrentIndex(look.findData(theme.read() or "dark"))
        look.currentIndexChanged.connect(lambda _n: (theme.save(look.currentData()), self.changed.emit("theme")))
        self.form.addRow(t("Theme (of all the SKAI apps)"), look)
        self._choice(t("Language"), "language", [(t("Like the system"), "")] + [(name, code) for code, name in LANGUAGES])
        self._choice(t("At start, open"), "start", [(t("All the photos"), "all"), (t("Where I was"), "last")])
        self._choice(t("Headings of the photos"), "dates", [(t("Days"), "day"), (t("Months"), "month"), (t("Years"), "year"),
                                                            (t("None"), "none")])
        self._switch(t("Thumbnails fill their square (their edges are cut)"), "fill")
        self._switch(t("Show the file names"), "show_names")
        self._choice(t("A picture opens with"), "click", [(t("a double click"), "double"), (t("one click"), "single")])
        self._number(t("A new event starts after a pause of"), "event_hours", 1, 240, t("hours"))

    def _library(self):
        self._choice(t("Look for pictures"), "where", [(t("on the whole disk of the home folder"), "all"),
                                                       (t("only in the folders below"), "folders")])
        self._folders(t("Folders to look at"), "folders")
        self._folders(t("Hidden folders"), "skip_folders")
        self._number(t("Leave out pictures smaller than"), "min_side", 16, 2000, t("pixels"), 20)
        self._note(t("System folders, hidden folders and software projects are always left out. To add another disk, "
                     "add its folder."))
        look = QPushButton(t("Look again now"))
        look.setAutoDefault(False)
        look.clicked.connect(self.look_asked)
        self.form.addRow(look)

    def _viewer(self):
        self._choice(t("The mouse wheel"), "wheel", [(t("zooms (with Ctrl: next picture)"), "zoom"),
                                                     (t("goes to the next picture (with Ctrl: zooms)"), "step")])
        self._number(t("Slide show: every"), "slideshow_seconds", 1, 120, t("seconds"))
        self._switch(t("Slide show: start again after the last one"), "slideshow_loop")
        edit, _save = self._text(t("Program for “Edit”"), "editor", t("the default program"),
                                 lambda c: "" if not c or shutil.which(c.split()[0]) else t("This program is not installed"))
        edit.setToolTip(t("A command, for example: gimp"))

    def _files(self):
        edit, save = self._text(t("Organise into"), "destination", config.pictures_folder(),
                                lambda f: organizer.bad_destination(os.path.expanduser(f))[0] if f else "")
        browse = QPushButton(t("Choose…"))
        browse.setAutoDefault(False)

        def choose():
            folder = QFileDialog.getExistingDirectory(self, t("Destination"), edit.text() or config.pictures_folder())
            if folder:
                edit.setText(folder)
                save()
        browse.clicked.connect(choose)
        self.form.addRow("", browse)
        self._text(t("Folders"), "folder_pattern", "", lambda p: organizer.bad_pattern(p, organizer.FOLDER_TOKENS))
        self._note(" ".join("{%s}" % w for w in organizer.FOLDER_TOKENS))
        self._text(t("File names"), "name_pattern", "{original}",
                   lambda p: organizer.bad_pattern(p, organizer.NAME_TOKENS) if p else t("Write at least {original}",
                                                                                         original="{original}"))
        self._note(" ".join("{%s}" % w for w in organizer.NAME_TOKENS))
        self._choice(t("If a different file has that name already"), "conflict",
                     [(t("Add a number to the new one"), "number"), (t("Leave the new one where it is"), "skip")])
        self._switch(t("Files that belong to a picture go along"), "companions")
        self._switch(t("Take away the folders left empty"), "remove_empty")
        self._switch(t("Ask before moving to the trash"), "confirm_trash")
        self._note(t("Moving, copying and renaming always show a preview and ask first."))

    def _descriptions(self):
        looks, seconds = self.facts.get("looks"), self.facts.get("seconds")
        self._choice(t("Descriptions of every picture"), "descriptions",
                     [(t("Automatic: {n} on this computer", n=looks) if looks else t("Automatic"), 0)]
                     + [(str(n), n) for n in range(1, config.MOST_LOOKS + 1)])
        self._note(t("Each one looks at something else, and the search goes through all of them. Every picture gets its "
                     "first before any gets its second.")
                   + (" " + t("One takes about {n} seconds here.", n=round(float(seconds))) if seconds else ""))
        code = translate.language()
        if words.missing(code):
            self._note(t("Descriptions are in English, the language that the models know best. The dictionary that lets you "
                         "search in your language comes with the vision model."))
        elif code in words.SOURCES:
            self._note(t("Descriptions are in English, the language that the models know best. You can search in your "
                         "language: the dictionary is there (FreeDict)."))
        embedder = self.facts.get("embedder")
        self._note(t("The search also goes by meaning, with {model}.", model=embedder.removesuffix(":latest")) if embedder else
                   t("The search goes by words. To search by meaning too, add an embedding model in SKAI Manager, MODELS tab."))
        self._switch(t("Write descriptions, tags and stars into the picture files too"), "write_metadata")
        self._note(t("Other programs see them, and so does who gets the file. Otherwise they stay in the gallery only.")
                   + ("" if metadata.available() else "\n" + t("ExifTool is not installed: nothing is written into the files.")))
        self._switch(t("Describe also when the computer runs on its battery"), "on_battery")
        self._note(t("The model that describes the pictures is chosen in SKAI Manager (Alt + F9)."))
        program = os.path.expanduser("~/.launcher/skai_manager.py")
        if os.path.isfile(program):
            b = QPushButton(t("Open SKAI Manager"))
            b.setAutoDefault(False)
            b.clicked.connect(lambda: QProcess.startDetached("python3", [program]))
            self.form.addRow(b)

    def _reset(self):
        if ask(self, t("Settings"), t("Put every setting back to its default value?"), t("Default values"),
               t("The lists of folders stay as they are. Pictures, albums and descriptions are not touched.")):
            keep = {k: self.values[k] for k in ("where", "folders", "skip_folders", "last_view")}
            config.save({**config.DEFAULTS, **keep})
            self.values = config.load()
            self._fill()
            self.changed.emit("all")

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            return                      # Enter ends the writing of a text, not the window
        super().keyPressEvent(event)
