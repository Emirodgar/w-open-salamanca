"""Imágenes para redes sociales (1200×630) de cada año de la máquina del tiempo.

Parte de assets/img/og-default.jpg: borra su texto (rellena cada fila interpolando el fondo)
y escribe el año y tres datos del año sacados de maquina-del-tiempo.json. Solo datos que ya
están en las páginas; si un dato falta en un año, se pasa al siguiente.

Uso (desde la raíz web): python scripts/maquina/imagenes_og.py
Salida: assets/img/maquina/<año>.jpg y assets/img/maquina/portada.jpg
"""
import json
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

RAIZ = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).resolve().parents[2]
SALIDA = RAIZ / "assets" / "img" / "maquina"
FUENTES = [Path("C:/Windows/Fonts"), Path("/usr/share/fonts/truetype/dejavu")]
AZUL, NARANJA, GRIS = (20, 33, 61), (214, 98, 30), (70, 70, 80)
PESETAS = 166.386


def fuente(nombre, tam):
    alternativas = {"bold": ["arialbd.ttf", "DejaVuSans-Bold.ttf"], "normal": ["arial.ttf", "DejaVuSans.ttf"]}[nombre]
    for carpeta in FUENTES:
        for f in alternativas:
            if (carpeta / f).exists():
                return ImageFont.truetype(str(carpeta / f), tam)
    raise SystemExit("No encuentro una fuente TrueType")


def num(n):
    return f"{round(n):,}".replace(",", ".")


def fondo():
    im = Image.open(RAIZ / "assets" / "img" / "og-default.jpg").convert("RGB")
    px = im.load()
    # Borra el texto original (x 40-672, y 236-396): cada columna se rellena interpolando
    # entre el fondo de justo encima y el de justo debajo, sin tocar la silueta.
    y0, y1 = 236, 396
    for x in range(40, 673):
        a, b = px[x, y0 - 1], px[x, y1 + 1]
        for y in range(y0, y1 + 1):
            t = (y - y0) / (y1 - y0)
            px[x, y] = tuple(round(a[i] + (b[i] - a[i]) * t) for i in range(3))
    return im


def datos_anio(d):
    out = []
    p = d["poblacion"]
    if p.get("padron"):
        out.append(("Habitantes", num(p["padron"]["total"])))
    elif p.get("censo"):
        out.append(("Habitantes (censo)", num(p["censo"]["derecho"])))
    alc = d["gobierno"]["alcaldes"]
    if alc:
        out.append(("Alcalde", alc[-1]["nombre"]))
    m = d["dinero"]
    if m["ipc_factor"] and d["anio"] < 2026:
        if m["moneda"] == "pesetas":
            out.append(("1.000 pesetas de entonces", f"{num(1000 / PESETAS * m['ipc_factor'])} € de hoy"))
        else:
            out.append(("100 euros de entonces", f"{num(100 * m['ipc_factor'])} € de hoy"))
    elif m["vivienda"]:
        out.append(("Vivienda", f"{num(m['vivienda']['euros_m2'])} €/m²"))
    out.append(("Edificios de hoy ya en pie", f"{d['edificios']['pct_en_pie']:.1f} %".replace(".", ",")))
    return out[:3]


def ajustar(draw, texto, f_nombre, tam, ancho):
    while tam > 18:
        f = fuente(f_nombre, tam)
        if draw.textlength(texto, font=f) <= ancho:
            return f
        tam -= 2
    return fuente(f_nombre, tam)


def dibujar(titulo, subtitulo, filas, destino):
    im = fondo()
    dr = ImageDraw.Draw(im)
    dr.text((72, 70), titulo, font=fuente("bold", 76), fill=AZUL)
    dr.text((74, 162), subtitulo, font=fuente("normal", 30), fill=GRIS)
    y = 250
    for etiqueta, valor in filas:
        dr.rectangle((72, y + 6, 80, y + 82), fill=NARANJA)
        dr.text((98, y), etiqueta, font=fuente("normal", 26), fill=GRIS)
        dr.text((98, y + 34), valor, font=ajustar(dr, valor, "bold", 42, 500), fill=AZUL)
        y += 108
    dr.text((72, 578), "opensalamanca.es", font=fuente("bold", 24), fill=NARANJA)
    im.save(destino, "JPEG", quality=82, optimize=True, progressive=True)


def main():
    datos = json.loads((RAIZ / "maquina-del-tiempo.json").read_text(encoding="utf-8"))
    SALIDA.mkdir(parents=True, exist_ok=True)
    for d in datos["anios"]:
        dibujar(f"Salamanca en {d['anio']}", "Máquina del tiempo de Salamanca", datos_anio(d), SALIDA / f"{d['anio']}.jpg")
    dibujar("Máquina del tiempo", "Cómo era Salamanca año a año, de 1950 a hoy",
            [("Elige un año", "1950 - 2026"), ("Cada año", "población, alcalde y precios"), ("Y además", "edificios, fotos y vuelos")],
            SALIDA / "portada.jpg")
    print(f"{len(datos['anios']) + 1} imágenes en {SALIDA}")


if __name__ == "__main__":
    main()
