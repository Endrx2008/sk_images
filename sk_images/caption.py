# Copyright (C) 2026 Enrico Miot (EndrX)
# Licensed under GNU GPL v3 or later — see the LICENSE file or <https://www.gnu.org/licenses/>
# SPDX-License-Identifier: GPL-3.0-or-later
"""A description of at most 30 words from what the model answered: build() for the lists of Mirage (a
JSON of scene, objects, text), QUESTIONS and parse() for the models that write sentences.

Always in English, the language that every model knows best: translate.py turns the searches into it."""

import re

from .config import MAX_WORDS

MIN_SCORE = 0.35        # weaker detections are often wrong
_SCENE_AFTER = ("background", "surface", "weather", "time_of_day")


def _clean(value):
    return " ".join(str(value).split()).strip(" .,;:") if isinstance(value, (str, int, float)) else ""


def objects(result):
    """[(name, colour, how many)] of the seen objects, the most evident first."""
    seen = {}
    for o in result.get("objects") or []:
        name = _clean(o.get("name")).lower()
        score = float(o.get("score") or 0)
        if not name or score < MIN_SCORE:
            continue
        x0, y0, x1, y1 = (o.get("bbox") or [0, 0, 0, 0])[:4]
        area = max(0, x1 - x0) * max(0, y1 - y0) / 1e6      # boxes go from 0 to 1000
        colour = _clean((o.get("description") or {}).get("color")).lower()
        entry = seen.setdefault(name, {"weight": 0, "count": 0, "colour": colour})
        entry["weight"] = max(entry["weight"], score * (0.3 + area))
        entry["count"] += 1
        if colour != entry["colour"]:
            entry["colour"] = ""                             # two cars of different colours
    ranked = sorted(seen.items(), key=lambda kv: -kv[1]["weight"])
    return [(name, e["colour"], e["count"]) for name, e in ranked]


def build(result):
    """(description, tags, text read in the picture). The text is kept apart: it may be private (a
    screenshot, a document), so it is only searched on this computer, never written in the file."""
    scene = result.get("scene") or {}
    place = _clean(scene.get("setting") or scene.get("location"))
    objs = objects(result)
    things = []
    for name, colour, count in objs:
        thing = f"{name} {colour}" if colour and colour not in name else name
        things.append(f"{thing} ×{count}" if count > 1 else thing)
    rest = []
    for key in _SCENE_AFTER:
        value = _clean(scene.get(key))
        if value and value.lower() not in ", ".join([place] + things + rest).lower():   # not said already
            rest.append(value)

    words, parts = 0, []
    for group, item in [("place", place)] + [("thing", t) for t in things] + [("rest", r) for r in rest]:
        n = len(item.split())
        if not n or words + n > MAX_WORDS:
            continue
        words += n
        parts.append((group, item))
    place_part = [t for g, t in parts if g == "place"]
    main = ", ".join(t for g, t in parts if g == "thing")
    tail = ", ".join(t for g, t in parts if g == "rest")
    text = ": ".join(place_part + ([main] if main else []))
    text = "; ".join(t for t in (text, tail) if t)
    tags = [name for name, _c, _n in objs] + ([place.lower()] if place else [])
    read = " ".join(_clean(t.get("string")) for t in result.get("text") or [] if float(t.get("score") or 0) >= 0.5)
    return text[:1].upper() + text[1:], list(dict.fromkeys(tags)), read


# ── models that write (Qwen, Gemma) ──
QUESTION = ("Describe this picture for a photo archive, in English. Answer with exactly three lines, without titles or "
            "comments:\n"
            "1. one sentence of at most 25 words: the main subject, what it does, where. Do not copy writing here.\n"
            "2. up to 8 different nouns of things that are really visible, in common everyday words, the most important "
            "first, separated by commas\n"
            "3. the writing that can be read in the picture, or a dash")
_ONE_LINE = ("Look at this picture for a photo archive. Answer in English with one line, without titles or comments, and do "
             "not copy writing that is in the picture: ")
# The descriptions of a picture, the most useful first: each looks for what the ones before leave out
QUESTIONS = [
    QUESTION,
    _ONE_LINE + "up to 12 other words somebody could type to search for it: synonyms of the things in it and what kind of "
                "thing they are (a dog is a pet and an animal), separated by commas.",
    _ONE_LINE + "one sentence of at most 25 words about what one does not notice at once: the background, small things, "
                "clothes, colours.",
    _ONE_LINE + "one sentence of at most 25 words: the kind of place, the occasion or activity, the season, the time of the "
                "day, the mood. Only what can be seen.",
]


def parse_more(answer):
    """The one line of the questions after the first."""
    lines = [_LABEL.sub("", line).strip(" *") for line in answer.splitlines() if line.strip()]
    text = shorten(" ".join(" ".join(lines).split()))
    return text[:1].upper() + text[1:], [], ""


_LABEL = re.compile(r"^[\s*#>-]*(?:\d+[.)]\s*)?(?:\**(?:descri|tag|noun|text|writing)\w*\**\s*:\**\s*)?", re.IGNORECASE)


def shorten(text):
    """At most MAX_WORDS words, cut at the end of a phrase when there is one."""
    words = text.split()
    if len(words) <= MAX_WORDS:
        return text
    cut = " ".join(words[:MAX_WORDS])
    phrase = max(cut.rfind(c) for c in ".;,")
    return (cut[:phrase] if phrase > len(cut) // 2 else cut).rstrip(" .;,") + "."


def parse(answer):
    """(description, tags, text read in the picture), like build()."""
    lines = [_LABEL.sub("", line).strip(" *") for line in answer.splitlines() if line.strip()]
    lines = [line for line in lines if line]
    if not lines:
        return "", [], ""
    text = shorten(" ".join(lines[0].split()))
    tags = [_clean(t).lower() for t in lines[1].split(",")] if len(lines) > 1 else []
    tags = [t for t in dict.fromkeys(tags) if t and len(t.split()) <= 3][:8]
    read = " ".join(" ".join(lines[2:]).split())
    return text[:1].upper() + text[1:], tags, "" if read in ("-", "–", "—") else read
