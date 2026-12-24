# sk_images: the photo gallery of Skorpion OS

The gallery of [Skorpion OS](https://github.com/Endrx2008/skorpion_os): it finds all the pictures on the
computer, SKAI describes them in a few words, and you search them by **what is in them**, not only by name:
"dog", "beach", "red sign". Everything happens on this computer. *Italiano: [README.it.md](README.it.md).*

This repository used to hold sk_files, the SKAI panel for Nemo: it is still in the git history.

## Install

```sh
sh install-deps.sh     # PySide6, ExifTool, Qt plugins for WebP, TIFF, HEIC, AVIF (apt or pacman)
sh install.sh          # "SKAI Images" in the menu, and the indexer at every login
```

The descriptions need a **vision model**: choose it in the SKAI setup wizard, among the secondary models like
the embedding one, or in SKAI Manager (Alt + F9), MODELS tab. Without one the gallery still works and searches
by name. There are three families:

| Family | Models | What it is like |
|---|---|---|
| Qwen 3.5 | 2B, 4B, 9B (1.9 to 6.6 GB) | writes sentences; a recent PC, better with a graphics card |
| Gemma 4 | E2B, E4B, 12B (3.4 to 7.4 GB) | writes sentences |
| Mirage | 51M (22 MB) | lists what it sees, with some mistakes; the fastest, for light PCs |

SKAI Manager also has the switch of the vision engine (ON / OFF tab, apart from Ollama) and the choice of the
model (APPS tab). After a change of model, right click on pictures, *Describe again*.

`sh install.sh --remove` takes the program away. For every user: copy this folder to a root-owned place
(e.g. `/usr/lib/sk_images`) and run `sudo sh install.sh --system` from there.

## The gallery

- **All pictures**: newest first, wherever they are.
- **By name**: together when their file names start the same way (`Sea 01.jpg`, `Sea 02.jpg`), also from
  different folders.
- **Similar**: together when the same things are in them; copies and nearly equal shots too. *Find similar*
  starts from one picture.
- **Albums**: you make them. Drag pictures onto an album to add them, drag them inside the album to put them in
  the order you like. An album does not move the files, and a picture moved or renamed stays in its album.
- **Search**: names, descriptions and the text that can be read in the pictures; "dogs" also finds "dog".

## Which pictures

All those on the partition the home folder is on (JPEG, PNG, WebP, GIF, TIFF, BMP and, with the plugins, HEIC,
AVIF and JPEG XL), except:

- system folders (`/usr`, `/var`, `/etc`…) and hidden folders (caches, trash);
- software projects (folders with `.git`, `node_modules`…) and folders with a `.nomedia` file;
- icons: pictures with a side under 160 pixels;
- the folders you hide (right click, *Hide this folder*).

New pictures show up after a few seconds. Their description comes later, one picture at a time at the lowest
priority: with Mirage up to about twenty seconds each, with the other families much more on a PC without a
graphics card, so with thousands of pictures the first time takes hours or days. It goes on from where it
stopped, and waits while on battery or when the free memory is not enough for the model.

## The description

At most 30 words, in the language of the system (English, Italian, French, German, Spanish, Dutch, Polish;
English otherwise), a sentence with Qwen and Gemma, a list with Mirage
(*Street: tree ×2, green grass, red sign; clear, day*). Every model gets something wrong at times, the small ones
more often.

It is written **in the metadata of the file** (XMP `dc:description`, and EXIF `ImageDescription` in JPEG and
TIFF), so other programs see it too. Good to know:

- who gets the photo gets its description too; `"write_metadata": false` in
  `~/.config/sk_images/settings.json` keeps it on this computer only;
- a description written by a person is never replaced;
- the text read in the picture (screenshots, documents) is kept apart and is **not** put in the file: it only serves
  the search here. Qwen and Gemma are asked not to copy it into the sentence, but may quote a word of it;
- BMP files, files of other users and hard-linked files are not changed: their description stays in the gallery.

Descriptions and albums are in `~/.local/share/sk_images/library.db`, thumbnails in `~/.cache/sk_images`. Other
settings: `"on_battery": true` describes on battery too, `"skip_folders"` is the list of the hidden folders.

## Files

| File | What it is |
|---|---|
| `main.py` | start: the gallery, or the indexer (`--index`) |
| `sk_images/gallery.py` | the window |
| `sk_images/indexer.py` | finds the pictures and has them described |
| `sk_images/vision.py`, `caption.py` | the models; from what they see to the description |
| `sk_images/metadata.py` | the description inside the file (ExifTool) |
| `sk_images/library.py`, `similar.py` | archive, search, albums; similarity |
| `sk_images/skai_vision.py`, `skai_settings.py` | copies of the modules of [skai_manager](https://github.com/Endrx2008/skai_manager): do not edit them here |
| `tests/` | `python3 -m unittest discover tests` |

## License

GPL-3.0-or-later, see [LICENSE](LICENSE). © 2026 Enrico Miot (EndrX), founder and maintainer of Skorpion OS.
The [Mirage](https://huggingface.co/Cactus-Compute/mirage) model and its engine are by Cactus Compute (Apache-2.0).
[Qwen 3.5](https://huggingface.co/Qwen) is by Alibaba and [Gemma 4](https://huggingface.co/google) by Google (Apache-2.0);
their engine is [llama.cpp](https://github.com/ggml-org/llama.cpp) (MIT).
