"""NobuSketch - scarica modelli da Sketchfab (uno o una lista intera),
nel formato scelto, col nome scelto, nella cartella scelta.

Usa l'API ufficiale di Sketchfab (serve il token del tuo account) e quindi
scarica solo i modelli che l'autore ha reso scaricabili. Le conversioni
(FBX, OBJ, STL, ...) le fa Blender in background.
"""
import base64
import ctypes
import ctypes.wintypes
import json
import os
import queue
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import webbrowser
import zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import urlparse

import tkinter as tk
from tkinter import filedialog, messagebox, ttk

import customtkinter as ctk
import requests

APP = "NobuSketch"
VERSIONE = "1.0"
API = "https://api.sketchfab.com/v3"
CONF_DIR = Path(os.environ.get("APPDATA", str(Path.home()))) / APP
CONF = CONF_DIR / "config.json"
QUI = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
SCRIPT_BLENDER = QUI / "converti_blender.py"

# etichetta -> (chiave, estensione, piu' file?)
FORMATI = {
    "GLB (consigliato)": ("glb", ".glb", False),
    "glTF (cartella con .bin e texture)": ("gltf", ".gltf", True),
    "FBX (texture incluse)": ("fbx", ".fbx", False),
    "OBJ (cartella con texture)": ("obj", ".obj", True),
    "STL (stampa 3D)": ("stl", ".stl", False),
    "PLY": ("ply", ".ply", False),
    "USD (cartella)": ("usd", ".usd", True),
    "USDZ (Apple)": ("usdz", ".usdz", False),
    "BLEND (Blender)": ("blend", ".blend", False),
    "Originale dell'autore (zip)": ("source", "", False),
}
TEXTURE = {"Originali": 0, "Max 4096": 4096, "Max 2048": 2048, "Max 1024": 1024, "Max 512": 512}
ESISTE = ["Aggiungi un numero", "Salta", "Sovrascrivi"]

EST_3D = r"(?:glb|gltf|fbx|obj|stl|ply|usdz?|blend|zip|dae|3ds|abc)"
RE_URL = re.compile(r"(?:https?://)?(?:www\.)?sketchfab\.com/\S+", re.I)
RE_UID = re.compile(r"[0-9a-f]{32}", re.I)
RE_FILE = re.compile(r"^\S+\." + EST_3D + r"$", re.I)
RE_PAROLA = re.compile(r"^[\w\-.]+$", re.U)

TOKEN_PAGINA = "https://sketchfab.com/settings/password"


# ---------------------------------------------------------------- utilita'
class _BLOB(ctypes.Structure):
    _fields_ = [("cbData", ctypes.wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]


def _dpapi(dati: bytes, proteggi: bool) -> bytes:
    """Cifra/decifra col DPAPI di Windows (legato al tuo utente Windows)."""
    crypt32 = ctypes.windll.crypt32
    kernel32 = ctypes.windll.kernel32
    kernel32.LocalFree.argtypes = [ctypes.c_void_p]
    buf = ctypes.create_string_buffer(dati, len(dati))
    entrata = _BLOB(len(dati), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char)))
    uscita = _BLOB()
    f = crypt32.CryptProtectData if proteggi else crypt32.CryptUnprotectData
    if not f(ctypes.byref(entrata), None, None, None, None, 0, ctypes.byref(uscita)):
        raise OSError("DPAPI non disponibile")
    try:
        return ctypes.string_at(uscita.pbData, uscita.cbData)
    finally:
        kernel32.LocalFree(ctypes.cast(uscita.pbData, ctypes.c_void_p))


def cifra_token(t: str) -> str:
    if not t:
        return ""
    try:
        return "dpapi:" + base64.b64encode(_dpapi(t.encode(), True)).decode()
    except Exception:
        return "plain:" + t


def decifra_token(s: str) -> str:
    if not s:
        return ""
    try:
        if s.startswith("dpapi:"):
            return _dpapi(base64.b64decode(s[6:]), False).decode()
        if s.startswith("plain:"):
            return s[6:]
    except Exception:
        pass
    return ""


def pulisci_nome(s: str) -> str:
    s = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "", s or "").strip().rstrip(". ")
    s = re.sub(r"\s+", " ", s)
    return s[:120]


def togli_estensione(nome: str) -> str:
    return re.sub(r"\." + EST_3D + r"$", "", nome, flags=re.I)


def leggi_lista(testo: str):
    """Trova i link Sketchfab in un testo e il nome da dare a ciascuno.

    Capisce:
      - le liste del gioco: riga "gatto.glb   titolo..." e sotto la riga col link
      - "nome  link", "link  nome", "nome.glb link", "nome;link"
      - un link per riga senza nome (si usera' il titolo del modello)
    Ritorna una lista di (uid, nome_o_None, link).
    """
    voci = []
    nome_prec = None
    for riga in testo.splitlines():
        r = riga.strip()
        if not r:
            nome_prec = None
            continue
        urls = RE_URL.findall(r)
        if not urls:
            primo = r.split()[0].strip(";,")
            nome_prec = primo if RE_FILE.match(primo) else None
            continue
        resto = [t.strip(";,|\t") for t in RE_URL.sub(" ", r).replace(";", " ").split()]
        resto = [t for t in resto if t]
        for u in urls:
            u = u.rstrip(").,;]>\"'")
            uids = RE_UID.findall(u)
            if not uids:
                continue
            nome = next((t for t in resto if RE_FILE.match(t)), None)
            if not nome and len(urls) == 1 and len(resto) == 1 and RE_PAROLA.match(resto[0]):
                nome = resto[0]
            if not nome and nome_prec:
                nome = nome_prec
            if nome:
                nome = pulisci_nome(togli_estensione(nome)) or None
            link = u if u.lower().startswith("http") else "https://" + u
            voci.append((uids[-1].lower(), nome, link))
        nome_prec = None
    return voci


