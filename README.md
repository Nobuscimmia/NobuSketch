<div align="center">

<img src="icona.png" width="96" alt="NobuSketch icon">

# NobuSketch

**Download Sketchfab models in bulk, in the format, name and folder you want.**
A small Windows app built on the official Sketchfab API.

**English** · [Italiano](README.it.md)

[**⬇ Download for Windows**](../../releases/latest) · [How to use it](#how-to-use-it)

![Version](https://img.shields.io/badge/version-1.0-1F6AA5)
![Python](https://img.shields.io/badge/Python-3.14-3776AB?logo=python&logoColor=white)
![UI](https://img.shields.io/badge/UI-CustomTkinter-1F6AA5)
![Platform](https://img.shields.io/badge/platform-Windows-444)
![Blender](https://img.shields.io/badge/conversions-Blender-E87D0D?logo=blender&logoColor=white)

<img src="docs/screenshot.png" width="860" alt="NobuSketch main window">

</div>

---

## What it is

Sketchfab's download button gives you one model at a time, always with the
same file name. NobuSketch takes a **whole list of links**, downloads every
model one after another and saves it **with the name you chose**, in the
**format** and **folder** you want. It also writes the credits that CC BY
licences require.

It only uses the **official Sketchfab API** with your own account token, so
it downloads exactly what the site's *Download* button would give you: only
models the author made downloadable.

## Features

| | |
|---|---|
| 🔗 **One link or a whole list** | Paste a link, load a text file or paste a list. It understands `name link`, link-only lines (the model's title becomes the name) and lists with the name on one line and the link on the next. |
| 🏷️ **Your file names** | Choose the name for each model, or keep the title. Double-click or F2 to rename. If a file already exists: add a number, skip it or overwrite it. |
| 📦 **Ten formats** | **GLB**, **glTF**, **USDZ** and the author's **original** files come straight from Sketchfab. **FBX**, **OBJ** (with textures), **STL** (3D printing), **PLY**, **USD** and **BLEND** are converted with Blender in the background. |
| 🖼️ **Lighter textures** | Optionally shrink textures to 4096, 2048, 1024 or 512 px. |
| 📝 **Automatic credits** | Adds author, licence and link of each model to `CREDITI.txt`, as CC BY requires. |
| ⏯️ **Resumable queue** | One model at a time with progress. *Stop*, *Retry errors* and *Remove completed* are one click away, and if you close the app the list picks up where it left off. |
| 🔒 **Token kept safe** | Your API token is stored encrypted with Windows DPAPI: only your Windows user can read it. |

## Download & install

1. Download **`NobuSketch.exe`** from the **[Releases](../../releases/latest)** page.
2. Run it: no installation and no Python needed. The exe is not code-signed,
   so Windows may show *"Windows protected your PC"*: click
   **More info → Run anyway**.
3. *(Optional)* Install **[Blender](https://www.blender.org/download/)** for the
   FBX, OBJ, STL, PLY, USD and BLEND formats and for texture resizing.
   NobuSketch finds it on its own in *Program Files*; otherwise use the
   **Blender…** button.

## How to use it

1. **First time:** press **Dove lo trovo?** (*Where do I find it?*). Sketchfab
   opens on *Settings → Password & API*: copy your **API token**, paste it in
   the app and press **Verifica** (*Verify*).
2. **Add models:** paste a link and an optional name, then press **Aggiungi**
   (or Enter), or use **Carica lista…** / **Incolla lista** for a whole list.
3. **Choose** format, textures and folder.
4. Press **Scarica tutto** (*Download all*).

> The interface is in Italian.

Models that are not downloadable are marked and skipped. glTF, OBJ and USD
produce several files, so each one goes in its own folder named after the
model.

## Running from source

```powershell
pip install -r requirements.txt
python nobusketch.py
```

To build the single-file exe with PyInstaller:

```powershell
pyinstaller --onefile --windowed --name NobuSketch --icon icona.ico `
  --collect-data customtkinter `
  --add-data "converti_blender.py;." --add-data "icona.ico;." nobusketch.py
```

| File | What it does |
|---|---|
| `nobusketch.py` | the app: UI, queue, Sketchfab API, list parsing, DPAPI token storage |
| `converti_blender.py` | runs inside headless Blender: imports the GLB and exports the chosen format, resizing textures if asked |
| `LEGGIMI.txt` | short user guide (Italian) |

## Notes

- Respect each model's licence. With the credits option on, NobuSketch keeps
  track of author and licence for you.
- NobuSketch is an independent tool and is not affiliated with or endorsed by
  Sketchfab.

---

<div align="center">
<sub>© 2026 Nobuscimmia. All rights reserved.</sub>
</div>
