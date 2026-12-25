# Copyright (C) 2026 Enrico Miot (EndrX)
# Licensed under GNU GPL v3 or later — see the LICENSE file or <https://www.gnu.org/licenses/>
# SPDX-License-Identifier: GPL-3.0-or-later
"""The gallery window. On the left two kinds of places: the ones that exist only here (photos by date,
groups, albums) and the real folders of the disk. What touches the files goes through organizer.py."""

import json
import os
import shlex
import subprocess
import time
from pathlib import Path

from PySide6.QtCore import QMimeData, QProcess, QSize, QStandardPaths, Qt, QThreadPool, QTimer, QUrl, Signal
from PySide6.QtGui import QAction, QActionGroup, QColor, QDesktopServices, QImage, QKeySequence, QPalette, QShortcut
from PySide6.QtWidgets import (QApplication, QComboBox, QFileDialog, QHBoxLayout, QInputDialog, QLabel, QLineEdit, QMenu,
                               QPlainTextEdit, QPushButton, QSlider, QStackedWidget, QToolButton, QTreeWidget,
                               QTreeWidgetItem, QVBoxLayout, QWidget)

from . import config, grouping, icons, metadata, organizer, pictures, sight, theme
from .dialogs import Albums, Copies, Export, History, Job, Organize, ask, count, result_text, tell, work_on_files
from .grid import IDS_MIME, Photos, PhotoView, Thumbs, heads_by_date
from .i18n import t
from .library import Library
from .settings_ui import Settings
from .similar import Similarity
from .viewer import InfoPanel, Viewer, _short, split_labels

VIEW, ALBUM, SMART, FOLDER, ADD = "view", "album", "smart", "folder", "add"     # kinds of places
ROLE = Qt.ItemDataRole.UserRole


SKAI_MANAGER = "skorpion-skai-manager"      # its entry in the menu


def open_skai_manager():
    if QStandardPaths.locate(QStandardPaths.StandardLocation.ApplicationsLocation, SKAI_MANAGER + ".desktop"):
        return QProcess.startDetached("gtk-launch", [SKAI_MANAGER])[0]
    return False


def sight_status(state):
    return {
        "model error": t("The model of the search by content does not start: install it again in SKAI Manager"),
        "off": t("Search by content is turned off in SKAI Manager"),
        "memory": t("Search by content waits: not enough free memory"),
        "battery": t("Search by content waits for the charger"),
    }.get(state, "")


class Places(QTreeWidget):
    """The list on the left. Pictures dropped on an album are added to it, on a folder they are moved
    there (after the preview)."""
    dropped = Signal(str, object, list)

    def __init__(self):
        super().__init__()
        self.setObjectName("places")
        self.setHeaderHidden(True)
        self.setIndentation(14)
        self.setIconSize(QSize(18, 18))
        self.setAcceptDrops(True)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)

    def _target(self, event):
        item = self.itemAt(event.position().toPoint())
        kind, value = item.data(0, ROLE) or (None, None) if item else (None, None)
        good = kind in (ALBUM, FOLDER) or (kind, value) == (VIEW, "favourites")
        return (kind, value) if good and event.mimeData().hasFormat(IDS_MIME) else None

    def dragEnterEvent(self, event):
        event.accept() if event.mimeData().hasFormat(IDS_MIME) else event.ignore()

    def dragMoveEvent(self, event):
        event.accept() if self._target(event) else event.ignore()

    def dropEvent(self, event):
        target = self._target(event)
        if target:
            event.accept()
            ids = json.loads(bytes(event.mimeData().data(IDS_MIME)))
            QTimer.singleShot(0, lambda: self.dropped.emit(*target, ids))      # the drag has to end first


