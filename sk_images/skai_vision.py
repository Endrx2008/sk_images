# Copyright (C) 2026 Enrico Miot (EndrX)
# Licensed under GNU GPL v3 or later — see the LICENSE file or <https://www.gnu.org/licenses/>
# SPDX-License-Identifier: GPL-3.0-or-later

"""SKAI vision models: the models that look at pictures and say what is in them (sk_images).

One file, the same in every Python SKAI app (copy it as it is). SKAI Manager and the setup wizard
install and remove the models with it, the apps find the one to use with pick() and model_files().

These models don't go through Ollama. They come in families, and the user takes the one they like:

  Qwen, Gemma   run in one engine for all of them, llama.cpp (MIT): its llama-server, started by the
                app that uses it on a private socket (no network port) and stopped when it is done
  Mirage        tiny (Cactus Compute, Apache-2.0), with its own 2 MB engine library, for PCs where
                the others are too slow

The switch of SKAI Manager (ON / OFF tab, "vision_enabled" in the suite settings) turns all of them
off and on. Everything is downloaded once, from Hugging Face and GitHub at fixed versions, and checked
with its SHA-256; no root, no pip package, and no network at all when a model is used."""

import hashlib
import os
import pathlib
import platform
import shutil
import subprocess
import tarfile
import time
import zipfile

HF = "https://huggingface.co"

# ── the engines: {processor: (url, size, sha256)} ─────────────────────────
CACTUS_VERSION = "4.2.2"
_CACTUS = (f"{HF}/Cactus-Compute/cactus/resolve/7a7cdaecce37d83bea9060a1b8be81daba02c00c/releases/"
           f"{CACTUS_VERSION}/python/cactus_runtime-{CACTUS_VERSION}-py3-none-manylinux2014_")
CACTUS = {
    "x86_64": (_CACTUS + "x86_64.whl", 977019,
               "b4dd0d35c755825046cb35590f340d55acdae2b1521dccc571349049446a5944"),
    "aarch64": (_CACTUS + "aarch64.whl", 937998,
                "835f97473f618e9c78d0453c71bada103aa67cdae5f7b12b425414cf8e8bed7d"),
}
LLAMA_VERSION = "b13675"         # the Vulkan build: it uses the graphics card when there is one, else the CPU
_LLAMA = (f"https://github.com/ggml-org/llama.cpp/releases/download/{LLAMA_VERSION}/"
          f"llama-{LLAMA_VERSION}-bin-ubuntu-vulkan-")
LLAMA = {
    "x86_64": (_LLAMA + "x64.tar.gz", 29504548,
               "e887e155d90b7d3456eeca41de1d89844a408201a330802af34a9aa65f58c111"),
    "aarch64": (_LLAMA + "arm64.tar.gz", 24938096,
                "806c40e23d3c56bdf165526daa64be5f4ff40b2800af8447bc95d95425bf0956"),
}

# ── the families: (key, name, what it is like) ────────────────────────────
FAMILIES = [
    ("qwen", "Qwen 3.5", "Full sentences, the same family as the chat models. It wants a recent PC, better "
                         "with a graphics card."),
    ("gemma", "Gemma 4", "Full sentences too, by Google. Bigger downloads than Qwen."),
    ("mirage", "Mirage", "Tiny and the fastest, for light PCs: a list of what it sees, with some mistakes."),
]


def _hf(repo, revision, name, size, sha256):
    return f"{HF}/{repo}/resolve/{revision}/{name}", size, sha256


