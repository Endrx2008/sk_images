# Copyright (C) 2026 Enrico Miot (EndrX)
# Licensed under GNU GPL v3 or later — see the LICENSE file or <https://www.gnu.org/licenses/>
# SPDX-License-Identifier: GPL-3.0-or-later
"""The Skorpion colours (dark and light) and the theme shared by the SKAI apps: the same palette and
file as skcommon.py of SKAI Manager, followed live."""

import json
import os
from pathlib import Path

from PySide6.QtCore import QFileSystemWatcher

THEME_DIR = Path.home() / ".config" / "pylauncher_settings"
THEME_FILE = THEME_DIR / "theme_config.json"
FONT = "'JetBrains Mono', 'JetBrainsMono Nerd Font', 'Fira Code', monospace"
PALETTES = {
    "dark": {"bg": "#0d0d0d", "bg2": "#141414", "hover": "#222222", "accent": "#e05c00", "accent2": "#ff7a1a",
             "on_accent": "#000000", "text": "#e8e8e8", "muted": "#9a9a9a", "dim": "#666666",
             "border": "#2a2a2a", "select": "rgba(224, 92, 0, 0.22)"},
    "light": {"bg": "#f6f4f1", "bg2": "#ffffff", "hover": "#e8e3dc", "accent": "#c75200", "accent2": "#e05c00",
              "on_accent": "#ffffff", "text": "#1a1a1a", "muted": "#5e5a55", "dim": "#8a8580",
              "border": "#d9d3cb", "select": "rgba(199, 82, 0, 0.16)"},
}


def read():
    try:
        theme = json.loads(THEME_FILE.read_text(encoding="utf-8")).get("theme")
    except (OSError, ValueError, AttributeError):
        theme = None
    return theme if theme in PALETTES else None


def save(theme):
    try:
        THEME_DIR.mkdir(parents=True, exist_ok=True)
        tmp = THEME_FILE.with_name(THEME_FILE.name + ".tmp")
        tmp.write_text(json.dumps({"theme": theme}), encoding="utf-8")
        os.replace(tmp, THEME_FILE)
    except OSError:
        pass


def watch(parent, on_change):
    """Calls on_change(theme) when any SKAI app switches the theme."""
    try:
        THEME_DIR.mkdir(parents=True, exist_ok=True)
    except OSError:
        pass
    watcher = QFileSystemWatcher(parent)

    def changed(*_):
        for p in (str(THEME_DIR), str(THEME_FILE)):   # save() replaces the file: watch the new one
            if os.path.exists(p) and p not in watcher.files() + watcher.directories():
                watcher.addPath(p)
        if read():
            on_change(read())

    watcher.fileChanged.connect(changed)
    watcher.directoryChanged.connect(changed)
    changed()
    return watcher


