# Copyright (C) 2026 Enrico Miot (EndrX)
# Licensed under GNU GPL v3 or later — see the LICENSE file or <https://www.gnu.org/licenses/>
# SPDX-License-Identifier: GPL-3.0-or-later
"""Groups that the gallery makes by itself: by date, event, name, content, camera, type… They exist only
in the gallery, no file moves. organizer.py uses the same rules when the user wants them as folders."""

import json
import os
import re
import time

from .i18n import t
from .library import name_group
from .similar import COPY

_SCREENSHOT = re.compile(r"screen[ _-]?shot|schermata|screencast|^screen[ _-]|captur[ea]|bildschirmfoto", re.I)
_COPY = re.compile(r"\b(copy|copia|kopie)\b|\(\d+\)\.\w+$", re.I)
_CHAT = re.compile(r"whatsapp|telegram|signal-|-WA\d{4}|^photo_\d{4}-\d\d-\d\d|^IMG-\d{8}-WA", re.I)
_NAME_DATE = re.compile(r"(?<!\d)((?:19|20)\d\d)([-_.]?)(0[1-9]|1[0-2])\2(0[1-9]|[12]\d|3[01])"
                        r"(?:[ _\-T]*(?:at |alle |WA)?([01]\d|2[0-3])[-_.:h]?([0-5]\d)[-_.:m]?([0-5]\d))?(?!\d{3})")


def date_in_name(name, near=0.0):
    """The date many programs put in the file name (IMG_20260704_101112, Screenshot 2026-07-04 10-11-12,
    IMG-20260704-WA0001), None without one. `near`: a time to prefer when it is on that same day."""
    m = _NAME_DATE.search(name)
    if not m:
        return None
    y, _sep, mo, d, h, mi, s = m.groups()
    day = f"{y}{mo}{d}"
    if h is None and near and time.strftime("%Y%m%d", time.localtime(near)) == day:
        return near
    try:
        found = time.mktime(time.strptime(day + (h or "12") + (mi or "00") + (s or "00"), "%Y%m%d%H%M%S"))
    except (ValueError, OverflowError):     # 31 February: a number, not a date
        return None
    return found if found < time.time() + 86400 else None


def words_of(row):
    """What is in a picture: the user's tags first, then what the model saw."""
    out = []
    for w in json.loads(row["labels"]) + json.loads(row["tags"]):
        if w and w not in out:
            out.append(w)
    return out


def kind(row):
    """screenshot, chat, camera, animation or other"""
    name = row["name"]
    if _SCREENSHOT.search(name) or _SCREENSHOT.search(os.path.basename(row["dir"])):
        return "screenshot"
    if _CHAT.search(name) or _CHAT.search(os.path.basename(row["dir"])):
        return "chat"
    if row["camera"]:
        return "camera"
    if name.lower().endswith(".gif"):
        return "animation"
    return "other"


def kind_title(k):
    return {"screenshot": t("Screenshots"), "chat": t("From chats"), "camera": t("Camera"),
            "animation": t("Animations"), "other": t("Other pictures")}[k]


def file_format(row):
    ext = os.path.splitext(row["name"])[1].lower().lstrip(".")
    return {"jpg": "JPEG", "jpeg": "JPEG", "jfif": "JPEG", "tif": "TIFF", "heif": "HEIC"}.get(ext, ext.upper())


def day(when):
    return time.strftime("%Y-%m-%d", time.localtime(when))


def events(rows, hours=6):
    """[(first day, last day, [rows])]: pictures taken one after the other, newest event first."""
    out = []
    for r in sorted(rows, key=lambda r: r["taken"], reverse=True):
        if out and out[-1][-1]["taken"] - r["taken"] <= hours * 3600:
            out[-1].append(r)
        else:
            out.append([r])
    return [(day(rs[-1]["taken"]), day(rs[0]["taken"]), rs) for rs in out]


def event_title(first, last):
    return first if first == last else f"{first} - {last}"


def by_content(rows, once=False):
    """[(thing, [rows])]. A picture is in the group of everything it shows; with `once` only in the
    one of its most common thing (a file can be in one folder only)."""
    count = {}
    for r in rows:
        for w in words_of(r):
            count[w] = count.get(w, 0) + 1
    out, rest = {}, []
    for r in rows:
        words = [w for w in words_of(r) if count[w] > 1]
        if once and words:
            own = [w for w in json.loads(r["labels"]) if w in words]
            words = [max(own or words, key=lambda w: count[w])]
        for w in words:
            out.setdefault(w, []).append(r)
        if not words:
            rest.append(r)
    groups = sorted(out.items(), key=lambda g: (-len(g[1]), g[0].casefold()))
    if rest and once:
        groups.append((t("Other"), rest))
    return groups


def _simple(rows, title_of):
    out = {}
    for r in rows:
        out.setdefault(title_of(r), []).append(r)
    return list(out.items())


RULES = ("name", "content", "similar", "event", "month", "year", "folder", "camera", "type", "format")


