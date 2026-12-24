# Copyright (C) 2026 Enrico Miot (EndrX)
# Licensed under GNU GPL v3 or later — see the LICENSE file or <https://www.gnu.org/licenses/>
# SPDX-License-Identifier: GPL-3.0-or-later
"""The dictionary that turns the searches into English, only the one of the user's language.

None is part of the program: the indexer gets it when it finds a vision model, once, from FreeDict
(https://freedict.org, free dictionaries under their own licenses), at a fixed version and checked with
its SHA-256. What is kept is one line per word, "gatto<TAB>cat|tomcat", without insults."""

import gzip
import hashlib
import os
import re
import tarfile
import tempfile
import urllib.request
import xml.etree.ElementTree as ET

from . import config

FOLDER = config.DATA / "words"
MOST = 6                # translations of a word that are kept
_HOST = "https://download.freedict.org/dictionaries/"


def _source(pair, version, size, sha256):
    return pair, f"{_HOST}{pair}/{version}/freedict-{pair}-{version}.src.tar.xz", size, sha256


# language -> its dictionaries; both directions together know which translation is the usual one
SOURCES = {
    "it": [_source("ita-eng", "2026.12.07", 767888, "a13d3d8468f8daee1a371d0022eb8e4054e595a8405fe28b7030ddf153fda284"),
           _source("eng-ita", "2026.12.07", 2184800, "6d62be83dc689cd25a06ccfad5db0fc639f5486ddd1e9edc83cec2a54e8a6ff5")],
    "de": [_source("deu-eng", "1.9-fd1", 18183480, "8ea17f210e15f2f999792d9560c686a3d7df43c5b1506db2e0a1a6eac01ac6cf")],
    "fr": [_source("fra-eng", "0.4.1", 214980, "8c0a93910929c550acd5a6e0d8068561132f2fd0128a913aa72953f86d94810f"),
           _source("eng-fra", "0.1.6", 212948, "22dd26b7ff92007042ced20c2379bd3b182019758c3d58318c24e99206765d0b")],
    "es": [_source("spa-eng", "0.3.1", 121624, "7ad87dba7c9f8d2ff48ad822e8483792370ee98315982aa6a0932ea4fb511595"),
           _source("eng-spa", "2026.12.07", 2798444, "0e532cbb0054fe0eb71fd92d56e80e06476934ee2b3f6a4929a9a6ec95eb4859")],
    "nl": [_source("nld-eng", "0.2", 440968, "050bf68d2deb3ef66f388389b19d82edfb7b552b31ba24bad5292eddfd22d4e5"),
           _source("eng-nld", "0.2", 246536, "72d8c1b0199e6cea3fcfd80281f9c0faf97f50517a42dda20e9295ac35bc214a")],
    "pl": [_source("pol-eng", "2026.12.07", 2140752, "f0ff1777428e51e59943f5ae9f245f5fce0ef266ae6c5e0de6c7c5b73f6e952e")],
}
# Insults that dictionaries have among the translations of ordinary words, as the beginning of their
# SHA-256: nobody has to read them here
_INSULTS = set("""
    0058beda64 90f3f77b50 ef74385116 8410599268 6939937b0a a6fe369adc 3160c321bc
    08a841e996 0be9b885f4 0f28c4960d 118418653f 120f6e5b4e 1290d04b90 13a465fc66 158869a973 16ea09fc78
    22fc75e65a 27a62b6817 27eb0c4ad7 2d84fef55b 2f5f6ce5ae 31506a8448 333f761809 33740da8a8 3b1e0d7c5d
    3cc0a581d3 43508b5c03 46505206c3 469c0fdb60 4b18aefe82 4c58f5d5fe 566f532d48 56d9e1f657 6122fdf4ae
    619bc82e0d 63bd9333b1 6ac3c336e4 6b571f65fa 6d1833779e 70aafb4266 77ccd22350 796e43a5a8 7991d51fe6
    7c686cf2ae 85fc17f706 886d51e97a 89133bc00e 8f5083e3e5 94a877e2ce 94c6d2e10a 98b52c4b6b 9915ba2d82
    9ae315a94e 9d57436661 a40ccba874 a7bf072c97 acc96930e3 ad505b0be8 ad64e56f21 ad6cacf3af b04a8a4006
    bb61ef4081 bb87adf8aa bdb1cc258d be00f1af52 c1b4ed0539 c2c3b68b48 c3de533e9b cc02032349 d067075bc9
    d75a838dc7 da88439262 dd92623b0a e7b98c6aa5 e9e8b6c5af ee5a869b5a eef3bd0916 f59e28f8bb f64c6fad9c
    f9d0d9b18a
""".split())