# One entry per model, the smallest of its family first. "files": name on disk -> (url, size, sha256)
MODELS = {
    "qwen3.5-2b": {
        "family": "qwen", "name": "Qwen 3.5 2B", "params": "2B", "badge": "BALANCED",
        "desc": "Short sentences about the photo, in English; you search in your language.",
        "hw": "RAM: 4 GB free  |  GPU: optional  |  On an old laptop: 2-6 minutes per photo",
        "files": {
            "model.gguf": _hf("unsloth/Qwen3.5-2B-GGUF", "f6d5376be1edb4d416d56da11e5397a961aca8ae",
                              "Qwen3.5-2B-Q4_K_M.gguf", 1280835840,
                              "aaf42c8b7c3cab2bf3d69c355048d4a0ee9973d48f16c731c0520ee914699223"),
            "mmproj.gguf": _hf("unsloth/Qwen3.5-2B-GGUF", "f6d5376be1edb4d416d56da11e5397a961aca8ae",
                               "mmproj-F16.gguf", 668227264,
                               "7035e9cb8d7c6a9681d07eef9a364783e86ea4cd73faab2eabb4f43a101830c7")}},
    "qwen3.5-4b": {
        "family": "qwen", "name": "Qwen 3.5 4B", "params": "4B", "badge": "RECOMMENDED",
        "desc": "More exact descriptions, better at names of things and at reading writing.",
        "hw": "RAM: 6 GB free  |  GPU: 6 GB of memory recommended",
        "files": {
            "model.gguf": _hf("ggml-org/Qwen3.5-4B-GGUF", "8d43d974efc48399cb58957ad49c8b26bf5a109c",
                              "Qwen3.5-4B-Q4_K_M.gguf", 3032091584,
                              "217002fa8008ef4fc6d548353a3aebef055a96e6ff8e0e2c0953ef8254a89c14"),
            "mmproj.gguf": _hf("ggml-org/Qwen3.5-4B-GGUF", "8d43d974efc48399cb58957ad49c8b26bf5a109c",
                               "mmproj-Qwen3.5-4B-Q8_0.gguf", 366894560,
                               "5a5ba634d46f9888599963bfc52194eadf099e1efdbee46d71957d911cf62654")}},
    "qwen3.5-9b": {
        "family": "qwen", "name": "Qwen 3.5 9B", "params": "9B", "badge": "ADVANCED",
        "desc": "The best descriptions of the family.",
        "hw": "RAM: 10 GB free  |  GPU: 8-12 GB of memory needed for a usable speed",
        "files": {
            "model.gguf": _hf("unsloth/Qwen3.5-9B-GGUF", "3885219b6810b007914f3a7950a8d1b469d598a5",
                              "Qwen3.5-9B-Q4_K_M.gguf", 5680522464,
                              "03b74727a860a56338e042c4420bb3f04b2fec5734175f4cb9fa853daf52b7e8"),
            "mmproj.gguf": _hf("unsloth/Qwen3.5-9B-GGUF", "3885219b6810b007914f3a7950a8d1b469d598a5",
                               "mmproj-F16.gguf", 918166080,
                               "f70dc3509053962b0d0d3ee8a7eacebf5d60aa560cad78254ae8698516ae029f")}},
    "gemma4-e2b": {
        "family": "gemma", "name": "Gemma 4 E2B", "params": "E2B", "badge": "BALANCED",
        "desc": "The small Gemma, made for laptops and phones.",
        "hw": "RAM: 5 GB free  |  GPU: optional",
        "files": {
            "model.gguf": _hf("ggml-org/gemma-4-E2B-it-GGUF", "2a8538c2e2d4687953a86c422c7c623cfd022880",
                              "gemma-4-E2B-it-Q4_0.gguf", 2841481184,
                              "8e30dff3ac4c8434c49a7036fa15564bdbb6044e42bf04550bf1a096ad7e6a52"),
            "mmproj.gguf": _hf("ggml-org/gemma-4-E2B-it-GGUF", "2a8538c2e2d4687953a86c422c7c623cfd022880",
                               "mmproj-gemma-4-E2B-it-Q8_0.gguf", 557368096,
                               "042cc2561806cd3b5cb5efb25cab76911e3100c43cc09d854904f921924b1429")}},
    "gemma4-e4b": {
        "family": "gemma", "name": "Gemma 4 E4B", "params": "E4B", "badge": "RECOMMENDED",
        "desc": "More exact descriptions than E2B.",
        "hw": "RAM: 8 GB free  |  GPU: 6-8 GB of memory recommended",
        "files": {
            "model.gguf": _hf("ggml-org/gemma-4-E4B-it-GGUF", "8903cb408c7df39cde2ed15fac397e6d7be92951",
                              "gemma-4-E4B-it-Q4_0.gguf", 4590807392,
                              "a555b900214b477d8880e7832e0b8925e139b0159640036b09fe472b6f2097f2"),
            "mmproj.gguf": _hf("ggml-org/gemma-4-E4B-it-GGUF", "8903cb408c7df39cde2ed15fac397e6d7be92951",
                               "mmproj-gemma-4-E4B-it-Q8_0.gguf", 559874848,
                               "9257f21a0f5358204b4a612cff83fad2e56412f4f607f0049331ce60c0cf9d34")}},
    "gemma4-12b": {
        "family": "gemma", "name": "Gemma 4 12B", "params": "12B", "badge": "ADVANCED",
        "desc": "The best descriptions of the family.",
        "hw": "RAM: 12 GB free  |  GPU: 10-12 GB of memory needed for a usable speed",
        "files": {
            "model.gguf": _hf("ggml-org/gemma-4-12B-it-GGUF", "501d13dba70e3c02b1b12c78fd9e6b08ad413960",
                              "gemma-4-12B-it-Q4_0.gguf", 7219673216,
                              "3712b9bd32cae83a22f67ee7a4466d8d7a4f21646ac8a07d19bf9418e8767a70"),
            "mmproj.gguf": _hf("ggml-org/gemma-4-12B-it-GGUF", "501d13dba70e3c02b1b12c78fd9e6b08ad413960",
                               "mmproj-gemma-4-12B-it-Q8_0.gguf", 158987648,
                               "6b1088334bda27d7f293dcf426c0efaf1f1f20b65415ea354b695dbed9a0d65d")}},
    "mirage": {
        "family": "mirage", "name": "Mirage", "params": "51M", "badge": "LIGHT",
        "desc": "Names what is in the photo (\"street: tree, red sign\"). The choice for a PC without a "
                "graphics card or with little RAM.",
        "hw": "RAM: 200 MB  |  GPU: not used  |  Any 64-bit CPU",
        "files": {
            "mirage.cact": _hf("Cactus-Compute/mirage", "76c1e9e53381aca8fc3843c636216c96ff220122",
                               "mirage.cact", 21611043,
                               "4249a0f7515272ff76b9414bec17d7e7daf84b15b66c7fb4f17fce1e66f9f237")}},
}
CACTUS_LIB = "libcactus.so"
SPARE = 500 * 10**6              # disk space left free by a download


