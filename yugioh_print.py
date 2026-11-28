#!/usr/bin/env python3
"""
yugioh_print.py
Descarga las imágenes de cartas de Yu-Gi-Oh! (YGOPRODeck API) a partir de una
lista con cantidades y genera un PDF listo para imprimir:
  - Tamaño real de carta: 59 x 86 mm
  - 9 cartas por hoja (3 x 3), centradas
  - Cada carta repetida tantas veces como se indique
  - Opcional: doble cara (--duplex) con una página de dorsos espejada tras
    cada hoja de cartas, para imprimir por ambos lados
  - Opcional: hoja de calibración (--calibrate) para comprobar la escala real

Formato de la lista (un elemento por línea, '#' para comentarios):
    3 Dark Magician
    2x Pot of Greed
    Blue-Eyes White Dragon x3
    1x 7 Colored Fish        <- usa 'x' si el nombre empieza con un número
    46986414                 <- también acepta el ID (passcode) de la carta
    Raigeki                  <- sin cantidad = 1

Uso:
    pip install requests reportlab
    python yugioh_print.py mazo.txt -o mazo.pdf
    python yugioh_print.py mazo.txt --page letter --crop-marks --gap 1
    python yugioh_print.py mazo.txt --duplex                  # dorso estándar
    python yugioh_print.py mazo.txt --duplex --back mi_dorso.png --flip short
    python yugioh_print.py --calibrate -o calibracion.pdf     # hoja de prueba
    python yugioh_print.py --backs-sheet -o dorsos.pdf        # hoja con 9 dorsos
    python yugioh_print.py --ydke "ydke://...!...!...!" -o mazo.pdf   # mazo por enlace
"""

import argparse
import difflib
import re
import sys
import time
from pathlib import Path

import requests
from reportlab.lib.pagesizes import A4, letter
from reportlab.lib.units import mm
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen import canvas
from PIL import Image, ImageDraw, ImageOps

API = "https://db.ygoprodeck.com/api/v7/cardinfo.php"
CARD_W_MM, CARD_H_MM = 59.0, 86.0
COLS, ROWS = 3, 3
HEADERS = {"User-Agent": "yugioh-print-script/1.0 (personal use)"}


# --------------------------------------------------------------------------
# Lectura de la lista
# --------------------------------------------------------------------------
def parse_deck(path: Path, include_side=False):
    """Devuelve una lista de (nombre_o_id, cantidad), sumando duplicados."""
    return parse_deck_text(path.read_text(encoding="utf-8"), include_side)


YDKE_RE = re.compile(r"ydke?://\S*", re.IGNORECASE)


def parse_ydke_url(url: str, include_side=False):
    """
    Decodifica un enlace ydke://main!extra!side! (formato de EDOPro, Master Duel,
    YGOPRODeck, etc.). Cada sección es base64 de passcodes uint32 little-endian.
    Devuelve [(passcode_str, cantidad)] en orden de aparición.
    """
    import base64
    import struct

    body = re.sub(r"^ydke?://", "", url.strip(), flags=re.IGNORECASE)
    parts = body.split("!")
    if len(parts) < 3:
        raise ValueError("Enlace ydke:// incompleto: deben ser tres secciones "
                         "separadas por '!' (main!extra!side!).")
    counts: dict[str, int] = {}
    order: list[str] = []
    for idx, part in enumerate(parts[:3]):
        if idx == 2 and not include_side:
            continue
        part = part.strip()
        if not part:
            continue
        try:
            raw = base64.b64decode(part + "=" * (-len(part) % 4))
        except Exception as e:  # noqa
            raise ValueError(f"Enlace ydke:// no válido (base64 incorrecto): {e}")
        if len(raw) % 4:
            raise ValueError("Enlace ydke:// no válido: longitud inesperada.")
        for (code,) in struct.iter_unpack("<I", raw):
            key = str(code)
            if key not in counts:
                order.append(key)
                counts[key] = 0
            counts[key] += 1
    if not order:
        raise ValueError("El enlace ydke:// no contiene cartas.")
    return [(k, counts[k]) for k in order]


