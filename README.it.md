# sk_images: la galleria di foto di Skorpion OS

La galleria di [Skorpion OS](https://github.com/Endrx2008/skorpion_os): trova tutte le immagini del
computer, SKAI le descrive in poche parole e tu le cerchi per **quello che contengono**, non solo per
nome: "cane", "spiaggia", "cartello rosso". Tutto avviene su questo computer. *English: [README.md](README.md).*

Prima questo repository conteneva sk_files, il pannello SKAI per Nemo: è ancora nella cronologia di git.

## Installazione

```sh
sh install-deps.sh     # PySide6, ExifTool, plugin Qt per WebP, TIFF, HEIC, AVIF (apt o pacman)
sh install.sh          # voce di menu "SKAI Immagini" e indicizzatore a ogni login
```

Per le descrizioni serve un **modello di visione**: si sceglie nella procedura guidata di SKAI, tra i modelli
secondari come quello di embedding, oppure in SKAI Manager (Alt + F9), scheda MODELS. Senza modello la galleria
funziona lo stesso e cerca per nome. Le famiglie sono tre:

| Famiglia | Modelli | Com'è |
|---|---|---|
| Qwen 3.5 | 2B, 4B, 9B (da 1,9 a 6,6 GB) | scrive frasi; vuole un PC recente, meglio con scheda grafica |
| Gemma 4 | E2B, E4B, 12B (da 3,4 a 7,4 GB) | scrive frasi |
| Mirage | 51M (22 MB) | elenca quello che vede, con qualche errore; il più veloce, per PC leggeri |

In SKAI Manager ci sono anche l'interruttore del motore di visione (scheda ON / OFF, separato da Ollama) e la
scelta del modello (scheda APPS). Dopo un cambio di modello: tasto destro sulle foto, *Describe again*.

`sh install.sh --remove` toglie il programma. Per tutti gli utenti: copia la cartella in un posto di root
(es. `/usr/lib/sk_images`) e da lì esegui `sudo sh install.sh --system`.

## La galleria

- **All pictures**: tutte, dalla più recente, ovunque siano.
- **By name**: riunite quando il nome del file inizia allo stesso modo (`Mare 01.jpg`, `Mare 02.jpg`), anche
  se sono in cartelle diverse.
- **Similar**: riunite quando contengono le stesse cose; anche copie e scatti quasi uguali. *Find similar*
  parte da una foto sola.
- **Albums**: li fai tu. Trascina le foto su un album per aggiungerle, trascinale dentro l'album per metterle
  nell'ordine che vuoi. Un album non sposta i file, e una foto spostata o rinominata resta nel suo album.
- **Ricerca**: nomi, descrizioni e testo che si legge nelle foto; "gatti" trova anche "gatto".

## Quali immagini

Tutte quelle della partizione in cui si trova la home (JPEG, PNG, WebP, GIF, TIFF, BMP e, con i plugin,
HEIC, AVIF e JPEG XL), tranne:

- cartelle di sistema (`/usr`, `/var`, `/etc`…) e cartelle nascoste (cache, cestino);
- progetti software (cartelle con `.git`, `node_modules`…) e cartelle con un file `.nomedia`;
- icone: immagini con un lato sotto i 160 pixel;
- le cartelle che nascondi tu (tasto destro, *Hide this folder*).

Le immagini nuove si vedono dopo pochi secondi. La descrizione arriva dopo, una foto alla volta con la
priorità più bassa: con Mirage fino a una ventina di secondi per foto, con le altre famiglie molto di più su un
PC senza scheda grafica, quindi con migliaia di foto la prima volta servono ore o giorni. Riprende da dove era
rimasta, e si ferma a batteria o quando la memoria libera non basta per il modello.

## La descrizione

Al massimo 30 parole, nella lingua del sistema (italiano, inglese, francese, tedesco, spagnolo, olandese,
polacco; altrimenti in inglese), una frase con Qwen e Gemma, un elenco con Mirage
(*Strada: albero ×2, erba verde, cartello rosso; sereno, giorno*). Tutti i modelli a volte sbagliano, quelli
piccoli più spesso.

È scritta **nei metadati del file** (XMP `dc:description`, e EXIF `ImageDescription` in JPEG e TIFF), così la
vedono anche altri programmi. Da sapere:

- chi riceve la foto riceve anche la descrizione; `"write_metadata": false` in
  `~/.config/sk_images/settings.json` la tiene solo su questo computer;
- una descrizione scritta da una persona non viene mai sostituita;
- il testo che si legge nella foto (schermate, documenti) è tenuto a parte e **non** va nel file: serve solo alla
  ricerca qui. A Qwen e Gemma è chiesto di non copiarlo nella frase, ma può capitare che citino una parola;
- i BMP, i file di altri utenti e quelli con hard link non si modificano: la descrizione resta nella galleria.

Descrizioni e album sono in `~/.local/share/sk_images/library.db`, le miniature in `~/.cache/sk_images`.
Altre impostazioni: `"on_battery": true` descrive anche a batteria, `"skip_folders"` è la lista delle cartelle nascoste.

## File

| File | Cos'è |
|---|---|
| `main.py` | avvio: galleria, oppure indicizzatore (`--index`) |
| `sk_images/gallery.py` | la finestra |
| `sk_images/indexer.py` | trova le immagini e le fa descrivere |
| `sk_images/vision.py`, `caption.py` | i modelli; da quello che vedono alla descrizione |
| `sk_images/metadata.py` | la descrizione dentro il file (ExifTool) |
| `sk_images/library.py`, `similar.py` | archivio, ricerca, album; somiglianza |
| `sk_images/skai_vision.py`, `skai_settings.py` | copie dei moduli di [skai_manager](https://github.com/Endrx2008/skai_manager): non modificarle qui |
| `tests/` | `python3 -m unittest discover tests` |

## Licenza

GPL-3.0-or-later, vedi [LICENSE](LICENSE). © 2026 Enrico Miot (EndrX), fondatore e manutentore di Skorpion OS.
Il modello [Mirage](https://huggingface.co/Cactus-Compute/mirage) e il suo motore sono di Cactus Compute (Apache-2.0).
[Qwen 3.5](https://huggingface.co/Qwen) è di Alibaba e [Gemma 4](https://huggingface.co/google) di Google (Apache-2.0);
il loro motore è [llama.cpp](https://github.com/ggml-org/llama.cpp) (MIT).