def family_models(family):
    return [m for m, d in MODELS.items() if d["family"] == family]


def uses_llama(model):
    return MODELS[model]["family"] != "mirage"


def size_text(model):
    size = sum(f[1] for f in MODELS[model]["files"].values())
    return f"~{size / 1e9:.1f} GB" if size >= 1e9 else f"~{size / 1e6:.0f} MB"


# ── what is installed ─────────────────────────────────────────────────────

def user_dir():
    base = os.environ.get("XDG_DATA_HOME", "")
    base = pathlib.Path(base) if os.path.isabs(base) else pathlib.Path.home() / ".local" / "share"
    return base / "skorpion-suite" / "vision"


def _dirs():
    """Where a model can be: the user's folder, then the system ones (a package may ship it)."""
    data = os.environ.get("XDG_DATA_DIRS") or "/usr/local/share:/usr/share"
    return [user_dir()] + [pathlib.Path(d) / "skorpion-suite" / "vision" for d in data.split(":") if d]


def llama_server():
    """The program of the engine of the Qwen and Gemma models, None when it is not installed."""
    for folder in _dirs():
        program = folder / "engine" / "llama-server"
        if program.is_file():
            return program
    return None


def _weights(model):
    """(folder, [weight files]) of an installed model, None when it is missing or not whole."""
    for folder in _dirs():
        files = [folder / model / name for name in MODELS[model]["files"]]
        try:
            if all(f.stat().st_size == d[1] for f, d in zip(files, MODELS[model]["files"].values())):
                return folder / model, files
        except OSError:
            continue
    return None


def model_files(model):
    """[engine, weights…] of an installed model, None when it is not installed. The engine is the
    library of Mirage or the llama-server program of the others."""
    found = _weights(model) if model in MODELS else None
    if not found:
        return None
    engine = llama_server() if uses_llama(model) else found[0] / CACTUS_LIB
    return [engine] + found[1] if engine and engine.is_file() else None


def installed():
    """The ids of the installed vision models."""
    return [m for m in MODELS if model_files(m)]


def removable(model):
    """True when the installed copy is the user's one (a system one belongs to its package)."""
    found = _weights(model)
    return bool(found) and found[0].parent == user_dir()


def pick(chosen=""):
    """The model an app uses: the chosen one when it is installed, else the biggest one. "" for none."""
    have = installed()
    if chosen in have:
        return chosen
    return max(have, key=lambda m: sum(f[1] for f in MODELS[m]["files"].values()), default="")


# ── install and remove ────────────────────────────────────────────────────

def _arch():
    arch = platform.machine().lower()
    return {"amd64": "x86_64", "arm64": "aarch64"}.get(arch, arch)


