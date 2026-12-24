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
         "-XMP-photoshop:CaptionWriter", "-EXIF:DateTimeOriginal", "-EXIF:Make", "-EXIF:Model",
         "-XMP-dc:Subject", "-IPTC:Keywords", "-XMP-xmp:Rating"]
_DETAILS = ["-EXIF:FNumber", "-EXIF:ExposureTime", "-EXIF:ISO", "-EXIF:FocalLength", "-EXIF:LensModel",
            "-Composite:GPSPosition"]


def available():
    return shutil.which("exiftool") is not None


def _run(args, timeout):
    """Arguments on stdin, one per line: no limit of length, nothing to quote."""
    return subprocess.run(["exiftool", "-@", "-"], input="\n".join(args) + "\n", capture_output=True,
                          text=True, errors="replace", timeout=timeout)


def read(paths):
    """{path: {"text": description, "ours": written by sk_images, "taken": time or None,
    "camera": name or "", "labels": [tags], "rating": 0 to 5}}"""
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
                                      "taken": _time(row.get("EXIF:DateTimeOriginal")), "camera": _camera(row),
                                      "labels": _labels(row), "rating": _rating(row.get("XMP:Rating"))}
    return out


def _camera(row):
    make, model = (" ".join(str(row.get(k, "")).split()) for k in ("EXIF:Make", "EXIF:Model"))
    return model if not make or model.lower().startswith(make.split()[0].lower()) else f"{make} {model}".strip()


def _labels(row):
    out = []
    for key in ("XMP:Subject", "IPTC:Keywords"):
        value = row.get(key, [])
        for text in value if isinstance(value, list) else [value]:
            text = " ".join(str(text).split())
            if text and text not in out:
                out.append(text)
    return out


def _rating(value):
    try:
        return max(0, min(5, int(float(value))))
    except (TypeError, ValueError):
        return 0


def details(path):
    """How the photo was taken, as short texts for the information panel."""
    if not available() or "\n" in path or "\r" in path:
        return []
    try:
        row = json.loads(_run(["-json", "-charset", "filename=utf8", "-c", "%.5f"] + _DETAILS + [path], 30).stdout)[0]
    except (OSError, ValueError, IndexError, subprocess.TimeoutExpired):
        return []
    shot = [f"f/{row['FNumber']}" if "FNumber" in row else "", f"{row['ExposureTime']} s" if "ExposureTime" in row else "",
            f"ISO {row['ISO']}" if "ISO" in row else "", str(row.get("FocalLength", ""))]
    return [x for x in ("  ".join(s for s in shot if s), str(row.get("LensModel", "")),
                        str(row.get("GPSPosition", ""))) if x]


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


def write_person(path, description=None, rating=None, add=(), remove=()):
    """What the user wrote in the information panel. A description given by a person loses the mark of
    sk_images, so it is never replaced. Tags are added and removed one by one: the others stay."""
    one = lambda text: " ".join(str(text).split())  # noqa: E731  (arguments go one per line)
    args = ["-overwrite_original", "-P", "-charset", "filename=utf8", "-charset", "exif=utf8"]
    if description is not None:
        args += [f"-XMP-dc:Description={one(description)}", "-XMP-photoshop:CaptionWriter="]
        if os.path.splitext(path)[1].lower() in EXIF_TYPES:
            args.append(f"-EXIF:ImageDescription={one(description)}")
    if rating is not None:
        args.append(f"-XMP-xmp:Rating={rating or ''}")
    args += [f"-XMP-dc:Subject-={one(x)}" for x in (*add, *remove)] + [f"-XMP-dc:Subject+={one(x)}" for x in add]
    args += [f"-IPTC:Keywords-={one(x)}" for x in remove]
    try:
        return _run(args + [path], 120).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def turn(path, clockwise):
    """Turns a JPEG or TIFF by changing its orientation mark: the picture itself is not saved again."""
    if os.path.splitext(path)[1].lower() not in EXIF_TYPES or not available() or not can_write(path):
        return False
    try:
        row = json.loads(_run(["-json", "-n", "-charset", "filename=utf8", "-EXIF:Orientation", path], 30).stdout)[0]
        now = row.get("Orientation", 1)
        after = {1: 6, 6: 3, 3: 8, 8: 1, 2: 7, 7: 4, 4: 5, 5: 2}
        if not clockwise:
            after = {b: a for a, b in after.items()}
        return _run(["-overwrite_original", "-P", "-n", "-charset", "filename=utf8",
                     f"-EXIF:Orientation={after.get(now, 6 if clockwise else 8)}", path], 120).returncode == 0
    except (OSError, ValueError, IndexError, subprocess.TimeoutExpired):
        return False