def parse_deck_text(text: str, include_side=False):
    """
    Igual que parse_deck, pero recibe el texto directamente. Además de líneas
    'cantidad nombre', admite enlaces ydke:// (uno o varios, sueltos o dentro
    de la línea); include_side decide si se incluye el side deck del enlace.
    """
    deck: dict[str, int] = {}
    order: list[str] = []

    def add(name, qty):
        key = name.lower()
        if key not in deck:
            order.append(name)
            deck[key] = 0
        deck[key] += qty

    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith(("#", "//", "!")):
            continue

        link = YDKE_RE.search(line)
        if link:
            for code, qty in parse_ydke_url(link.group(0), include_side):
                add(code, qty)
            continue

        m1 = re.match(r"^(\d+)\s*[xX]\s*(.+)$", line)      # "3x Nombre"
        m2 = re.match(r"^(.+?)\s*[xX]\s*(\d+)$", line)      # "Nombre x3"
        m3 = re.match(r"^(\d{1,2})\s+(.+)$", line)          # "3 Nombre"
        if m1:
            qty, name = int(m1.group(1)), m1.group(2)
        elif m2 and not line.isdigit():
            name, qty = m2.group(1), int(m2.group(2))
        elif m3:
            qty, name = int(m3.group(1)), m3.group(2)
        else:
            name, qty = line, 1

        add(name.strip().strip('"'), qty)
    return [(n, deck[n.lower()]) for n in order]


# --------------------------------------------------------------------------
# API + descarga
# --------------------------------------------------------------------------
def find_card(session: requests.Session, query: str):
    """Busca una carta por ID, nombre exacto o nombre aproximado."""
    if query.isdigit():
        r = session.get(API, params={"id": query}, timeout=30)
        if r.status_code == 200:
            return r.json()["data"][0]
        return None

    # 1) nombre exacto
    r = session.get(API, params={"name": query}, timeout=30)
    if r.status_code == 200:
        return r.json()["data"][0]

    # 2) búsqueda aproximada: nos quedamos con el nombre más parecido
    r = session.get(API, params={"fname": query}, timeout=30)
    if r.status_code == 200:
        data = r.json()["data"]
        names = [c["name"] for c in data]
        best = difflib.get_close_matches(query, names, n=1, cutoff=0.0)
        if best:
            card = next(c for c in data if c["name"] == best[0])
            print(f"   ~ '{query}' no existe exacto; usando '{card['name']}'")
            return card
    return None


def download_image(session, card, cache_dir: Path, art_index: int = 0):
    """Descarga la imagen completa (la de mayor resolución que ofrece la API)."""
    images = card["card_images"]
    img = images[min(art_index, len(images) - 1)]
    url = img["image_url"]               # carta completa, ~421x614 px
    dest = cache_dir / f"{img['id']}.jpg"
    if dest.exists() and dest.stat().st_size > 0:
        return dest
    r = session.get(url, timeout=60)
    r.raise_for_status()
    dest.write_bytes(r.content)
    return dest


# --------------------------------------------------------------------------
# Generación del PDF
# --------------------------------------------------------------------------
def draw_crop_marks(c, xs, ys, grid_left, grid_right, grid_bottom, grid_top):
    c.setLineWidth(0.25)
    c.setStrokeGray(0.3)
    off, ln = 1.0 * mm, 3.0 * mm
    for x in xs:   # marcas verticales arriba y abajo
        c.line(x, grid_top + off, x, grid_top + off + ln)
        c.line(x, grid_bottom - off, x, grid_bottom - off - ln)
    for y in ys:   # marcas horizontales a izquierda y derecha
        c.line(grid_left - off, y, grid_left - off - ln, y)
        c.line(grid_right + off, y, grid_right + off + ln, y)


def mirrored_slot(col, row, flip="long"):
    """
    Posición que ocupa en la página del dorso la carta que está en (col, row)
    del anverso, para que el dorso quede justo detrás al imprimir a doble cara.
      - 'long'  : voltear por el borde largo (lo habitual en hojas verticales):
                  se espeja la columna.
      - 'short' : voltear por el borde corto: se espeja la fila.
    """
    if flip == "short":
        return col, ROWS - 1 - row
    return COLS - 1 - col, row


