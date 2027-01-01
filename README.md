# sk_images: the photo gallery of Skorpion OS

The gallery of [Skorpion OS](https://github.com/Endrx2008/skorpion_os): it finds all the pictures on the
computer and you search them by **what is in them**, not only by name: "dog", "beach", "dinner by the sea", in
your language. Everything happens on this computer. *Italiano: [README.it.md](README.it.md).*

## Install

Download `sk-images_<version>_all.deb` from the [latest release](https://github.com/Endrx2008/sk_images/releases/latest), then:

```sh
sudo apt install ./sk-images_*_all.deb
```

"SKAI Images" is then in the menu, and the indexer starts at every login. On Arch, or without the package:

```sh
sh install-deps.sh     # PySide6, ExifTool, Qt plugins (apt or pacman)
sh install.sh          # "SKAI Images" in the menu, and the indexer at every login
```

The search by content needs the vision model of SKAI: the setup wizard or
[SKAI Manager](https://github.com/Endrx2008/skai_manager) (*Models*) downloads it, 1.5 GB, with what it needs to run. The
gallery itself downloads nothing. Without the model it works and searches names, tags and descriptions.

`sh install.sh --remove` takes the program away. For every user: copy this folder to a root-owned place
(e.g. `/usr/lib/sk_images`) and run `sudo sh install.sh --system` from there.

## The gallery

It works in two ways, and the list on the left keeps them apart.

**In the gallery only** (no file ever moves):

- **Photos**: all of them under their days, months or years. The date is the one of the camera, else the one in the
  file name (`IMG_20260704_101112`, `Screenshot 2026-07-04`, `IMG-20260704-WA0001`), else the one of the file.
- **Favourites** (F), **stars** (1 to 5), **tags** (T) and descriptions of your own.
- **Groups** that the gallery makes by itself: by name (`Sea 01.jpg`, `Sea 02.jpg`), tags, likeness, event, month,
  year, folder, camera, type (screenshots, chats, camera…) or file format.
- **Copies**: equal files and nearly equal shots. *Choose what to delete* ticks only the files that are equal to the
  last byte, and one of every group always stays.
- **Albums** that you fill by dragging, and albums that fill themselves (*Filter*, *Save as an album that fills itself*).
- **Search** in names, tags and your descriptions, then in what the pictures show (see below).
- **Albums by content**: you write the names ("sea, dogs, birthday cake"), the gallery proposes the pictures of each one,
  you untick the wrong ones and confirm.

**On the disk** (the real files):

- **Folders on the disk**: the real folders. Pictures dropped on one are moved there.
- **Organise on the disk**: makes real folders out of the groups, or by a rule: year and month, event, name, tag (`{content}`),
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
what goes away goes to the trash of the system. A moved picture keeps its albums, stars and tags, and is not looked at again.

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

New pictures show up after a few seconds.

## Search by content

One model does everything, [SigLIP 2](https://huggingface.co/google/siglip2-base-patch32-256): it turns pictures and words
of many languages into numbers that can be compared.

1. **Once per picture**, in the background at the lowest priority, the indexer looks at it and keeps 768
   numbers. It goes on from where it stopped, and waits while on battery or when the memory is not enough.
2. **When you search**, only your words are turned into numbers and compared with those that are there. No picture is
   opened.

The numbers are not in the picture files: they are in `library.sight`, next to the library, 768 bytes per picture. They
follow a file that is moved or renamed, and are made again when the picture changes.

Measured on an old laptop processor (i3-5005U, two cores): 0.6 seconds to look at a picture, so 10,000 take about two hours,
once. A search takes 0.7 seconds for the words, plus 0.03 seconds for the comparison with 10,000 pictures, 0.3 with 100,000 and
2.6 with a million. On 160 photos and 91 searches in Italian it found 60 % of the right pictures, and 56 % of what it showed was
right.

It makes mistakes: the results are in order, the most likely first, and pictures that only resemble what you wrote can
be among them. The text inside pictures is not read on purpose: a screenshot is not found by a sentence in it.

## In the files

Your descriptions, tags and stars are written in the metadata of the file (XMP, and EXIF or IPTC where other programs look
for them), if *Settings, Search by content* does not say otherwise. Who gets the photo gets them too; *Export copies*
leaves them out. BMP files, files of other users and hard-linked files are not changed.

Descriptions made by versions before 3.0 stay in the files where they were written, but are not used any more.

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
| `sk_images/indexer.py` | finds the pictures and looks at them |
| `sk_images/sight.py` | search by content: the model, the numbers of the pictures |
| `sk_images/metadata.py` | the words of the user inside the file (ExifTool) |
| `sk_images/library.py`, `similar.py` | archive, search, albums; similarity |
| `sk_images/skai_settings.py` | copy of the module of [skai_manager](https://github.com/Endrx2008/skai_manager): do not edit it here |
| `tests/` | `python3 -m unittest discover tests` |

## License

GPL-3.0-or-later, see [LICENSE](LICENSE). © 2026 Enrico Miot (EndrX), founder and maintainer of Skorpion OS.
The model is SigLIP 2 by Google (Apache-2.0), in the ONNX files published by [Immich](https://huggingface.co/immich-app);
its engine is [ONNX Runtime](https://onnxruntime.ai) (MIT).