def trova_blender() -> str:
    candidati = []
    for base in (os.environ.get("ProgramFiles", r"C:\Program Files"),
                 os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")):
        bf = Path(base) / "Blender Foundation"
        if bf.is_dir():
            candidati += list(bf.glob("*/blender.exe"))
        steam = Path(base) / "Steam" / "steamapps" / "common" / "Blender" / "blender.exe"
        if steam.is_file():
            candidati.append(steam)

    def versione(p):
        return [int(x) for x in re.findall(r"\d+", p.parent.name)] or [0]

    candidati.sort(key=versione, reverse=True)
    if candidati:
        return str(candidati[0])
    w = shutil.which("blender")
    return w or ""


def dimensione(n) -> str:
    if not n:
        return ""
    n = float(n)
    for u in ("B", "KB", "MB", "GB"):
        if n < 1024:
            return f"{n:.0f} {u}" if u == "B" else f"{n:.1f} {u}"
        n /= 1024
    return f"{n:.1f} TB"


class TokenErrato(Exception):
    pass


class Interrotto(Exception):
    pass


class Saltato(Exception):
    pass


# ---------------------------------------------------------------- app
class App(ctk.CTk):
    def __init__(self):
        super().__init__()
        ctk.set_appearance_mode("dark")
        ctk.set_default_color_theme("blue")
        self.title(f"{APP} {VERSIONE} - scarica modelli da Sketchfab")
        self.geometry("1180x720")
        self.minsize(980, 600)
        icona = QUI / "icona.ico"
        if icona.is_file():
            # customtkinter mette la sua icona dopo ~200 ms: la mia va messa dopo
            self.after(300, lambda: self.iconbitmap(str(icona)))

        self.ui_coda = queue.Queue()
        self.voci = {}          # iid -> dict
        self.ordine = []        # iid in ordine
        self.lavoro = None
        self.ferma = threading.Event()
        self.info_pool = ThreadPoolExecutor(max_workers=4)
        self.conf = self._carica_conf()

        self._costruisci()
        self._applica_conf()
        self.protocol("WM_DELETE_WINDOW", self._chiudi)
        self.after(80, self._svuota_ui)

    # ---------------- configurazione
    def _carica_conf(self):
        try:
            return json.loads(CONF.read_text(encoding="utf-8"))
        except Exception:
            return {}

    def _salva_conf(self):
        c = {
            "token": cifra_token(self.e_token.get().strip()),
            "cartella": self.e_cartella.get().strip(),
            "formato": self.v_formato.get(),
            "texture": self.v_texture.get(),
            "esiste": self.v_esiste.get(),
            "crediti": bool(self.v_crediti.get()),
            "blender": self.blender,
            "coda": [
                {k: v[k] for k in ("uid", "nome", "link", "titolo", "autore", "licenza", "stato")}
                for v in (self.voci[i] for i in self.ordine)
            ],
        }
        try:
            CONF_DIR.mkdir(parents=True, exist_ok=True)
            CONF.write_text(json.dumps(c, indent=1, ensure_ascii=False), encoding="utf-8")
        except Exception as e:
            print("config non salvata:", e)

    def _applica_conf(self):
        c = self.conf
        tok = decifra_token(c.get("token", ""))
        if tok:
            self.e_token.insert(0, tok)
            self.l_token.configure(text="Token salvato (premi Verifica per controllarlo)")
        self.e_cartella.insert(0, c.get("cartella") or str(Path.home() / "Downloads" / "Sketchfab"))
        if c.get("formato") in FORMATI:
            self.v_formato.set(c["formato"])
        if c.get("texture") in TEXTURE:
            self.v_texture.set(c["texture"])
        if c.get("esiste") in ESISTE:
            self.v_esiste.set(c["esiste"])
        self.v_crediti.set(1 if c.get("crediti", True) else 0)
        b = c.get("blender") or ""
        self.blender = b if b and Path(b).is_file() else trova_blender()
        self._mostra_blender()
        for v in c.get("coda", []):
            stato = v.get("stato") or "In coda"
            if not stato.startswith(("Fatto", "Saltato", "Errore", "Non scaricabile")):
                stato = "In coda"
            self._aggiungi(v["uid"], v.get("nome"), v.get("link"), info={
                "titolo": v.get("titolo", ""), "autore": v.get("autore", ""),
                "licenza": v.get("licenza", ""), "stato": stato})

    # ---------------- interfaccia
    def _costruisci(self):
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(3, weight=1)

        testa = ctk.CTkFrame(self, fg_color="transparent")
        testa.grid(row=0, column=0, sticky="ew", padx=16, pady=(14, 4))
        ctk.CTkLabel(testa, text="NobuSketch", font=ctk.CTkFont(size=26, weight="bold")).pack(side="left")
        ctk.CTkLabel(testa, text="   incolla i link, scegli formato, nome e cartella, poi Scarica tutto",
                     text_color="gray70").pack(side="left", pady=(8, 0))

        # token
        ft = ctk.CTkFrame(self)
        ft.grid(row=1, column=0, sticky="ew", padx=16, pady=6)
        ft.grid_columnconfigure(1, weight=1)
        ctk.CTkLabel(ft, text="Token API Sketchfab").grid(row=0, column=0, padx=(12, 8), pady=10)
        self.e_token = ctk.CTkEntry(ft, show="\u2022", placeholder_text="incolla qui il token del tuo account")
        self.e_token.grid(row=0, column=1, sticky="ew", pady=10)
        self.b_mostra = ctk.CTkButton(ft, text="Mostra", width=70, command=self._mostra_token)
        self.b_mostra.grid(row=0, column=2, padx=4)
        ctk.CTkButton(ft, text="Verifica", width=80, command=self._verifica_token).grid(row=0, column=3, padx=4)
        ctk.CTkButton(ft, text="Dove lo trovo?", width=110, fg_color="gray30", hover_color="gray40",
                      command=self._aiuto_token).grid(row=0, column=4, padx=(4, 12))
        self.l_token = ctk.CTkLabel(ft, text="Serve una volta sola: viene salvato cifrato sul PC.",
                                    text_color="gray65")
        self.l_token.grid(row=1, column=0, columnspan=5, sticky="w", padx=12, pady=(0, 8))

        # aggiunta
        fa = ctk.CTkFrame(self)
        fa.grid(row=2, column=0, sticky="ew", padx=16, pady=6)
        fa.grid_columnconfigure(0, weight=3)
        fa.grid_columnconfigure(1, weight=1)
        self.e_link = ctk.CTkEntry(fa, placeholder_text="Link del modello Sketchfab (https://sketchfab.com/3d-models/...)")
        self.e_link.grid(row=0, column=0, sticky="ew", padx=(12, 6), pady=10)
        self.e_nome = ctk.CTkEntry(fa, placeholder_text="Nome del file (facoltativo)")
        self.e_nome.grid(row=0, column=1, sticky="ew", padx=6, pady=10)
        ctk.CTkButton(fa, text="Aggiungi", width=90, command=self._aggiungi_da_campo).grid(row=0, column=2, padx=6)
        ctk.CTkButton(fa, text="Carica lista...", width=110, command=self._carica_lista).grid(row=0, column=3, padx=6)
        ctk.CTkButton(fa, text="Incolla lista", width=100, command=self._incolla_lista).grid(row=0, column=4, padx=(6, 12))
        self.e_link.bind("<Return>", lambda e: self._aggiungi_da_campo())
        self.e_nome.bind("<Return>", lambda e: self._aggiungi_da_campo())

        # coda
        fc = ctk.CTkFrame(self)
        fc.grid(row=3, column=0, sticky="nsew", padx=16, pady=6)
        fc.grid_columnconfigure(0, weight=1)
        fc.grid_rowconfigure(0, weight=1)
        st = ttk.Style(self)
        st.theme_use("clam")
        st.configure("Treeview", background="#232323", fieldbackground="#232323", foreground="#e6e6e6",
                     rowheight=27, borderwidth=0, font=("Segoe UI", 10))
        st.configure("Treeview.Heading", background="#303030", foreground="#f0f0f0", relief="flat",
                     font=("Segoe UI", 10, "bold"))
        st.map("Treeview.Heading", background=[("active", "#3a3a3a")])
        st.map("Treeview", background=[("selected", "#1f6aa5")], foreground=[("selected", "white")])
        colonne = ("nome", "titolo", "autore", "licenza", "stato")
        self.tree = ttk.Treeview(fc, columns=colonne, show="headings", selectmode="extended")
        for c, t, w in (("nome", "Nome file", 190), ("titolo", "Modello", 330), ("autore", "Autore", 150),
                        ("licenza", "Licenza", 140), ("stato", "Stato", 230)):
            self.tree.heading(c, text=t)
            self.tree.column(c, width=w, minwidth=60, stretch=(c in ("titolo", "stato")))
        self.tree.tag_configure("ok", foreground="#7ddc7d")
        self.tree.tag_configure("err", foreground="#ff7b7b")
        self.tree.tag_configure("run", foreground="#ffd36b")
        self.tree.tag_configure("skip", foreground="#9a9a9a")
        self.tree.grid(row=0, column=0, sticky="nsew", padx=(8, 0), pady=8)
        sb = ctk.CTkScrollbar(fc, command=self.tree.yview)
        sb.grid(row=0, column=1, sticky="ns", pady=8, padx=(0, 4))
        self.tree.configure(yscrollcommand=sb.set)
        self.tree.bind("<Double-1>", lambda e: self._rinomina())
        self.tree.bind("<Delete>", lambda e: self._rimuovi())
        self.tree.bind("<F2>", lambda e: self._rinomina())

        fb = ctk.CTkFrame(fc, fg_color="transparent")
        fb.grid(row=1, column=0, columnspan=2, sticky="ew", padx=8, pady=(0, 8))
        for testo, cmd in (("Rinomina", self._rinomina), ("Rimuovi", self._rimuovi),
                           ("Togli i completati", self._togli_completati), ("Svuota", self._svuota),
                           ("Riprova errori", self._riprova_errori), ("Apri pagina", self._apri_pagina)):
            ctk.CTkButton(fb, text=testo, width=40, height=28, fg_color="gray30", hover_color="gray40",
                          command=cmd).pack(side="left", padx=(0, 6))
        self.l_conta = ctk.CTkLabel(fb, text="", text_color="gray65")
        self.l_conta.pack(side="right")

        # opzioni
        fo = ctk.CTkFrame(self)
        fo.grid(row=4, column=0, sticky="ew", padx=16, pady=6)
        fo.grid_columnconfigure(1, weight=1)
        ctk.CTkLabel(fo, text="Formato").grid(row=0, column=0, padx=(12, 8), pady=(10, 4), sticky="w")
        riga = ctk.CTkFrame(fo, fg_color="transparent")
        riga.grid(row=0, column=1, columnspan=3, sticky="w", pady=(10, 4))
        self.v_formato = ctk.StringVar(value=next(iter(FORMATI)))
        ctk.CTkOptionMenu(riga, variable=self.v_formato, values=list(FORMATI), width=270,
                          command=lambda _: self._mostra_blender()).pack(side="left")
        ctk.CTkLabel(riga, text="   Texture").pack(side="left")
        self.v_texture = ctk.StringVar(value="Originali")
        ctk.CTkOptionMenu(riga, variable=self.v_texture, values=list(TEXTURE), width=120,
                          command=lambda _: self._mostra_blender()).pack(side="left", padx=6)
        ctk.CTkLabel(riga, text="   Se il file esiste").pack(side="left")
        self.v_esiste = ctk.StringVar(value=ESISTE[0])
        ctk.CTkOptionMenu(riga, variable=self.v_esiste, values=ESISTE, width=170).pack(side="left", padx=6)
        self.v_crediti = ctk.IntVar(value=1)
        ctk.CTkCheckBox(riga, text="Scrivi i crediti in CREDITI.txt", variable=self.v_crediti).pack(side="left", padx=(14, 0))

        ctk.CTkLabel(fo, text="Cartella").grid(row=1, column=0, padx=(12, 8), pady=4, sticky="w")
        self.e_cartella = ctk.CTkEntry(fo)
        self.e_cartella.grid(row=1, column=1, sticky="ew", pady=4)
        ctk.CTkButton(fo, text="Sfoglia...", width=90, command=self._scegli_cartella).grid(row=1, column=2, padx=6)
        ctk.CTkButton(fo, text="Apri", width=60, fg_color="gray30", hover_color="gray40",
                      command=self._apri_cartella).grid(row=1, column=3, padx=(0, 12))
        self.l_blender = ctk.CTkLabel(fo, text="", text_color="gray65", anchor="w")
        self.l_blender.grid(row=2, column=0, columnspan=3, sticky="w", padx=12, pady=(0, 8))
        ctk.CTkButton(fo, text="Blender...", width=60, fg_color="gray30", hover_color="gray40",
                      command=self._scegli_blender).grid(row=2, column=3, padx=(0, 12), pady=(0, 8))

        # avvio
        fs = ctk.CTkFrame(self, fg_color="transparent")
        fs.grid(row=5, column=0, sticky="ew", padx=16, pady=(6, 14))
        fs.grid_columnconfigure(0, weight=1)
        self.l_stato = ctk.CTkLabel(fs, text="Pronto.", anchor="w")
        self.l_stato.grid(row=0, column=0, sticky="ew")
        self.barra = ctk.CTkProgressBar(fs)
        self.barra.set(0)
        self.barra.grid(row=1, column=0, sticky="ew", pady=(4, 0))
        self.b_via = ctk.CTkButton(fs, text="Scarica tutto", width=170, height=42,
                                   font=ctk.CTkFont(size=15, weight="bold"), command=self._avvia)
        self.b_via.grid(row=0, column=1, rowspan=2, padx=(14, 6))
        self.b_ferma = ctk.CTkButton(fs, text="Ferma", width=90, height=42, state="disabled",
                                     fg_color="#8a2f2f", hover_color="#a33a3a", command=self._ferma)
        self.b_ferma.grid(row=0, column=2, rowspan=2)

    # ---------------- helper UI
    def ui(self, f, *a):
        self.ui_coda.put((f, a))

    def _svuota_ui(self):
        try:
            while True:
                f, a = self.ui_coda.get_nowait()
                try:
                    f(*a)
                except Exception as e:
                    print("errore UI:", e)
        except queue.Empty:
            pass
        self.after(80, self._svuota_ui)

    def _mostra_token(self):
        if self.e_token.cget("show"):
            self.e_token.configure(show="")
            self.b_mostra.configure(text="Nascondi")
        else:
            self.e_token.configure(show="\u2022")
            self.b_mostra.configure(text="Mostra")

    def _aiuto_token(self):
        messagebox.showinfo(
            "Token API Sketchfab",
            "1. Accedi a Sketchfab col tuo account.\n"
            "2. Vai in Impostazioni > Password & API (si apre ora nel browser).\n"
            "3. Copia il valore 'API Token' e incollalo qui.\n\n"
            "Il token permette di scaricare solo i modelli che l'autore ha reso scaricabili, "
            "come il pulsante 'Download 3D Model' del sito. Non condividerlo con nessuno.")
        webbrowser.open(TOKEN_PAGINA)

    def _verifica_token(self):
        tok = self.e_token.get().strip()
        if not tok:
            self.l_token.configure(text="Incolla prima il token.", text_color="#ff7b7b")
            return
        self.l_token.configure(text="Controllo...", text_color="gray65")

        def lavora():
            try:
                r = requests.get(API + "/me", headers={"Authorization": "Token " + tok}, timeout=20)
                if r.status_code == 200:
                    d = r.json()
                    testo = f"Token valido: account {d.get('displayName') or d.get('username')}"
                    self.ui(lambda: self.l_token.configure(text=testo, text_color="#7ddc7d"))
                    self.ui(self._salva_conf)
                elif r.status_code == 401:
                    self.ui(lambda: self.l_token.configure(text="Token non valido.", text_color="#ff7b7b"))
                else:
                    self.ui(lambda: self.l_token.configure(text=f"Risposta strana da Sketchfab ({r.status_code}).",
                                                           text_color="#ff7b7b"))
            except Exception as e:
                self.ui(lambda: self.l_token.configure(text=f"Connessione fallita: {e}", text_color="#ff7b7b"))

        threading.Thread(target=lavora, daemon=True).start()

    def _mostra_blender(self):
        chiave = FORMATI[self.v_formato.get()][0]
        serve = chiave not in ("glb", "gltf", "usdz", "source") or (
            TEXTURE[self.v_texture.get()] and chiave in ("glb", "gltf"))
        if self.blender:
            t = f"Conversioni con Blender: {self.blender}"
            col = "gray65"
        else:
            t = "Blender non trovato: senza Blender puoi scaricare solo GLB, glTF, USDZ e l'originale."
            col = "#ff7b7b" if serve else "gray65"
        if serve and self.blender:
            t += "   (questo formato passa da Blender: qualche secondo in piu' a modello)"
        self.l_blender.configure(text=t, text_color=col)

    def _scegli_blender(self):
        p = filedialog.askopenfilename(title="Dov'e' blender.exe?", filetypes=[("Blender", "blender.exe"), ("exe", "*.exe")])
        if p:
            self.blender = p
            self._mostra_blender()
            self._salva_conf()

    def _scegli_cartella(self):
        p = filedialog.askdirectory(title="Dove salvo i modelli?", initialdir=self.e_cartella.get() or None)
        if p:
            self.e_cartella.delete(0, "end")
            self.e_cartella.insert(0, os.path.normpath(p))
            self._salva_conf()

    def _apri_cartella(self):
        p = Path(self.e_cartella.get().strip())
        p.mkdir(parents=True, exist_ok=True)
        os.startfile(str(p))

    def _conta(self):
        n = len(self.ordine)
        fatti = sum(1 for i in self.ordine if self.voci[i]["stato"].startswith("Fatto"))
        err = sum(1 for i in self.ordine if self.voci[i]["stato"].startswith(("Errore", "Non scaricabile")))
        t = f"{n} modelli in lista   |   {fatti} fatti"
        if err:
            t += f"   |   {err} con errori"
        self.l_conta.configure(text=t)

    # ---------------- coda
    def _riga(self, iid):
        v = self.voci[iid]
        s = v["stato"]
        tag = ("ok" if s.startswith("Fatto") else "err" if s.startswith(("Errore", "Non scaricabile"))
               else "skip" if s.startswith("Saltato") else "run" if s not in ("In coda", "") else "")
        self.tree.item(iid, values=(v["nome"] or "(dal titolo)", v["titolo"], v["autore"], v["licenza"], s),
                       tags=(tag,) if tag else ())

    def _aggiungi(self, uid, nome, link, info=None):
        for i in self.ordine:
            v = self.voci[i]
            if v["uid"] == uid and (v["nome"] or "") == (nome or ""):
                if v["stato"].startswith(("Fatto", "Saltato", "Errore")) and not self.lavoro:
                    v["stato"] = "In coda"   # riaggiunto: lo riscarico (magari in un altro formato)
                    self._riga(i)
                    self._conta()
                    return True
                return False
        iid = self.tree.insert("", "end", values=("", "", "", "", ""))
        v = {"uid": uid, "nome": nome, "link": link or f"https://sketchfab.com/3d-models/{uid}",
             "titolo": "", "autore": "", "licenza": "", "stato": "In coda", "scaricabile": True,
             "username": ""}
        if info:
            v.update(info)
        self.voci[iid] = v
        self.ordine.append(iid)
        self._riga(iid)
        if not v["titolo"]:
            v["titolo"] = "lettura dati..."
            self._riga(iid)
            self.info_pool.submit(self._leggi_info, iid)
        self._conta()
        return True

    def _leggi_info(self, iid):
        v = self.voci.get(iid)
        if not v:
            return
        try:
            r = requests.get(f"{API}/models/{v['uid']}", timeout=25)
            if r.status_code == 404:
                agg = {"titolo": "(modello non trovato)", "stato": "Errore: il link non esiste"}
            else:
                r.raise_for_status()
                d = r.json()
                lic = d.get("license") or {}
                agg = {"titolo": d.get("name") or "", "autore": (d.get("user") or {}).get("displayName") or "",
                       "username": (d.get("user") or {}).get("username") or "",
                       "licenza": lic.get("label") or "", "scaricabile": bool(d.get("isDownloadable")),
                       "link": d.get("viewerUrl") or v["link"]}
                if not agg["scaricabile"]:
                    agg["stato"] = "Non scaricabile (l'autore non lo permette)"
        except Exception as e:
            agg = {"titolo": "(dati non letti)", "_errore": str(e)}

        def applica():
            if iid in self.voci:
                self.voci[iid].update(agg)
                self._riga(iid)
                self._conta()

        self.ui(applica)
        return agg

    def _aggiungi_da_campo(self):
        testo = self.e_link.get().strip()
        nome = pulisci_nome(togli_estensione(self.e_nome.get().strip())) or None
        voci = leggi_lista(testo)
        if not voci:
            if testo:
                messagebox.showwarning(APP, "Non trovo un link Sketchfab valido.\n"
                                            "Deve contenere il codice del modello (32 lettere e numeri), "
                                            "es. https://sketchfab.com/3d-models/gatto-0ab14bf98e754f8d90fe1bf1c84ca66c")
            return
        for uid, n, link in voci:
            self._aggiungi(uid, nome if (nome and len(voci) == 1) else n, link)
        self.e_link.delete(0, "end")
        self.e_nome.delete(0, "end")
        self.e_link.focus_set()

    def _carica_testo(self, testo, origine):
        voci = leggi_lista(testo)
        if not voci:
            messagebox.showwarning(APP, f"Nessun link Sketchfab trovato in {origine}.")
            return 0
        nuovi = sum(1 for uid, n, link in voci if self._aggiungi(uid, n, link))
        con_nome = sum(1 for _, n, _ in voci if n)
        self.l_stato.configure(text=f"Da {origine}: {len(voci)} link trovati ({con_nome} col nome), "
                                    f"{nuovi} aggiunti alla lista.")
        return nuovi

    def _carica_lista(self):
        p = filedialog.askopenfilename(title="Scegli la lista dei modelli",
                                       filetypes=[("Liste", "*.txt *.csv *.md *.html *.htm"), ("Tutti i file", "*.*")])
        if not p:
            return
        dati = Path(p).read_bytes()
        for cod in ("utf-8-sig", "cp1252", "latin-1"):
            try:
                testo = dati.decode(cod)
                break
            except UnicodeDecodeError:
                continue
        if self._carica_testo(testo, Path(p).name):
            cartella = os.path.normpath(str(Path(p).parent))
            if messagebox.askyesno(APP, f"Salvo i modelli nella cartella della lista?\n\n{cartella}\n\n"
                                        f"(No = lascio la cartella attuale: {self.e_cartella.get()})"):
                self.e_cartella.delete(0, "end")
                self.e_cartella.insert(0, cartella)
            self._salva_conf()

    def _incolla_lista(self):
        try:
            testo = self.clipboard_get()
        except tk.TclError:
            testo = ""
        if not testo.strip():
            messagebox.showinfo(APP, "Gli appunti sono vuoti: copia prima la lista (Ctrl+C).")
            return
        self._carica_testo(testo, "appunti")
        self._salva_conf()

    def _selezionati(self):
        return list(self.tree.selection())

    def _rinomina(self):
        sel = self._selezionati()
        if len(sel) != 1:
            if sel:
                messagebox.showinfo(APP, "Seleziona un solo modello da rinominare.")
            return
        iid = sel[0]
        v = self.voci[iid]
        nuovo = chiedi_testo(self, "Rinomina", f"Nome del file per:\n{v['titolo']}",
                             v["nome"] or pulisci_nome(v["titolo"]))
        if nuovo is None:
            return
        v["nome"] = pulisci_nome(togli_estensione(nuovo)) or None
        if v["stato"].startswith(("Fatto", "Saltato")):
            v["stato"] = "In coda"
        self._riga(iid)
        self._salva_conf()

    def _rimuovi(self):
        if self.lavoro:
            return
        for iid in self._selezionati():
            self.tree.delete(iid)
            self.voci.pop(iid, None)
            self.ordine.remove(iid)
        self._conta()

    def _togli_completati(self):
        if self.lavoro:
            return
        for iid in list(self.ordine):
            if self.voci[iid]["stato"].startswith(("Fatto", "Saltato")):
                self.tree.delete(iid)
                self.voci.pop(iid)
                self.ordine.remove(iid)
        self._conta()

    def _svuota(self):
        if self.lavoro or not self.ordine:
            return
        if messagebox.askyesno(APP, "Tolgo tutti i modelli dalla lista? (i file gia' scaricati restano)"):
            self.tree.delete(*self.ordine)
            self.voci.clear()
            self.ordine.clear()
            self._conta()

    def _riprova_errori(self):
        for iid in self.ordine:
            v = self.voci[iid]
            if v["stato"].startswith("Errore"):
                v["stato"] = "In coda"
                self._riga(iid)
        self._conta()

    def _apri_pagina(self):
        for iid in self._selezionati()[:5]:
            webbrowser.open(self.voci[iid]["link"])

    # ---------------- download
    def _avvia(self):
        if self.lavoro:
            return
        tok = self.e_token.get().strip()
        if not tok:
            messagebox.showwarning(APP, "Serve il token API di Sketchfab (premi 'Dove lo trovo?').")
            return
        cartella = self.e_cartella.get().strip()
        if not cartella:
            messagebox.showwarning(APP, "Scegli la cartella dove salvare.")
            return
        da_fare = [i for i in self.ordine if not self.voci[i]["stato"].startswith(("Fatto", "Saltato", "Non scaricabile"))]
        if not da_fare:
            messagebox.showinfo(APP, "Non c'e' niente da scaricare: aggiungi dei link.")
            return
        chiave, est, multi = FORMATI[self.v_formato.get()]
        tex = TEXTURE[self.v_texture.get()]
        serve_blender = chiave not in ("glb", "gltf", "usdz", "source") or (tex and chiave in ("glb", "gltf"))
        if serve_blender and not self.blender:
            messagebox.showwarning(APP, "Per questo formato (o per ridurre le texture) serve Blender.\n"
                                        "Installalo o indicami dov'e' con il pulsante 'Blender...'.")
            return
        opz = {"token": tok, "cartella": Path(cartella), "chiave": chiave, "est": est, "multi": multi,
               "tex": tex, "esiste": self.v_esiste.get(), "crediti": bool(self.v_crediti.get()),
               "blender": self.blender}
        self._salva_conf()
        self.ferma.clear()
        self.b_via.configure(state="disabled")
        self.b_ferma.configure(state="normal")
        self.lavoro = threading.Thread(target=self._lavora, args=(da_fare, opz), daemon=True)
        self.lavoro.start()

    def _ferma(self):
        self.ferma.set()
        self.l_stato.configure(text="Mi fermo appena finisce il passo in corso...")

    def _stato(self, iid, testo, prog=None, generale=None):
        def f():
            if iid in self.voci:
                self.voci[iid]["stato"] = testo
                self._riga(iid)
                self._conta()
            if prog is not None:
                self.barra.set(max(0.0, min(1.0, prog)))
            if generale:
                self.l_stato.configure(text=generale)
        self.ui(f)

    def _lavora(self, da_fare, opz):
        s = requests.Session()
        s.headers["Authorization"] = "Token " + opz["token"]
        s.headers["User-Agent"] = f"{APP}/{VERSIONE}"
        fatti = errori = 0
        totale = len(da_fare)
        for n, iid in enumerate(da_fare, 1):
            if self.ferma.is_set():
                break
            v = self.voci.get(iid)
            if not v:
                continue
            self.ui(self.tree.see, iid)
            pref = f"[{n}/{totale}] "
            try:
                self._uno(s, iid, v, opz, pref)
                fatti += 1
            except Saltato as e:
                self._stato(iid, f"Saltato: {e}")
            except Interrotto:
                self._stato(iid, "In coda")
                break
            except TokenErrato:
                self._stato(iid, "Errore: token non valido")
                self.ui(lambda: messagebox.showerror(APP, "Sketchfab dice che il token non e' valido.\n"
                                                          "Ricopialo da Impostazioni > Password & API."))
                errori += 1
                break
            except Exception as e:
                errori += 1
                self._stato(iid, f"Errore: {e}")
        fine = "Fermato." if self.ferma.is_set() else "Finito."
        fine += f"  Scaricati {fatti} modelli" + (f", {errori} con errori." if errori else ".")

        def chiudi():
            self.lavoro = None
            self.b_via.configure(state="normal")
            self.b_ferma.configure(state="disabled")
            self.l_stato.configure(text=fine)
            self.barra.set(1 if fatti else 0)
            self._salva_conf()
        self.ui(chiudi)

    def _api_download(self, s, uid):
        for tentativo in range(4):
            r = s.get(f"{API}/models/{uid}/download", timeout=30)
            if r.status_code == 200:
                return r.json()
            if r.status_code == 401:
                raise TokenErrato()
            if r.status_code == 429:
                attesa = int(r.headers.get("Retry-After") or 30)
                for _ in range(attesa):
                    if self.ferma.is_set():
                        raise Interrotto()
                    time.sleep(1)
                continue
            try:
                det = r.json().get("detail") or ""
            except Exception:
                det = ""
            if r.status_code == 403:
                raise RuntimeError("Sketchfab non permette il download" + (f" ({det})" if det else ""))
            if r.status_code == 404:
                raise RuntimeError("modello non trovato o non scaricabile")
            raise RuntimeError(f"risposta {r.status_code} {det}".strip())
        raise RuntimeError("troppe richieste: riprova tra qualche minuto")

    def _scarica_file(self, url, dest: Path, iid, pref, nome, dim=None):
        parte = dest.with_name(dest.name + ".part")
        with requests.get(url, stream=True, timeout=60) as r:
            r.raise_for_status()
            tot = int(r.headers.get("Content-Length") or dim or 0)
            preso = 0
            ultimo = 0
            with open(parte, "wb") as f:
                for blocco in r.iter_content(1 << 16):
                    if self.ferma.is_set():
                        f.close()
                        parte.unlink(missing_ok=True)
                        raise Interrotto()
                    f.write(blocco)
                    preso += len(blocco)
                    if time.time() - ultimo > 0.2:
                        ultimo = time.time()
                        frac = preso / tot if tot else 0
                        perc = f"{frac * 100:.0f}% " if tot else ""
                        self._stato(iid, f"Scarico {perc}({dimensione(preso)}"
                                         + (f" di {dimensione(tot)})" if tot else ")"),
                                    prog=frac, generale=f"{pref}Scarico {nome}...")
        os.replace(parte, dest)

    def _nome_libero(self, cartella: Path, nome, est, multi, esiste):
        def percorso(n):
            return cartella / n if multi else cartella / (n + est)
        if not percorso(nome).exists():
            return nome
        if esiste == "Salta":
            raise Saltato("esiste gia'")
        if esiste == "Sovrascrivi":
            p = percorso(nome)
            if p.is_dir():
                shutil.rmtree(p)
            else:
                p.unlink()
            return nome
        k = 2
        while percorso(f"{nome}_{k}").exists():
            k += 1
        return f"{nome}_{k}"

    def _uno(self, s, iid, v, opz, pref):
        if not v["titolo"] or v["titolo"] in ("lettura dati...", "(dati non letti)"):
            agg = self._leggi_info(iid) or {}
            v.update(agg)
        if not v.get("scaricabile", True):
            raise RuntimeError("l'autore non lo rende scaricabile")
        nome = v["nome"] or pulisci_nome(v["titolo"]) or v["uid"]
        cartella = opz["cartella"]
        cartella.mkdir(parents=True, exist_ok=True)
        chiave, est, multi, tex = opz["chiave"], opz["est"], opz["multi"], opz["tex"]

        self._stato(iid, "Chiedo il file a Sketchfab...", prog=0, generale=f"{pref}{nome}")
        info = self._api_download(s, v["uid"])

        if chiave in ("source", "usdz"):
            voce = info.get(chiave) or {}
            if not voce.get("url"):
                raise RuntimeError("l'originale non e' disponibile" if chiave == "source"
                                   else "USDZ non disponibile per questo modello")
            est_vera = est or (Path(urlparse(voce["url"]).path).suffix or ".zip")
            nome = self._nome_libero(cartella, nome, est_vera, False, opz["esiste"])
            finale = cartella / (nome + est_vera)
            self._scarica_file(voce["url"], finale, iid, pref, nome, voce.get("size"))
        elif chiave == "glb" and not tex and (info.get("glb") or {}).get("url"):
            nome = self._nome_libero(cartella, nome, est, False, opz["esiste"])
            finale = cartella / (nome + est)
            self._scarica_file(info["glb"]["url"], finale, iid, pref, nome, info["glb"].get("size"))
        elif chiave == "gltf" and not tex and (info.get("gltf") or {}).get("url"):
            nome = self._nome_libero(cartella, nome, est, True, opz["esiste"])
            finale = cartella / nome
            with tempfile.TemporaryDirectory(prefix="nobusketch_") as tmp:
                zp = Path(tmp) / "m.zip"
                self._scarica_file(info["gltf"]["url"], zp, iid, pref, nome, info["gltf"].get("size"))
                self._stato(iid, "Estraggo...")
                fuori = Path(tmp) / "x"
                estrai_zip(zp, fuori)
                scena = trova_gltf(fuori)
                radice = scena.parent
                scena.rename(radice / (nome + ".gltf"))
                shutil.move(str(radice), str(finale))
            finale = finale / (nome + ".gltf")
        else:
            # conversione (o riduzione texture) con Blender
            with tempfile.TemporaryDirectory(prefix="nobusketch_") as tmp:
                tmp = Path(tmp)
                if (info.get("glb") or {}).get("url"):
                    entrata = tmp / "m.glb"
                    self._scarica_file(info["glb"]["url"], entrata, iid, pref, nome, info["glb"].get("size"))
                elif (info.get("gltf") or {}).get("url"):
                    zp = tmp / "m.zip"
                    self._scarica_file(info["gltf"]["url"], zp, iid, pref, nome, info["gltf"].get("size"))
                    estrai_zip(zp, tmp / "x")
                    entrata = trova_gltf(tmp / "x")
                else:
                    raise RuntimeError("Sketchfab non offre ne' GLB ne' glTF per questo modello")
                nome = self._nome_libero(cartella, nome, est, multi, opz["esiste"])
                uscita_tmp = tmp / "out" / (nome + est)
                self._stato(iid, f"Converto in {chiave.upper()} con Blender...", prog=1,
                            generale=f"{pref}Converto {nome}...")
                self._blender(opz["blender"], entrata, uscita_tmp, chiave, tex)
                if multi:
                    finale_dir = cartella / nome
                    shutil.move(str(uscita_tmp.parent), str(finale_dir))
                    finale = finale_dir / (nome + est)
                else:
                    finale = cartella / (nome + est)
                    shutil.move(str(uscita_tmp), str(finale))

        if opz["crediti"]:
            self._scrivi_crediti(cartella, finale, v)
        self._stato(iid, f"Fatto: {finale.name}", prog=1, generale=f"{pref}{nome} salvato.")

    def _blender(self, exe, entrata, uscita, chiave, tex):
        cmd = [exe, "-b", "--factory-startup", "--python", str(SCRIPT_BLENDER), "--",
               str(entrata), str(uscita), chiave, str(tex)]
        log = Path(tempfile.gettempdir()) / "nobusketch_blender.log"
        with open(log, "w", encoding="utf-8", errors="replace") as fl:
            p = subprocess.Popen(cmd, stdout=fl, stderr=subprocess.STDOUT,
                                 creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            inizio = time.time()
            while p.poll() is None:
                if self.ferma.is_set():
                    p.kill()
                    raise Interrotto()
                if time.time() - inizio > 1800:
                    p.kill()
                    raise RuntimeError("Blender ci mette troppo (oltre 30 minuti)")
                time.sleep(0.3)
        testo = log.read_text(encoding="utf-8", errors="replace")
        if "CONVERSIONE_OK" not in testo or not uscita.exists():
            righe = [r for r in testo.splitlines() if "Error" in r or "error" in r]
            raise RuntimeError("conversione fallita" + (f": {righe[-1][:160]}" if righe else f" (vedi {log})"))

    def _scrivi_crediti(self, cartella: Path, finale: Path, v):
        try:
            rel = finale.relative_to(cartella)
        except ValueError:
            rel = finale.name
        riga = (f"{rel}  |  \"{v['titolo']}\" di {v['autore']}"
                + (f" (@{v['username']})" if v.get("username") else "")
                + f"  |  {v['licenza'] or 'licenza ?'}  |  {v['link']}\n")
        f = cartella / "CREDITI.txt"
        with self._lock_crediti:
            gia = f.read_text(encoding="utf-8") if f.exists() else ""
            if riga not in gia:
                with open(f, "a", encoding="utf-8") as fh:
                    if not gia:
                        fh.write("Modelli scaricati da Sketchfab con NobuSketch (autore e licenza di ognuno)\n\n")
                    fh.write(riga)

    _lock_crediti = threading.Lock()

    def _chiudi(self):
        if self.lavoro and not messagebox.askyesno(APP, "Sto ancora scaricando. Chiudo lo stesso?\n"
                                                        "(i modelli non finiti restano in lista)"):
            return
        self.ferma.set()
        self._salva_conf()
        self.info_pool.shutdown(wait=False, cancel_futures=True)
        self.destroy()


# ---------------------------------------------------------------- zip / gltf
def estrai_zip(zp: Path, dest: Path):
    dest.mkdir(parents=True, exist_ok=True)
    base = dest.resolve()
    with zipfile.ZipFile(zp) as z:
        for m in z.infolist():
            t = (dest / m.filename).resolve()
            if base != t and base not in t.parents:
                continue  # percorso strano nello zip: lo ignoro
            if m.is_dir():
                t.mkdir(parents=True, exist_ok=True)
            else:
                t.parent.mkdir(parents=True, exist_ok=True)
                with z.open(m) as src, open(t, "wb") as out:
                    shutil.copyfileobj(src, out)


def trova_gltf(cartella: Path) -> Path:
    tutti = sorted(cartella.rglob("*.gltf"), key=lambda p: (len(p.parts), p.name != "scene.gltf"))
    if not tutti:
        raise RuntimeError("nello zip non c'e' un file .gltf")
    return tutti[0]


def chiedi_testo(padre, titolo, domanda, iniziale=""):
    """Piccola finestra con un campo gia' compilato."""
    w = ctk.CTkToplevel(padre)
    w.title(titolo)
    w.geometry("440x170")
    w.resizable(False, False)
    w.transient(padre)
    ris = {"v": None}
    ctk.CTkLabel(w, text=domanda, justify="left", wraplength=400).pack(padx=16, pady=(14, 6), anchor="w")
    e = ctk.CTkEntry(w, width=400)
    e.pack(padx=16)
    e.insert(0, iniziale)

    def ok(_=None):
        ris["v"] = e.get()
        w.destroy()

    fb = ctk.CTkFrame(w, fg_color="transparent")
    fb.pack(pady=12)
    ctk.CTkButton(fb, text="OK", width=90, command=ok).pack(side="left", padx=6)
    ctk.CTkButton(fb, text="Annulla", width=90, fg_color="gray30", command=w.destroy).pack(side="left", padx=6)
    e.bind("<Return>", ok)
    e.bind("<Escape>", lambda _: w.destroy())
    w.after(120, lambda: (w.grab_set(), e.focus_set(), e.select_range(0, "end")))
    padre.wait_window(w)
    return ris["v"]


if __name__ == "__main__":
    App().mainloop()
