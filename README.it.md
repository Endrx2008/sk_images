# sk_images: la galleria di foto di Skorpion OS

La galleria di [Skorpion OS](https://github.com/Endrx2008/skorpion_os): trova tutte le immagini del
computer, SKAI le descrive in poche parole e tu le cerchi per **quello che contengono**, non solo per
nome: "cane", "spiaggia", "cartello rosso". Tutto avviene su questo computer. *English: [README.md](README.md).*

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
scelta del modello (scheda APPS). Dopo un cambio di modello: tasto destro sulle foto, *Descrivi di nuovo*.

`sh install.sh --remove` toglie il programma. Per tutti gli utenti: copia la cartella in un posto di root
(es. `/usr/lib/sk_images`) e da lì esegui `sudo sh install.sh --system`.

## La galleria

Lavora in due modi, e l'elenco a sinistra li tiene separati.

**Solo nella galleria** (nessun file si sposta):

- **Foto**: tutte, sotto i loro giorni, mesi o anni. La data è quella della fotocamera, altrimenti quella nel nome del
  file (`IMG_20260704_101112`, `Schermata del 2026-07-04`, `IMG-20260704-WA0001`), altrimenti quella del file.
- **Preferiti** (F), **stelle** (da 1 a 5), **etichette** (T) e descrizioni tue.
- **Gruppi** che la galleria forma da sola: per nome (`Mare 01.jpg`, `Mare 02.jpg`), contenuto, somiglianza, evento,
  mese, anno, cartella, fotocamera, tipo (schermate, chat, fotocamera…) o formato.
- **Copie**: file uguali e scatti quasi uguali. *Scegli cosa eliminare* spunta solo i file uguali fino all'ultimo byte, e
  uno per gruppo resta sempre.
- **Album** che riempi trascinando, e album che si riempiono da soli (*Filtra*, *Salva come album che si riempie da solo*).
- **Ricerca** in nomi, etichette, descrizioni e testo che si legge nelle immagini; "gatti" trova anche "gatto".

**Sul disco** (i file veri):

- **Cartelle sul disco**: le cartelle vere. Le immagini trascinate su una vengono spostate lì.
- **Organizza sul disco**: crea cartelle vere dai gruppi, oppure con una regola: anno e mese, evento, nome, contenuto,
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
nel cestino del sistema. Un'immagine spostata tiene album, stelle e descrizione.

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

- chi riceve la foto riceve anche la descrizione; *Impostazioni, Descrizioni* può
  tenerla solo su questo computer (anche etichette e stelle), ed *Esporta copie* lascia fuori tutto;
- una descrizione scritta da una persona non viene mai sostituita;
- il testo che si legge nella foto (schermate, documenti) è tenuto a parte e **non** va nel file: serve solo alla
  ricerca qui. A Qwen e Gemma è chiesto di non copiarlo nella frase, ma può capitare che citino una parola;
- i BMP, i file di altri utenti e quelli con hard link non si modificano: la descrizione resta nella galleria.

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
