# Copyright (C) 2026 Enrico Miot (EndrX)
# Licensed under GNU GPL v3 or later — see the LICENSE file or <https://www.gnu.org/licenses/>
# SPDX-License-Identifier: GPL-3.0-or-later
"""The gallery window: all the pictures, or grouped by name, by similarity or in the user's albums,
with one search field for names and contents."""

import json
import os
import subprocess
import time
from pathlib import Path

from PySide6.QtCore import (QAbstractListModel, QMimeData, QModelIndex, QObject, QProcess, QRunnable, QSize, Qt,
                            QThread, QThreadPool, QTimer, QUrl, Signal)
from PySide6.QtGui import QColor, QDesktopServices, QDrag, QImage, QKeySequence, QPainter, QPixmap, QShortcut
from PySide6.QtWidgets import (QAbstractItemView, QHBoxLayout, QInputDialog, QLabel, QLineEdit, QListView,
                               QListWidget, QListWidgetItem, QMenu, QMessageBox, QPushButton, QSizePolicy,
                               QStackedWidget, QVBoxLayout, QWidget)

from . import config, pictures, theme
from .library import Library
from .similar import Similarity

CELL = 176
IDS_MIME = "application/x-sk-images-ids"
VIEW, ALBUM, ADD = "view", "album", "add"      # kinds of rows of the side list
MODEL_STATUS = {
    "no model": "Search by content needs the vision model: SKAI Manager (Alt + F9), MODELS tab",
    "model error": "The vision model does not start: install it again in SKAI Manager, MODELS tab",
    "off": "Descriptions are off: SKAI is turned off for sk_images in SKAI Manager",
    "engine off": "Descriptions are off: turn the vision engine on in SKAI Manager, ON / OFF tab",
    "memory": "Descriptions wait: not enough free memory for the vision model (a smaller one is in SKAI Manager)",
    "battery": "Descriptions wait for the charger",
}


class _Relay(QObject):
    ready = Signal(int, QImage)


class _LoadThumb(QRunnable):
    def __init__(self, image_id, relay):
        super().__init__()
        self.image_id, self.relay = image_id, relay

    def run(self):
        image = QImage(str(pictures.thumb_file(self.image_id)))
        try:
            self.relay.ready.emit(self.image_id, image)
        except RuntimeError:            # the window was closed meanwhile
            pass


