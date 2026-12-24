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


def stylesheet(theme):
    c = PALETTES[theme]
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
QListView {{ background-color: {c['bg']}; border: none; outline: none; }}
QListView::item {{ border-radius: 4px; padding: 4px; color: {c['muted']}; }}
QListView::item:hover {{ background-color: {c['hover']}; }}
QListView::item:selected {{ background-color: {c['select']}; color: {c['text']}; }}
QListWidget#side {{ background-color: {c['bg2']}; border: 1px solid {c['border']}; border-radius: 6px; padding: 6px; }}
QListWidget#side::item {{ padding: 8px; color: {c['text']}; }}
QMenu {{ background-color: {c['bg2']}; border: 1px solid {c['border']}; padding: 4px; }}
QMenu::item {{ padding: 6px 18px; background: transparent; }}
QMenu::item:selected {{ background-color: {c['select']}; }}
QMenu::item:disabled {{ color: {c['dim']}; }}
QScrollBar:vertical {{ background: {c['bg']}; width: 10px; margin: 0; }}
QScrollBar::handle:vertical {{ background: {c['border']}; border-radius: 4px; min-height: 30px; }}
QScrollBar::handle:vertical:hover {{ background: {c['accent']}; }}
QScrollBar::add-line, QScrollBar::sub-line {{ height: 0; }}
QToolTip {{ background-color: {c['bg2']}; color: {c['text']}; border: 1px solid {c['accent']}; padding: 6px; }}
"""
