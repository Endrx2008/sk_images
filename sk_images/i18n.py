# Copyright (C) 2026 Enrico Miot (EndrX)
# Licensed under GNU GPL v3 or later — see the LICENSE file or <https://www.gnu.org/licenses/>
# SPDX-License-Identifier: GPL-3.0-or-later
"""The language of the window. The English text is the key; i18n_it.py has the Italian one."""

import os
import time

from PySide6.QtCore import QDate, QLocale

from .i18n_it import IT

LANGUAGES = (("en", "English"), ("it", "Italiano"))
_language = "en"


def system():
    for var in ("LC_ALL", "LC_MESSAGES", "LANG"):
        if os.environ.get(var):
            return "it" if os.environ[var].startswith("it") else "en"
    return "en"


def use(language=""):
    """"" = the language of the system."""
    global _language
    _language = language or system()


def t(text, /, **values):
    if _language == "it":
        text = IT.get(text, text)
    return text.format(**values) if values else text


def date(when, form):
    """form as in QLocale: "d MMMM yyyy" """
    s = time.localtime(when)
    return QLocale(_language).toString(QDate(s.tm_year, s.tm_mon, s.tm_mday), form)