def stylesheet(theme, icon):
    """icon(name, colour) -> the file of a small picture."""
    c = PALETTES[theme]
    tick, up, down = icon("tick", c["on_accent"]), icon("up", c["muted"]), icon("down", c["muted"])
    return f"""
QWidget {{ background-color: {c['bg']}; color: {c['text']}; font-family: {FONT}; font-size: 12px; }}
QLabel {{ background: transparent; }}
QLabel#title {{ color: {c['accent']}; font-size: 20px; font-weight: bold; letter-spacing: 3px; }}
QLabel#section {{ color: {c['accent2']}; font-weight: bold; letter-spacing: 1px; }}
QLabel#muted {{ color: {c['muted']}; }}
QLabel#caption {{ font-size: 14px; }}
QLineEdit {{ background-color: {c['bg2']}; border: 1px solid {c['border']}; border-radius: 4px;
    padding: 8px 12px; font-size: 13px; selection-background-color: {c['accent']}; }}
QLineEdit:focus {{ border-color: {c['accent']}; }}
QPushButton {{ background-color: transparent; color: {c['muted']}; border: 1px solid {c['border']};
    border-radius: 4px; padding: 7px 14px; }}
QPushButton:hover {{ border-color: {c['accent']}; color: {c['text']}; }}
QPushButton:disabled {{ color: {c['border']}; }}
QLabel#big {{ font-size: 16px; font-weight: bold; }}
QLabel#infoname {{ font-size: 13px; font-weight: bold; }}
QLabel#warning {{ color: {c['accent2']}; }}
QPushButton#primary {{ background-color: {c['accent']}; color: {c['on_accent']}; border-color: {c['accent']}; font-weight: bold; }}
QPushButton#primary:hover {{ background-color: {c['accent2']}; color: {c['on_accent']}; }}
QPushButton#primary:disabled {{ background-color: {c['border']}; color: {c['dim']}; border-color: {c['border']}; }}
QPushButton:focus, QToolButton:focus {{ border-color: {c['accent']}; }}
QToolButton {{ background: transparent; color: {c['muted']}; border: 1px solid transparent; border-radius: 4px; padding: 6px; }}
QToolButton:hover {{ background-color: {c['hover']}; color: {c['text']}; }}
QToolButton:checked, QToolButton#on {{ color: {c['accent2']}; background-color: {c['select']}; }}
QToolButton::menu-indicator {{ image: none; width: 0; }}
QToolButton#side:hover {{ background-color: {c['bg2']}; }}
QWidget#bar {{ background-color: {c['bg2']}; border-bottom: 1px solid {c['border']}; }}
QWidget#selection {{ background-color: {c['bg2']}; border: 1px solid {c['accent']}; border-radius: 6px; }}
QAbstractItemView {{ background-color: {c['bg']}; border: none; outline: none; }}
QTreeWidget, QListWidget {{ background-color: {c['bg2']}; border: 1px solid {c['border']}; border-radius: 6px; }}
QTreeWidget::item {{ padding: 4px; }}
QListWidget::item {{ padding: 8px; border: none; background: transparent; }}
QTreeWidget::item:hover, QListWidget::item:hover {{ background-color: {c['hover']}; }}
QTreeWidget::item:selected, QListWidget::item:selected {{ background-color: {c['select']}; color: {c['text']}; }}
QTreeWidget::item:disabled {{ color: {c['dim']}; }}
QTreeWidget#places {{ background: transparent; border: none; }}
QTreeWidget#places::item {{ padding: 6px 2px; }}
QTreeWidget#places::branch, QTreeWidget#places::branch:selected {{ background: transparent; }}
QTreeWidget#places {{ show-decoration-selected: 0; selection-background-color: transparent; }}
QTreeWidget#places::item:selected {{ border-radius: 4px; }}
QHeaderView::section {{ background-color: {c['bg']}; color: {c['muted']}; border: none; padding: 6px; }}
QScrollArea#info {{ border: none; border-left: 1px solid {c['border']}; }}
QWidget#infobody {{ background-color: {c['bg2']}; }}
QWidget#infobody QWidget {{ background-color: {c['bg2']}; }}
QPlainTextEdit {{ background-color: {c['bg']}; border: 1px solid {c['border']}; border-radius: 4px; padding: 6px; }}
QPlainTextEdit:focus {{ border-color: {c['accent']}; }}
QWidget#infobody QPlainTextEdit, QWidget#infobody QLineEdit {{ background-color: {c['bg']}; }}
QComboBox, QSpinBox {{ background-color: {c['bg2']}; border: 1px solid {c['border']}; border-radius: 4px; padding: 6px 10px; }}
QComboBox:hover, QSpinBox:hover, QComboBox:focus, QSpinBox:focus {{ border-color: {c['accent']}; }}
QComboBox QAbstractItemView {{ background-color: {c['bg2']}; border: 1px solid {c['border']}; selection-background-color: {c['select']};
    selection-color: {c['text']}; }}
QComboBox::drop-down {{ border: none; width: 26px; }}
QComboBox::down-arrow {{ image: url('{down}'); width: 12px; height: 12px; }}
QSpinBox::up-button, QSpinBox::down-button {{ border: none; background: transparent; width: 24px; }}
QSpinBox::up-arrow {{ image: url('{up}'); width: 11px; height: 11px; }}
QSpinBox::down-arrow {{ image: url('{down}'); width: 11px; height: 11px; }}
QCheckBox {{ spacing: 8px; }}
QCheckBox::indicator, QTreeView::indicator {{ width: 14px; height: 14px; border: 1px solid {c['dim']}; border-radius: 3px; background: {c['bg']}; }}
QCheckBox::indicator:checked, QTreeView::indicator:checked {{ background: {c['accent']}; border-color: {c['accent']}; image: url('{tick}'); }}
QCheckBox:focus {{ color: {c['accent2']}; }}
QSlider::groove:horizontal {{ height: 4px; background: {c['border']}; border-radius: 2px; }}
QSlider::handle:horizontal {{ width: 14px; margin: -5px 0; border-radius: 7px; background: {c['accent']}; }}
QProgressBar {{ border: 1px solid {c['border']}; border-radius: 4px; text-align: center; }}
QProgressBar::chunk {{ background-color: {c['accent']}; }}
QSplitter::handle {{ background: transparent; }}
QMenu {{ background-color: {c['bg2']}; border: 1px solid {c['border']}; padding: 4px; }}
QMenu::item {{ padding: 6px 18px; background: transparent; }}
QMenu::item:selected {{ background-color: {c['select']}; }}
QMenu::item:disabled {{ color: {c['dim']}; }}
QMenu::separator {{ height: 1px; background: {c['border']}; margin: 4px 8px; }}
QScrollBar:vertical {{ background: {c['bg']}; width: 10px; margin: 0; }}
QScrollBar::handle:vertical {{ background: {c['border']}; border-radius: 4px; min-height: 30px; }}
QScrollBar::handle:vertical:hover {{ background: {c['accent']}; }}
QScrollBar::add-line, QScrollBar::sub-line {{ height: 0; }}
QToolTip {{ background-color: {c['bg2']}; color: {c['text']}; border: 1px solid {c['accent']}; padding: 6px; }}
"""
