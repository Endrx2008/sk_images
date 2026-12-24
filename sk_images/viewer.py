# Copyright (C) 2026 Enrico Miot (EndrX)
# Licensed under GNU GPL v3 or later — see the LICENSE file or <https://www.gnu.org/licenses/>
# SPDX-License-Identifier: GPL-3.0-or-later
"""One picture: zoom, turn, slide show, the strip of the other ones; and the panel with what is known
about it, where description, tags and stars are changed."""

import json
import os

from PySide6.QtCore import (QEvent, QObject, QPoint, QPointF, QRect, QRectF, QRunnable, QSize, Qt, QThreadPool, QTimer,
                            Signal)
from PySide6.QtGui import QColor, QImageReader, QMovie, QPainter, QPen, QTransform
from PySide6.QtWidgets import (QCompleter, QFormLayout, QHBoxLayout, QLabel, QLineEdit, QPlainTextEdit, QScrollArea,
                               QSizePolicy, QToolButton, QVBoxLayout, QWidget)

from . import config, icons, metadata, pictures
from .i18n import date, t


class Canvas(QWidget):
    """The picture. scale 0 = as big as the space allows, never more than its real size."""
    stepped = Signal(int)
    twice = Signal()
    zoomed = Signal()

    def __init__(self):
        super().__init__()
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setMouseTracking(True)
        self.path, self.image, self.movie = "", None, None
        self.full = QSize()                 # the real size of the picture
        self.scale, self.middle = 0.0, QPointF(0.5, 0.5)     # which point of the picture is in the middle
        self.turned, self.step_with_wheel, self._sharp, self._from = 0, False, False, None

    def show_file(self, path):
        self.path, self.scale, self.middle, self.turned, self._sharp = path, 0.0, QPointF(0.5, 0.5), 0, False
        if self.movie is not None:
            self.movie.stop()
            self.movie = None
        side = int(max(self.screen().size().width(), self.screen().size().height()) * self.devicePixelRatioF())
        self.image, w, h = pictures.load(path, side) if path else (None, 0, 0)
        self.full = QSize(w, h)
        reader = QImageReader(path)
        if self.image is not None and reader.supportsAnimation() and reader.imageCount() != 1:
            self.movie = QMovie(path, parent=self)
            self.movie.frameChanged.connect(lambda _n: self.update())
            self.movie.start()
        self.update()
        self.zoomed.emit()

    def turn(self, clockwise):
        """On the screen only: for the files that can't be turned."""
        self.turned = (self.turned + (90 if clockwise else -90)) % 360
        if self.image is not None:
            self.image = self.image.transformed(QTransform().rotate(90 if clockwise else -90))
            self.full.transpose()
            self.movie = None
        self.update()

    def _fit(self):
        if self.full.isEmpty():
            return 1.0
        ratio = self.devicePixelRatioF()
        return min(1.0 / ratio, self.width() / self.full.width(), self.height() / self.full.height())

    def now(self):
        """The scale in use: 1 = one pixel of the picture on one of the window."""
        return self.scale or self._fit()

    def percent(self):
        return round(self.now() * self.devicePixelRatioF() * 100)

    def zoom(self, factor, at=None):
        old = self.now()
        new = max(min(self._fit(), 0.05), min(16.0, old * factor))
        if self.image is None:
            return
        if new <= self._fit() * 1.001 and factor < 1:
            self.scale, self.middle = 0.0, QPointF(0.5, 0.5)
        else:
            at = at or QPointF(self.width() / 2, self.height() / 2)
            away = at - QPointF(self.width() / 2, self.height() / 2)    # the point under the pointer stays there
            w, h = self.full.width(), self.full.height()
            self.middle += QPointF(away.x() / w * (1 / old - 1 / new), away.y() / h * (1 / old - 1 / new))
            self.scale = new
            self._keep_inside()
        self._sharpen()
        self.update()
        self.zoomed.emit()

    def real_size(self):
        if self.scale:
            self.scale, self.middle = 0.0, QPointF(0.5, 0.5)
        else:
            self.scale = 1.0 / self.devicePixelRatioF()
            self._sharpen()
        self.update()
        self.zoomed.emit()

    def _sharpen(self):
        """The picture was read at the size of the screen: from here on all its pixels are needed."""
        if not self._sharp and self.image is not None and self.now() * self.full.width() > self.image.width() + 1:
            self._sharp = True
            image = pictures.load(self.path, 30000)[0]
            if image is not None:
                self.image = image.transformed(QTransform().rotate(self.turned)) if self.turned else image

    def _keep_inside(self):
        s = self.now()
        for get, put, side, room in ((self.middle.x, self.middle.setX, self.full.width() * s, self.width()),
                                     (self.middle.y, self.middle.setY, self.full.height() * s, self.height())):
            half = min(0.5, room / 2 / side) if side else 0.5
            put(max(half, min(1 - half, get())))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._keep_inside()

    def wheelEvent(self, event):
        up = event.angleDelta().y()
        if not up:
            return
        if self.step_with_wheel != bool(event.modifiers() & Qt.KeyboardModifier.ControlModifier):
            self.stepped.emit(-1 if up > 0 else 1)
        else:
            self.zoom(1.2 if up > 0 else 1 / 1.2, event.position())

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and self.scale:
            self._from = event.position(), QPointF(self.middle)
            self.setCursor(Qt.CursorShape.ClosedHandCursor)
        elif event.button() == Qt.MouseButton.BackButton:
            self.stepped.emit(-1)
        elif event.button() == Qt.MouseButton.ForwardButton:
            self.stepped.emit(1)

    def mouseMoveEvent(self, event):
        if self._from:
            moved = event.position() - self._from[0]
            s = self.now()
            self.middle = self._from[1] - QPointF(moved.x() / (self.full.width() * s), moved.y() / (self.full.height() * s))
            self._keep_inside()
            self.update()

    def mouseReleaseEvent(self, _event):
        self._from = None
        self.unsetCursor()

    def mouseDoubleClickEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.twice.emit()

    def paintEvent(self, _event):
        p = QPainter(self)
        if self.image is None:
            p.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, t("This picture can't be read"))
            return
        s = self.now()
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, s * self.devicePixelRatioF() < 3)
        w, h = self.full.width() * s, self.full.height() * s
        where = QRectF(self.width() / 2 - self.middle.x() * w, self.height() / 2 - self.middle.y() * h, w, h)
        if self.movie is not None and not self.movie.currentPixmap().isNull():
            p.drawPixmap(where, self.movie.currentPixmap(), QRectF(self.movie.currentPixmap().rect()))
        else:
            p.drawImage(where, self.image)


