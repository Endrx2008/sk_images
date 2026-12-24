# Copyright (C) 2026 Enrico Miot (EndrX)
# Licensed under GNU GPL v3 or later — see the LICENSE file or <https://www.gnu.org/licenses/>
# SPDX-License-Identifier: GPL-3.0-or-later
"""Paths and settings of sk_images."""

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
DEFAULTS = {
    "skip_folders": [],                # folders the gallery ignores (Hide this folder)
    "write_metadata": True,            # put the description into the picture file too
    "on_battery": False,               # describe also when the laptop is not plugged in
}


def load():
    try:
        data = json.loads(SETTINGS_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        data = {}
    return {**DEFAULTS, **(data if isinstance(data, dict) else {})}


def save(settings):
    CONFIG.mkdir(parents=True, exist_ok=True)
    tmp = SETTINGS_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(settings, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    os.replace(tmp, SETTINGS_FILE)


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


def language():
    """The language of the descriptions: the system's, when the model knows it, else English."""
    for var in ("LC_ALL", "LC_MESSAGES", "LANG"):
        code = os.environ.get(var, "")
        if code:
            return code[:2] if code[:2] in ("en", "de", "fr", "es", "it", "nl", "pl") else "en"
    return "en"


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
