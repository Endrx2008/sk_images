# Copyright (C) 2026 Enrico Miot (EndrX)
# Licensed under GNU GPL v3 or later — see the LICENSE file or <https://www.gnu.org/licenses/>
# SPDX-License-Identifier: GPL-3.0-or-later
"""The vision models installed by SKAI Manager (skai_vision.py), one interface for all of them:
open_model(id).describe(image, stop, n) -> (description, tags, text read in the picture), in English. n is
which one of the descriptions of the picture: 1 is what it shows, the others look for something else.

Mirage runs in this process through its C library. The others (Qwen, Gemma) run in llama-server, a
child process that listens on a private socket file: nothing goes over the network, and it ends with
this process or when the model is closed."""

import base64
import ctypes
import http.client
import json
import locale
import os
import signal
import socket
import subprocess
import tempfile
import threading
import time

from PySide6.QtCore import QBuffer, QByteArray, QIODevice
from PySide6.QtGui import QImage

from . import caption, skai_vision

_OPTIONS = json.dumps({"sections": ["scene", "objects", "text"], "fields": ["bbox", "score", "description"]}).encode()


# The part of the picture (x, y, width, height) that Mirage looks at for each description: it names other
# things when it sees a part from nearer
_PARTS = [(0, 0, 1, 1), (.2, .2, .6, .6), (0, 0, .6, 1), (.4, 0, .6, 1)]


class Stopped(Exception):
    """stop() became true while the model was working."""


def open_model(model):
    files = skai_vision.model_files(model)
    if not files:
        raise FileNotFoundError("the vision model is not installed")
    return Llama(*files) if skai_vision.uses_llama(model) else Mirage(*files)


class Mirage:
    def __init__(self, library, weights):
        lib = ctypes.CDLL(str(library))
        text, integer = ctypes.c_char_p, ctypes.c_int
        lib.cactus_load.argtypes, lib.cactus_load.restype = [text, ctypes.c_uint64], integer
        lib.cactus_last_error.argtypes, lib.cactus_last_error.restype = [], text
        lib.cactus_set_threads.argtypes, lib.cactus_set_threads.restype = [integer], None
        lib.cactus_describe.argtypes = [text, integer, integer, text, text, text, text, integer]
        lib.cactus_describe.restype = integer
        self._lib = lib
        lib.cactus_set_threads(min(4, os.cpu_count() or 1))
        weights = weights.read_bytes()
        if lib.cactus_load(weights, len(weights)) < 0:
            raise RuntimeError(self._error())
        self._buffer = ctypes.create_string_buffer(4 * 1024 * 1024)

    def _error(self):
        return (self._lib.cactus_last_error() or b"unknown error").decode("utf-8", "replace")

    def look(self, image: QImage):
        """What the model sees in the picture, as the dict of its JSON answer."""
        image = image.convertToFormat(QImage.Format.Format_RGB888)
        w, h, line = image.width(), image.height(), image.bytesPerLine()
        data = bytes(image.constBits())
        if line != w * 3:                       # Qt pads every line to 4 bytes
            data = b"".join(data[y * line:y * line + w * 3] for y in range(h))
        # Qt turns on the system's locale, and with a decimal comma the engine writes broken JSON (0,54)
        locale.setlocale(locale.LC_NUMERIC, "C")
        code = self._lib.cactus_describe(data, w, h, _OPTIONS, b"en", b"",
                                         self._buffer, len(self._buffer))
        if code < 0:
            raise RuntimeError(self._error())
        return json.loads(self._buffer.value.decode("utf-8", "replace"))

    def describe(self, image, stop=lambda: False, n=1):
        x, y, w, h = _PARTS[n - 1]
        if n > 1:
            image = image.copy(int(x * image.width()), int(y * image.height()),
                               max(1, int(w * image.width())), max(1, int(h * image.height())))
        return caption.build(self.look(image))

    def close(self):
        pass


