#!/usr/bin/env python3
"""
yugioh_gui.py - Interfaz gráfica para yugioh_print.py

Requisitos:  pip install requests reportlab   (Pillow ya viene con reportlab)
Uso:         python yugioh_gui.py      (debe estar junto a yugioh_print.py)

Flujo:
  1. Pega la lista (o abre un .txt / .ydk) y pulsa "Buscar cartas",
     o busca cartas sueltas por nombre y añádelas con doble clic.
  2. Revisa la tabla: cambia cantidades, elige arte alternativo, mira la vista previa.
  3. Elige hoja / opciones y pulsa "Generar PDF".
     - "Doble cara": añade tras cada hoja una página de dorsos espejada.
     - "Calibrar…": hoja de prueba para ajustar la escala a tu impresora.
"""

import math
import os
import queue
import subprocess
import sys
import threading
import time
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, simpledialog, ttk

import requests
from PIL import Image, ImageTk
from reportlab.lib.pagesizes import A4, letter

from yugioh_print import (API, COLS, HEADERS, ROWS, YDKE_RE, build_backs_pdf,
                          build_calibration_pdf, build_pdf, download_image, find_card,
                          parse_deck_text, prepare_back, scale_from_measure)

CACHE_DIR = Path("card_cache")
CACHE_DIR.mkdir(exist_ok=True)

# --------------------------------------------------------------------------
# Red: sesión que respeta el límite de la API (20 req/s) automáticamente
# --------------------------------------------------------------------------
_api_lock = threading.Lock()
_last_call = [0.0]


def _throttle():
    with _api_lock:
        wait = 0.07 - (time.time() - _last_call[0])
        if wait > 0:
            time.sleep(wait)
        _last_call[0] = time.time()


class ThrottledSession(requests.Session):
    def __init__(self):
        super().__init__()
        self.headers.update(HEADERS)

    def get(self, url, **kw):
        if str(url).startswith(API):
            _throttle()
        return super().get(url, **kw)


# --------------------------------------------------------------------------
# Lógica de datos
# --------------------------------------------------------------------------
def parse_ydk(path: Path, include_side=False):
    """Lee un .ydk (formato de EDOPro/YGOPro/simuladores): lista de passcodes."""
    counts, order, section = {}, [], "main"
    for raw in path.read_text(encoding="utf-8", errors="ignore").splitlines():
        line = raw.strip()
        low = line.lower()
        if low == "#main":
            section = "main"
        elif low == "#extra":
            section = "extra"
        elif low == "!side":
            section = "side"
        elif line.isdigit():
            if section == "side" and not include_side:
                continue
            if line not in counts:
                order.append(line)
                counts[line] = 0
            counts[line] += 1
    return [(i, counts[i]) for i in order]


def _chunks(seq, n):
    for i in range(0, len(seq), n):
        yield seq[i:i + n]


def resolve(session, items, progress):
    """
    items: [(nombre_o_id, cantidad)] -> lista de entradas con la carta resuelta.
    Agrupa las consultas (ids con ',', nombres con '|') para hacer pocas peticiones
    y usa la búsqueda individual/aproximada solo para lo que falte.
    """
    entries = [{"query": q, "qty": n, "card": None, "art": 0, "status": ""}
               for q, n in items]
    ids = [e for e in entries if e["query"].isdigit()]
    names = [e for e in entries if not e["query"].isdigit()]
    by_id, by_name = {}, {}

    for chunk in _chunks(ids, 40):
        try:
            r = session.get(API, params={"id": ",".join(e["query"] for e in chunk)}, timeout=30)
            if r.status_code == 200:
                for card in r.json()["data"]:
                    for i, img in enumerate(card["card_images"]):
                        by_id[str(img["id"])] = (card, i)
                    by_id[str(card["id"])] = (card, 0)
        except requests.RequestException:
            pass

    for chunk in _chunks(names, 20):
        try:
            r = session.get(API, params={"name": "|".join(e["query"] for e in chunk)}, timeout=30)
            if r.status_code == 200:
                for card in r.json()["data"]:
                    by_name[card["name"].lower()] = card
        except requests.RequestException:
            pass

    for done, e in enumerate(entries, 1):
        q = e["query"]
        try:
            if q.isdigit():
                hit = by_id.get(q)
                if hit:
                    e["card"], e["art"] = hit
                else:
                    e["card"] = find_card(session, q)
            else:
                e["card"] = by_name.get(q.lower()) or find_card(session, q)
            time.sleep(0.0)
        except requests.RequestException:
            e["status"] = "✗ error de red"
        if e["card"]:
            exact = q.isdigit() or e["card"]["name"].lower() == q.lower()
            e["status"] = "✓" if exact else "≈ aproximada"
        elif not e["status"]:
            e["status"] = "✗ no encontrada"
        progress(done, len(entries), q)
    return entries


