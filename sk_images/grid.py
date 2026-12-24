# Copyright (C) 2026 Enrico Miot (EndrX)
# Licensed under GNU GPL v3 or later — see the LICENSE file or <https://www.gnu.org/licenses/>
# SPDX-License-Identifier: GPL-3.0-or-later
"""The pictures as tiles, under headings (days, months), or as piles of pictures (groups). Only the tiles
that can be seen are drawn and only their thumbnails are read, so it is quick with any number of them."""

import bisect
import json
import time

from PySide6.QtCore import (QAbstractListModel, QItemSelection, QItemSelectionModel, QMimeData, QModelIndex, QObject,
                            QPoint, QRect, QRectF, QRunnable, QSize, Qt, QThreadPool, QUrl, Signal)
from PySide6.QtGui import QColor, QDrag, QImage, QPainter, QPen, QPixmap, QRegion
from PySide6.QtWidgets import QAbstractItemView, QApplication

from . import icons, pictures
from .i18n import date, t

IDS_MIME = "application/x-sk-images-ids"
GAP, HEAD, NAME = 8, 40, 24             # between tiles, height of a heading, of the name under a tile
CHECK = 26                              # side of the corner that selects without a key


class _Relay(QObject):
    ready = Signal(int, int, QImage)


class _Load(QRunnable):
    def __init__(self, image_id, side, relay):
        super().__init__()
        self.image_id, self.side, self.relay = image_id, side, relay

    def run(self):
        image = QImage(str(pictures.thumb_file(self.image_id)))
        if not image.isNull() and min(image.width(), image.height()) > self.side:
            image = image.scaled(self.side, self.side, Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                                 Qt.TransformationMode.SmoothTransformation)
        try:
            self.relay.ready.emit(self.image_id, self.side, image)
        except RuntimeError:            # the window was closed meanwhile
            pass


class Thumbs(QObject):
    """The thumbnails in memory, read by other threads: the ones asked last come first."""
    came = Signal(int)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.side = 0
        self._have, self._asked, self._turn = {}, set(), 0
        self._relay = _Relay()
        self._relay.ready.connect(self._got)

    def set_side(self, side):
        side = min(side, pictures.THUMB_SIDE)
        if side != self.side:
            self.side = side
            self._have.clear()
            self._asked.clear()

    def get(self, image_id):
        if image_id in self._have:
            self._have[image_id] = pix = self._have.pop(image_id)       # used now: last to go
            return pix
        if image_id not in self._asked:
            self._asked.add(image_id)
            self._turn += 1
            QThreadPool.globalInstance().start(_Load(image_id, self.side, self._relay), self._turn)
        return None

    def forget(self, image_id):
        self._have.pop(image_id, None)

    def _got(self, image_id, side, image):
        if side != self.side:
            return
        self._asked.discard(image_id)
        self._have[image_id] = QPixmap.fromImage(image)
        while len(self._have) > (600 if self.side > 200 else 1500):
            del self._have[next(iter(self._have))]
        self.came.emit(image_id)