def build_pdf(image_paths, out_path: Path, pagesize, gap_mm=0.0,
              crop_marks=False, scale=1.0, back_image=None, flip="long"):
    """
    Genera el PDF. Si se pasa back_image, tras cada página de cartas se añade
    la página de dorsos correspondiente (orden intercalado, listo para
    impresión automática a doble cara).
    """
    cw, ch = CARD_W_MM * mm * scale, CARD_H_MM * mm * scale
    gap = gap_mm * mm
    pw, ph = pagesize
    grid_w = COLS * cw + (COLS - 1) * gap
    grid_h = ROWS * ch + (ROWS - 1) * gap
    if grid_w > pw or grid_h > ph:
        sys.exit("La cuadrícula 3x3 no cabe en la hoja con esos parámetros.")

    left = (pw - grid_w) / 2
    bottom = (ph - grid_h) / 2
    top = bottom + grid_h
    right = left + grid_w

    xs = sorted({left + i * (cw + gap) + d for i in range(COLS) for d in (0, cw)})
    ys = sorted({bottom + j * (ch + gap) + d for j in range(ROWS) for d in (0, ch)})

    def slot_xy(col, row):
        return left + col * (cw + gap), top - (row + 1) * ch - row * gap

    c = canvas.Canvas(str(out_path), pagesize=pagesize)
    c.setTitle("Yu-Gi-Oh! - cartas para imprimir")
    per_page = COLS * ROWS
    back = ImageReader(str(back_image)) if back_image is not None else None
    readers = {}  # cada imagen se carga una sola vez aunque se repita

    for start in range(0, len(image_paths), per_page):
        chunk = image_paths[start:start + per_page]
        for i, img_path in enumerate(chunk):
            col, row = i % COLS, i // COLS
            x, y = slot_xy(col, row)
            key = str(img_path)
            if key not in readers:
                readers[key] = ImageReader(key)
            c.drawImage(readers[key], x, y, width=cw, height=ch)
        if crop_marks:
            draw_crop_marks(c, xs, ys, left, right, bottom, top)
        c.showPage()

        if back is not None:
            for i in range(len(chunk)):
                col, row = mirrored_slot(i % COLS, i // COLS, flip)
                x, y = slot_xy(col, row)
                c.drawImage(back, x, y, width=cw, height=ch)
            if crop_marks:
                draw_crop_marks(c, xs, ys, left, right, bottom, top)
            c.showPage()
    c.save()


# --------------------------------------------------------------------------
# Dorso de las cartas (doble cara)
# --------------------------------------------------------------------------
BACK_SIZE_PX = (826, 1204)  # misma proporción que 59 x 86 mm


def make_default_back(dest: Path):
    """
    Genera un dorso genérico (marrón con óvalo central). Es un diseño propio,
    no el dorso oficial de Konami: para el oficial usa tu propia imagen.
    """
    w, h = BACK_SIZE_PX
    img = Image.new("RGB", (w, h), (52, 30, 14))
    d = ImageDraw.Draw(img)

    # marco dorado doble
    d.rectangle([14, 14, w - 15, h - 15], outline=(196, 150, 60), width=8)
    d.rectangle([40, 40, w - 41, h - 41], outline=(120, 80, 30), width=4)

    # óvalo central con anillos concéntricos
    cx, cy = w // 2, h // 2
    rx, ry = int(w * 0.36), int(h * 0.27)
    steps = 14
    for k in range(steps):
        t = k / (steps - 1)
        color = (int(190 - 120 * t), int(95 - 55 * t), int(25 - 10 * t))
        ax, ay = int(rx * (1 - t)), int(ry * (1 - t))
        d.ellipse([cx - ax, cy - ay, cx + ax, cy + ay], fill=color)
    d.ellipse([cx - rx, cy - ry, cx + rx, cy + ry], outline=(230, 185, 90), width=6)

    # rombos decorativos arriba y abajo
    for y in (int(h * 0.12), int(h * 0.88)):
        pts = [(cx, y - 34), (cx + 60, y), (cx, y + 34), (cx - 60, y)]
        d.polygon(pts, outline=(196, 150, 60), fill=(80, 48, 20))
    dest.parent.mkdir(parents=True, exist_ok=True)
    img.save(dest, "PNG")
    return dest


def prepare_back(cache_dir: Path, custom=None):
    """
    Devuelve la ruta de la imagen de dorso lista para el PDF.
    Sin 'custom' usa el dorso genérico. Con 'custom' recorta la imagen al
    centro para que tenga exactamente la proporción de una carta (sin
    deformarla) y la convierte a RGB.
    """
    cache_dir = Path(cache_dir)
    if custom is None:
        dest = cache_dir / "back_default.png"
        if not dest.exists():
            make_default_back(dest)
        return dest

    custom = Path(custom)
    if not custom.exists():
        raise FileNotFoundError(f"No existe la imagen de dorso: {custom}")
    with Image.open(custom) as im:
        im = ImageOps.exif_transpose(im).convert("RGB")
        im = ImageOps.fit(im, BACK_SIZE_PX, method=Image.LANCZOS)
        dest = cache_dir / "back_custom.png"
        cache_dir.mkdir(parents=True, exist_ok=True)
        im.save(dest, "PNG")
    return dest


def build_backs_pdf(out_path: Path, pagesize, back_image, gap_mm=0.0,
                    crop_marks=False, scale=1.0):
    """Una sola hoja con 9 dorsos (3 x 3) a escala real, para imprimir aparte."""
    build_pdf([back_image] * (COLS * ROWS), out_path, pagesize, gap_mm,
              crop_marks, scale)


# --------------------------------------------------------------------------
# Hoja de calibración
# --------------------------------------------------------------------------
def scale_from_measure(measured_mm: float, nominal_mm: float = 100.0) -> float:
    """Escala a aplicar para compensar una impresora que reduce o amplía."""
    if measured_mm <= 0:
        raise ValueError("La medida debe ser mayor que cero.")
    return nominal_mm / measured_mm


def _ruler(c, x0, y0, length_mm, vertical=False):
    """Regla con marcas cada 1, 5 y 10 mm y números cada cm."""
    c.setStrokeGray(0)
    c.setFillGray(0)
    c.setLineWidth(0.4)
    if vertical:
        c.line(x0, y0, x0, y0 - length_mm * mm)
    else:
        c.line(x0, y0, x0 + length_mm * mm, y0)
    c.setFont("Helvetica", 7)
    for i in range(length_mm + 1):
        big, mid = i % 10 == 0, i % 5 == 0
        tick = (5 if big else 3 if mid else 1.5) * mm
        c.setLineWidth(0.6 if big else 0.3)
        if vertical:
            y = y0 - i * mm
            c.line(x0, y, x0 + tick, y)
            if big:
                c.drawString(x0 + tick + 1.2 * mm, y - 2.4, str(i // 10))
        else:
            x = x0 + i * mm
            c.line(x, y0, x, y0 + tick)
            if big:
                c.drawCentredString(x, y0 - 3.2 * mm, str(i // 10))


def build_calibration_pdf(out_path: Path, pagesize):
    """
    Hoja de prueba: reglas de 100 mm (horizontal y vertical) y un rectángulo
    de 59 x 86 mm. Imprímela al 100 % y mide con una regla real.
    """
    pw, ph = pagesize
    c = canvas.Canvas(str(out_path), pagesize=pagesize)
    c.setTitle("Yu-Gi-Oh! - hoja de calibración")
    margin = 20 * mm

    c.setFont("Helvetica-Bold", 15)
    c.drawString(margin, ph - 18 * mm, "Hoja de calibración de escala")
    c.setFont("Helvetica", 9)
    lines = [
        "1. Imprime esta página al 100 % / tamaño real (NO 'Ajustar a página').",
        "2. Mide con una regla real la regla horizontal de abajo: debe medir 100 mm (0 a 10).",
        "3. Si mide otro valor X, usa escala = 100 / X  (p. ej. 98 mm -> escala 1.0204).",
        "4. Apoya una carta real sobre el rectángulo: debe encajar sin sobrar ni faltar.",
        "5. Comprueba también que la regla vertical mida lo mismo que la horizontal.",
    ]
    y = ph - 26 * mm
    for ln in lines:
        c.drawString(margin, y, ln)
        y -= 4.6 * mm

    # regla horizontal: 100 mm exactos
    hy = ph - 62 * mm
    _ruler(c, margin, hy, 100)
    c.setFont("Helvetica", 8)
    c.drawString(margin + 100 * mm + 3 * mm, hy - 1, "cm  (= 100 mm)")

    # regla vertical y rectángulo de carta debajo
    top_y = hy - 14 * mm
    _ruler(c, margin, top_y, 100, vertical=True)
    cw, chh = CARD_W_MM * mm, CARD_H_MM * mm
    rx = margin + 40 * mm
    c.setLineWidth(0.5)
    c.setDash(3, 2)
    c.rect(rx, top_y - chh, cw, chh)
    c.setDash()
    c.setFont("Helvetica", 8)
    c.drawCentredString(rx + cw / 2, top_y - chh / 2 + 3, f"{CARD_W_MM:g} x {CARD_H_MM:g} mm")
    c.drawCentredString(rx + cw / 2, top_y - chh / 2 - 8, "(tamaño de carta)")
    c.showPage()
    c.save()


# --------------------------------------------------------------------------
# Main
# --------------------------------------------------------------------------
def main():
    ap = argparse.ArgumentParser(description="Genera un PDF de cartas Yu-Gi-Oh! a escala real.")
    ap.add_argument("lista", type=Path, nargs="?",
                    help="archivo de texto con la lista de cartas (no hace falta con --calibrate)")
    ap.add_argument("-o", "--output", type=Path, default=None,
                    help="PDF de salida (default: yugioh_print.pdf, o calibracion.pdf con --calibrate)")
    ap.add_argument("--page", choices=["a4", "letter"], default="a4")
    ap.add_argument("--duplex", action="store_true",
                    help="añade tras cada hoja una página con los dorsos, para imprimir a doble cara")
    ap.add_argument("--back", type=Path, default=None,
                    help="imagen propia para el dorso (default: dorso genérico generado)")
    ap.add_argument("--flip", choices=["long", "short"], default="long",
                    help="borde por el que se voltea la hoja al imprimir a doble cara (default: long)")
    ap.add_argument("--calibrate", action="store_true",
                    help="genera la hoja de calibración de escala y termina")
    ap.add_argument("--backs-sheet", action="store_true",
                    help="genera una hoja con 9 dorsos (usa --back para una imagen propia) y termina")
    ap.add_argument("--ydke", type=str, default=None, metavar="ENLACE",
                    help="enlace ydke://... con el mazo (alternativa al archivo de lista)")
    ap.add_argument("--side", action="store_true",
                    help="incluir el side deck de los enlaces ydke://")
    ap.add_argument("--gap", type=float, default=0.0,
                    help="separación entre cartas en mm (default 0: se cortan por la línea compartida)")
    ap.add_argument("--crop-marks", action="store_true", help="dibuja marcas de corte")
    ap.add_argument("--scale", type=float, default=1.0,
                    help="escala de impresión; 1.0 = tamaño real 59x86 mm")
    ap.add_argument("--art", type=int, default=0,
                    help="índice de arte alternativo (0 = el principal) cuando existe")
    ap.add_argument("--cache", type=Path, default=Path("card_cache"))
    args = ap.parse_args()
    pagesize = A4 if args.page == "a4" else letter

    if args.calibrate:
        out = args.output or Path("calibracion.pdf")
        build_calibration_pdf(out, pagesize)
        print(f"Hoja de calibración generada: {out}")
        print("Imprímela al 100 % y mide la regla de 100 mm. Si mide X, usa --scale",
              "100/X (p. ej. 98 mm -> --scale 1.0204).")
        return
    if args.backs_sheet:
        out = args.output or Path("dorsos.pdf")
        args.cache.mkdir(parents=True, exist_ok=True)
        back = prepare_back(args.cache, args.back)
        build_backs_pdf(out, pagesize, back, args.gap, args.crop_marks, args.scale)
        print(f"Hoja de 9 dorsos generada: {out}")
        return
    if args.lista is None and not args.ydke:
        ap.error("falta el archivo con la lista de cartas, un enlace --ydke "
                 "(o usa --calibrate / --backs-sheet)")
    if args.output is None:
        args.output = Path("yugioh_print.pdf")

    try:
        deck = []
        if args.lista is not None:
            deck += parse_deck(args.lista, args.side)
        if args.ydke:
            deck += parse_deck_text(args.ydke, args.side)
    except ValueError as e:
        sys.exit(f"Error: {e}")
    if not deck:
        sys.exit("La lista está vacía.")
    args.cache.mkdir(parents=True, exist_ok=True)

    session = requests.Session()
    session.headers.update(HEADERS)

    image_paths, missing, total = [], [], 0
    print(f"Procesando {len(deck)} cartas distintas...")
    for name, qty in deck:
        try:
            card = find_card(session, name)
            time.sleep(0.1)  # la API permite ~20 peticiones/s
            if card is None:
                print(f" ✗ No encontrada: {name}")
                missing.append(name)
                continue
            path = download_image(session, card, args.cache, args.art)
        except requests.RequestException as e:
            print(f" ✗ Error de red con '{name}': {e}")
            missing.append(name)
            continue
        print(f" ✓ {qty} x {card['name']}")
        image_paths.extend([path] * qty)
        total += qty

    if not image_paths:
        sys.exit("No se pudo descargar ninguna carta.")

    back_image = prepare_back(args.cache, args.back) if args.duplex else None
    build_pdf(image_paths, args.output, pagesize, args.gap, args.crop_marks, args.scale,
              back_image=back_image, flip=args.flip)

    pages = -(-total // (COLS * ROWS))
    extra = f", {pages * 2} páginas con dorsos" if args.duplex else ""
    print(f"\nPDF generado: {args.output}  ({total} cartas, {pages} hojas{extra})")
    if args.duplex:
        edge = "largo" if args.flip == "long" else "corto"
        print(f"Impresión a doble cara: voltear por el borde {edge}.")
    if missing:
        print("Cartas no encontradas (revisa la ortografía):")
        for m in missing:
            print("  -", m)
    print("Al imprimir elige 'Tamaño real / 100%' (no 'Ajustar a página').")


if __name__ == "__main__":
    main()
