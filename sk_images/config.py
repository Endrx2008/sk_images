# Copyright (C) 2026 Enrico Miot (EndrX)
# Licensed under GNU GPL v3 or later — see the LICENSE file or <https://www.gnu.org/licenses/>
# SPDX-License-Identifier: GPL-3.0-or-later
"""Paths and settings of sk_images."""

import contextlib
import fcntl
import json
import os
from pathlib import Path

from . import APP_NAME, skai_settings


def _xdg(var, default):
    value = os.environ.get(var, "")
    return (Path(value) if os.path.isabs(value) else Path.home() / default) / APP_NAME


DATA = _xdg("XDG_DATA_HOME", ".local/share")
CACHE = _xdg("XDG_CACHE_HOME", ".cache")
CONFIG = _xdg("XDG_CONFIG_HOME", ".config")
DB_FILE = DATA / "library.db"          # descriptions and albums: data, not cache
THUMBS = CACHE / "thumbs"
SETTINGS_FILE = CONFIG / "settings.json"
LOCK_FILE = CACHE / "indexer.lock"

MAX_WORDS = 30                         # of a description
MOST_LOOKS = 4                         # descriptions of one picture
DEFAULTS = {
    # what the gallery looks at
    "where": "all",                    # "all": the whole partition of the home folder; "folders": only `folders`
    "folders": [],                     # folders to look at too (other disks), or the only ones
    "skip_folders": [],                # folders the gallery ignores (Hide this folder)
    "min_side": 160,                   # smaller pictures are icons and pieces of web pages, not photos
    # descriptions
    "write_metadata": True,            # put descriptions, tags and stars into the picture file too
    "descriptions": 0,                 # how many of every picture; 0 = as many as this computer makes easily
    "on_battery": False,               # describe also when the laptop is not plugged in
    # window
    "language": "",                    # "" = the system's, or "en", "it"
    "tile": 180,                       # side of the thumbnails
    "fill": True,                      # thumbnails fill their square (cut), or show the whole picture
    "show_names": False,
    "dates": "day",                    # headings of the photos: day, month, year, none
    "sort": "newest",                  # newest, oldest, name, size
    "start": "all",                    # what opens first: "all" or "last"
    "last_view": ["view", "all"],
    "group_by": "name",
    "event_hours": 6,                  # a pause longer than this starts another event
    "click": "double",                 # what opens a picture: single or double click
    "wheel": "zoom",                   # the wheel on an open picture: zoom or step
    "slideshow_seconds": 5,
    "slideshow_loop": True,
    "editor": "",                      # command of the program for "Edit", "" = the default program
    # files on the disk
    "destination": "",                 # where pictures are organised, "" = the Pictures folder
    "folder_pattern": "{year}/{year}-{month}",
    "name_pattern": "{original}",
    "conflict": "number",              # a different file has that name already: number or skip
    "companions": True,                # .xmp, raw and live-photo files with the same name go along
    "remove_empty": False,             # take away folders that a move left empty
    "confirm_trash": True,
}
_CHOICES = {"where": ("all", "folders"), "dates": ("day", "month", "year", "none"), "start": ("all", "last"),
            "sort": ("newest", "oldest", "name", "size"), "click": ("single", "double"),
            "wheel": ("zoom", "step"), "conflict": ("number", "skip"), "language": ("", "en", "it")}


def load():
    """The settings; what is missing or makes no sense in the file has its default value."""
    try:
        data = json.loads(SETTINGS_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        data = {}
    out = json.loads(json.dumps(DEFAULTS))
    for key, value in (data if isinstance(data, dict) else {}).items():
        if key in DEFAULTS and (type(value) is not type(DEFAULTS[key])
                                or key in _CHOICES and value not in _CHOICES[key]):
            continue
        out[key] = value
    out["descriptions"] = min(max(out["descriptions"], 0), MOST_LOOKS)
    for key in ("folders", "skip_folders"):
        out[key] = [f for f in out[key] if isinstance(f, str) and os.path.isabs(f)]
    return out


def save(settings):
    CONFIG.mkdir(parents=True, exist_ok=True)
    tmp = SETTINGS_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(settings, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    os.replace(tmp, SETTINGS_FILE)


def change(**values):
    settings = {**load(), **values}
    save(settings)
    return settings


def pictures_folder():
    from PySide6.QtCore import QStandardPaths
    return (QStandardPaths.writableLocation(QStandardPaths.StandardLocation.PicturesLocation)
            or str(Path.home() / "Pictures"))


@contextlib.contextmanager
def files_lock():
    """Held while a picture file is moved or rewritten: ExifTool puts a new file in the place of the
    old one, and would leave a second copy behind if the gallery moved it in that moment."""
    CACHE.mkdir(parents=True, exist_ok=True)
    with open(CACHE / "files.lock", "w") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        yield


def ai_enabled():
    """The switches of SKAI Manager (all apps, this app)."""
    return skai_settings.app_config(APP_NAME)["enabled"]


def vision_on():
    """The switch of the vision engine (SKAI Manager, ON / OFF tab)."""
    return skai_settings.app_config(APP_NAME)["vision"]


def vision_model():
    """The vision model chosen for this app in SKAI Manager, "" = automatic."""
    return skai_settings.app_config(APP_NAME)["vision_model"]


def memory_for(size):
    """False when the free memory surely is not enough for `size` bytes of weights: the computer
    would slow down to a crawl for a description."""
    try:
        for line in Path("/proc/meminfo").read_text().splitlines():
            if line.startswith("MemAvailable:"):
                return int(line.split()[1]) * 1024 > size + 900 * 10**6   # it needs more than its weights
    except (OSError, ValueError):
        pass
    return True


def automatic_looks(seconds):
    """How many descriptions every picture gets when the user leaves it to the gallery, from the
    seconds that one takes on this computer with its model (None: not known yet)."""
    if seconds is None:
        return 2                        # the second one of the first picture tells
    return 4 if seconds <= 8 else 3 if seconds <= 16 else 2 if seconds <= 45 else 1


def on_mains():
    """False only when the computer surely runs on its battery."""
    online = []
    for supply in Path("/sys/class/power_supply").glob("*"):
        try:
            if (supply / "type").read_text().strip() in ("Mains", "USB"):
                online.append((supply / "online").read_text().strip() == "1")
        except OSError:
            continue
    return any(online) or not online