class Photos(QAbstractListModel):
    """Pictures (rows of the library) or groups of them, (title, [rows]), shown by their first one."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.items, self.grouped = [], False
        self.heads = []                 # [(title, how many)]; empty = no headings

    def show(self, items, grouped, heads):
        self.beginResetModel()
        self.items, self.grouped, self.heads = items, grouped, heads
        self.endResetModel()

    @staticmethod
    def key(items, grouped):
        """What tells two lists apart: a refresh that changes nothing must not move the view."""
        if grouped:
            return [(title, [r["id"] for r in rows]) for title, rows in items]
        return [r["id"] for r in items]

    def cover(self, n):
        return self.items[n][1][0] if self.grouped else self.items[n]

    def rowCount(self, _parent=QModelIndex()):
        return len(self.items)

    def flags(self, index):
        base = super().flags(index)
        return base | Qt.ItemFlag.ItemIsDragEnabled if index.isValid() and not self.grouped else base

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid():
            return None
        row = self.cover(index.row())
        title = self.items[index.row()][0] if self.grouped else row["name"]
        if role == Qt.ItemDataRole.DisplayRole:
            return title
        if role == Qt.ItemDataRole.ToolTipRole:
            words = "" if self.grouped else row["user_text"] or row["caption"]
            return f"{title}\n{words}".strip()
        return None


class PhotoView(QAbstractItemView):
    opened = Signal(int)
    arranged = Signal(list, object)     # ids, the id they go in front of (None = the end)
    zoomed = Signal(int)                # Ctrl + wheel: 1 or -1

    def __init__(self, model, thumbs):
        super().__init__()
        self.thumbs = thumbs
        self.palette_ = {}
        self.tile, self.fill, self.names, self.single = 180, True, False, False
        self.can_arrange = False
        self.empty_text = ""
        self._columns, self._side, self._starts, self._firsts, self._tops, self._height = 1, 180, [0], [0], [0], 0
        self._anchor, self._hover, self._band, self._drop, self._press = 0, -1, QRect(), None, None
        self.setModel(model)
        model.modelReset.connect(self._new_items)
        thumbs.came.connect(lambda _i: self.viewport().update())
        self.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.setDragEnabled(True)
        self.setAcceptDrops(True)
        self.setMouseTracking(True)
        self.verticalScrollBar().setSingleStep(50)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOn)

    # ── where things are ──
    def configure(self, tile, fill, names, single):
        self.tile, self.fill, self.names, self.single = tile, fill, names, single
        self._arrange()

    def _new_items(self):
        self._anchor, self._hover = 0, -1
        self._arrange()

    def _cell(self):
        return self._side + GAP + (NAME if self.names or self.model().grouped else 0)

    def _arrange(self):
        width, n = self.viewport().width() - GAP, len(self.model().items)
        self._columns = max(1, width // (self.tile + GAP))
        self._side = max(40, width // self._columns - GAP)
        self.thumbs.set_side(int(self._side * self.devicePixelRatioF()))
        heads = self.model().heads or [("", n)]
        y, first = 0, 0
        self._firsts, self._tops = [], []       # of every section: its first picture, the top of its tiles
        for title, count in heads:
            y += HEAD if title else GAP
            self._firsts.append(first)
            self._tops.append(y)
            y += -(-count // self._columns) * self._cell()
            first += count
        self._height = y + GAP
        page = self.viewport().height()
        self.verticalScrollBar().setPageStep(page)
        self.verticalScrollBar().setRange(0, max(0, self._height - page))
        self.viewport().update()

    def _rect(self, n):
        """Of a tile, in the coordinates of the whole list."""
        s = bisect.bisect_right(self._firsts, n) - 1
        line, column = divmod(n - self._firsts[s], self._columns)
        cell = self._cell()
        return QRect(GAP + column * (self._side + GAP), self._tops[s] + line * cell, self._side, cell - GAP)

    def _count(self, s):
        end = self._firsts[s + 1] if s + 1 < len(self._firsts) else len(self.model().items)
        return end - self._firsts[s]

    def _hits(self, rect):
        """The tiles that a rectangle (of the whole list) touches."""
        out, cell = [], self._cell()
        s = max(0, bisect.bisect_right(self._tops, rect.top()) - 1)
        while s < len(self._tops) and self._tops[s] <= rect.bottom():
            count, top = self._count(s), self._tops[s]
            for line in range(max(0, (rect.top() - top) // cell), (rect.bottom() - top) // cell + 1):
                for n in range(line * self._columns, min(count, (line + 1) * self._columns)):
                    if self._rect(self._firsts[s] + n).intersects(rect):
                        out.append(self._firsts[s] + n)
            s += 1
        return out

    def updateGeometries(self):
        super().updateGeometries()
        self._arrange()

    def resizeEvent(self, event):
        top = self._hits(QRect(0, self.verticalOffset(), self.viewport().width(), self.viewport().height()))
        super().resizeEvent(event)
        self._arrange()
        if top and self.verticalOffset():       # the same pictures stay in sight
            self.verticalScrollBar().setValue(self._rect(top[0]).top() - GAP)

    # ── what QAbstractItemView asks ──
    def horizontalOffset(self):
        return 0

    def verticalOffset(self):
        return self.verticalScrollBar().value()

    def isIndexHidden(self, _index):
        return False

    def visualRect(self, index):
        if not index.isValid() or index.row() >= len(self.model().items):
            return QRect()
        return self._rect(index.row()).translated(0, -self.verticalOffset())

    def indexAt(self, point):
        hits = self._hits(QRect(point + QPoint(0, self.verticalOffset()), QSize(1, 1)))
        return self.model().index(hits[0]) if hits else QModelIndex()

    def scrollTo(self, index, hint=QAbstractItemView.ScrollHint.EnsureVisible):
        if not index.isValid():
            return
        r, bar, page = self._rect(index.row()), self.verticalScrollBar(), self.viewport().height()
        if hint == QAbstractItemView.ScrollHint.PositionAtCenter:
            bar.setValue(r.center().y() - page // 2)
        elif r.top() - GAP < bar.value():
            bar.setValue(r.top() - (HEAD if index.row() < self._columns else GAP))
        elif r.bottom() + GAP > bar.value() + page:
            bar.setValue(r.bottom() + GAP - page)

    def scrollContentsBy(self, _dx, _dy):
        self._hover = -1
        self.viewport().update()

    def moveCursor(self, action, _modifiers):
        A, n, total = QAbstractItemView.CursorAction, self.currentIndex().row(), len(self.model().items)
        if not total:
            return QModelIndex()
        if n < 0:
            return self.model().index(0)
        if action in (A.MoveUp, A.MoveDown, A.MovePageUp, A.MovePageDown):
            down = action in (A.MoveDown, A.MovePageDown)
            times = max(1, self.viewport().height() // self._cell() - 1) if "Page" in action.name else 1
            for _ in range(times):
                n = self._next_line(n, down)
        else:
            n = {A.MoveLeft: n - 1, A.MovePrevious: n - 1, A.MoveRight: n + 1, A.MoveNext: n + 1, A.MoveHome: 0,
                 A.MoveEnd: total - 1}.get(action, n)
        return self.model().index(max(0, min(total - 1, n)))

    def _next_line(self, n, down):
        s = bisect.bisect_right(self._firsts, n) - 1
        line, column = divmod(n - self._firsts[s], self._columns)
        last = (self._count(s) - 1) // self._columns
        if 0 <= line + (1 if down else -1) <= last:
            line += 1 if down else -1
        elif 0 <= s + (1 if down else -1) < len(self._firsts):
            s += 1 if down else -1
            line = 0 if down else (self._count(s) - 1) // self._columns
        else:
            return n
        return self._firsts[s] + min(line * self._columns + column, self._count(s) - 1)

    def setSelection(self, rect, command):
        """The base class gives a rectangle also for the keys and for Shift, which here select everything
        between two pictures, not a block."""
        chosen = QItemSelection()
        if self.state() == QAbstractItemView.State.DragSelectingState:
            self._band = rect
            for n in self._hits(rect.translated(0, self.verticalOffset())):
                chosen.select(self.model().index(n), self.model().index(n))
        elif self.currentIndex().isValid():
            n = self.currentIndex().row()
            if not QApplication.keyboardModifiers() & Qt.KeyboardModifier.ShiftModifier:
                self._anchor = n
            a, b = sorted((min(self._anchor, len(self.model().items) - 1), n))
            chosen.select(self.model().index(a), self.model().index(b))
        self.selectionModel().select(chosen, command)
        self.viewport().update()

    def visualRegionForSelection(self, _selection):
        return QRegion(self.viewport().rect())

    # ── the mouse and the keys ──
    def _check_at(self, point):
        """The number of the tile whose corner is under the pointer, else -1."""
        index = self.indexAt(point)
        if index.isValid() and not self.model().grouped:
            r = self.visualRect(index)
            if QRect(r.topLeft(), QSize(CHECK + 6, CHECK + 6)).contains(point):
                return index.row()
        return -1

    def _head_at(self, point):
        """The section whose heading is under the pointer, else -1."""
        y = point.y() + self.verticalOffset()
        for s, (title, _n) in enumerate(self.model().heads):
            if title and self._tops[s] - HEAD <= y < self._tops[s]:
                return s
        return -1

    def _toggle(self, numbers):
        pick, model = self.selectionModel(), self.model()
        on = all(pick.isSelected(model.index(n)) for n in numbers)
        chosen = QItemSelection(model.index(numbers[0]), model.index(numbers[-1]))
        F = QItemSelectionModel.SelectionFlag
        pick.select(chosen, F.Deselect if on else F.Select)
        pick.setCurrentIndex(model.index(numbers[0]), F.NoUpdate)
        self._anchor = numbers[0]
        self.viewport().update()

    def mousePressEvent(self, event):
        point, self._press = event.position().toPoint(), None
        if event.button() == Qt.MouseButton.LeftButton:
            n = self._check_at(point)
            if n >= 0:
                return self._toggle([n])
            index = self.indexAt(point)
            if not index.isValid():
                s = self._head_at(point)
                if s >= 0 and not self.model().grouped:
                    return self._toggle(range(self._firsts[s], self._firsts[s] + self._count(s)))
                if not event.modifiers():
                    self.clearSelection()
            elif not event.modifiers():
                self._press = index.row(), point
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        point = event.position().toPoint()
        if self._press and (point - self._press[1]).manhattanLength() > QApplication.startDragDistance():
            self._press = None
        super().mouseMoveEvent(event)
        index = self.indexAt(point)
        self._hover = index.row() if index.isValid() else -1
        self.viewport().update()

    def leaveEvent(self, event):
        self._hover = -1
        self.viewport().update()
        super().leaveEvent(event)

    def mouseReleaseEvent(self, event):
        super().mouseReleaseEvent(event)
        self._band = QRect()
        self.viewport().update()
        press, self._press = self._press, None
        if press and self.single and event.button() == Qt.MouseButton.LeftButton:
            self.opened.emit(press[0])

    def mouseDoubleClickEvent(self, event):
        point = event.position().toPoint()
        n = self._check_at(point)
        if n >= 0:
            return self._toggle([n])
        index = self.indexAt(point)
        if index.isValid() and event.button() == Qt.MouseButton.LeftButton and not self.single:
            self.opened.emit(index.row())

    def wheelEvent(self, event):
        if event.modifiers() & Qt.KeyboardModifier.ControlModifier:
            if event.angleDelta().y():
                self.zoomed.emit(1 if event.angleDelta().y() > 0 else -1)
            return event.accept()
        super().wheelEvent(event)

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Space) and not event.modifiers():
            if self.currentIndex().isValid():
                self.opened.emit(self.currentIndex().row())
            return
        super().keyPressEvent(event)

    def keyboardSearch(self, _text):    # letters are shortcuts here
        pass

    def chosen(self):
        """The selected pictures (of the selected groups too), in the order of the grid."""
        model = self.model()
        rows = [model.items[i.row()] for i in sorted(self.selectedIndexes(), key=lambda i: i.row())]
        return [r for _t, rs in rows for r in rs] if model.grouped else rows

    # ── dragging ──
    def startDrag(self, _actions):
        rows = self.chosen()
        if not rows:
            return
        mime = QMimeData()
        mime.setData(IDS_MIME, json.dumps([r["id"] for r in rows]).encode())
        mime.setUrls([QUrl.fromLocalFile(r["path"]) for r in rows])     # for the other programs
        drag = QDrag(self)
        drag.setMimeData(mime)
        pix = self.thumbs.get(rows[0]["id"])
        if pix is not None and not pix.isNull():
            drag.setPixmap(pix.scaled(90, 90, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation))
        drag.exec(Qt.DropAction.CopyAction)

    def _wanted(self, event):
        return self.can_arrange and event.source() is self and event.mimeData().hasFormat(IDS_MIME)

    def dragEnterEvent(self, event):
        event.accept() if self._wanted(event) else event.ignore()

    def dragMoveEvent(self, event):
        if not self._wanted(event):
            return event.ignore()
        event.accept()
        point = event.position().toPoint()
        index = self.indexAt(point)
        self._drop = index.row() if index.isValid() else len(self.model().items)
        if index.isValid() and point.x() > self.visualRect(index).center().x():
            self._drop += 1             # on the right half: after that picture
        self.viewport().update()

    def dragLeaveEvent(self, event):
        self._drop = None
        self.viewport().update()

    def dropEvent(self, event):
        at, self._drop = self._drop, None
        self.setState(QAbstractItemView.State.NoState)
        self.viewport().update()
        if not self._wanted(event) or at is None:
            return event.ignore()
        items = self.model().items
        event.accept()
        self.arranged.emit(json.loads(bytes(event.mimeData().data(IDS_MIME))), items[at]["id"] if at < len(items) else None)

    # ── drawing ──
    def paintEvent(self, _event):
        p, model, c = QPainter(self.viewport()), self.model(), self.palette_
        p.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform)
        if not c:
            return
        off, page = self.verticalOffset(), self.viewport().rect()
        if not model.items:
            p.setPen(QColor(c["muted"]))
            p.drawText(page.adjusted(60, 0, -60, 0), Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap, self.empty_text)
            return
        for s, (title, count) in enumerate(model.heads):
            top = self._tops[s] - HEAD - off
            if title and -HEAD < top < page.height():
                font = p.font()
                font.setBold(True)
                p.setFont(font)
                p.setPen(QColor(c["text"]))
                box = QRect(GAP, top, page.width() - 2 * GAP, HEAD - 4)
                drawn = p.boundingRect(box, Qt.AlignmentFlag.AlignVCenter, title)
                p.drawText(box, Qt.AlignmentFlag.AlignVCenter, title)
                font.setBold(False)
                p.setFont(font)
                p.setPen(QColor(c["dim"]))
                p.drawText(box.adjusted(drawn.width() + 12, 0, 0, 0), Qt.AlignmentFlag.AlignVCenter, str(count))
        many = self.selectionModel().hasSelection()
        for n in self._hits(QRect(0, off, page.width(), page.height())):
            self._tile(p, n, self._rect(n).translated(0, -off), many)
        if not self._band.isNull():
            p.setPen(QColor(c["accent"]))
            p.setBrush(QColor(224, 92, 0, 40))
            p.drawRect(self._band)
        if self._drop is not None:
            end = self._drop >= len(model.items)
            r = self._rect(min(self._drop, len(model.items) - 1)).translated(0, -off)
            p.fillRect(QRect((r.right() + 3) if end else (r.left() - 6), r.top(), 3, self._side), QColor(c["accent"]))

    def _tile(self, p, n, cell, many):
        model, c, row = self.model(), self.palette_, self.model().cover(n)
        box = QRect(cell.topLeft(), QSize(self._side, self._side))
        chosen = self.selectionModel().isSelected(model.index(n))
        if model.grouped:               # a pile: the edges of the pictures below
            p.setPen(Qt.PenStyle.NoPen)
            for k in (2, 1):
                if len(model.items[n][1]) > k:
                    p.setBrush(QColor(c["border"]))
                    p.drawRoundedRect(box.adjusted(6 * k, 0, -6 * k, 0), 5, 5)
                    box.setTop(box.top() + 5) if k == 1 else None
        inner = box.adjusted(7, 7, -7, -7) if chosen else box
        pix = self.thumbs.get(row["id"])
        if pix is None or pix.isNull():
            p.fillRect(inner, QColor(c["bg2"]))
        elif self.fill:
            side = min(pix.width(), pix.height())
            p.drawPixmap(inner, pix, QRect((pix.width() - side) // 2, (pix.height() - side) // 2, side, side))
        else:
            size = pix.size().scaled(inner.size(), Qt.AspectRatioMode.KeepAspectRatio)
            inner = QRect(inner.center() - QPoint(size.width() // 2, size.height() // 2), size)
            p.drawPixmap(inner, pix)
        if chosen:
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.setPen(QPen(QColor(c["accent"]), 3))
            p.drawRoundedRect(box.adjusted(2, 2, -2, -2), 4, 4)
        elif self.hasFocus() and self.currentIndex().row() == n:
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.setPen(QPen(QColor(c["muted"]), 1))
            p.drawRect(box)
        if not model.grouped:
            if chosen or many or self._hover == n:
                self._check(p, box, chosen)
            self._marks(p, inner, row)
        if self.names or model.grouped:
            title = model.items[n][0] if model.grouped else row["name"]
            under = QRect(cell.left(), cell.top() + self._side, self._side, NAME)
            if model.grouped:
                number = str(len(model.items[n][1]))
                p.setPen(QColor(c["dim"]))
                p.drawText(under, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, number)
                under.setRight(under.right() - p.fontMetrics().horizontalAdvance(number) - 8)
            p.setPen(QColor(c["text"] if model.grouped else c["muted"]))
            p.drawText(under, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                       p.fontMetrics().elidedText(title, Qt.TextElideMode.ElideMiddle, under.width()))

    def _check(self, p, box, chosen):
        c = self.palette_
        r = QRectF(box.left() + 7, box.top() + 7, CHECK - 6, CHECK - 6)
        p.setPen(QPen(QColor("#ffffff"), 1.6))
        p.setBrush(QColor(c["accent"]) if chosen else QColor(0, 0, 0, 110))
        p.drawEllipse(r)
        if chosen:
            x, y = r.left(), r.top()
            p.drawPolyline([QPoint(int(x + 5), int(y + 10)), QPoint(int(x + 9), int(y + 14)), QPoint(int(x + 15), int(y + 6))])

    def _marks(self, p, inner, row):
        """The heart and the stars, on a dark strip so that they can be seen on any picture."""
        if not row["favourite"] and not row["rating"]:
            return
        width = (18 if row["favourite"] else 0) + 13 * row["rating"] + 8
        strip = QRect(inner.right() - width - 3, inner.bottom() - 24, width, 21)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(0, 0, 0, 140))
        p.drawRoundedRect(strip, 5, 5)
        x = strip.left() + 4
        for shape, count, side in ((icons.star(13), row["rating"], 13), (icons.heart(17), row["favourite"], 17)):
            for _ in range(count):
                p.fillPath(shape.translated(x, strip.top() + (21 - side) / 2), QColor("#ffffff" if side == 13 else "#ff7a1a"))
                x += side


def heads_by_date(rows, how, today=None):
    """[(heading, how many)] for pictures that are sorted by date."""
    if how == "none" or not rows:
        return []
    title = {"day": "dddd d MMMM yyyy", "month": "MMMM yyyy", "year": "yyyy"}[how]
    parts = {"day": 3, "month": 2, "year": 1}[how]
    now = today or time.time()
    names = {time.localtime(now)[:3]: t("Today"), time.localtime(now - 86400)[:3]: t("Yesterday")}
    out, last = [], None
    for r in rows:
        key = time.localtime(r["taken"])[:parts]
        if key != last:
            text = names.get(key) or date(r["taken"], title)
            out.append([text[0].upper() + text[1:], 0])
            last = key
        out[-1][1] += 1
    return [tuple(x) for x in out]
