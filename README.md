# Impresor Gratuito de cartas Yu-Gi-Oh!

Aplicación en Python que, a partir de una lista de cartas con sus cantidades,
descarga las imágenes y genera un **PDF listo para imprimir**: cartas de
**59 × 86 mm** (tamaño real), **9 por hoja** (3 × 3), cada carta repetida las
veces que necesites.

Incluye una **interfaz gráfica** y una **herramienta de línea de comandos**.

> Pensada para uso personal (proxies, pruebas de mazos, impresión casera).
> Las imágenes y textos de las cartas son © Konami Digital Entertainment.

---

## Contenido

- [Funcionalidades](#funcionalidades)
- [Instalación](#instalación)
- [Uso de la interfaz gráfica](#uso-de-la-interfaz-gráfica)
- [Formatos de lista admitidos](#formatos-de-lista-admitidos)
- [Imprimir correctamente](#imprimir-correctamente)
- [Doble cara y hoja de dorsos](#doble-cara-y-hoja-de-dorsos)
- [Calibrar la escala](#calibrar-la-escala)
- [Uso desde la línea de comandos](#uso-desde-la-línea-de-comandos)
- [Calidad de imagen](#calidad-de-imagen)
- [Datos, caché y límites de la API](#datos-caché-y-límites-de-la-api)
- [Crear un ejecutable (Windows / Linux)](#crear-un-ejecutable-windows--linux)
- [Solución de problemas](#solución-de-problemas)
- [Archivos del proyecto](#archivos-del-proyecto)

---

## Funcionalidades

**Entrada de cartas**
- Lista pegada como texto: `3 Dark Magician`, `2x Raigeki`, `Blue-Eyes White Dragon x3`, o el ID de la carta.
- Abrir archivos `.txt` y `.ydk` (formato de EDOPro, YGOPro y otros simuladores).
- Importar mazos mediante un enlace **`ydke://`**.
- Búsqueda de cartas sueltas por nombre (parcial) y añadido con doble clic.
- Opción para incluir o no el *side deck* al importar `.ydk` o enlaces `ydke://`.
- Búsqueda aproximada de nombres: si el nombre no existe exacto, usa el más parecido y te lo indica (`≈ aproximada`).

**Revisión antes de imprimir**
- Tabla editable con cantidad, nombre, arte y estado de cada carta.
- Botones `+1`, `−1`, `Cantidad…`, `Quitar`, `Vaciar` y `Guardar lista…` (exporta a `.txt`).
- Vista previa de la carta seleccionada.
- Selector de **arte alternativo** cuando la carta tiene varias versiones.
- Contador de cartas y hojas, y aviso de las cartas no encontradas.

**Generación del PDF**
- Tamaño real 59 × 86 mm, cuadrícula 3 × 3 centrada, en **A4 o Carta (Letter)**.
- Separación configurable entre cartas (0 mm por defecto: se corta por la línea compartida).
- **Marcas de corte** opcionales.
- Escala ajustable (1.0 = tamaño real).
- **Hoja de calibración** para ajustar la escala a tu impresora.
- **Hoja de 9 dorsos** en un PDF aparte, con dorso genérico o imagen propia.
- **Dorsos intercalados** en el mismo PDF (doble cara automática), volteando por el borde largo o el corto.

**Detalles técnicos**
- Las imágenes se descargan una sola vez y se guardan en una caché local.
- Las consultas a la API se agrupan y se limitan para respetar su límite de peticiones.
- La interfaz no se bloquea mientras busca o descarga (barra de progreso).

---

## Instalación

Requiere **Python 3.9 o superior**.

```bash
pip install -r requirements.txt
```

o, equivalente:

```bash
pip install requests reportlab pillow
```

La interfaz gráfica usa **tkinter**, que *no* se instala con pip: viene con Python.
Si falta, consulta [Solución de problemas](#solución-de-problemas).

Para abrir la interfaz:

```bash
python yugioh_gui.py
```

`yugioh_gui.py` y `yugioh_print.py` deben estar en la misma carpeta.

---

## Uso de la interfaz gráfica

La ventana tiene cuatro zonas.

### 1 · Lista de cartas (izquierda)

- **Cuadro de texto:** pega aquí tu lista (una carta por línea) y pulsa **Buscar cartas ▶**.
- **Abrir .txt / .ydk…:** carga un archivo. Un `.txt` se muestra en el cuadro de texto para que lo revises; un `.ydk` se busca directamente.
- **Importar enlace ydke://…:** abre un cuadro donde pegar el enlace del mazo. Si el portapapeles ya contiene un enlace `ydke://`, aparece precargado.
- **Incluir side deck (.ydk y enlaces):** por defecto el side deck se ignora.
- **Buscar carta suelta:** escribe parte del nombre, pulsa *Buscar* y haz **doble clic** en un resultado para añadirlo (×1).

### 2 · Cartas a imprimir (centro)

La tabla muestra cada carta con su estado:

| Estado | Significado |
|---|---|
| `✓` | Encontrada con el nombre exacto |
| `≈ aproximada` | No existía ese nombre exacto; se usó el más parecido (revísalo) |
| `✗ no encontrada` | No se encontró; se ignora al generar el PDF (aparece en rojo) |

Acciones: doble clic en una fila para cambiar la cantidad, `Supr` para quitarla,
y los botones de la parte inferior. **Guardar lista…** exporta la tabla actual a un `.txt`
que puedes reabrir más adelante.

### Vista previa (derecha)

Muestra la carta seleccionada. Si tiene varias versiones de arte, el selector
**Arte alternativo** permite elegir cuál imprimir.

### 3 · Opciones y PDF (abajo)

| Control | Qué hace |
|---|---|
| **Hoja** | A4 o Carta (Letter) |
| **Separación (mm)** | Espacio entre cartas. `0` = cartas pegadas |
| **Escala** | `1.0` = tamaño real. Se ajusta con *Calibrar…* |
| **Calibrar…** | Asistente de calibración (ver [Calibrar la escala](#calibrar-la-escala)) |
| **Marcas de corte** | Dibuja marcas fuera de la cuadrícula |
| **Dorso** | Muestra el dorso activo; *Imagen propia…* o *Genérico* para cambiarlo |
| **Hoja de 9 dorsos…** | Guarda un PDF aparte con 9 dorsos |
| **Intercalar dorsos…** | Añade una página de dorsos tras cada hoja de cartas |
| **Voltear por** | Borde largo o corto (solo con dorsos intercalados) |
| **Guardar en / Examinar…** | Ruta del PDF de salida |
| **Generar PDF** | Descarga lo que falte y crea el PDF |

Al terminar, la aplicación ofrece abrir el PDF.

---

## Formatos de lista admitidos

Una carta por línea. Las líneas que empiezan por `#`, `//` o `!` se ignoran.

```text
# Comentario
3 Dark Magician
2x Pot of Greed
Blue-Eyes White Dragon x3
1x 7 Colored Fish
46986414
Raigeki
```

- Cantidad **antes** o **después** del nombre (`3 Nombre`, `3x Nombre`, `Nombre x3`).
- Sin cantidad = 1.
- Si el nombre empieza con un número (como *7 Colored Fish*), usa la forma `1x 7 Colored Fish`, para que no se confunda con la cantidad.
- Un número largo se interpreta como **ID (passcode)** de la carta.
- Las cartas repetidas se suman.

### Archivos `.ydk`

Lista de IDs con secciones `#main`, `#extra` y `!side`. Cada ID repetido cuenta como una copia.
El side deck se incluye solo si marcas la casilla correspondiente.

### Enlaces `ydke://`

Formato compacto que usan simuladores y webs de mazos para compartir un mazo en una sola línea:

```text
ydke://<main>!<extra>!<side>!
```

Cada sección es una lista de IDs codificada en base64. Puedes pegarlo:
- con **Importar enlace ydke://…**,
- en el cuadro de texto (solo o mezclado con otras líneas),
- o en la línea de comandos con `--ydke`.

También se acepta la variante escrita `ydk://`. Si el enlace está incompleto o dañado, la
aplicación muestra un mensaje de error claro.

---

## Imprimir correctamente

1. En el diálogo de impresión elige **tamaño real / 100 %**. *No* uses "Ajustar a la página", porque las cartas saldrían más pequeñas.
2. Desactiva cualquier opción de "escalar" o "reducir al área imprimible".
3. Haz primero una **prueba con 2 o 3 cartas**, sobre todo si usas doble cara.
4. Para cartas con tamaño exacto, calibra la escala una vez por impresora.

---

## Doble cara y hoja de dorsos

Hay dos formas de trabajar con los dorsos.

### A) Hoja de 9 dorsos aparte

Pulsa **Hoja de 9 dorsos…** (o usa `--backs-sheet` en consola). Se genera un PDF de una sola
página con 9 dorsos a escala real. Es útil si imprimes los anversos en una hoja y los dorsos
en otra, y luego pegas o montas las cartas.

### B) Dorsos intercalados (doble cara automática)

Marca **Intercalar dorsos en el PDF de cartas**. Tras cada hoja de anversos se añade una página
de dorsos con las posiciones **espejadas**, para que cada dorso quede detrás de su carta al
imprimir por las dos caras.

- **Voltear por borde largo:** lo habitual en hojas verticales.
- **Voltear por borde corto:** si tu impresora gira el papel de otra manera.
- Si los dorsos salen invertidos, prueba la otra opción.
- Las hojas incompletas también quedan alineadas.

### Elegir el dorso

- **Genérico:** un dorso marrón con óvalo dorado, de diseño propio. **No** es el dorso oficial.
- **Imagen propia…:** cualquier PNG, JPG, WEBP o BMP. Se **recorta al centro** con la proporción de una carta (sin deformarla).

---

## Calibrar la escala

Algunas impresoras reducen o amplían ligeramente la página. Para comprobarlo:

1. Pulsa **Calibrar…** y luego **Generar hoja de calibración…** (o `python yugioh_print.py --calibrate`).
2. Imprime la hoja al **100 %**.
3. Mide con una regla real la **regla horizontal** impresa: debe medir **100 mm**.
4. Escribe la medida en el asistente y pulsa **Aplicar escala**. La escala se calcula como `100 / medida` (por ejemplo, 98 mm → `1.0204`).
5. Vuelve a generar el PDF de cartas.

La hoja incluye además una regla vertical y un rectángulo de **59 × 86 mm** sobre el que
puedes apoyar una carta real. Con **Restablecer escala a 1.0** vuelves al valor original.

---

## Uso desde la línea de comandos

```bash
python yugioh_print.py mazo.txt -o mazo.pdf
```

| Opción | Descripción |
|---|---|
| `lista` | Archivo de texto con la lista (opcional si usas `--ydke`, `--calibrate` o `--backs-sheet`) |
| `-o`, `--output` | PDF de salida (por defecto `yugioh_print.pdf`) |
| `--page {a4,letter}` | Tamaño de hoja (por defecto `a4`) |
| `--gap MM` | Separación entre cartas en mm (por defecto `0`) |
| `--crop-marks` | Dibuja marcas de corte |
| `--scale X` | Escala (por defecto `1.0`) |
| `--art N` | Índice de arte alternativo (`0` = principal), cuando existe |
| `--cache CARPETA` | Carpeta de caché de imágenes (por defecto `card_cache`) |
| `--ydke ENLACE` | Mazo desde un enlace `ydke://…` |
| `--side` | Incluir el side deck de los enlaces `ydke://` |
| `--duplex` | Intercala una página de dorsos tras cada hoja |
| `--back IMAGEN` | Imagen propia para el dorso |
| `--flip {long,short}` | Borde de volteo para doble cara (por defecto `long`) |
| `--backs-sheet` | Genera una hoja con 9 dorsos y termina (por defecto `dorsos.pdf`) |
| `--calibrate` | Genera la hoja de calibración y termina (por defecto `calibracion.pdf`) |

**Ejemplos**

```bash
# Mazo en Carta con marcas de corte y 1 mm de separación
python yugioh_print.py mazo.txt --page letter --crop-marks --gap 1

# Mazo desde un enlace ydke:// (con side deck)
python yugioh_print.py --ydke "ydke://...!...!...!" --side -o mazo.pdf

# Doble cara con dorso propio, volteando por el borde corto
python yugioh_print.py mazo.txt --duplex --back mi_dorso.png --flip short

# Solo la hoja de 9 dorsos
python yugioh_print.py --backs-sheet --back mi_dorso.png -o dorsos.pdf

# Hoja de calibración
python yugioh_print.py --calibrate -o calibracion.pdf
```

---

## Calidad de imagen

La aplicación descarga la mayor resolución que ofrece la API de YGOPRODeck:
unos **421 × 614 px** por carta. A 59 mm de ancho equivalen a unos **180 dpi**:
se ven bien en impresión doméstica, pero no alcanzan calidad de imprenta.
Ampliar las imágenes con software suaviza los bordes, pero no añade detalle real.

---

## Datos, caché y límites de la API

Las cartas se obtienen de la API gratuita de [YGOPRODeck](https://ygoprodeck.com/api-guide/)
(no requiere clave).

- **Límite:** 20 peticiones por segundo; si se supera, la API bloquea el acceso durante una hora. La aplicación agrupa las consultas y espera entre peticiones, así que con un uso normal no debería acercarse.
- **Caché:** cada imagen se descarga una sola vez en la carpeta `card_cache/` (en la carpeta desde la que ejecutes la aplicación). **No la borres** si vas a reimprimir mazos: evita descargas repetidas de imágenes y cumple la recomendación de la API de no enlazarlas directamente.
- **Nombres:** la búsqueda exacta usa el nombre en inglés tal como aparece en la base de datos. Si dudas de la ortografía, revisa los avisos `≈ aproximada`.
- **Conexión:** hace falta internet para buscar cada carta (consulta a la API). La caché solo evita volver a descargar las imágenes, no las búsquedas, así que la aplicación no funciona sin conexión.

---

## Crear un ejecutable (Windows / Linux)

Puedes empaquetar la aplicación con [PyInstaller](https://pyinstaller.org) para usarla sin
instalar Python. PyInstaller **no hace compilación cruzada**: el `.exe` de Windows se genera
en Windows y el binario de Linux se genera en Linux.

```bash
pip install pyinstaller
pyinstaller --noconfirm --onefile --windowed --name YuGiOhPrint yugioh_gui.py
```

El resultado queda en la carpeta `dist/`:

- **Windows:** `dist/YuGiOhPrint.exe`
- **Linux:** `dist/YuGiOhPrint`

Notas:
- La compilación para Linux se ha probado (genera un binario de unos 26 MB que arranca correctamente); la de Windows usa el mismo comando, pero no se ha probado.
- Al ser un solo archivo, el primer arranque puede tardar unos segundos.
- El ejecutable crea `card_cache/` y guarda los PDF en la carpeta de trabajo desde la que se lanza. Si lo abres con doble clic, coloca el ejecutable en una carpeta propia.
- Algunos antivirus de Windows dan falsos positivos con ejecutables creados con PyInstaller `--onefile`. Si ocurre, usa `--onedir` en lugar de `--onefile`.
- **Móvil:** tkinter no funciona en Android ni en iOS, así que esta interfaz no se puede empaquetar tal cual para móviles.

---

## Solución de problemas

**`ModuleNotFoundError: No module named 'tkinter'`**
tkinter no se instala con pip (`pip install tkinter` falla). Instálalo según tu sistema:

- **Windows:** vuelve a ejecutar el instalador de Python, elige *Modify* y marca **tcl/tk and IDLE**. Si usas un entorno virtual, créalo de nuevo después.
- **Debian / Ubuntu:** `sudo apt install python3-tk`
- **Fedora:** `sudo dnf install python3-tkinter`
- **Arch:** `sudo pacman -S tk`
- **macOS:** `brew install python-tk` (de la misma versión que tu Python) o instala Python desde python.org.
- **Conda:** `conda install tk`

Comprueba con `python -m tkinter`: si se abre una ventana de prueba, está listo.

**Una carta sale como "no encontrada"**
Revisa la ortografía (nombre en inglés) o usa su ID. Las cartas muy nuevas pueden tardar en aparecer en la base de datos.

**Las cartas salen más pequeñas al imprimir**
El visor o la impresora está reduciendo la página. Imprime al 100 % / tamaño real y, si persiste, usa la hoja de calibración.

**Los dorsos salen invertidos o desalineados en la doble cara**
Cambia **Voltear por** entre borde largo y borde corto. Si la desalineación es de un milímetro o dos, es un límite de la impresora: prueba con la hoja de 9 dorsos por separado.

**Error de red o la API no responde**
Comprueba tu conexión. Si superaste el límite de peticiones, espera una hora y vuelve a intentarlo. Las imágenes ya descargadas se reutilizan desde `card_cache/`, pero las búsquedas siempre necesitan conexión.

---

## Archivos del proyecto

| Archivo | Descripción |
|---|---|
| `yugioh_gui.py` | Interfaz gráfica (tkinter) |
| `yugioh_print.py` | Motor: lectura de listas, descarga, generación de PDF; también es la herramienta de línea de comandos |
| `requirements.txt` | Dependencias de Python |
| `card_cache/` | Caché de imágenes (se crea sola) |
