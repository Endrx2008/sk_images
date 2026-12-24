# Copyright (C) 2026 Enrico Miot (EndrX)
# Licensed under GNU GPL v3 or later — see the LICENSE file or <https://www.gnu.org/licenses/>
# SPDX-License-Identifier: GPL-3.0-or-later
"""The icons of the window, drawn here in the colours of the theme: icon themes and emoji are not on
every desktop. Each one is lines on a 24 × 24 sheet; "o x y r" is a circle, a last "z" closes the line."""

from functools import lru_cache

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPainterPath, QPen, QPixmap

_LINES = {
    "photos": ["3 5 21 5 21 19 3 19 z", "3 16 9 10 14 15 17 12 21 16", "o 16 9 1.4"],
    "groups": ["4 4 10 4 10 10 4 10 z", "14 4 20 4 20 10 14 10 z", "4 14 10 14 10 20 4 20 z", "o 17 17 3.2"],
    "copies": ["8 8 20 8 20 20 8 20 z", "16 8 16 4 4 4 4 16 8 16"],
    "folder": ["3 6 9 6 11 8 21 8 21 19 3 19 z"],
    "album": ["5 3 19 3 19 21 5 21 z", "9 3 9 21"],
    "smart": ["o 10 10 6", "14.5 14.5 20 20"],
    "plus": ["12 5 12 19", "5 12 19 12"],
    "menu": ["4 7 20 7", "4 12 20 12", "4 17 20 17"],
    "filter": ["3 5 21 5 14 13 14 20 10 18 10 13 z"],
    "sort": ["7 4 7 20 3.5 16.5", "7 20 10.5 16.5", "17 20 17 4 13.5 7.5", "17 4 20.5 7.5"],
    "info": ["o 12 12 9", "12 11 12 17", "12 7 12 7.6"],
    "trash": ["4 7 20 7", "9 7 9 4 15 4 15 7", "6 7 7 20 17 20 18 7", "10 11 10 16", "14 11 14 16"],
    "back": ["14 5 7 12 14 19"],
    "next": ["10 5 17 12 10 19"],
    "left": ["8 4 4 8 8 12", "4 8 14 8 18 10 20 14 18 18 14 20 9 20"],
    "right": ["16 4 20 8 16 12", "20 8 10 8 6 10 4 14 6 18 10 20 15 20"],
    "play": ["8 5 19 12 8 19 z"],
    "pause": ["8 5 8 19", "16 5 16 19"],
    "full": ["4 9 4 4 9 4", "15 4 20 4 20 9", "20 15 20 20 15 20", "9 20 4 20 4 15"],
    "zoom_in": ["o 10 10 6", "14.5 14.5 20 20", "7.5 10 12.5 10", "10 7.5 10 12.5"],
    "zoom_out": ["o 10 10 6", "14.5 14.5 20 20", "7.5 10 12.5 10"],
    "move": ["3 6 9 6 11 8 21 8 21 19 3 19 z", "8 13.5 16 13.5", "13 10.5 16 13.5 13 16.5"],
    "edit": ["4 20 5 15 16 4 20 8 9 19 z"],
    "close": ["6 6 18 18", "18 6 6 18"],
    "tag": ["3 4 11 4 21 14 14 21 3 11 z", "o 7.5 8.5 1.2"],
    "up": ["5 15 12 8 19 15"],
    "down": ["5 9 12 16 19 9"],
    "tick": ["4 12 10 18 20 6"],
    "similar": ["o 9 12 5.5", "o 15 12 5.5"],
}


def heart(size):
    p = QPainterPath(QPointF(12, 20))
    p.cubicTo(2, 13, 2, 5, 7.5, 5)
    p.cubicTo(10, 5, 11.5, 6.5, 12, 8)
    p.cubicTo(12.5, 6.5, 14, 5, 16.5, 5)
    p.cubicTo(22, 5, 22, 13, 12, 20)
    return _scaled(p, size)


def star(size):
    points = [(12, 3), (14.7, 9), (21, 9.6), (16.2, 13.9), (17.6, 20.2), (12, 16.9), (6.4, 20.2), (7.8, 13.9), (3, 9.6),
              (9.3, 9)]
    p = QPainterPath(QPointF(*points[0]))
    for x, y in points[1:]:
        p.lineTo(x, y)
    p.closeSubpath()
    return _scaled(p, size)


def _scaled(path, size):
    from PySide6.QtGui import QTransform
    return QTransform.fromScale(size / 24, size / 24).map(path)


def _path(name):
    path = QPainterPath()
    for line in _LINES[name]:
        parts = line.split()
        if parts[0] == "o":
            x, y, r = map(float, parts[1:])
            path.addEllipse(QRectF(x - r, y - r, 2 * r, 2 * r))
            continue
        close = parts[-1] == "z"
        numbers = [float(x) for x in (parts[:-1] if close else parts)]
        path.moveTo(numbers[0], numbers[1])
        for i in range(2, len(numbers), 2):
            path.lineTo(numbers[i], numbers[i + 1])
        if close:
            path.closeSubpath()
    return path


def _paint(name, colour, side=20):
    ratio = 3
    pix = QPixmap(side * ratio, side * ratio)
    pix.fill(Qt.GlobalColor.transparent)
    p = QPainter(pix)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    if name.startswith(("heart", "star")):
        shape = (heart if name.startswith("heart") else star)(side * ratio)
        if name.endswith("_on"):
            p.fillPath(shape, QColor(colour))
        else:
            p.strokePath(shape, QPen(QColor(colour), 1.7 * side * ratio / 24))
    else:
        p.scale(side * ratio / 24, side * ratio / 24)
        p.strokePath(_path(name), QPen(QColor(colour), 1.7, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap,
                                       Qt.PenJoinStyle.RoundJoin))
    p.end()
    pix.setDevicePixelRatio(ratio)
    return pix


@lru_cache(maxsize=256)
def icon(name, colour, off="#777777"):
    out = QIcon(_paint(name, colour))
    out.addPixmap(_paint(name, off), QIcon.Mode.Disabled)
    return out


def file(name, colour):
    """An icon as a file: the only thing that a style sheet takes."""
    from .config import CACHE
    path = CACHE / f"{name}-{colour.lstrip('#')}.png"
    if not path.exists():
        CACHE.mkdir(parents=True, exist_ok=True)
        _paint(name, colour).save(str(path))
    return str(path)
