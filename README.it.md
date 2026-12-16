<div align="center">

<img src="icona.png" width="96" alt="Icona di NobuSketch">

# NobuSketch

**Scarica i modelli di Sketchfab in blocco, nel formato, col nome e nella cartella che vuoi.**
Una piccola app per Windows basata sull'API ufficiale di Sketchfab.

[English](README.md) · **Italiano**

[**⬇ Scarica per Windows**](../../releases/latest) · [Come si usa](#come-si-usa)

![Versione](https://img.shields.io/badge/versione-1.0-1F6AA5)
![Python](https://img.shields.io/badge/Python-3.14-3776AB?logo=python&logoColor=white)
![Interfaccia](https://img.shields.io/badge/interfaccia-CustomTkinter-1F6AA5)
![Piattaforma](https://img.shields.io/badge/piattaforma-Windows-444)
![Blender](https://img.shields.io/badge/conversioni-Blender-E87D0D?logo=blender&logoColor=white)

<img src="docs/screenshot.png" width="860" alt="Finestra principale di NobuSketch">

</div>

---

## Cos'è

Il pulsante di download di Sketchfab scarica un modello alla volta, sempre
con lo stesso nome di file. NobuSketch prende **un'intera lista di link**,
scarica i modelli uno dopo l'altro e li salva **col nome che hai scelto**,
nel **formato** e nella **cartella** che vuoi. In più scrive i crediti che
le licenze CC BY richiedono.

Usa solo l'**API ufficiale di Sketchfab** col token del tuo account, quindi
scarica esattamente quello che ti darebbe il pulsante *Download* del sito:
solo i modelli che l'autore ha reso scaricabili.

## Cosa sa fare

| | |
|---|---|
| 🔗 **Un link o una lista intera** | Incolli un link, carichi un file di testo o incolli una lista. Capisce `nome link`, le righe con solo il link (il nome diventa il titolo del modello) e le liste col nome su una riga e il link sotto. |
| 🏷️ **I nomi che vuoi tu** | Scegli il nome di ogni modello o tieni il titolo. Doppio clic o F2 per rinominare. Se il file c'è già: aggiunge un numero, lo salta o lo sovrascrive. |
| 📦 **Dieci formati** | **GLB**, **glTF**, **USDZ** e i file **originali** dell'autore arrivano direttamente da Sketchfab. **FBX**, **OBJ** (con le texture), **STL** (stampa 3D), **PLY**, **USD** e **BLEND** vengono convertiti con Blender in sottofondo. |
| 🖼️ **Texture più leggere** | A scelta riduce le texture a 4096, 2048, 1024 o 512 px. |
| 📝 **Crediti automatici** | Aggiunge autore, licenza e link di ogni modello in `CREDITI.txt`, come chiede la CC BY. |
| ⏯️ **Coda che riprende** | Un modello alla volta con l'avanzamento. *Ferma*, *Riprova errori* e *Togli i completati* sono a un clic, e se chiudi l'app la lista riparte da dove era rimasta. |
| 🔒 **Token al sicuro** | Il token API viene salvato cifrato con DPAPI di Windows: lo può leggere solo il tuo utente di Windows. |

## Scaricare e installare

1. Scarica **`NobuSketch.exe`** dalla pagina **[Releases](../../releases/latest)**.
2. Aprilo: non serve installarlo e non serve Python. L'exe non ha la firma
   digitale, quindi Windows può mostrare *«PC protetto da Windows»*: clicca
   **Ulteriori informazioni → Esegui comunque**.
3. *(Facoltativo)* Installa **[Blender](https://www.blender.org/download/)**
   per i formati FBX, OBJ, STL, PLY, USD e BLEND e per ridurre le texture.
   NobuSketch lo trova da solo in *Programmi*; altrimenti usa il pulsante
   **Blender…**.

## Come si usa

1. **La prima volta:** premi **Dove lo trovo?**. Si apre Sketchfab su
   *Impostazioni → Password & API*: copia l'**API token**, incollalo nell'app
   e premi **Verifica**.
2. **Aggiungi i modelli:** incolla un link e, se vuoi, un nome, poi premi
   **Aggiungi** (o Invio); oppure usa **Carica lista…** / **Incolla lista**
   per una lista intera.
3. **Scegli** formato, texture e cartella.
4. Premi **Scarica tutto**.

I modelli non scaricabili vengono segnati e saltati. glTF, OBJ e USD sono
fatti di più file, quindi ognuno finisce in una cartella col nome del modello.

## Avviare dal sorgente

```powershell
pip install -r requirements.txt
python nobusketch.py
```

Per creare l'exe in un unico file con PyInstaller:

```powershell
pyinstaller --onefile --windowed --name NobuSketch --icon icona.ico `
  --collect-data customtkinter `
  --add-data "converti_blender.py;." --add-data "icona.ico;." nobusketch.py
```

| File | Cosa fa |
|---|---|
| `nobusketch.py` | l'app: interfaccia, coda, API di Sketchfab, lettura delle liste, token salvato con DPAPI |
| `converti_blender.py` | gira dentro Blender senza finestra: importa il GLB ed esporta nel formato scelto, riducendo le texture se richiesto |
| `LEGGIMI.txt` | breve guida per l'utente |

## Note

- Rispetta la licenza di ogni modello. Con l'opzione dei crediti attiva,
  NobuSketch tiene nota di autore e licenza al posto tuo.
- NobuSketch è uno strumento indipendente, non affiliato né approvato da
  Sketchfab.

---

<div align="center">
<sub>© 2026 Nobuscimmia. Tutti i diritti riservati.</sub>
</div>