def open_file(path):
    if sys.platform.startswith("win"):
        os.startfile(path)  # noqa
    elif sys.platform == "darwin":
        subprocess.run(["open", str(path)])
    else:
        subprocess.run(["xdg-open", str(path)])


# --------------------------------------------------------------------------
# Interfaz
# --------------------------------------------------------------------------
class App:
    def __init__(self, root):
        self.root = root
        root.title("Yu-Gi-Oh! — Impresor de cartas a escala real")
        root.geometry("1200x800")
        root.minsize(1100, 760)

        self.entries, self.by_iid, self.counter = [], {}, 0
        self.q = queue.Queue()
        self.selected = None
        self.preview_img = None
        self.search_results = []
        self.busy_widgets = []
        self.duplex_widgets = []
        self.back_custom = None  # None = dorso genérico generado

        self.build_ui()
        self.poll()

    # ---------- construcción de la interfaz ----------
    def build_ui(self):
        r = self.root
        r.columnconfigure(1, weight=1)
        r.rowconfigure(0, weight=1)

        # --- Columna izquierda: lista + búsqueda ---
        left = ttk.Frame(r, padding=8)
        left.grid(row=0, column=0, sticky="ns")

        lf = ttk.LabelFrame(left, text="1 · Lista de cartas", padding=6)
        lf.pack(fill="x")
        ttk.Label(lf, wraplength=310, foreground="#555", text=(
            "Una carta por línea:  3 Dark Magician · 2x Raigeki · "
            "Nombre x3 · o el ID. Si el nombre empieza con número, usa «1x 7 Colored Fish».")
        ).pack(anchor="w")
        self.txt = tk.Text(lf, width=40, height=10, wrap="none")
        self.txt.pack(fill="x", pady=4)
        row = ttk.Frame(lf)
        row.pack(fill="x")
        b_open = ttk.Button(row, text="Abrir .txt / .ydk…", command=self.on_open_file)
        b_open.pack(side="left")
        b_find = ttk.Button(row, text="Buscar cartas ▶", command=self.on_resolve_text)
        b_find.pack(side="right")
        b_link = ttk.Button(lf, text="Importar enlace ydke://…", command=self.on_import_ydke)
        b_link.pack(fill="x", pady=(4, 0))
        self.side_var = tk.BooleanVar(value=False)
        ttk.Checkbutton(lf, text="Incluir side deck (.ydk y enlaces)",
                        variable=self.side_var).pack(anchor="w", pady=(4, 0))
        self.busy_widgets += [b_open, b_find, b_link]

        sf = ttk.LabelFrame(left, text="Buscar carta suelta", padding=6)
        sf.pack(fill="both", expand=True, pady=(8, 0))
        row = ttk.Frame(sf)
        row.pack(fill="x")
        self.search_var = tk.StringVar()
        e = ttk.Entry(row, textvariable=self.search_var)
        e.pack(side="left", fill="x", expand=True)
        e.bind("<Return>", lambda _: self.on_search_one())
        ttk.Button(row, text="Buscar", command=self.on_search_one).pack(side="left", padx=(4, 0))
        lb_frame = ttk.Frame(sf)
        lb_frame.pack(fill="both", expand=True, pady=4)
        self.listbox = tk.Listbox(lb_frame, height=8, exportselection=False)
        sb = ttk.Scrollbar(lb_frame, command=self.listbox.yview)
        self.listbox.config(yscrollcommand=sb.set)
        self.listbox.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")
        self.listbox.bind("<Double-1>", self.on_add_from_search)
        ttk.Label(sf, text="Doble clic para añadir (x1)", foreground="#555").pack(anchor="w")

        # --- Centro: tabla ---
        mid = ttk.LabelFrame(r, text="2 · Cartas a imprimir", padding=6)
        mid.grid(row=0, column=1, sticky="nsew", pady=8)
        mid.rowconfigure(0, weight=1)
        mid.columnconfigure(0, weight=1)
        cols = ("qty", "name", "art", "status")
        self.tree = ttk.Treeview(mid, columns=cols, show="headings", selectmode="browse")
        for c, t, w, a in (("qty", "Cant.", 55, "center"), ("name", "Carta", 330, "w"),
                           ("art", "Arte", 60, "center"), ("status", "Estado", 110, "w")):
            self.tree.heading(c, text=t)
            self.tree.column(c, width=w, anchor=a, stretch=(c == "name"))
        vs = ttk.Scrollbar(mid, command=self.tree.yview)
        self.tree.config(yscrollcommand=vs.set)
        self.tree.grid(row=0, column=0, sticky="nsew")
        vs.grid(row=0, column=1, sticky="ns")
        self.tree.bind("<<TreeviewSelect>>", self.on_select)
        self.tree.bind("<Double-1>", lambda _: self.on_set_qty())
        self.tree.bind("<Delete>", lambda _: self.on_remove())
        self.tree.tag_configure("bad", foreground="#b00020")

        row = ttk.Frame(mid)
        row.grid(row=1, column=0, columnspan=2, sticky="ew", pady=(6, 0))
        for text, cmd in (("+1", lambda: self.change_qty(1)), ("−1", lambda: self.change_qty(-1)),
                          ("Cantidad…", self.on_set_qty), ("Quitar", self.on_remove),
                          ("Vaciar", self.on_clear), ("Guardar lista…", self.on_save_list)):
            ttk.Button(row, text=text, command=cmd, width=13 if len(text) > 3 else 5
                       ).pack(side="left", padx=(0, 4))
        self.total_var = tk.StringVar(value="0 cartas · 0 hojas")
        ttk.Label(row, textvariable=self.total_var, font=("TkDefaultFont", 10, "bold")
                  ).pack(side="right")

        # --- Derecha: vista previa ---
        right = ttk.LabelFrame(r, text="Vista previa", padding=8)
        right.grid(row=0, column=2, sticky="ns", padx=8, pady=8)
        self.preview_lbl = ttk.Label(right, text="Selecciona una carta", anchor="center",
                                     width=36)
        self.preview_lbl.pack(pady=(0, 6))
        self.name_var = tk.StringVar()
        ttk.Label(right, textvariable=self.name_var, wraplength=290,
                  font=("TkDefaultFont", 10, "bold")).pack()
        ttk.Label(right, text="Arte alternativo:").pack(anchor="w", pady=(10, 0))
        self.art_cb = ttk.Combobox(right, state="readonly", width=20)
        self.art_cb.pack(anchor="w")
        self.art_cb.state(["disabled"])
        self.art_cb.bind("<<ComboboxSelected>>", self.on_art_change)

        # --- Abajo: opciones y generación ---
        bot = ttk.LabelFrame(r, text="3 · Opciones y PDF", padding=8)
        bot.grid(row=1, column=0, columnspan=3, sticky="ew", padx=8, pady=(0, 8))
        bot.columnconfigure(0, weight=1)
        self.page_var = tk.StringVar(value="A4")
        self.gap_var = tk.StringVar(value="0")
        self.scale_var = tk.StringVar(value="1.0")
        self.crop_var = tk.BooleanVar(value=False)
        self.duplex_var = tk.BooleanVar(value=False)
        self.flip_var = tk.StringVar(value="Borde largo")
        self.back_name_var = tk.StringVar(value="Dorso genérico")
        self.out_var = tk.StringVar(value=str(Path.cwd() / "yugioh_print.pdf"))

        # fila 0: hoja, separación, escala, marcas de corte, calibración
        opts = ttk.Frame(bot)
        opts.grid(row=0, column=0, sticky="ew")
        ttk.Label(opts, text="Hoja:").pack(side="left")
        ttk.Combobox(opts, textvariable=self.page_var, values=["A4", "Carta (Letter)"],
                     state="readonly", width=13).pack(side="left", padx=(4, 12))
        ttk.Label(opts, text="Separación (mm):").pack(side="left")
        ttk.Spinbox(opts, textvariable=self.gap_var, from_=0, to=10, increment=0.5,
                    width=5).pack(side="left", padx=(4, 12))
        ttk.Label(opts, text="Escala:").pack(side="left")
        ttk.Spinbox(opts, textvariable=self.scale_var, from_=0.5, to=1.2, increment=0.01,
                    width=7).pack(side="left", padx=(4, 4))
        ttk.Button(opts, text="Calibrar…", command=self.on_calibrate, width=10
                   ).pack(side="left", padx=(0, 12))
        ttk.Checkbutton(opts, text="Marcas de corte", variable=self.crop_var
                        ).pack(side="left")

        # fila 1: dorso (siempre disponible) + hoja aparte con 9 dorsos
        bk = ttk.Frame(bot)
        bk.grid(row=1, column=0, sticky="ew", pady=(8, 0))
        ttk.Label(bk, text="Dorso:").pack(side="left")
        ttk.Label(bk, textvariable=self.back_name_var, width=18, foreground="#444"
                  ).pack(side="left", padx=(4, 4))
        ttk.Button(bk, text="Imagen propia…", command=self.on_pick_back
                   ).pack(side="left", padx=(0, 4))
        ttk.Button(bk, text="Genérico", command=self.on_default_back, width=10
                   ).pack(side="left", padx=(0, 12))
        ttk.Button(bk, text="Hoja de 9 dorsos…", command=self.on_backs_sheet
                   ).pack(side="left")

        # fila 2: dorsos intercalados en el mismo PDF (doble cara automática)
        dup = ttk.Frame(bot)
        dup.grid(row=2, column=0, sticky="ew", pady=(8, 0))
        ttk.Checkbutton(dup, text="Intercalar dorsos en el PDF de cartas (doble cara)",
                        variable=self.duplex_var, command=self.update_duplex_state
                        ).pack(side="left", padx=(0, 12))
        lbl_flip = ttk.Label(dup, text="Voltear por:")
        lbl_flip.pack(side="left")
        cb_flip = ttk.Combobox(dup, textvariable=self.flip_var, state="readonly", width=13,
                               values=["Borde largo", "Borde corto"])
        cb_flip.pack(side="left", padx=(4, 0))
        self.duplex_widgets += [lbl_flip, cb_flip]
        self.update_duplex_state()

        # fila 3: archivo de salida
        outf = ttk.Frame(bot)
        outf.grid(row=3, column=0, sticky="ew", pady=(8, 0))
        ttk.Label(outf, text="Guardar en:").pack(side="left")
        ttk.Entry(outf, textvariable=self.out_var).pack(side="left", fill="x", expand=True,
                                                        padx=4)
        ttk.Button(outf, text="Examinar…", command=self.on_browse_out).pack(side="left")

        self.gen_btn = ttk.Button(bot, text="Generar PDF", command=self.on_generate)
        self.gen_btn.grid(row=0, column=1, rowspan=4, sticky="nsew", padx=(16, 0))
        self.busy_widgets.append(self.gen_btn)

        self.progress = ttk.Progressbar(bot, mode="determinate")
        self.progress.grid(row=4, column=0, columnspan=2, sticky="ew", pady=(8, 0))
        self.status_var = tk.StringVar(value="Listo.")
        ttk.Label(bot, textvariable=self.status_var).grid(row=5, column=0, columnspan=2,
                                                          sticky="w")

    # ---------- hilos ----------
    def run_bg(self, fn, on_done=None):
        def target():
            try:
                res, err = fn(), None
            except (Exception, SystemExit) as e:  # noqa
                res, err = None, e
            self.q.put(lambda: on_done(res, err) if on_done else None)
        threading.Thread(target=target, daemon=True).start()

    def poll(self):
        try:
            while True:
                self.q.get_nowait()()
        except queue.Empty:
            pass
        self.root.after(50, self.poll)

    def progress_cb(self, done, total, msg):
        self.q.put(lambda: self.set_progress(done, total, msg))

    def set_progress(self, done, total, msg):
        self.progress.config(maximum=max(total, 1), value=done)
        self.status_var.set(f"{done}/{total} · {msg}")

    def set_busy(self, busy):
        for w in self.busy_widgets:
            w.state(["disabled"] if busy else ["!disabled"])

    # ---------- tabla ----------
    def row_values(self, e):
        card = e["card"]
        name = card["name"] if card else e["query"]
        art = f"{e['art'] + 1}/{len(card['card_images'])}" if card else "-"
        return (e["qty"], name, art, e["status"])

    def insert_entry(self, e):
        self.counter += 1
        e["iid"] = f"e{self.counter}"
        self.entries.append(e)
        self.by_iid[e["iid"]] = e
        self.tree.insert("", "end", iid=e["iid"], values=self.row_values(e),
                         tags=() if e["card"] else ("bad",))

    def update_row(self, e):
        self.tree.item(e["iid"], values=self.row_values(e))

    def add_entries(self, new):
        for e in new:
            dup = None
            if e["card"]:
                dup = next((x for x in self.entries if x["card"]
                            and x["card"]["id"] == e["card"]["id"]
                            and x["art"] == e["art"]), None)
            if dup:
                dup["qty"] += e["qty"]
                self.update_row(dup)
            else:
                self.insert_entry(e)
        self.update_total()

    def update_total(self):
        found = sum(e["qty"] for e in self.entries if e["card"])
        pages = math.ceil(found / (COLS * ROWS))
        missing = sum(1 for e in self.entries if not e["card"])
        txt = f"{found} cartas · {pages} hojas"
        if missing:
            txt += f" · {missing} sin encontrar"
        self.total_var.set(txt)

    def current(self):
        sel = self.tree.selection()
        return self.by_iid.get(sel[0]) if sel else None

    def change_qty(self, d):
        e = self.current()
        if e:
            e["qty"] = max(0, min(99, e["qty"] + d))
            self.update_row(e)
            self.update_total()

    def on_set_qty(self):
        e = self.current()
        if not e:
            return
        n = simpledialog.askinteger("Cantidad", "¿Cuántas copias?", initialvalue=e["qty"],
                                    minvalue=0, maxvalue=99, parent=self.root)
        if n is not None:
            e["qty"] = n
            self.update_row(e)
            self.update_total()

    def on_remove(self):
        e = self.current()
        if e:
            self.tree.delete(e["iid"])
            self.entries.remove(e)
            del self.by_iid[e["iid"]]
            self.show_preview(None)
            self.update_total()

    def on_clear(self):
        if self.entries and messagebox.askyesno("Vaciar", "¿Quitar todas las cartas de la tabla?"):
            self.tree.delete(*self.tree.get_children())
            self.entries.clear()
            self.by_iid.clear()
            self.show_preview(None)
            self.update_total()

    def on_save_list(self):
        if not self.entries:
            return
        path = filedialog.asksaveasfilename(defaultextension=".txt",
                                            filetypes=[("Lista de texto", "*.txt")])
        if path:
            lines = [f"{e['qty']}x {e['card']['name'] if e['card'] else e['query']}"
                     for e in self.entries if e["qty"] > 0]
            Path(path).write_text("\n".join(lines) + "\n", encoding="utf-8")
            self.status_var.set(f"Lista guardada en {path}")

    # ---------- carga de listas ----------
    def on_open_file(self):
        path = filedialog.askopenfilename(
            filetypes=[("Listas de mazo", "*.txt *.ydk"), ("Todos", "*.*")])
        if not path:
            return
        p = Path(path)
        if p.suffix.lower() == ".ydk":
            from_ydk = parse_ydk_safe(p, self.side_var.get())
            self.resolve_and_add(from_ydk)
        else:
            self.txt.delete("1.0", "end")
            self.txt.insert("1.0", p.read_text(encoding="utf-8", errors="ignore"))

    def on_resolve_text(self):
        try:
            items = parse_deck_text(self.txt.get("1.0", "end"), self.side_var.get())
        except ValueError as e:
            messagebox.showerror("Enlace ydke:// no válido", str(e))
            return
        self.resolve_and_add(items)

    def on_import_ydke(self):
        """Pide un enlace ydke://… (precargado desde el portapapeles si lo hay)."""
        initial = ""
        try:
            clip = self.root.clipboard_get()
            m = YDKE_RE.search(clip)
            if m:
                initial = m.group(0)
        except tk.TclError:
            pass
        link = simpledialog.askstring(
            "Importar mazo por enlace",
            "Pega el enlace del mazo (empieza por ydke://):",
            initialvalue=initial, parent=self.root)
        if not link or not link.strip():
            return
        if not YDKE_RE.search(link):
            messagebox.showerror("Enlace no válido",
                                 "El texto no parece un enlace ydke://…")
            return
        try:
            items = parse_deck_text(link, self.side_var.get())
        except ValueError as e:
            messagebox.showerror("Enlace ydke:// no válido", str(e))
            return
        self.resolve_and_add(items)

    def resolve_and_add(self, items):
        if not items:
            messagebox.showinfo("Lista vacía", "No hay cartas que buscar.")
            return
        self.set_busy(True)
        self.set_progress(0, len(items), "Buscando…")

        def work():
            return resolve(ThrottledSession(), items, self.progress_cb)

        def done(entries, err):
            self.set_busy(False)
            if err:
                self.status_var.set(f"Error: {err}")
                messagebox.showerror("Error", str(err))
                return
            self.add_entries(entries)
            bad = [e["query"] for e in entries if not e["card"]]
            self.status_var.set("Listo." if not bad else f"No encontradas: {', '.join(bad)}")
            self.progress.config(value=0)

        self.run_bg(work, done)

    # ---------- búsqueda suelta ----------
    def on_search_one(self):
        q = self.search_var.get().strip()
        if not q:
            return
        self.status_var.set(f"Buscando '{q}'…")

        def work():
            r = ThrottledSession().get(API, params={"fname": q}, timeout=30)
            return r.json()["data"][:60] if r.status_code == 200 else []

        def done(res, err):
            self.listbox.delete(0, "end")
            self.search_results = res or []
            for c in self.search_results:
                self.listbox.insert("end", c["name"])
            self.status_var.set(f"{len(self.search_results)} resultado(s)." if not err
                                else f"Error: {err}")

        self.run_bg(work, done)

    def on_add_from_search(self, _):
        sel = self.listbox.curselection()
        if sel:
            card = self.search_results[sel[0]]
            self.add_entries([{"query": card["name"], "qty": 1, "card": card,
                               "art": 0, "status": "✓"}])

    # ---------- vista previa ----------
    def on_select(self, _):
        self.show_preview(self.current())

    def on_art_change(self, _):
        e = self.selected
        if e and e["card"]:
            e["art"] = self.art_cb.current()
            self.update_row(e)
            self.show_preview(e)

    def show_preview(self, entry):
        self.selected = entry
        if not entry or not entry["card"]:
            self.preview_lbl.config(image="", text="Selecciona una carta")
            self.preview_img = None
            self.name_var.set("")
            self.art_cb.set("")
            self.art_cb.state(["disabled"])
            return
        card, art = entry["card"], entry["art"]
        n = len(card["card_images"])
        self.name_var.set(card["name"])
        self.art_cb.config(values=[f"Arte {i + 1} de {n}" for i in range(n)])
        self.art_cb.current(art)
        self.art_cb.state(["!disabled"] if n > 1 else ["disabled"])
        self.preview_lbl.config(image="", text="Cargando…")

        def work():
            return download_image(ThrottledSession(), card, CACHE_DIR, art)

        def done(path, err):
            if err or self.selected is not entry or entry["art"] != art:
                return
            img = Image.open(path)
            img.thumbnail((280, 410))
            self.preview_img = ImageTk.PhotoImage(img)
            self.preview_lbl.config(image=self.preview_img, text="")

        self.run_bg(work, done)

    # ---------- doble cara ----------
    def update_duplex_state(self):
        state = ["!disabled"] if self.duplex_var.get() else ["disabled"]
        for w in self.duplex_widgets:
            w.state(state)

    def on_pick_back(self):
        path = filedialog.askopenfilename(
            title="Imagen para el dorso",
            filetypes=[("Imágenes", "*.png *.jpg *.jpeg *.webp *.bmp"), ("Todos", "*.*")])
        if path:
            self.back_custom = Path(path)
            self.back_name_var.set(Path(path).name)

    def on_default_back(self):
        self.back_custom = None
        self.back_name_var.set("Dorso genérico")

    def on_backs_sheet(self):
        """Genera un PDF aparte con una hoja de 9 dorsos a escala real."""
        try:
            gap = float(self.gap_var.get().replace(",", "."))
            scale = float(self.scale_var.get().replace(",", "."))
        except ValueError:
            messagebox.showerror("Opciones", "Separación y escala deben ser números.")
            return
        path = filedialog.asksaveasfilename(defaultextension=".pdf",
                                            filetypes=[("PDF", "*.pdf")],
                                            initialfile="dorsos.pdf")
        if not path:
            return
        try:
            back = prepare_back(CACHE_DIR, self.back_custom)
            build_backs_pdf(Path(path), self.current_page(), back, gap,
                            self.crop_var.get(), scale)
        except (Exception, SystemExit) as e:  # noqa
            messagebox.showerror("Error al generar la hoja de dorsos", str(e))
            return
        self.status_var.set(f"Hoja de 9 dorsos guardada en {path}")
        if messagebox.askyesno("Hoja de dorsos",
                               "Hoja con 9 dorsos generada.\nImprímela al 100 % (tamaño real).\n"
                               "¿Abrirla ahora?"):
            open_file(path)

    # ---------- calibración ----------
    def current_page(self):
        return A4 if self.page_var.get() == "A4" else letter

    def on_calibrate(self):
        win = tk.Toplevel(self.root)
        win.title("Calibrar escala de impresión")
        win.transient(self.root)
        win.resizable(False, False)
        body = ttk.Frame(win, padding=12)
        body.pack()
        ttk.Label(body, wraplength=420, justify="left", text=(
            "Cada impresora puede reducir o ampliar un poco la página. Para que las cartas "
            "salgan exactamente de 59 × 86 mm:\n\n"
            "1. Genera la hoja de calibración e imprímela al 100 % (tamaño real).\n"
            "2. Mide con una regla real la regla horizontal impresa (debe medir 100 mm).\n"
            "3. Escribe lo que mediste y pulsa «Aplicar escala».")
        ).pack(anchor="w")
        ttk.Button(body, text="1 · Generar hoja de calibración…",
                   command=lambda: self.make_calibration_sheet(win)
                   ).pack(anchor="w", pady=(10, 6))

        row = ttk.Frame(body)
        row.pack(anchor="w", pady=4)
        ttk.Label(row, text="2 · Medida de la regla impresa (mm):").pack(side="left")
        meas = tk.StringVar(value="100")
        ttk.Entry(row, textvariable=meas, width=8).pack(side="left", padx=6)

        def apply_scale():
            try:
                m = float(meas.get().replace(",", "."))
                if not 50 <= m <= 150:
                    raise ValueError
            except ValueError:
                messagebox.showerror("Medida no válida",
                                     "Escribe la medida en mm (entre 50 y 150).", parent=win)
                return
            s = scale_from_measure(m)
            self.scale_var.set(f"{s:.4f}")
            messagebox.showinfo("Escala aplicada",
                                f"Escala fijada a {s:.4f}.\n"
                                "Vuelve a generar el PDF de cartas para que se aplique.",
                                parent=win)
            win.destroy()

        ttk.Button(row, text="Aplicar escala", command=apply_scale).pack(side="left")
        ttk.Button(body, text="Restablecer escala a 1.0",
                   command=lambda: (self.scale_var.set("1.0"), win.destroy())
                   ).pack(anchor="w", pady=(8, 0))

    def make_calibration_sheet(self, parent):
        path = filedialog.asksaveasfilename(parent=parent, defaultextension=".pdf",
                                            filetypes=[("PDF", "*.pdf")],
                                            initialfile="calibracion.pdf")
        if not path:
            return
        try:
            build_calibration_pdf(Path(path), self.current_page())
        except Exception as e:  # noqa
            messagebox.showerror("Error", str(e), parent=parent)
            return
        self.status_var.set(f"Hoja de calibración guardada en {path}")
        if messagebox.askyesno("Hoja de calibración",
                               "Hoja generada. Imprímela al 100 % (tamaño real).\n¿Abrirla ahora?",
                               parent=parent):
            open_file(path)

    # ---------- generación ----------
    def on_browse_out(self):
        path = filedialog.asksaveasfilename(defaultextension=".pdf",
                                            filetypes=[("PDF", "*.pdf")],
                                            initialfile=Path(self.out_var.get()).name)
        if path:
            self.out_var.set(path)

    def on_generate(self):
        ents = [e for e in self.entries if e["card"] and e["qty"] > 0]
        if not ents:
            messagebox.showwarning("Nada que imprimir", "La tabla no tiene cartas válidas.")
            return
        try:
            gap = float(self.gap_var.get().replace(",", "."))
            scale = float(self.scale_var.get().replace(",", "."))
        except ValueError:
            messagebox.showerror("Opciones", "Separación y escala deben ser números.")
            return
        out = Path(self.out_var.get())
        page = self.current_page()
        crop = self.crop_var.get()
        duplex = self.duplex_var.get()
        flip = "long" if self.flip_var.get() == "Borde largo" else "short"
        back_custom = self.back_custom
        self.set_busy(True)

        def work():
            s = ThrottledSession()
            paths = []
            for i, e in enumerate(ents, 1):
                paths.extend([download_image(s, e["card"], CACHE_DIR, e["art"])] * e["qty"])
                self.progress_cb(i, len(ents), f"Descargando {e['card']['name']}")
            back = prepare_back(CACHE_DIR, back_custom) if duplex else None
            build_pdf(paths, out, page, gap, crop, scale, back_image=back, flip=flip)
            return len(paths)

        def done(total, err):
            self.set_busy(False)
            if err:
                self.status_var.set(f"Error: {err}")
                messagebox.showerror("Error al generar", str(err))
                return
            sheets = math.ceil(total / (COLS * ROWS))
            if duplex:
                edge = "largo" if flip == "long" else "corto"
                detail = (f"{total} cartas en {sheets} hojas ({sheets * 2} páginas con dorsos).\n\n"
                          f"Imprime a doble cara volteando por el borde {edge}, al 100% "
                          "(tamaño real).")
                self.status_var.set(f"PDF generado: {out} ({total} cartas, {sheets} hojas, "
                                    f"doble cara por borde {edge})")
            else:
                detail = (f"{total} cartas en {sheets} hojas.\n\n"
                          "Recuerda imprimir al 100% (tamaño real).")
                self.status_var.set(f"PDF generado: {out} ({total} cartas, {sheets} hojas)")
            if messagebox.askyesno("Listo", f"PDF generado con {detail}\n\n¿Abrirlo ahora?"):
                open_file(out)

        self.run_bg(work, done)


def parse_ydk_safe(path, include_side):
    try:
        return parse_ydk(path, include_side)
    except OSError as e:
        messagebox.showerror("Error", f"No se pudo leer el archivo:\n{e}")
        return []


def main():
    root = tk.Tk()
    App(root)
    root.mainloop()


if __name__ == "__main__":
    main()
