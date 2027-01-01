# sk_images: la galleria di foto di Skorpion OS

La galleria di [Skorpion OS](https://github.com/Endrx2008/skorpion_os): trova tutte le immagini del
computer e tu le cerchi per **quello che contengono**, non solo per nome: "cane", "spiaggia", "cena in riva al mare",
nella tua lingua. Tutto avviene su questo computer. *English: [README.md](README.md).*

## Installazione

Scarica `sk-images_<versione>_all.deb` dall'[ultima release](https://github.com/Endrx2008/sk_images/releases/latest), poi:

```sh
sudo apt install ./sk-images_*_all.deb
```

Nel menu c'è poi "SKAI Immagini", e l'indicizzatore parte a ogni accesso. Su Arch, o senza il pacchetto:

```sh
sh install-deps.sh     # PySide6, ExifTool, plugin Qt (apt o pacman)
sh install.sh          # voce di menu "SKAI Immagini" e indicizzatore a ogni login
```

La ricerca per contenuto usa il modello di visione di SKAI: lo scarica la procedura guidata o
[SKAI Manager](https://github.com/Endrx2008/skai_manager) (*Modelli*), 1,5 GB, con quello che gli serve per funzionare. La
galleria non scarica niente. Senza il modello funziona e cerca nomi, etichette e descrizioni.

`sh install.sh --remove` toglie il programma. Per tutti gli utenti: copia la cartella in un posto di root
(es. `/usr/lib/sk_images`) e da lì esegui `sudo sh install.sh --system`.

## La galleria

Lavora in due modi, e l'elenco a sinistra li tiene separati.

**Solo nella galleria** (nessun file si sposta):

- **Foto**: tutte, sotto i loro giorni, mesi o anni. La data è quella della fotocamera, altrimenti quella nel nome del
  file (`IMG_20260704_101112`, `Schermata del 2026-07-04`, `IMG-20260704-WA0001`), altrimenti quella del file.
- **Preferiti** (F), **stelle** (da 1 a 5), **etichette** (T) e descrizioni tue.
- **Gruppi** che la galleria forma da sola: per nome (`Mare 01.jpg`, `Mare 02.jpg`), etichette, somiglianza, evento,
  mese, anno, cartella, fotocamera, tipo (schermate, chat, fotocamera…) o formato.
- **Copie**: file uguali e scatti quasi uguali. *Scegli cosa eliminare* spunta solo i file uguali fino all'ultimo byte, e
  uno per gruppo resta sempre.
- **Album** che riempi trascinando, e album che si riempiono da soli (*Filtra*, *Salva come album che si riempie da solo*).
- **Ricerca** in nomi, etichette e descrizioni tue, poi in quello che le immagini mostrano (vedi sotto).
- **Album per contenuto**: scrivi i nomi ("mare, cani, torta di compleanno"), la galleria propone le immagini di ognuno,
  togli la spunta a quelle sbagliate e confermi.

**Sul disco** (i file veri):

- **Cartelle sul disco**: le cartelle vere. Le immagini trascinate su una vengono spostate lì.
- **Organizza sul disco**: crea cartelle vere dai gruppi, oppure con una regola: anno e mese, evento, nome, etichetta (`{content}`),
  fotocamera, tipo, o una tua come `{year}/{camera}`. Sposta, copia o solo rinomina (`{date} {number}`).
- **Importa** da una cartella, una fotocamera o una chiavetta: le immagini che la galleria ha già restano fuori.
- **Cestino**, ed **esportazione** di copie più piccole senza i dati scritti nel file.

### Cosa succede ai file

1. Un'**anteprima** mostra ogni nuova cartella e nome. Le cartelle si possono rinominare o escludere; niente è stato
   ancora toccato.
2. **Controlli**: nomi già presi, file uguali già presenti, permessi, spazio libero, collegamenti, cartelle di sistema.
3. **Confermi** tu.
4. Ogni file è controllato **di nuovo** nel momento in cui si sposta. Nessun file viene mai sovrascritto. Verso un altro
   disco viene copiato, riletto e confrontato, e solo allora l'originale se ne va.
5. Si può **tornare indietro** (Ctrl + Z, o *Operazioni sui file* nel menu), anche dopo un'interruzione a metà.

I file legati a un'immagine (`.xmp`, raw, il video di una foto animata) la seguono. Niente viene eliminato per sempre: va
nel cestino del sistema. Un'immagine spostata tiene album, stelle ed etichette, e non viene guardata di nuovo.

F1 mostra i tasti, Ctrl + , le impostazioni: tema, lingua (italiano, inglese), dove guardare, titoli, clic singolo o
doppio, presentazione, regole per cartelle e nomi, cosa scrivere nei file.

## Quali immagini

Tutte quelle della partizione in cui si trova la home (JPEG, PNG, WebP, GIF, TIFF, BMP e, con i plugin,
HEIC, AVIF e JPEG XL), tranne:

- cartelle di sistema (`/usr`, `/var`, `/etc`…) e cartelle nascoste (cache, cestino);
- progetti software (cartelle con `.git`, `node_modules`…) e cartelle con un file `.nomedia`;
- icone: immagini con un lato sotto i 160 pixel (si può cambiare);
- le cartelle che escludi tu (tasto destro, *Escludi tutta questa cartella*).

*Impostazioni, Libreria* cambia tutto questo: solo alcune cartelle, cartelle in più (altri dischi), un altro lato minimo.

Le immagini nuove si vedono dopo pochi secondi.

## Ricerca per contenuto

Fa tutto un solo modello, [SigLIP 2](https://huggingface.co/google/siglip2-base-patch32-256): trasforma immagini e parole di
molte lingue in numeri che si possono confrontare.

1. **Una volta per immagine**, in sottofondo e con la priorità più bassa, l'indicizzatore la guarda e tiene 768 numeri.
   Riprende da dove era rimasto, e si ferma a batteria o quando la memoria non basta.
2. **Quando cerchi**, solo le tue parole diventano numeri e vengono confrontate con quelli già pronti. Nessuna immagine
   viene aperta.

I numeri non stanno nei file delle immagini: sono in `library.sight`, accanto alla libreria, 768 byte per immagine. Seguono
un file spostato o rinominato, e si rifanno quando l'immagine cambia.

Misurato su un vecchio processore da portatile (i3-5005U, due core): 0,6 secondi per guardare un'immagine, quindi 10.000 ne
richiedono quasi due ore, una volta sola. Una ricerca richiede 0,7 secondi per le parole, più 0,03 secondi per il confronto con
10.000 immagini, 0,3 con 100.000 e 2,6 con un milione. Su 160 foto e 91 ricerche in italiano ha trovato il 60 % delle immagini
giuste, e il 56 % di quello che mostrava era giusto.

Sbaglia: i risultati sono in ordine, prima i più probabili, e tra loro può esserci un'immagine che somiglia soltanto a
quello che hai scritto. Il testo dentro le immagini non viene letto apposta: una schermata non si trova con una sua frase.

## Nei file

Le tue descrizioni, etichette e stelle sono scritte nei metadati del file (XMP, ed EXIF o IPTC dove altri programmi le
cercano), se *Impostazioni, Ricerca per contenuto* non dice altro. Chi riceve la foto riceve anche quelle; *Esporta copie* le
lascia fuori. I BMP, i file di altri utenti e quelli con hard link non si modificano.

Le descrizioni fatte dalle versioni prima della 3.0 restano nei file in cui erano state scritte, ma non si usano più.

Descrizioni, album, etichette, stelle ed elenco delle operazioni sui file sono in
`~/.local/share/sk_images/library.db`, le miniature in `~/.cache/sk_images`, le impostazioni in
`~/.config/sk_images/settings.json`.

## File

| File | Cos'è |
|---|---|
| `main.py` | avvio: galleria, oppure indicizzatore (`--index`) |
| `sk_images/gallery.py` | la finestra |
| `sk_images/grid.py`, `viewer.py` | le miniature; l'immagine aperta e il pannello delle informazioni |
| `sk_images/dialogs.py`, `settings_ui.py` | organizzazione, copie, storico, esportazione; impostazioni |
| `sk_images/grouping.py` | le regole dei gruppi, i filtri, le copie |
| `sk_images/organizer.py` | tutto quello che tocca i file: piano, controlli, spostamento, ripristino |
| `sk_images/i18n.py`, `i18n_it.py` | la lingua della finestra |
| `sk_images/indexer.py` | trova le immagini e le guarda |
| `sk_images/sight.py` | ricerca per contenuto: il modello, i numeri delle immagini |
| `sk_images/metadata.py` | le parole dell'utente dentro il file (ExifTool) |
| `sk_images/library.py`, `similar.py` | archivio, ricerca, album; somiglianza |
| `sk_images/skai_settings.py` | copia del modulo di [skai_manager](https://github.com/Endrx2008/skai_manager): non modificarla qui |
| `tests/` | `python3 -m unittest discover tests` |

## Licenza

GPL-3.0-or-later, vedi [LICENSE](LICENSE). © 2026 Enrico Miot (EndrX), fondatore e manutentore di Skorpion OS.
Il modello è SigLIP 2 di Google (Apache-2.0), nei file ONNX pubblicati da [Immich](https://huggingface.co/immich-app); il suo
motore è [ONNX Runtime](https://onnxruntime.ai) (MIT).
