# Copyright (C) 2026 Enrico Miot (EndrX)
# Licensed under GNU GPL v3 or later — see the LICENSE file or <https://www.gnu.org/licenses/>
# SPDX-License-Identifier: GPL-3.0-or-later
"""The description inside the picture file, read and written with ExifTool.

It goes in the standard fields (XMP dc:description, and EXIF ImageDescription where there is EXIF), so
other programs see it too. XMP CaptionWriter marks the descriptions written by sk_images: a description
that a person wrote is never replaced."""

import json
import os
import re
import shutil
import subprocess
import time

WRITER = "SKAI sk_images"
EXIF_TYPES = {".jpg", ".jpeg", ".jfif", ".tif", ".tiff"}
WRITABLE = EXIF_TYPES | {".png", ".webp", ".gif", ".heic", ".heif", ".avif", ".jxl"}   # not bmp
# what cameras put there by themselves
_JUNK = re.compile(r"^\W*$|digital camera|^sony dsc|^dcim|^minolta|^samsung|^default$|^screenshot$", re.I)
_READ = ["-XMP-dc:Description", "-EXIF:ImageDescription", "-IPTC:Caption-Abstract", "-PNG:Description",
         "-XMP-photoshop:CaptionWriter", "-EXIF:DateTimeOriginal"]


def available():
    return shutil.which("exiftool") is not None


def _run(args, timeout):
    """Arguments on stdin, one per line: no limit of length, nothing to quote."""
    return subprocess.run(["exiftool", "-@", "-"], input="\n".join(args) + "\n", capture_output=True,
                          text=True, errors="replace", timeout=timeout)


def read(paths):
    """{path: {"text": description, "ours": written by sk_images, "taken": time or None}}"""
    paths = [p for p in paths if "\n" not in p and "\r" not in p]
    out = {}
    if not paths or not available():
        return out
    for i in range(0, len(paths), 200):
        try:
            p = _run(["-json", "-G0", "-charset", "filename=utf8"] + _READ + paths[i:i + 200], 300)
            rows = json.loads(p.stdout or "[]")
        except (OSError, ValueError, subprocess.TimeoutExpired):
            continue
        for row in rows:
            texts = [str(row[k]).strip() for k in ("XMP:Description", "EXIF:ImageDescription",
                                                   "IPTC:Caption-Abstract", "PNG:Description") if k in row]
            text = next((t for t in texts if not _JUNK.search(t)), "")
            out[row["SourceFile"]] = {"text": text, "ours": row.get("XMP:CaptionWriter") == WRITER,
                                      "taken": _time(row.get("EXIF:DateTimeOriginal"))}
    return out


def _time(text):
    try:
        return time.mktime(time.strptime(str(text)[:19], "%Y:%m:%d %H:%M:%S"))
    except (ValueError, OverflowError):
        return None


def can_write(path):
    """Only files of the user, and not hard links (writing makes a new file: the link would break)."""
    try:
        st = os.lstat(path)
    except OSError:
        return False
    return (os.path.splitext(path)[1].lower() in WRITABLE and "\n" not in path and "\r" not in path
            and st.st_uid == os.getuid() and st.st_nlink == 1
            and os.access(path, os.W_OK) and os.access(os.path.dirname(path), os.W_OK))


def write(path, text):
    """True when the description is in the file. ExifTool writes a new file and then puts it in the
    place of the old one, so the picture can't be left half written; its date does not change (-P)."""
    text = " ".join(text.split())
    args = ["-overwrite_original", "-P", "-charset", "filename=utf8", "-charset", "exif=utf8",
            f"-XMP-dc:Description={text}", f"-XMP-photoshop:CaptionWriter={WRITER}"]
    if os.path.splitext(path)[1].lower() in EXIF_TYPES:
        args.append(f"-EXIF:ImageDescription={text}")
    try:
        return _run(args + [path], 120).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False