def rule_title(rule):
    return {"name": t("Name"), "content": t("Content"), "similar": t("Likeness"), "event": t("Event"),
            "month": t("Month"), "year": t("Year"), "folder": t("Folder"), "camera": t("Camera"),
            "type": t("Type"), "format": t("File format")}[rule]


def group(rows, rule, hours=6, cancelled=lambda: False):
    """[(title, [rows])] of any rule. "similar" compares everything: not in the window's thread."""
    rows = list(rows)
    if rule == "similar":
        from .similar import Similarity
        return Similarity(rows).groups(cancelled)
    if rule == "name":
        return by_name(rows)
    if rule == "content":
        return by_content(rows)
    if rule == "event":
        return [(event_title(a, b), rs) for a, b, rs in events(rows, hours)]
    if rule in ("month", "year"):
        rows.sort(key=lambda r: r["taken"], reverse=True)
        form = "%Y-%m" if rule == "month" else "%Y"
        return _simple(rows, lambda r: time.strftime(form, time.localtime(r["taken"])))
    if rule == "folder":
        return sorted(_simple(rows, lambda r: r["dir"]), key=lambda g: g[0].casefold())
    if rule == "camera":
        groups = _simple(rows, lambda r: r["camera"] or t("Unknown camera"))
    elif rule == "type":
        groups = _simple(rows, lambda r: kind_title(kind(r)))
    elif rule == "format":
        groups = _simple(rows, file_format)
    else:
        raise ValueError(rule)
    return sorted(groups, key=lambda g: -len(g[1]))


def by_name(rows):
    """[(common name, [rows])] sorted by name; a name used by one picture only goes in a group with
    its first letter, or there would be a group per picture."""
    groups = {}
    for r in sorted(rows, key=lambda r: (r["name"].casefold(), r["path"])):
        groups.setdefault(name_group(r["name"]).casefold(), []).append(r)
    out = {}
    for rs in groups.values():
        title = name_group(rs[0]["name"])
        if len(rs) == 1:
            title = title[0].upper() + "…"
        out.setdefault(title, []).extend(rs)
    return sorted(out.items(), key=lambda kv: kv[0].casefold())


# ── filters ──
FILTERS = {"favourite": False, "rating": 0, "kind": "", "shape": "", "year": "", "format": "", "untold": False}


def matches(row, f):
    """Whether a picture passes the filters (a dict like FILTERS; missing keys do not filter)."""
    w, h = row["width"], row["height"]
    shape = "wide" if w > h else "tall" if h > w else "square"
    return not (f.get("favourite") and not row["favourite"]
                or row["rating"] < f.get("rating", 0)
                or f.get("kind") and kind(row) != f["kind"]
                or f.get("shape") and shape != f["shape"]
                or f.get("year") and time.strftime("%Y", time.localtime(row["taken"])) != f["year"]
                or f.get("format") and file_format(row) != f["format"]
                or f.get("untold") and (row["caption"] or row["user_text"]))


def active(f):
    return {k: v for k, v in f.items() if v and k in FILTERS}


SORTS = {"newest": (lambda r: (r["taken"], r["id"]), True), "oldest": (lambda r: (r["taken"], r["id"]), False),
         "name": (lambda r: (r["name"].casefold(), r["path"]), False), "size": (lambda r: r["size"], True)}


def sort(rows, how):
    key, reverse = SORTS[how]
    return sorted(rows, key=key, reverse=reverse)


# ── copies ──
def best_of(rows):
    """The one to keep among copies: a favourite, then most pixels, biggest file, oldest, one whose name
    does not say that it is a copy, shortest path."""
    return max(rows, key=lambda r: (r["favourite"], r["rating"], r["width"] * r["height"], r["size"],
                                    -r["taken"], not _COPY.search(r["name"]), -len(r["path"])))


def copies(rows, cancelled=lambda: False):
    """[(name, [rows])]: copies of the same picture and nearly equal shots, the one to keep first.
    Each picture is compared with the first one of every group whose fingerprint shares a byte with its
    own: fingerprints that differ in up to COPY (6) bits share at least two of their 8."""
    leaders, members, by_byte = [], [], {}
    for r in rows:
        if not r["print"]:
            continue
        if cancelled():
            return []
        bits = int(r["print"], 16)
        slots = [(k, bits >> 8 * k & 255) for k in range(8)]
        best, where = COPY + 1, None
        for slot in slots:
            for g in by_byte.get(slot, ()):
                far = (leaders[g] ^ bits).bit_count()
                if far < best:
                    best, where = far, g
        if where is not None:
            members[where].append(r)
            continue
        for slot in slots:
            by_byte.setdefault(slot, []).append(len(leaders))
        leaders.append(bits)
        members.append([r])
    out = []
    for rs in members:
        if len(rs) > 1:
            best = best_of(rs)
            out.append((best["name"], [best] + [r for r in rs if r is not best]))
    return sorted(out, key=lambda g: -len(g[1]))