def _download(source, target, progress, cancelled, on_response):
    """One file to disk, checked. A connection that drops is taken up again where it stopped."""
    import requests   # only needed here: the apps that just use a model do without it
    url, size, sha256 = source
    digest, done, failures = hashlib.sha256(), 0, 0
    with open(target, "wb") as out:
        while done < size:
            before = done
            try:
                headers = {"Range": f"bytes={done}-"} if done else {}
                with requests.get(url, stream=True, timeout=(10, 60), headers=headers) as r:
                    if on_response:
                        on_response(r)
                    r.raise_for_status()
                    if done and r.status_code != 206:      # no resume here: from the start
                        out.seek(0)
                        out.truncate()
                        digest, done = hashlib.sha256(), 0
                    for chunk in r.iter_content(1024 * 1024):
                        if cancelled():
                            raise InterruptedError("cancelled")
                        out.write(chunk)
                        digest.update(chunk)
                        done += len(chunk)
                        progress(done)
                        if done > size:
                            break
            except (requests.ConnectionError, requests.Timeout, requests.exceptions.ChunkedEncodingError):
                if cancelled():
                    raise InterruptedError("cancelled") from None
                failures = 0 if done > before else failures + 1
                if failures >= 4:
                    raise
                time.sleep(2)
                continue
            if done == before:
                break
    if done != size or digest.hexdigest() != sha256:
        raise RuntimeError("The downloaded file is not the expected one (wrong checksum): "
                           "nothing was installed. Try again later.")


def _engine_current():
    program = llama_server()
    try:
        return bool(program) and (program.parent / "version").read_text().strip() == LLAMA_VERSION
    except OSError:
        return False


def _put(tmp, target):
    """tmp becomes target. The old folder goes away last: a program using its files keeps them."""
    old = target.with_name(f".{target.name}.old")
    shutil.rmtree(old, ignore_errors=True)
    if target.exists():
        target.rename(old)
    tmp.rename(target)
    shutil.rmtree(old, ignore_errors=True)


def install(model, report=lambda pct, text: None, cancelled=lambda: False, on_response=None):
    """Downloads a model, and its engine when it is not there yet, into the user's folder.
    InterruptedError when cancelled() becomes true, RuntimeError (or a requests error) when it fails:
    a half installed model is never left there."""
    data, arch = MODELS[model], _arch()
    name, llama = data["name"], uses_llama(model)
    source = (LLAMA if llama else CACTUS).get(arch)
    if not source:
        raise RuntimeError(f"The vision models have no version for this processor ({arch}).")
    if llama and _engine_current():
        source = None
    total = (source[1] if source else 0) + sum(f[1] for f in data["files"].values())
    base = user_dir()
    base.mkdir(parents=True, exist_ok=True)
    free = shutil.disk_usage(base).free
    if free < total + SPARE:
        raise RuntimeError(f"Not enough space on the disk: {name} needs {(total + SPARE) / 1e9:.1f} GB, "
                           f"{free / 1e9:.1f} GB are free.")
    before = 0

    def progress(done):
        done += before
        report(int(done * 100 / total), f"Downloading {name}: {done / 1e6:.0f} MB of {total / 1e6:.0f} MB")

    report(None, f"Starting the download of {name}…")
    tmp, engine = base / f".{model}.new", base / ".engine.new"
    for folder in (tmp, engine):
        shutil.rmtree(folder, ignore_errors=True)
        folder.mkdir()
    try:
        if source:
            archive = engine / "archive"
            _download(source, archive, progress, cancelled, on_response)
            before += source[1]
            if llama:
                with tarfile.open(archive) as tar:
                    tar.extractall(engine, filter="data")
                folder = engine / f"llama-{LLAMA_VERSION}"
                # tried before gigabytes of weights are downloaded for it
                check = subprocess.run([str(folder / "llama-server"), "--version"], capture_output=True,
                                       text=True, timeout=60)
                if check.returncode:
                    raise RuntimeError("The engine of the vision models does not run on this system:\n"
                                       + (check.stderr or check.stdout).strip()[-300:])
                (folder / "version").write_text(LLAMA_VERSION + "\n")
                _put(folder, base / "engine")
            else:
                with zipfile.ZipFile(archive) as z:
                    (tmp / CACTUS_LIB).write_bytes(z.read(f"cactus/{CACTUS_LIB}"))
        for file, weights in data["files"].items():
            _download(weights, tmp / file, progress, cancelled, on_response)
            before += weights[1]
        _put(tmp, base / model)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
        shutil.rmtree(engine, ignore_errors=True)
        _drop_unused_engine()
    report(100, f"{name} downloaded.")
    return model


def _drop_unused_engine():
    if not any(uses_llama(m) and removable(m) for m in MODELS):
        shutil.rmtree(user_dir() / "engine", ignore_errors=True)


def remove(model):
    """Deletes the user's copy of a model, and the engine with the last model that needs it."""
    if model in MODELS:
        shutil.rmtree(user_dir() / model)
        _drop_unused_engine()