class Strip(QWidget):
    """The neighbours of the open picture."""
    picked = Signal(int)
    SIDE = 58

    def __init__(self, thumbs):
        super().__init__()
        self.thumbs, self.rows, self.at, self.accent = thumbs, [], 0, "#e05c00"
        self.setFixedHeight(self.SIDE + 10)
        thumbs.came.connect(lambda _i: self.update())

    def show_rows(self, rows, at):
        self.rows, self.at = rows, at
        self.update()

    def _places(self):
        step, half = self.SIDE + 5, self.width() // 2
        reach = half // step + 1
        for n in range(max(0, self.at - reach), min(len(self.rows), self.at + reach + 1)):
            yield n, QRect(half - self.SIDE // 2 + (n - self.at) * step, 5, self.SIDE, self.SIDE)

    def paintEvent(self, _event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        for n, box in self._places():
            pix = self.thumbs.get(self.rows[n]["id"]) if self.rows[n]["id"] else None
            if pix is not None and not pix.isNull():
                side = min(pix.width(), pix.height())
                p.setOpacity(1.0 if n == self.at else 0.65)
                p.drawPixmap(box, pix, QRect((pix.width() - side) // 2, (pix.height() - side) // 2, side, side))
                p.setOpacity(1.0)
            if n == self.at:
                p.setPen(QPen(QColor(self.accent), 3))
                p.drawRect(box.adjusted(1, 1, -1, -1))

    def mousePressEvent(self, event):
        for n, box in self._places():
            if box.contains(event.position().toPoint()):
                return self.picked.emit(n)

    def wheelEvent(self, event):
        at = self.at + (-1 if event.angleDelta().y() > 0 else 1)
        if 0 <= at < len(self.rows):
            self.picked.emit(at)


class Stars(QWidget):
    changed = Signal(int)

    def __init__(self, side=20):
        super().__init__()
        self.value, self.side, self._over, self.colours = 0, side, 0, ("#e05c00", "#666666")
        self.setFixedSize(side * 5 + 4, side + 4)
        self.setMouseTracking(True)
        self.setToolTip(t("Stars (keys 1 to 5, 0 for none)"))

    def set(self, value):
        self.value = value
        self.update()

    def _at(self, event):
        return max(1, min(5, int(event.position().x() // self.side) + 1))

    def mouseMoveEvent(self, event):
        self._over = self._at(event)
        self.update()

    def leaveEvent(self, _event):
        self._over = 0
        self.update()

    def mousePressEvent(self, event):
        n = self._at(event)
        self.changed.emit(0 if n == self.value else n)      # the same star again takes them away

    def paintEvent(self, _event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        for n in range(5):
            shape = icons.star(self.side).translated(n * self.side + 2, 2)
            if n < (self._over or self.value):
                p.fillPath(shape, QColor(self.colours[0]))
            else:
                p.strokePath(shape, QPen(QColor(self.colours[1]), 1.3))


class _Told(QObject):
    details = Signal(str, list)


class _Details(QRunnable):
    def __init__(self, path, relay):
        super().__init__()
        self.path, self.relay = path, relay

    def run(self):
        found = metadata.details(self.path)
        try:
            self.relay.details.emit(self.path, found)
        except RuntimeError:
            pass


class _Lines(QPlainTextEdit):
    """Ctrl + Enter or going elsewhere ends the writing."""
    ended = Signal()

    def focusOutEvent(self, event):
        super().focusOutEvent(event)
        self.ended.emit()

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            return self.clearFocus()        # a description is one paragraph
        super().keyPressEvent(event)


class InfoPanel(QScrollArea):
    """What is known about one picture. Texts are saved when they are left."""
    described = Signal(int, str)
    labelled = Signal(int, list)
    rated = Signal(int)
    favoured = Signal()
    folder_asked = Signal(str)

    def __init__(self):
        super().__init__()
        self.setObjectName("info")
        self.setFixedWidth(310)
        self.setWidgetResizable(True)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.row, self._filling, self._leaving, self._typed = None, False, False, None
        self._relay = _Told()
        self._relay.details.connect(self._got_details)
        self._late = QTimer(self, singleShot=True, interval=250)    # not for every picture that is skipped over
        self._late.timeout.connect(self._ask_details)
        inside = QWidget()
        inside.setObjectName("infobody")
        self.setWidget(inside)
        col = QVBoxLayout(inside)
        col.setContentsMargins(16, 14, 16, 14)
        col.setSpacing(8)
        self.name = self._label("", "infoname")
        col.addWidget(self.name)
        line = QHBoxLayout()
        self.stars = Stars()
        self.stars.changed.connect(self.rated)
        self.heart = QToolButton()
        self.heart.setToolTip(t("Favourite (F)"))
        self.heart.clicked.connect(self.favoured)
        line.addWidget(self.stars)
        line.addStretch()
        line.addWidget(self.heart)
        col.addLayout(line)
        col.addWidget(self._label(t("Description"), "section"))
        self.text = _Lines()
        self.text.setFixedHeight(92)
        self.text.setPlaceholderText(t("Write what this picture is about"))
        self.text.setTabChangesFocus(True)
        self.text.ended.connect(self._text_ended)
        col.addWidget(self.text)
        self.author = self._label("", "muted")
        col.addWidget(self.author)
        col.addWidget(self._label(t("Tags"), "section"))
        self.labels = QLineEdit()
        self.labels.setPlaceholderText(t("family, sea, Rome"))
        self.labels.setToolTip(t("Separate them with commas"))
        self.labels.editingFinished.connect(self._labels_ended)
        col.addWidget(self.labels)
        self.seen = self._label("", "muted")
        col.addWidget(self.seen)
        self.others_title = self._label(t("Other descriptions"), "section")
        self.others = self._label("")
        col.addWidget(self.others_title)
        col.addWidget(self.others)
        col.addWidget(self._label(t("Details"), "section"))
        self.form = QFormLayout()
        self.form.setHorizontalSpacing(12)
        self.facts = {}
        for key, title in (("date", t("Date")), ("size", t("Size")), ("camera", t("Camera")), ("shot", t("Shot")),
                           ("albums", t("Albums")), ("folder", t("Folder"))):
            name, value = self._label(title, "muted"), self._label("")
            self.facts[key] = name, value
            self.form.addRow(name, value)
        self.facts["folder"][1].setCursor(Qt.CursorShape.PointingHandCursor)
        self.facts["folder"][1].installEventFilter(self)
        col.addLayout(self.form)
        col.addStretch()
        self.colours = {}
        self.show_row(None)

    @staticmethod
    def _label(text, name=""):
        out = QLabel(text)
        out.setObjectName(name)
        out.setWordWrap(True)
        out.setTextFormat(Qt.TextFormat.PlainText)
        if not name:
            out.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        return out

    def eventFilter(self, _who, event):
        if event.type() == QEvent.Type.MouseButtonRelease and self.row is not None:
            self.folder_asked.emit(os.path.dirname(self.row["path"]))
        return False

    def set_colours(self, c):
        self.colours = c
        self.stars.colours = c["accent"], c["dim"]
        self._draw_heart()

    def _draw_heart(self):
        if self.colours:
            on = self.row is not None and self.row["favourite"]
            self.heart.setIcon(icons.icon("heart_on" if on else "heart", self.colours["accent" if on else "muted"]))

    def suggest(self, labels):
        """Completes the last tag that is being written."""
        completer = QCompleter(labels, self)
        completer.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        completer.setWidget(self.labels)

        def typed(text):
            last = text.rsplit(",", 1)[-1].strip()
            completer.setCompletionPrefix(last)
            completer.complete() if last and completer.completionCount() else completer.popup().hide()

        def put(word):
            before = self.labels.text().rsplit(",", 1)
            self.labels.setText((before[0] + ", " if len(before) > 1 else "") + word)
        completer.activated.connect(put)
        if self._typed is not None:
            self.labels.textEdited.disconnect(self._typed)
        self._typed = typed
        self.labels.textEdited.connect(typed)

    def writing(self):
        return self.text.hasFocus() or self.labels.hasFocus()

    def leave(self):
        """Saves what is being written, before another picture takes its place."""
        self._leaving = True            # who hears of it shows the row again: not now
        self._text_ended()
        self._labels_ended()
        self._leaving = False

    def show_row(self, row, albums=(), others=()):
        if self._leaving:
            return
        same = row is not None and self.row is not None and row["id"] == self.row["id"]
        if same and self.writing():
            return
        if not same and self.row is not None:
            self.leave()
        self.row = row
        self.widget().setEnabled(row is not None)
        self._filling = True
        self.name.setText(row["name"] if row else t("No picture selected"))
        self.text.setPlainText((row["user_text"] or row["caption"]) if row else "")
        self.author.setText(t("Written by SKAI: change it and it becomes yours")
                            if row and row["caption"] and not row["user_text"] else "")
        self.author.setVisible(bool(self.author.text()))
        self.labels.setText(", ".join(json.loads(row["labels"])) if row else "")
        seen = json.loads(row["tags"]) if row else []
        self.seen.setText(t("SKAI sees: {words}", words=", ".join(seen)) if seen else "")
        self.seen.setVisible(bool(seen))
        self.others.setText("\n\n".join(others))
        self.others.setVisible(bool(others))
        self.others_title.setVisible(bool(others))
        self.stars.set(row["rating"] if row else 0)
        self._draw_heart()
        known = {}
        if row:
            w, h = row["width"], row["height"]
            known = {"date": date(row["taken"], "d MMMM yyyy") + "  " + _hour(row["taken"]),
                     "size": f"{w} × {h}  ({w * h / 10**6:.1f} MP)\n{pictures.human(row['size'] or 0)}",
                     "camera": row["camera"] or "", "albums": ", ".join(albums), "folder": _short(row["dir"])}
        for key, (name, value) in self.facts.items():
            if key == "shot" and same:
                continue
            value.setText(known.get(key, ""))
            name.setVisible(bool(known.get(key)))
            value.setVisible(bool(known.get(key)))
        self.facts["folder"][1].setToolTip(row["dir"] if row else "")
        self._filling = False
        if row and not same:
            self._late.start()

    def _ask_details(self):
        if self.row is not None and self.isVisible():
            QThreadPool.globalInstance().start(_Details(self.row["path"], self._relay))

    def showEvent(self, event):
        super().showEvent(event)
        self._late.start()

    def _got_details(self, path, found):
        if self.row is not None and self.row["path"] == path:
            name, value = self.facts["shot"]
            value.setText("\n".join(found))
            name.setVisible(bool(found))
            value.setVisible(bool(found))

    def _text_ended(self):
        if self.row is None or self._filling:
            return
        text = " ".join(self.text.toPlainText().split())
        if text != " ".join((self.row["user_text"] or self.row["caption"]).split()):
            self.described.emit(self.row["id"], text)

    def _labels_ended(self):
        if self.row is None or self._filling:
            return
        labels = split_labels(self.labels.text())
        if labels != json.loads(self.row["labels"]):
            self.labelled.emit(self.row["id"], labels)


def split_labels(text):
    out = []
    for x in text.split(","):
        x = " ".join(x.split())
        if x and x.casefold() not in [o.casefold() for o in out]:
            out.append(x)
    return out


def _hour(when):
    import time
    return time.strftime("%H:%M", time.localtime(when))


def _short(path):
    home = os.path.expanduser("~")
    return "~" + path[len(home):] if path == home or path.startswith(home + "/") else path


class Viewer(QWidget):
    """The page of one picture."""
    closed = Signal()
    moved = Signal()            # another picture is shown
    asked = Signal(str)         # what a button wants: favourite, info, trash, menu, left, right, full

    def __init__(self, thumbs):
        super().__init__()
        self.rows, self.at = [], 0
        col = QVBoxLayout(self)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(0)
        self.bar = QWidget()
        self.bar.setObjectName("bar")
        bar = QHBoxLayout(self.bar)
        bar.setContentsMargins(10, 8, 10, 8)
        self.buttons = {}
        self._button(bar, "back", t("Back to the gallery (Esc)"), self.closed.emit)
        self.title = QLabel()
        self.title.setTextFormat(Qt.TextFormat.PlainText)
        self.title.setMinimumWidth(40)
        self.title.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        bar.addWidget(self.title, 1)
        self.canvas = Canvas()
        self._button(bar, "zoom_out", t("Smaller (-)"), lambda: self.canvas.zoom(1 / 1.25))
        self.percent = QToolButton()
        self.percent.setToolTip(t("Real size, or the whole picture (Z)"))
        self.percent.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.percent.setMinimumWidth(56)
        self.percent.clicked.connect(self.canvas.real_size)
        bar.addWidget(self.percent)
        self._button(bar, "zoom_in", t("Bigger (+)"), lambda: self.canvas.zoom(1.25))
        for name, tip in (("left", t("Turn left (Shift + R)")), ("right", t("Turn right (R)")),
                          ("heart", t("Favourite (F)")), ("play", t("Slide show (F5)")), ("full", t("Full screen (F11)")),
                          ("info", t("Information (I)")), ("trash", t("Move to the trash (Del)")), ("menu", t("More"))):
            self._button(bar, name, tip, self.play if name == "play" else lambda n=name: self.asked.emit(n))
        col.addWidget(self.bar)
        middle = QHBoxLayout()
        middle.setSpacing(0)
        self._button(middle, "previous", t("Previous (←)"), lambda: self.step(-1), "back")
        middle.addWidget(self.canvas, 1)
        self._button(middle, "next", t("Next (→)"), lambda: self.step(1))
        for name in ("previous", "next"):
            self.buttons[name][0].setObjectName("side")
            self.buttons[name][0].setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Expanding)
        col.addLayout(middle, 1)
        self.strip = Strip(thumbs)
        self.strip.picked.connect(self.go)
        col.addWidget(self.strip)
        self.canvas.stepped.connect(self.step)
        self.canvas.twice.connect(lambda: self.asked.emit("full"))
        self.canvas.zoomed.connect(lambda: self.percent.setText(f"{self.canvas.percent()}%"))
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self._show = QTimer(self)
        self._show.timeout.connect(self._next_slide)
        self.colours = {}

    def _button(self, layout, name, tip, slot, icon=None):
        b = QToolButton()
        b.setToolTip(tip)
        b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        b.setIconSize(QSize(20, 20))
        b.clicked.connect(lambda _c=False: slot())
        layout.addWidget(b)
        self.buttons[name] = b, icon or name

    def set_colours(self, c):
        self.colours = c
        self.strip.accent = c["accent"]
        for button, icon in self.buttons.values():
            button.setIcon(icons.icon(icon, c["text"]))
        self._draw()

    def row(self):
        return self.rows[self.at] if self.rows else None

    def open(self, rows, at):
        self.rows, self.at = list(rows), at
        self.canvas.step_with_wheel = config.load()["wheel"] == "step"
        self.go(at)

    def go(self, at):
        if not self.rows:
            return self.closed.emit()
        self.at = max(0, min(len(self.rows) - 1, at))
        self.canvas.show_file(self.row()["path"])
        self.strip.show_rows(self.rows, self.at)
        self._draw()
        self.moved.emit()

    def step(self, by):
        if 0 <= self.at + by < len(self.rows):
            self.go(self.at + by)

    def replace(self, row):
        """The library knows something new about the open picture."""
        if self.rows and row is not None:
            self.rows[self.at] = row
            self._draw()

    def drop(self):
        """The open picture is gone: the next one."""
        del self.rows[self.at]
        self.strip.show_rows(self.rows, self.at)
        self.go(self.at)

    def _draw(self):
        row = self.row()
        if not row or not self.colours:
            return
        self.title.setText(t("{name}   {n} of {total}", name=row["name"], n=self.at + 1, total=len(self.rows)))
        on = bool(row["favourite"])
        self.buttons["heart"][0].setIcon(icons.icon("heart_on" if on else "heart", self.colours["accent" if on else "text"]))
        self.buttons["previous"][0].setEnabled(self.at > 0)
        self.buttons["next"][0].setEnabled(self.at < len(self.rows) - 1)

    # ── slide show ──
    def playing(self):
        return self._show.isActive()

    def play(self):
        if self.playing():
            return self.stop()
        self._show.start(max(1, config.load()["slideshow_seconds"]) * 1000)
        self.buttons["play"][0].setIcon(icons.icon("pause", self.colours["text"]))
        self.asked.emit("play")

    def stop(self):
        if self.playing():
            self._show.stop()
            self.buttons["play"][0].setIcon(icons.icon("play", self.colours["text"]))
            self.asked.emit("stop")

    def _next_slide(self):
        if self.at < len(self.rows) - 1:
            self.go(self.at + 1)
        elif config.load()["slideshow_loop"] and len(self.rows) > 1:
            self.go(0)
        else:
            self.stop()

    def plain(self, on):
        """Only the picture, for the full screen."""
        for w in (self.bar, self.strip, self.buttons["previous"][0], self.buttons["next"][0]):
            w.setVisible(not on)
        self.canvas.setCursor(Qt.CursorShape.BlankCursor if on else Qt.CursorShape.ArrowCursor)
