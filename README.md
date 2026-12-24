# sk_images: the photo gallery of Skorpion OS

The gallery of [Skorpion OS](https://github.com/Endrx2008/skorpion_os): it finds all the pictures on the
computer, SKAI describes them in a few words, and you search them by **what is in them**, not only by name:
"dog", "beach", "red sign". Everything happens on this computer. *Italiano: [README.it.md](README.it.md).*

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

It works in two ways, and the list on the left keeps them apart.

**In the gallery only** (no file ever moves):

- **Photos**: all of them under their days, months or years. The date is the one of the camera, else the one in the
  file name (`IMG_20260704_101112`, `Screenshot 2026-07-04`, `IMG-20260704-WA0001`), else the one of the file.
- **Favourites** (F), **stars** (1 to 5), **tags** (T) and descriptions of your own.
- **Groups** that the gallery makes by itself: by name (`Sea 01.jpg`, `Sea 02.jpg`), content, likeness, event, month,
  year, folder, camera, type (screenshots, chats, camera…) or file format.
- **Copies**: equal files and nearly equal shots. *Choose what to delete* ticks only the files that are equal to the
  last byte, and one of every group always stays.
- **Albums** that you fill by dragging, and albums that fill themselves (*Filter*, *Save as an album that fills itself*).
- **Search** in names, tags, descriptions and the text that can be read in the pictures; "dogs" also finds "dog".
  With an embedding model it goes by meaning too: "feline" finds a lion (see below).

**On the disk** (the real files):

- **Folders on the disk**: the real folders. Pictures dropped on one are moved there.
- **Organise on the disk**: makes real folders out of the groups, or by a rule: year and month, event, name, content,
  camera, type, or your own such as `{year}/{camera}`. It moves, copies or only renames (`{date} {number}`).
- **Import** from a folder, a camera or a stick: pictures that the gallery has already are left out.
- **Trash**, and **export** of smaller copies without the data inside the file.

### What happens to the files

1. A **preview** shows every new folder and name. Folders can be renamed or left out; nothing has been touched yet.
2. It is **checked**: names already taken, equal files already there, rights, free space, links, system folders.
3. You **confirm**.
4. Every file is checked **again** in the moment it moves. No file is ever written over. To another disk it is copied,
   read back and compared, and only then the original goes away.
5. It can be **undone** (Ctrl + Z, or *File operations* in the menu), also after a crash in the middle.

Files that belong to a picture (`.xmp`, raw, the video of a live photo) go along with it. Nothing is deleted for good:
what goes away goes to the trash of the system. A moved picture keeps its albums, stars and description.

F1 shows the keys, Ctrl + , the settings: theme, language (English, Italian), what to look at, headings, single or
double click, slide show, rules for folders and names, what is written into the files.

## Which pictures

All those on the partition the home folder is on (JPEG, PNG, WebP, GIF, TIFF, BMP and, with the plugins, HEIC,
AVIF and JPEG XL), except:

- system folders (`/usr`, `/var`, `/etc`…) and hidden folders (caches, trash);
- software projects (folders with `.git`, `node_modules`…) and folders with a `.nomedia` file;
- icons: pictures with a side under 160 pixels (it can be changed);
- the folders you leave out (right click, *Leave out this whole folder*).

*Settings, Library* changes this: only some folders, more folders (other disks), another smallest side.

New pictures show up after a few seconds. Their description comes later, one picture at a time at the lowest
priority: with Mirage up to about twenty seconds each, with the other families much more on a PC without a
graphics card, so with thousands of pictures the first time takes hours or days. It goes on from where it
stopped, and waits while on battery or when the free memory is not enough for the model.

## The description

At most 30 words, in English, a sentence with Qwen and Gemma, a list with Mirage
(*Street: tree ×2, green grass, red sign; clear, day*). Every model gets something wrong at times, the small ones
more often.

### Always in English

Every vision model knows English best, so all of them describe in it; the searches are translated instead. With the
vision model comes the dictionary of your language (Italian, German, French, Spanish, Dutch, Polish): "macchina" finds
*vintage car*. It is downloaded once from [FreeDict](https://freedict.org), checked, and kept without its insults in
`~/.local/share/sk_images/words`; only that one language, and none is part of this program. The dictionaries are free, under
the licenses that FreeDict gives (GPL, AGPL or CC BY-SA 4.0). Words of your own, tags and file names are found as you wrote
them.

### More than one

A picture can have up to four descriptions, and the search goes through all of them. The first one is the one that is
shown and written into the file; the others are in the information panel (I). Each looks for something else, the most
useful first:

| | Mirage | Qwen, Gemma |
|---|---|---|
| 1 | the whole picture | what it shows |
| 2 | its centre, from nearer | synonyms and kinds of things |
| 3 | its left part | background and small things |
| 4 | its right part | place, occasion, season, mood |

Every picture gets its first description before any gets its second. How many they are depends on how long one takes on
this computer: up to 8 seconds 4, up to 16 seconds 3, up to 45 seconds 2, else 1. *Settings, Descriptions* sets another
number.

### Search by meaning

With an **embedding model** in Ollama (SKAI Manager, MODELS tab) the search also finds descriptions that mean the same
in other words. They come under their own heading, after the pictures that have the very words. The light all-MiniLM
(46 MB) is enough: it knows English only, but so are the descriptions and the translated searches. SKAI Manager, APPS tab,
chooses the model or turns it off. Descriptions, tags and searches go to the Ollama set in SKAI Manager, normally the one
on this computer; the text read in the pictures does not.

### In the file

The first one is written **in the metadata of the file** (XMP `dc:description`, and EXIF `ImageDescription` in JPEG and
TIFF), so other programs see it too. Good to know:

- who gets the photo gets its description too; *Settings, Descriptions* can keep it on
  this computer only (tags and stars too), and *Export copies* leaves everything out;
- a description written by a person is never replaced;
- the text read in the picture (screenshots, documents) is kept apart and is **not** put in the file: it only serves
  the search here. Qwen and Gemma are asked not to copy it into the sentence, but may quote a word of it;
- BMP files, files of other users and hard-linked files are not changed: their description stays in the gallery.

Descriptions, albums, tags, stars and the list of file operations are in `~/.local/share/sk_images/library.db`,
thumbnails in `~/.cache/sk_images`, settings in `~/.config/sk_images/settings.json`.

## Files

| File | What it is |
|---|---|
| `main.py` | start: the gallery, or the indexer (`--index`) |
| `sk_images/gallery.py` | the window |
| `sk_images/grid.py`, `viewer.py` | the tiles; the open picture and the information panel |
| `sk_images/dialogs.py`, `settings_ui.py` | organising, copies, history, export; settings |
| `sk_images/grouping.py` | the rules of the groups, filters, copies |
| `sk_images/organizer.py` | everything that touches the files: plan, checks, move, undo |
| `sk_images/i18n.py`, `i18n_it.py` | the language of the window |
| `sk_images/indexer.py` | finds the pictures and has them described |
| `sk_images/vision.py`, `caption.py` | the models; from what they see to the description |
| `sk_images/words.py`, `translate.py` | gets the dictionary; the searches in English |
| `sk_images/meaning.py` | the search by meaning (embedding model of Ollama) |
| `sk_images/metadata.py` | the description inside the file (ExifTool) |
| `sk_images/library.py`, `similar.py` | archive, search, albums; similarity |
| `sk_images/skai_vision.py`, `skai_settings.py` | copies of the modules of [skai_manager](https://github.com/Endrx2008/skai_manager): do not edit them here |
| `tests/` | `python3 -m unittest discover tests` |

## License

GPL-3.0-or-later, see [LICENSE](LICENSE). © 2026 Enrico Miot (EndrX), founder and maintainer of Skorpion OS.
The [Mirage](https://huggingface.co/Cactus-Compute/mirage) model and its engine are by Cactus Compute (Apache-2.0).
[Qwen 3.5](https://huggingface.co/Qwen) is by Alibaba and [Gemma 4](https://huggingface.co/google) by Google (Apache-2.0);
their engine is [llama.cpp](https://github.com/ggml-org/llama.cpp) (MIT).
