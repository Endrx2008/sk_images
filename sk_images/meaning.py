# Copyright (C) 2026 Enrico Miot (EndrX)
# Licensed under GNU GPL v3 or later — see the LICENSE file or <https://www.gnu.org/licenses/>
# SPDX-License-Identifier: GPL-3.0-or-later
"""Search by meaning: "car" finds a picture described as "vintage automobile". Only when Ollama has an
embedding model (SKAI Manager, MODELS tab); without one the search goes by words.

The indexer turns every description into a vector, the gallery turns the search into one and compares.
Vectors are kept as one byte per number: small, and quick to compare without numpy."""

import json
import math
import re

from . import APP_NAME, skai_settings, translate

BATCH = 16
MOST = 200              # pictures found by meaning
NEAR = 0.08             # how much less alike than the best one a picture may be
# these know English only: a search in another language needs the dictionary, or they answer at random (tried)
_ENGLISH = re.compile(r"minilm|mxbai|nomic-embed-text(?!-v2)|snowflake-arctic-embed(?!2)|granite-embedding:30m", re.I)
# (name, what goes before a search, before a description, least likeness); tried with real descriptions
_KINDS = [("embeddinggemma", "task: search result | query: ", "title: none | text: ", 0.22),
          ("all-minilm", "", "", 0.32),
          ("nomic-embed", "search_query: ", "search_document: ", None),
          ("mxbai", "Represent this sentence for searching relevant passages: ", "", None)]


class Unavailable(Exception):
    """Ollama does not answer, or not as expected."""


def _ask(path, body=None, timeout=4):
    import urllib.error
    import urllib.request
    host = skai_settings.app_config(APP_NAME)["host"].rstrip("/")
    request = urllib.request.Request((host if "://" in host else "http://" + host) + path,
                                     json.dumps(body).encode() if body else None, {"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as answer:
            return json.load(answer)
    except (OSError, ValueError, urllib.error.URLError) as e:
        raise Unavailable(str(e)) from e


def model():
    """The embedding model to use, "" for none: the choice of SKAI Manager, else the biggest one that
    understands the searches."""
    settings = skai_settings.app_config(APP_NAME)
    if not settings["enabled"] or settings["embed_model"] == skai_settings.EMBED_OFF:
        return ""
    try:
        models = [m for m in _ask("/api/tags").get("models") or [] if isinstance(m, dict)]
    except (Unavailable, AttributeError):
        return ""
    if not settings["embed_model"] and not translate.ready():
        models = [m for m in models if not _ENGLISH.search(str(m.get("name")))]
    return skai_settings.pick_embed_model(APP_NAME, models) or ""


def _kind(name):
    return next((k for k in _KINDS if k[0] in name), ("", "", "", None))


def vectors(name, texts, searching=False):
    """[(bytes, scale)] of the texts."""
    before = _kind(name)[1 if searching else 2]
    answer = _ask("/api/embed", {"model": name, "input": [before + x for x in texts], "keep_alive": "3m"}, 120)
    found = answer.get("embeddings") if isinstance(answer, dict) else None
    if not isinstance(found, list) or len(found) != len(texts):
        raise Unavailable("not the vectors that were asked for")
    return [pack(v) for v in found]


def pack(vector):
    """The numbers as bytes, 0 at 128, and what a step is worth in a vector of length 1."""
    length = math.sqrt(math.sumprod(vector, vector)) or 1
    step = max(map(abs, vector), default=0) / 127 or 1
    return bytes(round(x / step) + 128 for x in vector), step / length


def alike(a, b):
    """The cosine of two packed vectors: 1 for the same meaning."""
    (x, s), (y, z) = a, b
    if len(x) != len(y):
        return 0.0
    return (math.sumprod(x, y) - 128 * (sum(x) + sum(y)) + 16384 * len(x)) * s * z


def nearest(name, query, known, stopped=lambda: False):
    """Ids of the pictures whose descriptions mean what `query` (a packed vector) does, the best first.
    known: [(picture, bytes, scale)]; a picture is as near as the nearest of its descriptions."""
    best = {}
    for n, (image, data, scale) in enumerate(known):
        if n % 1000 == 0 and stopped():
            return []
        score = alike(query, (data, scale))
        if score > best.get(image, -1):
            best[image] = score
    if not best:
        return []
    least = _kind(name)[3]
    if least is None:           # a model that was not tried: what stands out from all the others
        mean = sum(best.values()) / len(best)
        least = mean + 2.5 * math.sqrt(sum((x - mean) ** 2 for x in best.values()) / len(best))
    least = max(least, max(best.values()) - NEAR)
    return sorted((i for i, x in best.items() if x >= least and x > 0), key=lambda i: -best[i])[:MOST]

