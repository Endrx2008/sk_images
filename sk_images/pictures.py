# Copyright (C) 2026 Enrico Miot (EndrX)
# Licensed under GNU GPL v3 or later — see the LICENSE file or <https://www.gnu.org/licenses/>
# SPDX-License-Identifier: GPL-3.0-or-later
"""Reading pictures: which files are pictures, thumbnails, and the numbers used to compare them."""

import os

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QColor, QImage, QImageIOHandler, QImageReader, QPainter

from .config import THUMBS

EXTENSIONS = {".jpg", ".jpeg", ".jfif", ".png", ".webp", ".gif", ".tif", ".tiff", ".bmp",
              ".heic", ".heif", ".avif", ".jxl"}
THUMB_SIDE = 320


def is_picture(name):
    return os.path.splitext(name)[1].lower() in EXTENSIONS


def load(path, side):
    """(picture turned upright, at most `side` wide and high, on white; its full width and height).
    The picture is None when it can't be read."""
    reader = QImageReader(path)
    reader.setDecideFormatFromContent(True)
    reader.setAutoTransform(True)
    size = reader.size()
    if size.isValid() and max(size.width(), size.height()) > side:
        reader.setScaledSize(size.scaled(QSize(side, side), Qt.AspectRatioMode.KeepAspectRatio)
                             .expandedTo(QSize(1, 1)))
    image = reader.read()
    if image.isNull():
        return None, 0, 0
    if not size.isValid():
        size = image.size()
    elif reader.transformation() & QImageIOHandler.Transformation.TransformationRotate90:
        size.transpose()
    if max(image.width(), image.height()) > side:
        image = image.scaled(side, side, Qt.AspectRatioMode.KeepAspectRatio,
                             Qt.TransformationMode.SmoothTransformation)
    if image.hasAlphaChannel():
        flat = QImage(image.size(), QImage.Format.Format_RGB32)
        flat.fill(QColor("white"))
        painter = QPainter(flat)
        painter.drawImage(0, 0, image)
        painter.end()
        image = flat
    return image, size.width(), size.height()


def human(size):
    """1234567 -> 1.2 MB"""
    for unit in ("B", "kB", "MB", "GB"):
        if size < 1000 or unit == "GB":
            return f"{size:.0f} {unit}" if unit in ("B", "kB") else f"{size:.1f} {unit}"
        size /= 1000


def thumb_file(image_id):
    return THUMBS / f"{image_id}.jpg"


def _small(image, w, h):
    return image.scaled(w, h, Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation)


def fingerprint(image):
    """64 bits as 16 hex digits: they stay (nearly) the same when a picture is resized or saved again."""
    g = _small(image, 9, 8).convertToFormat(QImage.Format.Format_Grayscale8)
    bits = 0
    for y in range(8):
        row = [g.pixelColor(x, y).red() for x in range(9)]
        for x in range(8):
            bits = bits << 1 | (row[x] > row[x + 1])
    return f"{bits:016x}"


def distance(a, b):
    return (int(a, 16) ^ int(b, 16)).bit_count()


def colours(image):
    """The mean colour of the four quarters of the picture: 12 bytes."""
    s = _small(image, 2, 2)
    return bytes(v for y in range(2) for x in range(2) for v in s.pixelColor(x, y).getRgb()[:3])
