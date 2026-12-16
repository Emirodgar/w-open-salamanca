"""La UD Salamanca temporada a temporada, para la máquina del tiempo.

Lee la tabla «Trayectoria temporada a temporada» del artículo «Unión Deportiva Salamanca» de la
Wikipedia en español y escribe fuentes/uds.json. Antes de escribir comprueba que el número de
temporadas en Primera y en Segunda coincide con el que da el propio artículo en «Datos del club»;
si no coincide, se para sin escribir nada.

Uso: python cronica.py
"""
import json
import re
import ssl
import time
import urllib.parse
import urllib.request
from collections import Counter
from pathlib import Path

import certifi

CTX = ssl.create_default_context(cafile=certifi.where())
UA = {"User-Agent": "opensalamanca-datos/1.0 (datos abiertos de Salamanca)"}
ARTICULO = "Unión Deportiva Salamanca"
SALIDA = Path(__file__).resolve().parent / "fuentes" / "uds.json"
CATEGORIAS = {"1.ª División": "Primera División", "2.ª División": "Segunda División", "2.ª División B": "Segunda División B",
              "3.ª División": "Tercera División", "Divisiones Regionales": "categorías regionales"}


def get(url):
    return json.loads(urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=120, context=CTX).read())


def limpio(c):
    c = re.sub(r"\[\[Archivo:[^\]]*\]\]", "", c)
    c = re.sub(r"\[\[(?:[^|\]]*\|)?([^\]]*)\]\]", r"\1", c)
    c = re.sub(r'bgcolor="[^"]*"\|', "", c)
    c = re.sub(r"'''?|<[^>]+>|\s*10px", "", c)
    return c.split("\n")[0].strip()


def main():
    r = get("https://es.wikipedia.org/w/api.php?format=json&action=parse&prop=wikitext|revid&redirects=1&page="
            + urllib.parse.quote(ARTICULO))
    w, revid = r["parse"]["wikitext"]["*"], r["parse"]["revid"]
    i = w.index("== Trayectoria temporada a temporada")
    j = w.index("|}", i)
    temporadas, previo = [], 0
    for fila in w[i:j].split("|-"):
        celdas = [limpio(x) for x in re.split(r"\n\|", "\n" + fila.split("\n", 1)[-1]) if x.strip()]
        if not celdas or not re.match(r"\d{4}-\d{2}$", celdas[0]):
            continue
        inicio = int(celdas[0][:4])
        if inicio < previo:
            break
        previo = inicio
        temporadas.append({"temporada": celdas[0], "inicio": inicio, "categoria": celdas[1],
                           "puesto": celdas[2] if len(celdas) > 2 else None})
    c = Counter(t["categoria"] for t in temporadas)
    datos = re.sub(r"\[\[(?:[^|\]]*\|)?([^\]]*)\]\]", r"\1", w[w.index("== Datos del club"):])
    en1 = int(re.search(r"Temporadas en 1\.ª'*: (\d+)", datos).group(1))
    en2 = int(re.search(r"Temporadas en 2\.ª'*: (\d+)", datos).group(1))
    if (c["1.ª División"], c["2.ª División"]) != (en1, en2):
        raise SystemExit(f"La tabla no cuadra con el resumen del artículo: {c} frente a {en1} y {en2}")
    for t in temporadas:
        t["categoria_texto"] = CATEGORIAS.get(t["categoria"], t["categoria"])
    SALIDA.write_text(json.dumps({
        "fuente": f"Wikipedia, «{ARTICULO}», tabla «Trayectoria temporada a temporada» (revisión {revid})",
        "url": "https://es.wikipedia.org/wiki/" + urllib.parse.quote(ARTICULO.replace(" ", "_")),
        "comprobacion": f"{en1} temporadas en Primera y {en2} en Segunda, igual que el resumen del propio artículo",
        "disolucion": "El juzgado de lo mercantil de Salamanca dictó la disolución del club en junio de 2013.",
        "generado": time.strftime("%Y-%m-%d"),
        "temporadas": temporadas,
    }, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"{len(temporadas)} temporadas en {SALIDA} ({en1} en Primera, {en2} en Segunda)")


if __name__ == "__main__":
    main()
