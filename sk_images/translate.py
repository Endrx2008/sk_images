# Copyright (C) 2026 Enrico Miot (EndrX)
# Licensed under GNU GPL v3 or later — see the LICENSE file or <https://www.gnu.org/licenses/>
# SPDX-License-Identifier: GPL-3.0-or-later
"""The words of a search in English, the language of the descriptions: every vision model knows it best.

With the dictionary of the user's language (words.py): at once, without a model and without the network."""

import functools
import gzip
import os
import re

from . import config, words as dictionaries

MOST = 3                # translations of a word that are looked for; the rarer ones find something else
# words that say nothing about a picture: with other words they are left out of the search
_SMALL = {
    "it": "d l un dell all dall nell sull il lo la i gli le un uno una di a da in con su per tra fra e ed o del dello della dei degli delle al allo alla ai "
          "agli alle dal dallo dalla dai dagli dalle nel nello nella nei negli nelle sul sullo sulla sui sugli sulle che mio "
          "mia miei mie",
    "de": "der die das den dem des ein eine einen einem einer eines und oder in im am an auf mit von vom zu zum zur bei für mein "
          "meine",
    "fr": "le la les l un une des de du d et ou à au aux en dans sur avec pour par mon ma mes",
    "es": "el la los las un una unos unas de del a al en con y e o por para sobre mi mis",
    "nl": "de het een en of in op met van voor bij aan te mijn",
    "pl": "i w we z ze na do od po pod nad za przy oraz lub mój moja",
}


def language():
    """The language of the user: the one chosen in the settings, else the system's."""
    chosen = config.load()["language"]
    if chosen:
        return chosen
    for var in ("LC_ALL", "LC_MESSAGES", "LANG"):
        code = os.environ.get(var, "")
        if code:
            return code[:2]
    return "en"


@functools.lru_cache(maxsize=1)
def _read(path, _changed):
    with gzip.open(path, "rt", encoding="utf-8") as f:
        return dict(line.rstrip("\n").split("\t", 1) for line in f)


def _dictionary(code):
    path = dictionaries.file(code)
    try:
        return _read(path, path.stat().st_mtime_ns)
    except (OSError, ValueError, EOFError):
        return {}                       # not there yet: the search goes on with the words as they are


def ready():
    """True when the searches can be in English."""
    code = language()
    return code == "en" or dictionaries.file(code).is_file()


def _singular(word, language):
    """What the word of the dictionary may be: "gatti" -> "gatto"; "boschi" -> "bosco"."""
    out = [word]
    if language == "it" and len(word) > 3:
        if word.endswith(("chi", "ghi", "che", "ghe")):
            out += [word[:-2] + v for v in "oa"]
        if word[-1] in "ie":
            out += [word[:-1] + v for v in "oea"]
            out += [word + "o"] if word[-1] == "i" else []
    elif language in ("es", "fr", "nl", "de") and len(word) > 3:
        for end in {"es": ("s", "es"), "fr": ("s", "x"), "nl": ("en", "s"), "de": ("en", "n", "e", "er", "s")}[language]:
            if word.endswith(end):
                out.append(word[:-len(end)])
        if language == "es" and word.endswith("ces"):
            out.append(word[:-3] + "z")
        if language == "fr" and word.endswith("aux"):
            out += [word[:-3] + "al", word[:-1]]
        if language == "nl" and word.endswith("en") and len(word) > 5 and word[-3] == word[-4]:
            out.append(word[:-3])
        if language == "de":
            plain = word.translate(str.maketrans("äöü", "aou"))
            out += [plain] + [plain[:-len(e)] for e in ("er", "e") if plain.endswith(e)]
    return list(dict.fromkeys(w for w in out if len(w) > 1))


def _find(word, known, code):
    """The translations of a word, or of a few words that belong together."""
    found = [d.split("|")[:MOST] for d in map(known.get, _singular(word, code)) if d]
    # the first of every form, then the second of every form...
    return list(dict.fromkeys(f[n] for n in range(MOST) for f in found if n < len(f)))[:MOST + 1]


def words(text):
    """[(as it was written, [in English])] of a search. A word that is not in the dictionary stays without."""
    parts = re.findall(r"[^\W_]+", text.lower())
    code = language()
    known = _dictionary(code) if code != "en" else {}
    if not known:
        return [(w, []) for w in parts]
    small = set(_SMALL.get(code, "").split())
    if all(w in small for w in parts):
        small = set()
    out, i = [], 0
    while i < len(parts):
        for n in (3, 2, 1):             # "luna di miele" before "luna"
            some = " ".join(parts[i:i + n])
            if i + n > len(parts) or n == 1 and some in small:
                continue
            found = _find(some, known, code)
            if found or n == 1:
                out.append((some, found))
                break
        i += n
    return out


def sentence(text):
    """The search in English as one text, for the search by meaning: two translations of every
    word find the right picture more often than one (tried)."""
    return " ".join(", ".join(found[:2]) or word for word, found in words(text))