def file(language):
    return FOLDER / f"{language}.gz"


def missing(language):
    """True when there is a dictionary for this language and it is not here yet."""
    return language in SOURCES and not file(language).is_file()


def insult(text):
    return any(hashlib.sha256(w.encode()).hexdigest()[:10] in _INSULTS
               for word in re.findall(r"[^\W\d_]+", text.lower()) for w in (word, word.removesuffix("s"), word.removesuffix("es")))


def _clean(text):
    text = re.sub(r"\([^)]*\)|\[[^]]*\]|\{[^}]*\}", " ", (text or "").lower())
    text = re.sub(r"^(to|a|an|the) ", "", " ".join(text.split()))
    return text if re.fullmatch(r"[^\W\d_]+(?:[ '\-][^\W\d_]+){0,2}", text) else ""


def entries(stream):
    """(word, [translations]) of a dictionary (TEI), read bit by bit: the German one is 450 MB."""
    body = None
    for event, e in ET.iterparse(stream, ("start", "end")):
        tag = e.tag.rsplit("}", 1)[-1]
        if event == "start":
            body = e if tag == "body" else body
        elif tag == "entry":
            word = next((_clean(x.text) for x in e.iter() if x.tag.endswith("}orth")), "")
            found = [_clean(q.text) for c in e.iter() if c.tag.endswith("}cit") and c.get("type") == "trans"
                     for q in c if q.tag.endswith("}quote")]
            if word:
                yield word, [x for x in dict.fromkeys(found) if x]
            if body is not None:
                body.clear()


def join(there, back):
    """[(word, [translations])], the usual translation first. there: entries from the language to
    English, back: from English. A translation is worth more the sooner each side names the other:
    "dog" is the first thing "cane" is, and "cane" the first thing "dog" is; "hammer" is not."""
    worth = {}

    def count(word, english, place):
        if word != english and len(word) > 1 and len(english) > 1:
            known = worth.setdefault(word, {}).setdefault(english, {})
            known[side] = max(known.get(side, 0), 1 / (place + 1))
    side = "there"
    for word, found in there:
        for n, x in enumerate(found):
            count(word, x, n)
    side = "back"
    for english, found in back:
        for n, x in enumerate(found):
            count(x, english, n)
    out = []
    for word in sorted(worth):
        found = sorted(worth[word], key=lambda x: (-sum(worth[word][x].values()), len(x), x))
        # a word that is an insult in one language and a colour in another stays the colour
        found = [x for x in found if not insult(x) and (x == "black" or not insult(word))][:MOST]
        if found:
            out.append((word, found))
    return out


def _download(source, folder):
    pair, url, size, sha256 = source
    path, digest, done = os.path.join(folder, pair), hashlib.sha256(), 0
    with urllib.request.urlopen(url, timeout=60) as answer, open(path, "wb") as f:
        while chunk := answer.read(1 << 18):
            done += len(chunk)
            if done > size:
                break
            digest.update(chunk)
            f.write(chunk)
    if done != size or digest.hexdigest() != sha256:
        raise OSError(f"{pair}: the downloaded file is not the expected one")
    return path


def _read(path, pair):
    with tarfile.open(path, "r|xz") as tar:
        for member in tar:
            if member.isfile() and member.name.endswith(f"/{pair}.tei"):
                yield from entries(tar.extractfile(member))
                return


def install(language):
    """Downloads and makes the dictionary of a language; the one of another language goes away."""
    sources = SOURCES[language]
    FOLDER.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="words-", dir=FOLDER) as tmp:
        read = [_read(_download(s, tmp), s[0]) for s in sources]
        lines = [f"{word}\t{'|'.join(found)}\n" for word, found in join(read[0], read[1] if len(read) > 1 else ())]
        if len(lines) < 1000:
            raise OSError(f"{language}: the dictionary is empty")
        new = os.path.join(tmp, "new.gz")
        with gzip.open(new, "wt", encoding="utf-8") as f:
            f.writelines(lines)
        os.replace(new, file(language))
    for old in FOLDER.glob("*.gz"):
        if old != file(language):
            old.unlink()
    return len(lines)