class Grid(QAbstractListModel):
    """Pictures (rows of the library) or groups of them, (title, [rows]), shown by their first one."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.items, self.grouped = [], False
        self._thumbs, self._asked = {}, set()
        self._relay = _Relay()
        self._relay.ready.connect(self._got_thumb)
        self._empty = QPixmap(CELL, CELL)
        self._empty.fill(QColor(128, 128, 128, 40))

    def show(self, items, grouped=False):
        self.beginResetModel()
        self.items, self.grouped = items, grouped
        self.endResetModel()

    def key(self):
        """What tells two lists apart: a refresh that changes nothing must not move the view."""
        if self.grouped:
            return [(t, [r["id"] for r in rows]) for t, rows in self.items]
        return [r["id"] for r in self.items]

    def cover(self, row):
        return self.items[row][1][0] if self.grouped else self.items[row]

    def rowCount(self, _parent=QModelIndex()):
        return len(self.items)

    def flags(self, index):
        base = super().flags(index)
        return base if self.grouped or not index.isValid() else base | Qt.ItemFlag.ItemIsDragEnabled

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid():
            return None
        row = self.cover(index.row())
        if role == Qt.ItemDataRole.DisplayRole:
            if self.grouped:
                title, rows = self.items[index.row()]
                return f"{title} ({len(rows)})"
            return row["name"]
        if role == Qt.ItemDataRole.DecorationRole:
            return self._thumb(row["id"])
        if role == Qt.ItemDataRole.ToolTipRole:
            return self.items[index.row()][0] if self.grouped else (row["user_text"] or row["caption"] or row["name"])
        if role == Qt.ItemDataRole.SizeHintRole:
            return QSize(CELL + 12, CELL + 32)
        return None

    def forget_thumb(self, image_id):
        self._thumbs.pop(image_id, None)

    def _thumb(self, image_id):
        if image_id in self._thumbs:
            self._thumbs[image_id] = pixmap = self._thumbs.pop(image_id)    # used now: last to go
            return pixmap
        if image_id not in self._asked:
            self._asked.add(image_id)
            QThreadPool.globalInstance().start(_LoadThumb(image_id, self._relay))
        return self._empty

    def _got_thumb(self, image_id, image):
        self._asked.discard(image_id)
        square = QPixmap(CELL, CELL)
        square.fill(Qt.GlobalColor.transparent)
        if not image.isNull():
            image = image.scaled(CELL, CELL, Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                                 Qt.TransformationMode.SmoothTransformation)
            painter = QPainter(square)
            painter.drawImage((CELL - image.width()) // 2, (CELL - image.height()) // 2, image)
            painter.end()
        self._thumbs[image_id] = square
        while len(self._thumbs) > 1500:
            del self._thumbs[next(iter(self._thumbs))]
        for n in range(len(self.items)):
            if self.cover(n)["id"] == image_id:
                self.dataChanged.emit(self.index(n), self.index(n), [Qt.ItemDataRole.DecorationRole])


class GridView(QListView):
    """The pictures: dragged onto an album to add them, inside an album to change their order."""
    arranged = Signal(list, object)     # ids, the id they go in front of (None = the end)

    def __init__(self, model):
        super().__init__()
        self.setModel(model)
        self.can_arrange = False
        self.setViewMode(QListView.ViewMode.IconMode)
        self.setMovement(QListView.Movement.Static)
        self.setResizeMode(QListView.ResizeMode.Adjust)
        self.setUniformItemSizes(True)
        self.setIconSize(QSize(CELL, CELL))
        self.setGridSize(QSize(CELL + 20, CELL + 40))
        self.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.verticalScrollBar().setSingleStep(40)
        self.setTextElideMode(Qt.TextElideMode.ElideMiddle)
        self.setDragEnabled(True)
        self.setAcceptDrops(True)

    def chosen(self):
        """The selected pictures, in the order of the grid."""
        model = self.model()
        return [] if model.grouped else [model.items[i.row()] for i in
                                         sorted(self.selectedIndexes(), key=lambda i: i.row())]

    def startDrag(self, _actions):
        rows = self.chosen()
        if not rows:
            return
        mime = QMimeData()
        mime.setData(IDS_MIME, json.dumps([r["id"] for r in rows]).encode())
        mime.setUrls([QUrl.fromLocalFile(r["path"]) for r in rows])     # for the other programs
        drag = QDrag(self)
        drag.setMimeData(mime)
        drag.setPixmap(self.model()._thumb(rows[0]["id"]).scaled(80, 80))
        drag.exec(Qt.DropAction.CopyAction)

    def _wanted(self, event):
        return self.can_arrange and event.source() is self and event.mimeData().hasFormat(IDS_MIME)

    def dragEnterEvent(self, event):
        event.accept() if self._wanted(event) else event.ignore()

    dragMoveEvent = dragEnterEvent

    def dropEvent(self, event):
        if not self._wanted(event):
            return event.ignore()
        point = event.position().toPoint()
        index = self.indexAt(point)
        row = index.row() if index.isValid() else len(self.model().items)
        if index.isValid() and point.x() > self.visualRect(index).center().x():
            row += 1                    # on the right half: after that picture
        before = self.model().items[row]["id"] if row < len(self.model().items) else None
        event.accept()
        self.arranged.emit(json.loads(bytes(event.mimeData().data(IDS_MIME))), before)


class SideList(QListWidget):
    dropped = Signal(int, list)         # album, ids

    def __init__(self):
        super().__init__()
        self.setObjectName("side")
        self.setFixedWidth(230)
        self.setAcceptDrops(True)
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)

    def _album_at(self, event):
        item = self.itemAt(event.position().toPoint())
        kind, value = item.data(Qt.ItemDataRole.UserRole) if item else (None, None)
        return value if kind == ALBUM and event.mimeData().hasFormat(IDS_MIME) else None

    def dragEnterEvent(self, event):
        event.accept() if event.mimeData().hasFormat(IDS_MIME) else event.ignore()

    def dragMoveEvent(self, event):
        event.accept() if self._album_at(event) is not None else event.ignore()

    def dropEvent(self, event):
        album = self._album_at(event)
        if album is not None:
            event.accept()
            self.dropped.emit(album, json.loads(bytes(event.mimeData().data(IDS_MIME))))


class Picture(QWidget):
    """One picture, as big as the space allows."""

    def __init__(self):
        super().__init__()
        self._image = None
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)

    def show_file(self, path):
        side = int(max(self.screen().size().width(), self.screen().size().height()) * self.devicePixelRatioF())
        self._image = pictures.load(path, side)[0] if path else None
        self.update()

    def paintEvent(self, _event):
        painter = QPainter(self)
        if self._image is None:
            painter.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, "This picture can't be read")
            return
        size = self._image.size()
        if size.width() > self.width() or size.height() > self.height():
            size.scale(self.size(), Qt.AspectRatioMode.KeepAspectRatio)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        x, y = (self.width() - size.width()) // 2, (self.height() - size.height()) // 2
        painter.drawImage(self.rect().adjusted(x, y, -(self.width() - size.width() - x),
                                               -(self.height() - size.height() - y)), self._image)


class GroupJob(QThread):
    """Grouping by similarity takes a while with thousands of pictures."""
    done = Signal(object)

    def __init__(self, rows, parent):
        super().__init__(parent)
        self.rows = rows

    def run(self):
        groups = Similarity(self.rows).groups(self.isInterruptionRequested)
        if not self.isInterruptionRequested():
            self.done.emit(groups)


class Gallery(QWidget):
    def __init__(self, library=None):
        super().__init__()
        self.lib = library or Library()
        self.view = (VIEW, "all")       # what the side list shows
        self.group = None               # title of the opened group
        self.like = None                # id: "find similar" of that picture
        self.job = None
        self._version = None
        self._shown = []                # the pictures the viewer goes through
        self._at = 0
        self.setWindowTitle("sk_images")
        self.resize(1180, 760)
        self._build()
        self.theme = theme.read() or "dark"
        self._apply_theme(self.theme)
        self._watcher = theme.watch(self, self._apply_theme)
        self._fill_side()
        self.refresh()
        self._timer = QTimer(self, interval=2000)
        self._timer.timeout.connect(self._poll)
        self._timer.start()

    # ── window ──
    def _build(self):
        self.pages = QStackedWidget()
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(self.pages)

        main = QWidget()
        row = QHBoxLayout(main)
        row.setContentsMargins(14, 14, 14, 14)
        row.setSpacing(14)
        left = QVBoxLayout()
        title = QLabel("SK_IMAGES")
        title.setObjectName("title")
        left.addWidget(title)
        self.side = SideList()
        self.side.currentItemChanged.connect(self._side_changed)
        self.side.itemClicked.connect(self._side_clicked)
        self.side.customContextMenuRequested.connect(self._album_menu)
        self.side.dropped.connect(self._add_to_album)
        left.addWidget(self.side, 1)
        self.btn_theme = QPushButton()
        self.btn_theme.clicked.connect(self._switch_theme)
        left.addWidget(self.btn_theme)
        row.addLayout(left)

        right = QVBoxLayout()
        self.search = QLineEdit()
        self.search.setPlaceholderText("Search names and what is in the pictures…")
        self.search.setClearButtonEnabled(True)
        self._typing = QTimer(self, singleShot=True, interval=250)
        self._typing.timeout.connect(self._searched)
        self.search.textChanged.connect(lambda _t: self._typing.start())
        right.addWidget(self.search)
        head = QHBoxLayout()
        self.btn_back = QPushButton("← Back")
        self.btn_back.clicked.connect(self._leave_group)
        head.addWidget(self.btn_back)
        self.heading = QLabel()
        self.heading.setObjectName("section")
        self.heading.setTextFormat(Qt.TextFormat.PlainText)
        head.addWidget(self.heading, 1)
        right.addLayout(head)
        self.grid = Grid(self)
        self.list = GridView(self.grid)
        self.list.activated.connect(self._open)
        self.list.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.list.customContextMenuRequested.connect(self._picture_menu)
        self.list.arranged.connect(self._arrange)
        right.addWidget(self.list, 1)
        self.status = QLabel()
        self.status.setObjectName("muted")
        self.status.setWordWrap(True)
        right.addWidget(self.status)
        row.addLayout(right, 1)
        self.pages.addWidget(main)

        viewer = QWidget()
        col = QVBoxLayout(viewer)
        col.setContentsMargins(14, 14, 14, 14)
        bar = QHBoxLayout()
        for text, slot in (("← Gallery", self._close_viewer), ("‹ Previous", lambda: self._step(-1)),
                           ("Next ›", lambda: self._step(1))):
            b = QPushButton(text)
            b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            b.clicked.connect(slot)
            bar.addWidget(b)
        bar.addStretch()
        b = QPushButton("Find similar")
        b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        b.clicked.connect(lambda: self._find_similar(self._shown[self._at]))
        bar.addWidget(b)
        col.addLayout(bar)
        self.picture = Picture()
        col.addWidget(self.picture, 1)
        self.caption = QLabel()
        self.caption.setObjectName("caption")
        self.details = QLabel()
        self.details.setObjectName("muted")
        for lbl in (self.caption, self.details):
            lbl.setWordWrap(True)
            lbl.setTextFormat(Qt.TextFormat.PlainText)
            lbl.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            col.addWidget(lbl)
        self.pages.addWidget(viewer)
        for key, slot in ((Qt.Key.Key_Left, lambda: self._step(-1)), (Qt.Key.Key_Right, lambda: self._step(1)),
                          (Qt.Key.Key_Escape, self._close_viewer)):
            QShortcut(QKeySequence(key), viewer, slot, context=Qt.ShortcutContext.WidgetWithChildrenShortcut)
        QShortcut(QKeySequence.StandardKey.Find, self, lambda: (self._close_viewer(), self.search.setFocus()))
        QShortcut(QKeySequence(Qt.Key.Key_Escape), self.list, self._leave_group,
                  context=Qt.ShortcutContext.WidgetShortcut)

    def _apply_theme(self, name):
        self.theme = name
        self.setStyleSheet(theme.stylesheet(name))
        self.btn_theme.setText("☀  LIGHT" if name == "dark" else "☾  DARK")

    def _switch_theme(self):
        name = "light" if self.theme == "dark" else "dark"
        theme.save(name)
        self._apply_theme(name)

    # ── side list ──
    def _fill_side(self):
        self.side.blockSignals(True)
        self.side.clear()

        def row(text, data, tip=""):
            item = QListWidgetItem(text)
            item.setData(Qt.ItemDataRole.UserRole, data)
            item.setToolTip(tip)
            self.side.addItem(item)
            if data == self.view:
                self.side.setCurrentItem(item)

        row("All pictures", (VIEW, "all"))
        row("By name", (VIEW, "name"), "Pictures whose file names start the same way, wherever they are")
        row("Similar", (VIEW, "similar"), "Pictures with the same things in them, copies and nearly equal shots")
        title = QListWidgetItem("\nALBUMS")
        title.setFlags(Qt.ItemFlag.NoItemFlags)
        title.setData(Qt.ItemDataRole.UserRole, (None, None))
        self.side.addItem(title)
        for album_id, name, count in self.lib.albums():
            row(f"{name}  ({count})", (ALBUM, album_id), "Drag pictures here to add them; right click for more")
        row("+ New album", (ADD, None))
        self.side.blockSignals(False)

    def _side_changed(self, item, _old):
        data = item.data(Qt.ItemDataRole.UserRole) if item else (None, None)
        if data[0] in (VIEW, ALBUM):
            self._go(data)

    def _side_clicked(self, item):
        data = item.data(Qt.ItemDataRole.UserRole)
        if data[0] == ADD:
            self.new_album([])
        elif data == self.view and (self.group is not None or self.like is not None or self.search.text()):
            self._go(data)              # the view that is already open: back to its start

    def _go(self, view):
        self.view, self.group, self.like = view, None, None
        self.side.blockSignals(True)
        for n in range(self.side.count()):
            if self.side.item(n).data(Qt.ItemDataRole.UserRole) == view:
                self.side.setCurrentRow(n)
        self.side.blockSignals(False)
        self._set_search("")
        self.refresh()
        self.list.scrollToTop()

    def _set_search(self, text):
        self.search.blockSignals(True)
        self.search.setText(text)
        self.search.blockSignals(False)
        self._typing.stop()

    # ── content ──
    def _searched(self):
        self.group = self.like = None
        self.refresh()
        self.list.scrollToTop()

    def refresh(self):
        """Shows what the library holds now for the current view."""
        self._version = self.lib.version()
        text = self.search.text().strip()
        kind, value = self.view
        self.list.can_arrange = False
        if self.like is not None:
            me = self.lib.get(self.like)
            rows = Similarity(self.lib.all()).like(self.like) if me and me["shown"] and not me["missing"] else []
            self._fill(rows, f"Similar to {me['name']}" if me else "")
        elif text:
            self._fill(self.lib.search(text), f"Search: {text}")
        elif kind == ALBUM:
            name = next((n for i, n, _c in self.lib.albums() if i == value), "")
            self.list.can_arrange = True
            self._fill(self.lib.album(value), name)
        elif value == "name":
            self._fill_groups(self.lib.by_name(), "By name")
        elif value == "similar":
            self._start_grouping()
        else:
            self._fill(self.lib.all(), "All pictures")
        self._fill_status()

    def _start_grouping(self):
        if self.job is not None:
            self.job.requestInterruption()
        self.job = GroupJob(self.lib.all(), self)
        self.job.done.connect(self._grouped)
        self.job.finished.connect(self.job.deleteLater)
        job = self.job
        self.job.finished.connect(lambda: setattr(self, "job", None) if self.job is job else None)
        if not self.grid.grouped or not self.heading.text().startswith("Similar"):
            self._show([], True, "Similar: comparing the pictures…")
        self.job.start()

    def _grouped(self, groups):
        if self.view == (VIEW, "similar") and not self.search.text().strip() and self.like is None:
            self._fill_groups(groups, "Similar")

    def _fill_groups(self, groups, heading):
        if self.group is not None:
            rows = next((rows for title, rows in groups if title == self.group), None)
            if rows is not None:
                return self._fill(rows, f"{heading}: {self.group}")
            self.group = None
        self._show(groups, True, f"{heading}  ({len(groups)} groups)")

    def _fill(self, rows, heading):
        self._show(rows, False, f"{heading}  ({len(rows)})")

    def _show(self, items, grouped, heading):
        self.heading.setText(heading)
        self.btn_back.setVisible(self.group is not None or self.like is not None)
        old = self.grid.key(), self.grid.grouped
        chosen = {r["id"] for r in self.list.chosen()}
        scroll = self.list.verticalScrollBar().value()
        before, was = self.grid.items, self.grid.grouped
        self.grid.items, self.grid.grouped = items, grouped
        same = (self.grid.key(), grouped) == old
        if same:                        # only descriptions changed: nothing moves
            return
        self.grid.items, self.grid.grouped = before, was
        self.grid.show(items, grouped)
        if not grouped and chosen:
            pick = self.list.selectionModel()
            for n, r in enumerate(items):
                if r["id"] in chosen:
                    pick.select(self.grid.index(n), pick.SelectionFlag.Select)
        self.list.doItemsLayout()
        self.list.verticalScrollBar().setValue(scroll)

    def _poll(self):
        if self.isVisible() and self.pages.currentIndex() == 0 and self.lib.version() != self._version:
            if self.view == (VIEW, "similar") and time.time() - getattr(self, "_grouped_at", 0) < 60:
                return self._fill_status()      # comparing everything again: once a minute is enough
            self._grouped_at = time.time()
            self._fill_side()
            self.refresh()

    def _fill_status(self):
        total, left = self.lib.counts()
        state = self.lib.get_meta("status")
        parts = [f"{total} pictures"]
        if state == "looking for pictures":
            parts.append("looking for pictures…")
        if left and state in MODEL_STATUS:
            parts.append(MODEL_STATUS[state] + f" ({left} without description)")
        elif left:
            parts.append(f"{left} still to describe")
        self.status.setText("  ·  ".join(parts))

    # ── opening ──
    def _open(self, index):
        if self.grid.grouped:
            self.group = self.grid.items[index.row()][0]
            title = self.heading.text().split("  (")[0]
            self._fill_groups(self.grid.items, title)
            self.list.scrollToTop()
        else:
            self._view(self.grid.items, index.row())

    def _leave_group(self):
        if self.group is not None or self.like is not None:
            self.group = self.like = None
            self.refresh()

    def _view(self, rows, at):
        self._shown, self._at = list(rows), at
        self.pages.setCurrentIndex(1)
        self.pages.currentWidget().setFocus()
        self._step(0)

    def _step(self, by):
        if not self._shown:
            return
        self._at = max(0, min(len(self._shown) - 1, self._at + by))
        row = self.lib.get(self._shown[self._at]["id"]) or self._shown[self._at]
        self.picture.show_file(row["path"])
        self.caption.setText(row["user_text"] or row["caption"] or "No description yet")
        when = time.strftime("%d/%m/%Y %H:%M", time.localtime(row["taken"]))
        self.details.setText(f"{self._at + 1} of {len(self._shown)}  ·  {row['path']}  ·  "
                             f"{row['width']}×{row['height']}  ·  {when}")

    def _close_viewer(self):
        if self.pages.currentIndex() == 1:
            self.pages.setCurrentIndex(0)
            self.list.setFocus()
            self.refresh()

    def open_file(self, path):
        """A picture given on the command line or by the file manager."""
        path = os.path.abspath(path)
        row = self.lib.by_path(path)
        if row and row["shown"]:
            rows = self.lib.all()
            at = next((n for n, r in enumerate(rows) if r["id"] == row["id"]), None)
            if at is not None:
                return self._view(rows, at)
        st = os.stat(path) if os.path.exists(path) else None    # not in the library (yet)
        self._view([{"id": 0, "path": path, "name": os.path.basename(path), "caption": "", "user_text": "",
                     "taken": st.st_mtime if st else 0, "width": 0, "height": 0}], 0)

    def _find_similar(self, row):
        self.pages.setCurrentIndex(0)
        self._set_search("")
        self.group, self.like = None, row["id"]
        self.refresh()
        self.list.scrollToTop()

    # ── menus, albums ──
    def _picture_menu(self, pos):
        rows = self.list.chosen()
        if not rows:
            return
        menu = QMenu(self)
        menu.addAction("Open", lambda: self._view(self.grid.items, self.grid.items.index(rows[0])))
        menu.addAction("Open with the default program", lambda: QDesktopServices.openUrl(
            QUrl.fromLocalFile(rows[0]["path"])))
        menu.addAction("Show in its folder", lambda: show_in_folder(rows[0]["path"]))
        menu.addAction("Find similar", lambda: self._find_similar(rows[0]))
        menu.addSeparator()
        ids = [r["id"] for r in rows]
        menu.addAction("Describe again", lambda: self._describe_again(ids))
        sub = menu.addMenu("Add to album")
        for album_id, name, _count in self.lib.albums():
            sub.addAction(name.replace("&", "&&"), lambda a=album_id: self._add_to_album(a, ids))
        sub.addSeparator()
        sub.addAction("New album…", lambda: self.new_album(ids))
        if self.list.can_arrange:
            menu.addAction("Remove from this album", lambda: self._remove_from_album(ids))
        menu.addSeparator()
        folder = os.path.dirname(rows[0]["path"])
        menu.addAction("Hide this folder from the gallery…", lambda: self._hide_folder(folder))
        menu.exec(self.list.viewport().mapToGlobal(pos))

    def _describe_again(self, ids):
        self.lib.describe_again(i for i in ids if i)
        self.refresh()

    def _album_menu(self, pos):
        item = self.side.itemAt(pos)
        kind, album = item.data(Qt.ItemDataRole.UserRole) if item else (None, None)
        if kind != ALBUM:
            return
        name = next(n for i, n, _c in self.lib.albums() if i == album)
        menu = QMenu(self)
        menu.addAction("Rename…", lambda: self._rename_album(album, name))
        menu.addAction("Delete album…", lambda: self._delete_album(album, name))
        menu.exec(self.side.viewport().mapToGlobal(pos))

    def new_album(self, ids):
        name, ok = QInputDialog.getText(self, "New album", "Name of the album:")
        if not ok or not name.strip():
            return
        album = self.lib.create_album(name)
        if album is None:
            QMessageBox.information(self, "New album", f"There is already an album called “{name.strip()}”.")
            return
        self.lib.add_to_album(album, ids)
        if not ids:
            self._go((ALBUM, album))
        self._fill_side()

    def _rename_album(self, album, old):
        name, ok = QInputDialog.getText(self, "Rename album", "Name of the album:", text=old)
        if ok and name.strip() and not self.lib.rename_album(album, name):
            QMessageBox.information(self, "Rename album", f"There is already an album called “{name.strip()}”.")
        self._fill_side()
        self.refresh()

    def _delete_album(self, album, name):
        if QMessageBox.question(self, "Delete album", f"Delete the album “{name}”?\n\nIts pictures stay where they are.",
                                defaultButton=QMessageBox.StandardButton.No) != QMessageBox.StandardButton.Yes:
            return
        self.lib.delete_album(album)
        if self.view == (ALBUM, album):
            self._go((VIEW, "all"))
        self._fill_side()

    def _add_to_album(self, album, ids):
        self.lib.add_to_album(album, ids)
        self._fill_side()
        if self.view == (ALBUM, album):
            self.refresh()

    def _remove_from_album(self, ids):
        self.lib.remove_from_album(self.view[1], ids)
        self._fill_side()
        self.refresh()

    def _arrange(self, ids, before):
        self.lib.arrange_album(self.view[1], ids, before)
        self.refresh()

    def _hide_folder(self, folder):
        if QMessageBox.question(self, "Hide folder", f"Leave out of the gallery everything in\n{folder}\n"
                                "and in its subfolders?\n\nThe files are not touched. To undo, take the folder out of "
                                f"“skip_folders” in {config.SETTINGS_FILE}.",
                                defaultButton=QMessageBox.StandardButton.No) != QMessageBox.StandardButton.Yes:
            return
        settings = config.load()
        settings["skip_folders"] = sorted(set(settings["skip_folders"]) | {folder})
        config.save(settings)
        self.lib.set_missing([r["id"] for r in self.lib.all() if (r["dir"] + "/").startswith(folder + "/")])
        self._fill_side()
        self.refresh()

    def closeEvent(self, event):
        if self.job is not None:
            self.job.requestInterruption()
            self.job.wait()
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