class Gallery(QWidget):
    def __init__(self, library=None):
        super().__init__()
        self.lib = library or Library()
        self.settings = s = config.load()
        organizer.close_interrupted(self.lib)
        self.view = tuple(s["last_view"]) if s["start"] == "last" and len(s["last_view"]) == 2 else (VIEW, "all")
        self.group = None               # title of the opened group
        self.like = None                # id: "find similar" of that picture
        self.filters = {}
        self.job = None                 # groups that take a while
        self.shows = {}                 # {searched text: ([ids of the pictures that show it], when)}
        self.sight_job = None
        self._to_write = []             # words for the files, in the order they were given
        self._writes = False
        self.works = 0                  # things that are being done to the files
        self._version = None
        self._grouped_at = 0
        self._open_places = {"folders"}
        self.setWindowTitle("sk_images")
        self.resize(1240, 800)
        self._build()
        self._apply_theme(theme.read() or "dark")
        self._watcher = theme.watch(self, self._apply_theme)
        self._apply_settings()
        self._fill_places()
        self.refresh()
        self._timer = QTimer(self, interval=2000)
        self._timer.timeout.connect(self._poll)
        self._timer.start()

    # ── window ──
    def _build(self):
        self.thumbs = Thumbs(self)
        outer = QHBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        self.pages = QStackedWidget()
        outer.addWidget(self.pages, 1)
        self.info = InfoPanel()
        self.info.hide()
        self.info.described.connect(self._describe)
        self.info.labelled.connect(self._label)
        self.info.rated.connect(self._rate)
        self.info.favoured.connect(self._favour)
        self.info.folder_asked.connect(lambda f: self._go((FOLDER, f)))
        outer.addWidget(self.info)
        self._tools = []                # [(button, icon)]

        main = QWidget()
        row = QHBoxLayout(main)
        row.setContentsMargins(12, 12, 12, 12)
        row.setSpacing(12)
        left = QWidget()
        left.setFixedWidth(236)
        col = QVBoxLayout(left)
        col.setContentsMargins(0, 0, 0, 0)
        title = QLabel("SK_IMAGES")
        title.setObjectName("title")
        col.addWidget(title)
        self.places = Places()
        self.places.currentItemChanged.connect(self._place_changed)
        self.places.itemClicked.connect(self._place_clicked)
        self.places.itemExpanded.connect(lambda i: self._opened_place(i, True))
        self.places.itemCollapsed.connect(lambda i: self._opened_place(i, False))
        self.places.customContextMenuRequested.connect(self._place_menu)
        self.places.dropped.connect(self._dropped)
        col.addWidget(self.places, 1)
        row.addWidget(left)

        right = QVBoxLayout()
        right.setSpacing(8)
        bar = QHBoxLayout()
        self.search = QLineEdit()
        self.search.setPlaceholderText(t("Search names, tags and what is in the pictures…"))
        self.search.setClearButtonEnabled(True)
        self._typing = QTimer(self, singleShot=True, interval=250)
        self._typing.timeout.connect(self._searched)
        self.search.textChanged.connect(lambda _t: self._typing.start())
        bar.addWidget(self.search, 1)
        self.btn_filter = self._tool(bar, "filter", t("Filter"), menu=self._filter_menu)
        self.btn_sort = self._tool(bar, "sort", t("Sort"), menu=self._sort_menu)
        self.size = QSlider(Qt.Orientation.Horizontal)
        self.size.setRange(90, 340)
        self.size.setFixedWidth(110)
        self.size.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.size.setToolTip(t("Size of the thumbnails (Ctrl + wheel)"))
        self.size.valueChanged.connect(self._resized)
        self._save_size = QTimer(self, singleShot=True, interval=500)
        self._save_size.timeout.connect(lambda: self._keep(tile=self.size.value()))
        bar.addWidget(self.size)
        self._tool(bar, "info", t("Information (I)"), self._toggle_info)
        self._tool(bar, "menu", t("Menu"), menu=self._main_menu)
        right.addLayout(bar)

        head = QHBoxLayout()
        self.btn_back = QToolButton()
        self.btn_back.setToolTip(t("Back (Esc)"))
        self.btn_back.clicked.connect(self._leave)
        self._tools.append((self.btn_back, "back"))
        head.addWidget(self.btn_back)
        self.heading = QLabel()
        self.heading.setObjectName("big")
        self.heading.setTextFormat(Qt.TextFormat.PlainText)
        head.addWidget(self.heading)
        self.number = QLabel()
        self.number.setObjectName("muted")
        head.addWidget(self.number)
        head.addStretch(1)
        self.by_label = QLabel(t("Group by"))
        self.by_label.setObjectName("muted")
        self.by = QComboBox()
        for rule in grouping.RULES:
            self.by.addItem(grouping.rule_title(rule), rule)
        self.by.currentIndexChanged.connect(self._regroup)
        head.addWidget(self.by_label)
        head.addWidget(self.by)
        self.btn_album = QPushButton(t("Make an album"))
        self.btn_album.setToolTip(t("An album with these pictures. The files stay where they are."))
        self.btn_album.clicked.connect(self._album_of_view)
        head.addWidget(self.btn_album)
        self.btn_copies = QPushButton(t("Choose what to delete…"))
        self.btn_copies.clicked.connect(self._clean_copies)
        head.addWidget(self.btn_copies)
        self.btn_organize = QPushButton(t("Organise on the disk…"))
        self.btn_organize.setToolTip(t("Moves the files of these pictures into real folders. First you see a preview."))
        self.btn_organize.clicked.connect(self._organize_view)
        head.addWidget(self.btn_organize)
        right.addLayout(head)
        self.hint = QLabel()
        self.hint.setObjectName("muted")
        self.hint.setWordWrap(True)
        right.addWidget(self.hint)

        self.grid = Photos(self)
        self.list = PhotoView(self.grid, self.thumbs)
        self.list.opened.connect(self._open)
        self.list.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.list.customContextMenuRequested.connect(lambda p: self._picture_menu(self.list.viewport().mapToGlobal(p)))
        self.list.arranged.connect(self._arrange)
        self.list.zoomed.connect(lambda d: self.size.setValue(self.size.value() + 20 * d))
        self.list.selectionModel().selectionChanged.connect(lambda *_: self._selected())
        right.addWidget(self.list, 1)
        self.selection = self._selection_bar()
        right.addWidget(self.selection)
        foot = QHBoxLayout()
        self.status = QLabel()
        self.status.setObjectName("muted")
        self.status.setWordWrap(True)
        foot.addWidget(self.status, 1)
        self.btn_content = QPushButton(t("Search by what is in the pictures…"))
        self.btn_content.clicked.connect(self._want_content)
        foot.addWidget(self.btn_content)
        right.addLayout(foot)
        row.addLayout(right, 1)
        self.pages.addWidget(main)

        self.viewer = Viewer(self.thumbs)
        self.viewer.closed.connect(self._close_viewer)
        self.viewer.moved.connect(self._show_info)
        self.viewer.asked.connect(self._viewer_asked)
        self.pages.addWidget(self.viewer)
        self._shortcuts()

    def _tool(self, layout, icon, tip, slot=None, menu=None):
        b = QToolButton()
        b.setToolTip(tip)
        b.setIconSize(QSize(20, 20))
        if menu:
            m = QMenu(b)
            m.aboutToShow.connect(lambda: (m.clear(), menu(m)))
            b.setMenu(m)
            b.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        else:
            b.clicked.connect(lambda _c=False: slot())
        layout.addWidget(b)
        self._tools.append((b, icon))
        return b

    def _selection_bar(self):
        """What can be done with the selected pictures; it is there only when some are."""
        bar = QWidget()
        bar.setObjectName("selection")
        bar.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        line = QHBoxLayout(bar)
        line.setContentsMargins(12, 4, 6, 4)
        self.chosen = QLabel()
        line.addWidget(self.chosen)
        line.addStretch()
        self._tool(line, "heart", t("Favourite (F)"), self._favour)
        self._tool(line, "album", t("Add to album"), menu=self._album_choice)
        self._tool(line, "tag", t("Add tags… (T)"), self._add_labels)
        self._tool(line, "move", t("Move to a folder…"), self._move_to)
        self._tool(line, "trash", t("Move to the trash (Del)"), self._trash)
        self._tool(line, "close", t("Select nothing (Esc)"), self.list.clearSelection)
        bar.hide()
        return bar

    def _shortcuts(self):
        K = Qt.Key

        def key(keys, slot, on=self):
            QShortcut(QKeySequence(keys), on, slot, context=Qt.ShortcutContext.WidgetWithChildrenShortcut)

        def plain(keys, slot):
            """Not while a text is written: there the key is a letter."""
            key(keys, lambda: None if self._writing() else slot(), self.pages)
        key(QKeySequence.StandardKey.Find, lambda: (self._close_viewer(), self.search.setFocus(), self.search.selectAll()))
        key("Ctrl+,", self._settings)
        key("F1", self._help)
        key("F11", self._full)
        key("Ctrl++", lambda: self._bigger(1))
        key("Ctrl+=", lambda: self._bigger(1))
        key("Ctrl+-", lambda: self._bigger(-1))
        key("Ctrl+E", self._export)
        plain("Ctrl+C", self._copy)
        plain("Ctrl+Z", self._undo_last)
        plain("F", self._favour)
        plain("I", self._toggle_info)
        plain("T", self._add_labels)
        plain("F2", self._rename)
        plain(K.Key_Delete, self._trash)
        plain("F5", self._slides)
        for n in range(6):
            plain(str(n), lambda n=n: self._rate(n))
        v = self.viewer
        for keys, slot in ((K.Key_Left, lambda: v.step(-1)), (K.Key_Right, lambda: v.step(1)), (K.Key_Backspace, lambda: v.step(-1)),
                           (K.Key_Space, lambda: v.step(1)), (K.Key_PageUp, lambda: v.step(-1)),
                           (K.Key_PageDown, lambda: v.step(1)), (K.Key_Home, lambda: v.go(0)),
                           (K.Key_End, lambda: v.go(len(v.rows) - 1)), ("+", lambda: v.canvas.zoom(1.25)),
                           ("-", lambda: v.canvas.zoom(1 / 1.25)), ("Z", v.canvas.real_size), ("R", lambda: self._turn(True)),
                           ("Shift+R", lambda: self._turn(False)), (K.Key_Escape, self._escape)):
            key(keys, slot, v)
        QShortcut(QKeySequence(K.Key_Escape), self.list, self._escape, context=Qt.ShortcutContext.WidgetShortcut)
        QShortcut(QKeySequence(K.Key_Escape), self.search, lambda: (self.search.clear(), self.list.setFocus()),
                  context=Qt.ShortcutContext.WidgetShortcut)

    def _writing(self):
        return isinstance(QApplication.focusWidget(), (QLineEdit, QPlainTextEdit))

    def _escape(self):
        if self.isFullScreen():
            self._full()
        elif self.pages.currentIndex() == 1:
            self.viewer.closed.emit()
        elif self.list.selectionModel().hasSelection():
            self.list.clearSelection()
        else:
            self._leave()

    def _apply_theme(self, name):
        self.theme = name
        c = theme.PALETTES[name]
        self.setStyleSheet(theme.stylesheet(name, icons.file))
        colours = self.palette()
        colours.setColor(QPalette.ColorRole.Highlight, QColor(c["accent"]))
        colours.setColor(QPalette.ColorRole.HighlightedText, QColor(c["on_accent"]))
        QApplication.setPalette(colours)
        for button, icon in self._tools:
            button.setIcon(icons.icon(icon, c["text"]))
        self.list.palette_ = c
        self.list.viewport().update()
        self.viewer.set_colours(c)
        self.info.set_colours(c)
        self._fill_places()

    def _apply_settings(self):
        self.settings = s = config.load()
        self.size.blockSignals(True)
        self.size.setValue(s["tile"])
        self.size.blockSignals(False)
        self.by.blockSignals(True)
        self.by.setCurrentIndex(max(0, self.by.findData(s["group_by"])))
        self.by.blockSignals(False)
        self.list.configure(self.size.value(), s["fill"], s["show_names"], s["click"] == "single")

    def _keep(self, **values):
        self.settings = config.change(**values)

    def _resized(self, tile):
        s = self.settings
        self.list.configure(tile, s["fill"], s["show_names"], s["click"] == "single")
        self._save_size.start()

    def _bigger(self, by):
        if self.pages.currentIndex() == 1:
            self.viewer.canvas.zoom(1.25 if by > 0 else 1 / 1.25)
        else:
            self.size.setValue(self.size.value() + 20 * by)

    # ── the places on the left ──
    def _fill_places(self):
        tree, c = self.places, theme.PALETTES[self.theme]
        scroll = tree.verticalScrollBar().value()
        tree.blockSignals(True)
        tree.clear()

        def row(text, data, icon="", parent=tree, tip="", number=None):
            item = QTreeWidgetItem(parent, [text if number is None else f"{text}  {number}"])
            item.setData(0, ROLE, data)
            item.setToolTip(0, tip)
            if icon:
                item.setIcon(0, icons.icon(icon, c["accent2"] if data == self.view else c["muted"]))
            if data == self.view:
                tree.setCurrentItem(item)
            return item

        def section(text, key, tip):
            item = QTreeWidgetItem(tree, [text])
            item.setData(0, ROLE, (None, key))
            item.setFlags(Qt.ItemFlag.ItemIsEnabled)
            item.setToolTip(0, tip)
            font = item.font(0)
            font.setBold(True)
            item.setFont(0, font)
            return item
        row(t("Photos"), (VIEW, "all"), "photos")
        row(t("Favourites"), (VIEW, "favourites"), "heart")
        row(t("Groups"), (VIEW, "groups"), "groups", tip=t("The gallery puts them together by itself. No file moves."))
        row(t("Copies"), (VIEW, "copies"), "copies", tip=t("Equal files and nearly equal shots"))
        albums = section(t("ALBUMS"), "albums", t("Collections that exist only in the gallery"))
        for album_id, name, n in self.lib.albums():
            row(name, (ALBUM, album_id), "album", albums, t("Drag pictures here to add them; right click for more"), n)
        for smart_id, name, _query in self.lib.smart_albums():
            row(name, (SMART, smart_id), "smart", albums, t("Fills itself: a saved search"))
        row(t("New album…"), (ADD, None), "plus", albums)
        row(t("Albums by content…"), (ADD, "content"), "plus", albums, t("You write the names, the gallery proposes the pictures"))
        folders = section(t("FOLDERS ON THE DISK"), "folders", t("The real folders. Pictures dropped on one are moved there."))
        self._fill_folders(folders, row)
        albums.setExpanded("albums closed" not in self._open_places)
        folders.setExpanded("folders" in self._open_places)
        tree.blockSignals(False)
        tree.verticalScrollBar().setValue(scroll)

    def _fill_folders(self, top, row):
        """The folders with pictures as a tree; a folder with nothing but one folder in it is joined to it."""
        tree = {}
        for path, n in self.lib.folders():
            node = tree
            for part in path.strip("/").split("/"):
                node = node.setdefault(part, {})
            node[None] = n

        def total(node):
            return node.get(None, 0) + sum(total(v) for k, v in node.items() if k is not None)

        def add(parent, name, path, node):
            while None not in node and len(node) == 1:
                (part, node), = node.items()
                name, path = f"{name}/{part}", f"{path}/{part}"
            shown = _short(path) if parent is top else name
            item = row(shown, (FOLDER, path), "folder", parent, path, total(node))
            for part in sorted((k for k in node if k is not None), key=str.casefold):
                add(item, part, f"{path}/{part}", node[part])
            item.setExpanded(path in self._open_places)
        if None not in tree and len(tree) == 1:         # everything is below one folder: start from there
            path, node = "", tree
            while None not in node and len(node) == 1:
                (part, node), = node.items()
                path += "/" + part
            if None in node:
                add(top, os.path.basename(path), path, node)
            else:
                for part in sorted(node, key=str.casefold):
                    add(top, part, f"{path}/{part}", node[part])
        else:
            for part in sorted((k for k in tree if k is not None), key=str.casefold):
                add(top, part, "/" + part, tree[part])

    def _opened_place(self, item, on):
        kind, value = item.data(0, ROLE)
        key, on = ("albums closed", not on) if value == "albums" else (value, on)
        (self._open_places.add if on else self._open_places.discard)(key)

    def _place_changed(self, item, _old):
        data = item.data(0, ROLE) if item else (None, None)
        if data[0] in (VIEW, ALBUM, SMART, FOLDER):
            self._go(tuple(data))

    def _place_clicked(self, item, _column):
        data = tuple(item.data(0, ROLE))
        if data[0] is None:
            item.setExpanded(not item.isExpanded())
        elif data[0] == ADD:
            self._make_albums() if data[1] else self.new_album([])
        elif data == self.view and (self.group is not None or self.like is not None or self.search.text()):
            self._go(data)              # the view that is already open: back to its start

    def _go(self, view):
        self._close_viewer(False)
        self.view, self.group, self.like, self.filters = view, None, None, {}
        self._keep(last_view=list(view))
        self._set_search("")
        self._fill_places()
        self.refresh()
        self.list.verticalScrollBar().setValue(0)

    def _set_search(self, text):
        self.search.blockSignals(True)
        self.search.setText(text)
        self.search.blockSignals(False)
        self._typing.stop()

    # ── content ──
    def _searched(self):
        self.group = self.like = None
        self.refresh()
        self.list.verticalScrollBar().setValue(0)

    def _search(self, text):
        """The pictures with these words in their name, tags or description, then those that show it (they
        come a moment later)."""
        rows = self.lib.search(text)
        self.by_words = {r["id"] for r in rows}
        ids, when = self.shows.get(text, ((), 0))
        if time.time() - when > 30:     # the library may have changed
            self._look_for(text)
        return rows + self.lib.some((i for i in ids if i not in self.by_words), seen=True)

    def _look_for(self, text):
        if self.sight_job is not None or not (sight.readable(text) and sight.ready()):
            return                      # one at a time: the end of that one looks for the present text

        def work(_job):
            return [i for i, _score in self.lib.sight.search(sight.reader().read(text))]

        def ended(ids):
            old = self.shows.get(text, ([], 0))[0]
            self.shows[text] = ids, time.time()
            self.sight_job = None
            now = self._searched_text()
            if now and (now != text or ids != old):
                self.refresh()
        self.sight_job = job = Job(work, self)
        job.done.connect(ended)
        job.broke.connect(lambda _why: ended([]))
        job.start()

    def _want_content(self):
        """The gallery downloads nothing: the model comes from SKAI Manager, like those of the other apps."""
        self._keep(content=True)
        self._fill_status()
        if not sight.ready() and ask(
                self, t("Search by content"), t("The vision model is not installed: get it in SKAI Manager, in the MODELS tab."),
                t("Open SKAI Manager"), t("Then the gallery looks at every picture once, in the background, and finds them "
                                          "by what they show. Everything stays on this computer.")) \
                and not open_skai_manager():
            tell(self, t("Search by content"), t("SKAI Manager was not found on this computer."))

    def _searched_text(self):
        """What is looked for now: in the search field, or by an album that fills itself."""
        if self.like is not None:
            return ""
        kind, value = self.view
        saved = next((q.get("text", "") for i, _n, q in self.lib.smart_albums() if i == value), "") if kind == SMART else ""
        return self.search.text().strip() or saved

    def _rows(self):
        """(heading, pictures) of the place that is open, before the filters."""
        kind, value = self.view
        text = self.search.text().strip()
        if self.like is not None:
            me = self.lib.get(self.like)
            rows = Similarity(self.lib.all(), self.lib.sight).like(self.like) if me and me["shown"] and not me["missing"] \
                and not me["hidden"] else []
            return t("Similar to {name}", name=me["name"]) if me else "", rows
        if text:
            rows = self._search(text)
            return t("Search: {text}", text=text), rows
        if kind == ALBUM:
            return next((n for i, n, _c in self.lib.albums() if i == value), ""), self.lib.album(value)
        if kind == SMART:
            name, query = next(((n, q) for i, n, q in self.lib.smart_albums() if i == value), ("", {}))
            rows = self._search(query["text"]) if query.get("text") else self.lib.all()
            return name, [r for r in rows if grouping.matches(r, query.get("filters", {}))]
        if kind == FOLDER:
            return _short(value), self.lib.below(value)
        if value == "favourites":
            return t("Favourites"), [r for r in self.lib.all() if r["favourite"]]
        if value == "hidden":
            return t("Hidden pictures"), self.lib.hidden()
        if value == "groups":
            return t("Groups"), self.lib.all()
        if value == "copies":
            return t("Copies"), self.lib.all()
        return t("Photos"), self.lib.all()

    def _grouping(self):
        """The rule of the groups that are shown, "" when pictures are shown."""
        if self.like is not None or self.search.text().strip() or self.view[0] != VIEW:
            return ""
        return {"groups": self.settings["group_by"], "copies": "copies"}.get(self.view[1], "")

    def refresh(self):
        """Shows what the library holds now for the present place."""
        self._version = self.lib.version()
        heading, rows = self._rows()
        if self.filters:
            rows = [r for r in rows if grouping.matches(r, self.filters)]
        rule = self._grouping()
        self.list.can_arrange = self.view[0] == ALBUM and self.like is None and not self.search.text().strip()
        if self.job is not None:
            self.job.requestInterruption()
            self.job = None
        self.by_label.setVisible(self.view == (VIEW, "groups") and bool(rule))
        self.by.setVisible(self.by_label.isVisibleTo(self.by_label.parentWidget()))
        self.hint.setText({
            "groups": t("Groups live only in the gallery: no file moves. To make real folders out of them use "
                        "“Organise on the disk”."), "copies": t("Every group is the same picture or nearly the same shot. "
                                                                "Open a group to look at it.")}
            .get(self.view[1], "") if rule else "")
        self.hint.setVisible(bool(self.hint.text()))
        if not rule:
            self._show_rows(rows, heading)
        elif rule in ("similar", "copies"):         # compares everything: in another thread
            if not self.grid.grouped or self.heading.text() != heading:
                self._show([], True, heading, t("Comparing the pictures…"))
            self.job = job = Job(lambda j: grouping.copies(rows, j.stopped) if rule == "copies"
                                 else grouping.group(rows, rule, cancelled=j.stopped, store=self.lib.sight), self)
            job.done.connect(lambda groups: self._show_groups(groups, heading) if self.job is job else None)
            job.finished.connect(lambda: setattr(self, "job", None) if self.job is job else None)
            job.start()
        else:
            self._show_groups(grouping.group(rows, rule, self.settings["event_hours"]), heading)
        self._fill_status()

    def _show_groups(self, groups, heading):
        if self._grouping() == "folder":
            groups = [(_short(title), rows) for title, rows in groups]
        self._groups = groups
        if self.group is not None:
            rows = next((rows for title, rows in groups if title == self.group), None)
            if rows is not None:
                return self._show_rows(rows, self.group, arranged=self._grouping() == "copies")
            self.group = None
        empty = {"content": t("No tags on more than one picture yet: select some pictures and press T"),
                 "copies": t("No copies found")}.get(self._grouping(), "")
        self._show(groups, True, heading, empty)

    def _show_rows(self, rows, heading, arranged=False):
        """arranged: the order says something (albums, copies, likeness, search)."""
        arranged = arranged or self.list.can_arrange or self.like is not None or bool(self.search.text().strip())
        how = self.settings["sort"]
        if not arranged:
            rows = grouping.sort(rows, how)
        heads = heads_by_date(rows, self.settings["dates"]) if not arranged and how in ("newest", "oldest") else []
        if self.like is None and self.search.text().strip():
            exact = sum(r["id"] in self.by_words for r in rows)
            if exact < len(rows):
                heads = [h for h in ((t("With these words"), exact), (t("In the picture"), len(rows) - exact)) if h[1]]
        if self.filters:
            empty = t("Nothing passes the filters")
        elif self.view[0] == ALBUM:
            empty = t("This album is empty: drag pictures onto its name")
        elif self.view == (VIEW, "favourites"):
            empty = t("Press F on a picture you like: it comes here")
        else:
            empty = self._why_nothing() if self.search.text().strip() else t("No pictures here yet")
        self._show(rows, False, heading, empty, heads)

    def _why_nothing(self):
        """Until all the pictures were looked at, a search finds only some of them: says so."""
        total, left = self.lib.counts()
        if not left:
            return t("Nothing found")
        if not (self.settings["content"] and sight.ready()):
            return t("Nothing found among names, tags and descriptions. The search by what is in the pictures is off.")
        return t("Nothing found so far. {left} pictures of {total} are still to be looked at.", left=left, total=total)

    def _show(self, items, grouped, heading, empty="", heads=()):
        self.heading.setText(heading)
        self.number.setText(str(len(items)) if items else "")
        inside = self.group is not None or self.like is not None
        self.btn_back.setVisible(inside)
        copies = self._grouping() == "copies"
        self.btn_copies.setVisible(copies and bool(items))
        self.btn_organize.setVisible(not copies and bool(items))
        self.btn_album.setVisible(bool(items) and not copies and self.view[0] not in (ALBUM, SMART)
                                  and (inside or bool(self.search.text().strip()) or bool(self.filters)))
        self.list.empty_text = empty
        c = theme.PALETTES[self.theme]
        self.btn_filter.setIcon(icons.icon("filter", c["accent2"] if self.filters else c["text"]))
        same = (self.grid.grouped == grouped and list(heads) == self.grid.heads
                and Photos.key(self.grid.items, grouped) == Photos.key(items, grouped))
        if same:                        # only descriptions, hearts or stars changed: nothing moves
            self.grid.items = items
            self.list.viewport().update()
            return self._selected()
        chosen = {r["id"] for r in self.list.chosen()} if not self.grid.grouped else set()
        now = self.list.currentIndex().row()
        now = self.grid.cover(now)["id"] if 0 <= now < len(self.grid.items) else None
        scroll = self.list.verticalScrollBar().value()
        self.grid.show(items, grouped, list(heads))
        pick = self.list.selectionModel()
        if not grouped:
            for n, r in enumerate(items):
                if r["id"] in chosen:
                    pick.select(self.grid.index(n), pick.SelectionFlag.Select)
                if r["id"] == now:
                    pick.setCurrentIndex(self.grid.index(n), pick.SelectionFlag.NoUpdate)
        self.list.verticalScrollBar().setValue(scroll)
        self._selected()

    def _poll(self):
        if self.works or not self.isVisible() or self.lib.version() == self._version:
            return
        if self.pages.currentIndex() == 1:
            self._version = self.lib.version()
            row = self.viewer.row()
            if row and row["id"]:
                self.viewer.replace(self.lib.get(row["id"]))
                self._show_info()
            return
        if self._grouping() in ("similar", "copies") and time.time() - self._grouped_at < 60:
            return self._fill_status()          # comparing everything again: once a minute is enough
        self._grouped_at = began = time.time()
        self._fill_places()
        self.refresh()
        # while the indexer works something changes all the time: a big library is shown again less often
        self._timer.setInterval(max(2000, int((time.time() - began) * 20000)))

    def _again(self):
        """After a change made here."""
        self._fill_places()
        self.refresh()

    def _fill_status(self):
        total, left = self.lib.counts()
        state = self.lib.get_meta("status")
        parts = [count(total)]
        if state == "looking for pictures":
            parts.append(t("looking for pictures…"))
        wanted, why = self.settings["content"] and sight.ready(), sight_status(state)
        self.btn_content.setVisible(not wanted)
        if wanted and why:
            parts.append(why)
        if wanted and left:
            parts.append(t("{n} still to look at", n=left))
        self.status.setText("  ·  ".join(parts))

    # ── selection ──
    def _chosen(self):
        """The pictures a command works on: the open one, or the selected ones."""
        if self.pages.currentIndex() == 1:
            row = self.viewer.row()
            return [row] if row and row["id"] else []
        return self.list.chosen()

    def _selected(self):
        rows = self.list.chosen()
        self.selection.setVisible(bool(rows))
        if rows:
            self.chosen.setText(t("Selected: {n}", n=len(rows)) + "  ·  " + pictures.human(sum(r["size"] or 0 for r in rows)))
        self._show_info()

    def _show_info(self):
        if self.info.isHidden():
            return
        rows = self._chosen()
        row = rows[0] if len(rows) == 1 else None
        row = self.lib.get(row["id"]) if row else None
        self.info.show_row(row, self.lib.albums_of(row["id"]) if row else ())

    def _toggle_info(self):
        self.info.leave()
        self.info.setVisible(self.info.isHidden())
        if self.info.isVisible():
            self.info.suggest(self.lib.labels())
        self._show_info()

    # ── the menus of the bar ──
    def _filter_menu(self, menu):
        rows = self._rows()[1]
        f = self.filters

        def check(m, text, key, value):
            a = QAction(text, m, checkable=True, checked=f.get(key, grouping.FILTERS[key]) == value)
            a.triggered.connect(lambda: self._filter(key, value))
            m.addAction(a)
        a = QAction(t("Only favourites"), menu, checkable=True, checked=bool(f.get("favourite")))
        a.triggered.connect(lambda on: self._filter("favourite", on))
        menu.addAction(a)
        a = QAction(t("Without description"), menu, checkable=True, checked=bool(f.get("untold")))
        a.triggered.connect(lambda on: self._filter("untold", on))
        menu.addAction(a)
        menu.addSeparator()
        years = sorted({time.strftime("%Y", time.localtime(r["taken"])) for r in rows}, reverse=True)
        kinds = {grouping.kind(r) for r in rows}
        formats = sorted({grouping.file_format(r) for r in rows})
        for title, key, options in (
                (t("Stars"), "rating", [(t("{n} or more", n=n) if n < 5 else "5", n) for n in range(1, 6)]),
                (t("Year"), "year", [(y, y) for y in years]),
                (t("Type"), "kind", [(grouping.kind_title(k), k) for k in ("camera", "screenshot", "chat", "animation", "other")
                                     if k in kinds]),
                (t("Shape"), "shape", [(t("Wide"), "wide"), (t("Tall"), "tall"), (t("Square"), "square")]),
                (t("File format"), "format", [(x, x) for x in formats])):
            sub = menu.addMenu(title)
            check(sub, t("Any"), key, grouping.FILTERS[key])
            for text, value in options:
                check(sub, text, key, value)
        menu.addSeparator()
        a = menu.addAction(t("Save as an album that fills itself…"), self._save_smart)
        a.setEnabled(bool(self.filters or self.search.text().strip()))
        a = menu.addAction(t("No filters"), lambda: self._filter(None, None))
        a.setEnabled(bool(self.filters))

    def _filter(self, key, value):
        self.filters = grouping.active({**self.filters, key: value}) if key else {}
        self.refresh()
        self.list.verticalScrollBar().setValue(0)

    def _sort_menu(self, menu):
        groups = (("sort", ((t("Newest first"), "newest"), (t("Oldest first"), "oldest"), (t("By name"), "name"),
                            (t("Biggest files first"), "size"))),
                  ("dates", ((t("Headings: days"), "day"), (t("Headings: months"), "month"), (t("Headings: years"), "year"),
                             (t("No headings"), "none"))))
        for key, options in groups:
            one = QActionGroup(menu)
            for text, value in options:
                a = QAction(text, menu, checkable=True, checked=self.settings[key] == value)
                a.triggered.connect(lambda _on, k=key, v=value: (self._keep(**{k: v}), self.refresh()))
                one.addAction(a)
                menu.addAction(a)
            menu.addSeparator()

    def _main_menu(self, menu):
        menu.addAction(t("Albums by content…"), self._make_albums)
        menu.addAction(t("Import from a folder or a device…"), self._import)
        menu.addAction(t("File operations and undo…"), self._history)
        menu.addAction(t("Hidden pictures"), lambda: self._go((VIEW, "hidden")))
        menu.addAction(t("Slide show") + "\tF5", self._slides)
        menu.addSeparator()
        menu.addAction(t("Light theme") if self.theme == "dark" else t("Dark theme"), self._switch_theme)
        menu.addAction(t("Settings") + "\tCtrl+,", self._settings)
        menu.addAction(t("Keys") + "\tF1", self._help)

    def _regroup(self, _n):
        self._keep(group_by=self.by.currentData())
        self.group = None
        self.refresh()
        self.list.verticalScrollBar().setValue(0)

    def _switch_theme(self):
        name = "light" if self.theme == "dark" else "dark"
        theme.save(name)
        self._apply_theme(name)

    def _settings(self):
        dialog = Settings(self)
        dialog.changed.connect(self._setting_changed)
        dialog.look_asked.connect(lambda: self.lib.set_meta("look", str(time.time())))
        dialog.exec()

    def _setting_changed(self, key):
        if key == "theme":
            return self._apply_theme(theme.read() or "dark")
        if key == "language":
            tell(self, t("Language"), t("The language changes the next time you open the gallery."))
        self._apply_settings()
        self._again()

    def _help(self):
        tell(self, t("Keys"), "\n".join(f"{k}:  {what}" for k, what in (
            ("Ctrl + F", t("search")), (t("Enter, Space"), t("open")), ("Esc", t("back")), ("F", t("favourite")),
            ("1 … 5, 0", t("stars, none")), ("T", t("add tags")), ("I", t("information")), ("F2", t("rename")),
            (t("Del"), t("to the trash")), ("Ctrl + Z", t("undo the last thing done to the files")),
            ("Ctrl + C", t("copy")), ("Ctrl + E", t("export copies")), ("Ctrl + A", t("select everything")),
            ("R, Shift + R", t("turn the open picture")), ("+, -, Z", t("zoom, real size")), ("F5", t("slide show")),
            ("F11", t("full screen")), (t("Ctrl + wheel"), t("size of the thumbnails")))))

    # ── opening ──
    def _open(self, n):
        if self.grid.grouped:
            self.group = self.grid.items[n][0]
            self._show_groups(self._groups, self.heading.text())
            self.list.verticalScrollBar().setValue(0)
        else:
            self._view(self.grid.items, n)

    def _leave(self):
        if self.group is not None or self.like is not None:
            self.group = self.like = None
            self.refresh()

    def _view(self, rows, at):
        self.pages.setCurrentIndex(1)
        self.viewer.setFocus()
        self.viewer.open(rows, at)

    def _close_viewer(self, refresh=True):
        if self.pages.currentIndex() != 1:
            return
        self.viewer.stop()
        if self.isFullScreen():
            self._full()
        self.viewer.canvas.show_file("")
        at = self.viewer.row()
        self.pages.setCurrentIndex(0)
        self.list.setFocus()
        if refresh:
            self.refresh()
            n = next((n for n, r in enumerate(self.grid.items) if r["id"] == at["id"]), None) \
                if at and not self.grid.grouped else None
            if n is not None:           # the last picture that was open is in sight
                pick = self.list.selectionModel()
                pick.setCurrentIndex(self.grid.index(n), pick.SelectionFlag.NoUpdate)
                self.list.scrollTo(self.grid.index(n))

    def _viewer_asked(self, what):
        if what in ("left", "right"):
            self._turn(what == "right")
        elif what == "menu":
            b = self.viewer.buttons["menu"][0]
            self._picture_menu(b.mapToGlobal(b.rect().bottomLeft()))
        elif what == "play" and not self.isFullScreen():
            self._full()
        elif what in ("heart", "info", "trash", "full"):
            {"heart": self._favour, "info": self._toggle_info, "trash": self._trash, "full": self._full}[what]()

    def _full(self):
        if self.pages.currentIndex() != 1:
            return self.showNormal() if self.isFullScreen() else self.showFullScreen()
        on = not self.isFullScreen()
        self.viewer.plain(on)
        if on:
            self._was_info, self._was_big = self.info.isVisible(), self.isMaximized()
            self.info.hide()
            self.showFullScreen()
        else:
            self.viewer.stop()
            self.showMaximized() if self._was_big else self.showNormal()
            self.info.setVisible(self._was_info)

    def _slides(self):
        if self.pages.currentIndex() != 1:
            rows = self.list.chosen()
            if len(rows) < 2:
                rows = [r for _t, rs in self.grid.items for r in rs] if self.grid.grouped else self.grid.items
            if not rows:
                return
            self._view(rows, 0)
        self.viewer.play()

    def open_file(self, path):
        """A picture given on the command line or by the file manager: with the others of its folder."""
        path = os.path.abspath(path)
        row = self.lib.by_path(path)
        if row and row["shown"] and not row["missing"]:
            rows = grouping.sort([r for r in self.lib.below(row["dir"]) if r["dir"] == row["dir"]], "name")
            at = next((n for n, r in enumerate(rows) if r["id"] == row["id"]), None)
            if at is not None:
                return self._view(rows, at)
        st = os.stat(path) if os.path.exists(path) else None    # not in the library (yet)
        self._view([{"id": 0, "path": path, "dir": os.path.dirname(path), "name": os.path.basename(path),
                     "user_text": "", "taken": st.st_mtime if st else 0, "size": st.st_size if st else 0, "width": 0,
                     "height": 0, "favourite": 0, "rating": 0, "labels": "[]", "camera": ""}], 0)

    def _find_similar(self, row):
        self._close_viewer(False)
        self._set_search("")
        self.group, self.like, self.filters = None, row["id"], {}
        self.refresh()
        self.list.verticalScrollBar().setValue(0)

    # ── what the user says about pictures ──
    def _marked(self, ids):
        """Shows a change of the pictures at once, also in the open one."""
        if self.pages.currentIndex() == 1:
            self.viewer.replace(self.lib.get(self.viewer.row()["id"]))
            self._show_info()
        else:
            self.refresh()

    def _favour(self):
        rows = self._chosen()
        if rows:
            on = not all(r["favourite"] for r in rows)
            self.lib.mark([r["id"] for r in rows], favourite=int(on))
            self._marked(rows)

    def _rate(self, stars):
        rows = self._chosen()
        if rows:
            self.lib.mark([r["id"] for r in rows], rating=stars)
            self._write_files([r["id"] for r in rows], rating=stars)
            self._marked(rows)

    def _describe(self, image_id, text):
        self.lib.update(image_id, user_text=text)
        self._write_files([image_id], description=text)
        self._marked([image_id])

    def _label(self, image_id, labels):
        old = json.loads(self.lib.get(image_id)["labels"])
        self.lib.update(image_id, labels=labels)
        self._write_files([image_id], add=[x for x in labels if x not in old], remove=[x for x in old if x not in labels])
        self._marked([image_id])
        self.info.suggest(self.lib.labels())

    def _add_labels(self):
        rows = self._chosen()
        if not rows:
            return
        text, ok = QInputDialog.getText(self, t("Add tags"), t("Tags for {what}, separated by commas:", what=count(len(rows))))
        new = split_labels(text) if ok else []
        if not new:
            return
        for r in rows:
            old = json.loads(self.lib.get(r["id"])["labels"])
            self.lib.update(r["id"], labels=old + [x for x in new if x not in old])
        self._write_files([r["id"] for r in rows], add=new)
        self._marked(rows)

    def _write_files(self, ids, **what):
        """Descriptions, tags and stars go into the files too, if the settings say so."""
        if not config.load()["write_metadata"] or not metadata.available():
            return
        self._to_write.append((ids, what))
        if not self._writes:
            self._write_next()

    def _write_next(self):
        """One thread at a time, or of two stars given quickly the first could come last."""
        self._writes = bool(self._to_write)
        if not self._writes:
            return
        path, (ids, what) = self.lib.path, self._to_write.pop(0)

        def work(_job):
            lib = Library(path)
            try:
                self._write_some(lib, ids, what)
            finally:
                lib.close()
        job = self._work(Job(work, self))
        job.finished.connect(self._write_next)
        job.start()

    @staticmethod
    def _write_some(lib, ids, what):
        for i in ids:
            with config.files_lock():
                row = lib.get(i)
                if row and metadata.can_write(row["path"]) and metadata.write_person(row["path"], **what):
                    st = os.stat(row["path"])
                    lib.update(i, ino=st.st_ino, size=st.st_size, mtime=st.st_mtime_ns)

    def _work(self, job):
        """The window waits for it before it closes. Called before the job starts."""
        self.works += 1
        job.finished.connect(self._worked)
        return job

    def _worked(self):
        self.works -= 1

    def _turn(self, clockwise):
        row = self.viewer.row()
        if not row:
            return
        with config.files_lock():
            turned = bool(row["id"]) and metadata.turn(row["path"], clockwise)
            if turned:
                st = os.stat(row["path"])
                image, w, h = pictures.load(row["path"], pictures.THUMB_SIDE)
                image.save(str(pictures.thumb_file(row["id"])), "JPEG", 85)
                self.lib.update(row["id"], ino=st.st_ino, size=st.st_size, mtime=st.st_mtime_ns, width=w, height=h,
                                print=pictures.fingerprint(image), colours=pictures.colours(image))
        if turned:
            self.thumbs.forget(row["id"])
            self.viewer.canvas.show_file(row["path"])
            self._marked([row["id"]])
        else:
            self.viewer.canvas.turn(clockwise)
            self.viewer.title.setText(t("{name}   turned on the screen only: this file can't be turned", name=row["name"]))

    # ── the menu of the pictures ──
    def _picture_menu(self, where):
        rows = self._chosen()
        if not rows:
            return
        ids, first, viewing = [r["id"] for r in rows], rows[0], self.pages.currentIndex() == 1
        menu = QMenu(self)
        if not viewing and not self.grid.grouped:
            menu.addAction(t("Open"), lambda: self._view(self.grid.items, self.grid.items.index(first)))
        menu.addAction(t("Edit"), lambda: self._edit(first["path"]))
        menu.addAction(t("Open with the default program"), lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(first["path"])))
        menu.addAction(t("Show in the file manager"), lambda: show_in_folder(first["path"]))
        menu.addAction(t("Find similar"), lambda: self._find_similar(first))
        menu.addSeparator()
        self._album_choice(menu.addMenu(t("Add to album")))
        if self.list.can_arrange and not viewing:
            menu.addAction(t("Remove from this album"), lambda: self._remove_from_album(ids))
        menu.addAction(t("Add tags…") + "\tT", self._add_labels)
        shown = self.view != (VIEW, "hidden")
        menu.addAction(t("Hide from the gallery") if shown else t("Show in the gallery again"), lambda: self._hide(ids, shown))
        menu.addSeparator()
        files = menu.addMenu(t("Files on the disk"))
        files.addAction(t("Rename…") + "\tF2", self._rename)
        files.addAction(t("Move to a folder…"), self._move_to)
        files.addAction(t("Copy to a folder…"), lambda: self._move_to(organizer.COPY))
        files.addAction(t("Organise into folders…"), lambda: self._organize(rows))
        files.addSeparator()
        files.addAction(t("Export copies…") + "\tCtrl+E", self._export)
        files.addAction(t("Leave out this whole folder…"), lambda: self._hide_folder(os.path.dirname(first["path"])))
        menu.addAction(t("Copy") + "\tCtrl+C", self._copy)
        menu.addAction(t("Move to the trash") + "\t" + t("Del"), self._trash)
        menu.exec(where)

    def _edit(self, path):
        command = shlex.split(self.settings["editor"]) if self.settings["editor"] else []
        if not command or not QProcess.startDetached(command[0], command[1:] + [path]):
            QDesktopServices.openUrl(QUrl.fromLocalFile(path))

    def _copy(self):
        rows = self._chosen()
        if not rows:
            return
        mime = QMimeData()
        mime.setUrls([QUrl.fromLocalFile(r["path"]) for r in rows])
        if len(rows) == 1:
            image = pictures.load(rows[0]["path"], 8000)[0]
            mime.setImageData(image if image is not None else QImage())
        QApplication.clipboard().setMimeData(mime)

    def _hide(self, ids, on):
        self.lib.mark(ids, hidden=int(on))
        if self.pages.currentIndex() == 1:
            self.viewer.drop()
        self._again()

    def _export(self):
        rows = self._chosen()
        if rows:
            Export(self, rows).exec()

    # ── albums ──
    def _album_choice(self, menu):
        ids = [r["id"] for r in self._chosen()]
        for album_id, name, _count in self.lib.albums():
            menu.addAction(name.replace("&", "&&"), lambda a=album_id: self._add_to_album(a, ids))
        menu.addSeparator()
        menu.addAction(t("New album…"), lambda: self.new_album(ids))

    def _place_menu(self, pos):
        item = self.places.itemAt(pos)
        kind, value = item.data(0, ROLE) if item else (None, None)
        menu = QMenu(self)
        if kind == ALBUM:
            name = next(n for i, n, _c in self.lib.albums() if i == value)
            menu.addAction(t("Rename…"), lambda: self._rename_album(value, name))
            menu.addAction(t("Make a real folder of it…"), lambda: self._organize(self.lib.album(value), [(name, self.lib.album(value))]))
            menu.addAction(t("Delete the album…"), lambda: self._delete_album(value, name))
        elif kind == SMART:
            name = next(n for i, n, _q in self.lib.smart_albums() if i == value)
            menu.addAction(t("Delete the album…"), lambda: self._delete_smart(value, name))
        elif kind == FOLDER:
            menu.addAction(t("Organise into folders…"), lambda: self._organize(self.lib.below(value)))
            menu.addAction(t("Rename the pictures…"), lambda: self._organize(self.lib.below(value), kind=organizer.RENAME))
            menu.addAction(t("Open in the file manager"), lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(value)))
            menu.addAction(t("Leave out this whole folder…"), lambda: self._hide_folder(value))
        else:
            return
        menu.exec(self.places.viewport().mapToGlobal(pos))

    def _ask_name(self, title, text=""):
        name, ok = QInputDialog.getText(self, title, t("Name of the album:"), text=text)
        return " ".join(name.split()) if ok else ""

    def _taken(self, name):
        tell(self, t("New album"), t("There is already an album called “{name}”.", name=name))

    def new_album(self, ids, name=""):
        name = self._ask_name(t("New album"), name)
        if not name:
            return
        album = self.lib.create_album(name)
        if album is None:
            return self._taken(name)
        self.lib.add_to_album(album, ids)
        if ids:
            self._fill_places()
        else:
            self._go((ALBUM, album))

    def _make_albums(self):
        if not sight.ready():
            return self._want_content()
        dialog = Albums(self, self.lib)
        if dialog.exec():
            for name, ids in dialog.answer:
                album = next((i for i, n, _c in self.lib.albums() if n == name), None) or self.lib.create_album(name)
                self.lib.add_to_album(album, ids)
            self._fill_places()

    def _album_of_view(self):
        self.new_album([r["id"] for r in self.grid.items] if not self.grid.grouped else
                       [r["id"] for _t, rows in self.grid.items for r in rows], self.group or self.search.text().strip())

    def _save_smart(self):
        name = self._ask_name(t("Album that fills itself"), self.search.text().strip())
        if not name:
            return
        query = {"text": self.search.text().strip(), "filters": self.filters}
        if self.view == (VIEW, "favourites"):
            query["filters"] = {**self.filters, "favourite": True}
        smart = self.lib.create_smart(name, query)
        self._go((SMART, smart)) if smart else self._taken(name)

    def _delete_smart(self, smart, name):
        if ask(self, t("Delete the album"), t("Delete the album “{name}”?", name=name), t("Delete"),
               t("Its pictures stay where they are.")):
            self.lib.delete_smart(smart)
            self._go((VIEW, "all")) if self.view == (SMART, smart) else self._fill_places()

    def _rename_album(self, album, old):
        name = self._ask_name(t("Rename the album"), old)
        if name and not self.lib.rename_album(album, name):
            self._taken(name)
        self._again()

    def _delete_album(self, album, name):
        if ask(self, t("Delete the album"), t("Delete the album “{name}”?", name=name), t("Delete"),
               t("Its pictures stay where they are.")):
            self.lib.delete_album(album)
            self._go((VIEW, "all")) if self.view == (ALBUM, album) else self._fill_places()

    def _add_to_album(self, album, ids):
        self.lib.add_to_album(album, ids)
        self._again()

    def _remove_from_album(self, ids):
        self.lib.remove_from_album(self.view[1], ids)
        self._again()

    def _arrange(self, ids, before):
        self.lib.arrange_album(self.view[1], ids, before)
        self.refresh()

    def _dropped(self, kind, value, ids):
        if kind == ALBUM:
            return self._add_to_album(value, ids)
        if kind == VIEW:
            self.lib.mark(ids, favourite=1)
            return self.refresh()
        rows = [r for r in (self.lib.get(i) for i in ids) if r]
        self._organize(rows, base=value, one_folder=True)

    # ── the files ──
    def _organize(self, rows, groups=None, kind=organizer.MOVE, base="", one_folder=False, source=""):
        rows = [r for r in rows if r["id"]]
        if not rows and not source:
            return
        dialog = Organize(self, self.lib, rows, kind, groups, source, base, one_folder)
        dialog.over.connect(self._files_changed)
        dialog.exec()

    def _organize_view(self):
        """The groups that are shown become folders; pictures that are shown are organised by a rule."""
        if self.grid.grouped:
            groups = [(os.path.basename(title) if self._grouping() == "folder" else title, rows)
                      for title, rows in self.grid.items]
            chosen = sorted(i.row() for i in self.list.selectedIndexes())
            groups = [groups[n] for n in chosen] or groups
            rows = list({r["id"]: r for _t, rs in groups for r in rs}.values())
            return self._organize(rows, groups)
        rows = self.list.chosen() or self.grid.items
        title = self.group or (self.heading.text() if self.view[0] in (ALBUM, SMART) else "")
        self._organize(rows, [(title, rows)] if title else None)

    def _move_to(self, kind=organizer.MOVE):
        rows = self._chosen()
        if not rows:
            return
        folder = QFileDialog.getExistingDirectory(self, t("Move to a folder") if kind == organizer.MOVE else t("Copy to a folder"),
                                                  os.path.dirname(rows[0]["path"]))
        if folder:
            self._organize(rows, kind=kind, base=folder, one_folder=True)

    def _import(self):
        start = next((p for p in (f"/run/media/{os.environ.get('USER', '')}", f"/media/{os.environ.get('USER', '')}")
                      if os.path.isdir(p)), os.path.expanduser("~"))
        source = QFileDialog.getExistingDirectory(self, t("The folder, camera or stick to import from"), start)
        if source:
            self._organize([], source=source)

    def _files_changed(self, result, kind):
        self._after_files(result)
        done, failed = result_text(result, kind)
        if result.failed or result.stopped:
            tell(self, t("Files on the disk"), done, failed)
        else:
            self.status.setText(done + "  ·  " + t("Ctrl + Z takes it back"))

    def _after_files(self, _result):
        if self.view[0] == FOLDER and not self.lib.below(self.view[1]):
            self.view = (VIEW, "all")
        if self.pages.currentIndex() == 1:
            row = self.lib.get(self.viewer.row()["id"])
            if row and not row["missing"]:
                self.viewer.replace(row)
                self._show_info()
            else:
                self.viewer.drop()
        self._again()

    def _rename(self):
        """One picture: a new name. More: the names follow a rule, with the preview."""
        rows = self._chosen()
        if len(rows) > 1:
            return self._organize(rows, kind=organizer.RENAME)
        if not rows:
            return
        stem, ext = os.path.splitext(rows[0]["name"])
        name, ok = QInputDialog.getText(self, t("Rename"), t("New name (without {ext}):", ext=ext), text=stem)
        name = organizer.clean(name, 200) if ok else ""
        if not name or name == stem:
            return
        # the name is only text here, even with brackets in it
        plan = organizer.make_plan([rows[0]], organizer.RENAME, conflict="skip",
                                   companions=self.settings["companions"], name=name)
        if not plan.todo():
            return tell(self, t("Rename"), t("It can't be renamed:") + " " + plan.items[0].why)
        result = organizer.run(self.lib, plan, f"{rows[0]['name']} → {os.path.basename(plan.items[0].dst)}")
        self._files_changed(result, organizer.RENAME)

    def _trash(self):
        rows = self._chosen()
        if rows:
            self._trash_rows(rows, self.settings["confirm_trash"] or len(rows) > 1)

    def _trash_rows(self, rows, confirm):
        what = rows[0]["name"] if len(rows) == 1 else count(len(rows))
        if confirm and not ask(self, t("Move to the trash"), t("Move {what} to the trash?", what=what), t("Move to the trash"),
                               t("You can undo it: Ctrl + Z, or File operations in the menu.")):
            return

        def finished(result):
            if result is not None:
                self._files_changed(result, organizer.TRASH)
        self.running = work_on_files(self, self.lib, t("Move to the trash"), lambda lib, step, stop: organizer.trash(
            lib, rows, what, step, stop), finished, self._work)

    def _clean_copies(self):
        groups = [(self.group, self.grid.items)] if self.group is not None else self._groups
        dialog = Copies(self, groups)
        dialog.chosen.connect(lambda rows: self._trash_rows(rows, False))
        dialog.exec()

    def _history(self):
        dialog = History(self, self.lib)
        dialog.undo_asked.connect(self._undo)
        dialog.exec()

    def _undo_last(self):
        last = next((o for o in self.lib.operations() if o["files"] and o["state"] not in ("running", "undone")), None)
        if last:
            self._undo(last["id"])
        else:
            self.status.setText(t("Nothing to undo"))

    def _undo(self, op):
        o = self.lib.operation(op)
        text = {organizer.MOVE: t("Put the files back where they were?"), organizer.RENAME: t("Give the files their old names back?"),
                organizer.TRASH: t("Take the files out of the trash?"),
                organizer.COPY: t("Move the copies to the trash?")}[o["kind"]]
        if not ask(self, t("Undo"), text, t("Undo"), o["title"]):
            return

        def finished(result):
            if result is None:
                return
            self._after_files(result)
            done, failed = result_text(result, "undo")
            tell(self, t("Undo"), done, failed) if result.failed else self.status.setText(done)
        self.running = work_on_files(self, self.lib, t("Undo"), lambda lib, step, _stop: organizer.undo(lib, op, step),
                                     finished, self._work)

    def _hide_folder(self, folder):
        if not ask(self, t("Leave out a folder"), t("Leave out of the gallery everything in {folder} and in its subfolders?",
                                                     folder=folder), t("Leave out"),
                   t("The files are not touched. To undo: Settings, Library, Hidden folders.")):
            return
        self._keep(skip_folders=sorted(set(self.settings["skip_folders"]) | {folder}))
        self._close_viewer(False)
        self.lib.set_missing([r["id"] for r in self.lib.below(folder)])
        self._go((VIEW, "all"))

    def closeEvent(self, event):
        self.info.leave()
        for job in (self.job, self.sight_job):
            if job is not None:
                job.requestInterruption()
        for job in self.findChildren(Job):          # what was begun on the files is finished first
            job.wait()
        while self._to_write:
            self._write_some(self.lib, *self._to_write.pop(0))
        QThreadPool.globalInstance().waitForDone()
        super().closeEvent(event)


def show_in_folder(path):
    """The file manager with the file selected, or at least its folder."""
    uri = QUrl.fromLocalFile(path).toString(QUrl.ComponentFormattingOption.FullyEncoded)
    try:
        ok = subprocess.run(["dbus-send", "--session", "--print-reply", "--dest=org.freedesktop.FileManager1",
                             "/org/freedesktop/FileManager1", "org.freedesktop.FileManager1.ShowItems",
                             "array:string:" + uri.replace(",", "%2C"), "string:"],
                            capture_output=True, timeout=5).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        ok = False
    if not ok:
        QDesktopServices.openUrl(QUrl.fromLocalFile(os.path.dirname(path)))


def start_indexer(main_file: Path):
    """The indexer normally runs as a user service; without it the gallery starts one (a second one
    ends by itself)."""
    QProcess.startDetached("python3", [str(main_file), "--index"])