class _Connection(http.client.HTTPConnection):
    """HTTP over a socket file."""
    def __init__(self, path, timeout):
        super().__init__("localhost", timeout=timeout)
        self._path = path

    def connect(self):
        self.sock = socket.socket(socket.AF_UNIX)
        self.sock.settimeout(self.timeout)
        self.sock.connect(self._path)


_LIBC = ctypes.CDLL(None)


def _end_with_parent():
    _LIBC.prctl(1, signal.SIGKILL)       # PR_SET_PDEATHSIG


class Llama:
    START = 300             # seconds to load the weights, also from a slow disk
    ANSWER = 900            # seconds for one picture, also on a slow processor
    IMAGE_TOKENS = 256      # how finely the picture is looked at: more is slower

    def __init__(self, program, weights, projector):
        self._folder = tempfile.TemporaryDirectory(prefix="sk_images-", dir=os.environ.get("XDG_RUNTIME_DIR") or None)
        self._socket = os.path.join(self._folder.name, "engine.sock")
        env = {k: x for k, x in os.environ.items() if not k.startswith("LLAMA_")}
        self._process = subprocess.Popen(
            [str(program), "--model", str(weights), "--mmproj", str(projector), "--host", self._socket,
             "--offline", "--no-ui", "--reasoning", "off", "--parallel", "1", "--ctx-size", "4096",
             "--cache-ram", "0", "--image-max-tokens", str(self.IMAGE_TOKENS), "--log-disable"],
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            env=env, preexec_fn=_end_with_parent)
        self._ready = False

    def _wait_ready(self, stop):
        end = time.time() + self.START
        while time.time() < end:
            if stop():
                raise Stopped
            if self._process.poll() is not None:
                raise RuntimeError(f"the engine ended while starting (code {self._process.returncode})")
            try:
                if self._ask("GET", "/health", timeout=5)[0] == 200:
                    self._ready = True
                    return
            except (OSError, http.client.HTTPException):
                pass
            time.sleep(0.5)
        raise RuntimeError("the engine did not start in time")

    def _ask(self, method, path, body=None, timeout=ANSWER):
        connection = _Connection(self._socket, timeout)
        try:
            connection.request(method, path, body, {"Content-Type": "application/json"})
            answer = connection.getresponse()
            return answer.status, answer.read()
        finally:
            connection.close()

    def alive(self):
        return self._process.poll() is None

    def describe(self, image, stop=lambda: False, n=1):
        if not self._ready:
            self._wait_ready(stop)
        data = QByteArray()
        buffer = QBuffer(data)
        buffer.open(QIODevice.OpenModeFlag.WriteOnly)
        image.convertToFormat(QImage.Format.Format_RGB888).save(buffer, "JPEG", 90)
        url = "data:image/jpeg;base64," + base64.b64encode(bytes(data)).decode()
        body = json.dumps({
            "messages": [{"role": "user", "content": [{"type": "image_url", "image_url": {"url": url}},
                                                      {"type": "text", "text": caption.QUESTIONS[n - 1]}]}],
            "temperature": 0, "max_tokens": 160})
        out = {}

        def work():
            try:
                out["answer"] = self._ask("POST", "/v1/chat/completions", body)
            except Exception as e:
                out["error"] = e

        thread = threading.Thread(target=work, daemon=True)
        thread.start()
        while thread.is_alive():             # it can take a minute: the switch must work at once
            thread.join(0.5)
            if thread.is_alive() and stop():
                self.close()
                raise Stopped
        if "error" in out:
            raise RuntimeError(f"the engine did not answer: {out['error']}")
        status, answer = out["answer"]
        if status != 200:
            raise RuntimeError(f"the engine answered {status}: {answer[:200].decode('utf-8', 'replace')}")
        parse = caption.parse if n == 1 else caption.parse_more
        return parse(json.loads(answer)["choices"][0]["message"]["content"] or "")

    def close(self):
        if self._process.poll() is None:
            self._process.kill()             # it has nothing to save
        self._process.wait()
        self._folder.cleanup()
