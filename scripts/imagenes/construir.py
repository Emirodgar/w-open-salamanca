#!/usr/bin/env python3
"""Construye imagenes-antiguas-salamanca.json a partir de seleccion.json.

seleccion.json es la lista revisada a mano (sale de candidatos.py): para cada
fichero de Wikimedia Commons, un título en castellano, la fecha tal como la da
Commons, el rango de años y, si se sabe con seguridad, el elemento de Wikidata
del lugar que muestra. Este script añade autor, licencia, miniatura y enlace
desde Commons, y las coordenadas del lugar desde Wikidata (propiedad P625).
Las fotos sin lugar quedan en el JSON sin coordenadas.

También añade las fotos de vecinos aprobadas con moderar.py (aportaciones.json),
que se sirven desde el Worker fotos-aportaciones. Su lugar puede ser un
elemento de Wikidata ("lugar") o unas coordenadas propias ("coordenadas" y
"lugar_nombre"); las que aún no tienen "desde" y "hasta" se omiten. Las que
lleva el propio portal en vez del Worker tienen "archivo": el nombre base de
assets/img/fotos-antiguas/<archivo>.jpg y <archivo>-mini.jpg.

Uso (desde la raíz del repo):
    python3 scripts/imagenes/construir.py

Solo usa la librería estándar (y certifi si está instalado).
"""
import json
import re
import ssl
import time
import urllib.parse
import urllib.request
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SELECCION = Path(__file__).with_name("seleccion.json")
APORTACIONES = Path(__file__).with_name("aportaciones.json")
SALIDA = ROOT / "imagenes-antiguas-salamanca.json"
UA = "OpenSalamanca/1.0 (portal de datos abiertos; https://opensalamanca.es)"
try:  # algunos Python locales traen certificados raíz caducados
    import certifi
    CTX = ssl.create_default_context(cafile=certifi.where())
except ImportError:
    CTX = ssl.create_default_context()


def get(url, **params):
    params["format"] = "json"
    req = urllib.request.Request(url + "?" + urllib.parse.urlencode(params),
                                 headers={"User-Agent": UA})
    for intento in range(4):
        try:
            with urllib.request.urlopen(req, timeout=60, context=CTX) as r:
                return json.load(r)
        except Exception:
            time.sleep(2 + intento * 3)
    raise RuntimeError("Sin respuesta de " + url)


# Nombres de autor tal como vienen de Commons, normalizados para mostrarlos.
AUTORES = {
    "Unknown author": "Autor desconocido",
    "Unknown photographer": "Autor desconocido",
    "Unknown author Unknown author": "Autor desconocido",
    "Foto de la familia del usuario.": "Autor desconocido (foto familiar subida a Commons)",
    "Daniel VILLAFRUELA .": "Daniel Villafruela",
    "Photoglob Co., publisher": "Photoglob Co. (editor)",
    "J.Laurent": "Juan Laurent",
    "Venancio Gombau Santos (1861-1929)": "Venancio Gombau",
    "Agence Rol. Agence photographique (commanditaire)": "Agence Rol",
    "Rijksmuseum": "Autor desconocido (Rijksmuseum)",
}


def limpiar(html):
    texto = re.sub(r"<[^>]+>", " ", html or "")
    return re.sub(r"\s+", " ", texto).strip()


def lugares(qids):
    res = {}
    qids = sorted(set(qids))
    for i in range(0, len(qids), 50):
        d = get("https://www.wikidata.org/w/api.php", action="wbgetentities",
                ids="|".join(qids[i:i + 50]), props="labels|claims", languages="es|en")
        for q, e in d["entities"].items():
            p625 = e.get("claims", {}).get("P625")
            if not p625:
                raise SystemExit(f"{q} no tiene coordenadas en Wikidata")
            v = p625[0]["mainsnak"]["datavalue"]["value"]
            etiquetas = e.get("labels", {})
            nombre = (etiquetas.get("es") or etiquetas.get("en"))["value"]
            res[q] = {"nombre": nombre[:1].upper() + nombre[1:],
                      "lat": round(v["latitude"], 5), "lon": round(v["longitude"], 5),
                      "wikidata": "https://www.wikidata.org/wiki/" + q}
    return res


def main():
    sel = json.loads(SELECCION.read_text(encoding="utf-8"))
    meta = {}
    for i in range(0, len(sel), 40):
        lote = [s["archivo"] for s in sel[i:i + 40]]
        d = get("https://commons.wikimedia.org/w/api.php", action="query",
                titles="|".join(lote), prop="imageinfo", iiprop="extmetadata|url",
                iiurlwidth="480", formatversion="2")
        for p in d["query"]["pages"]:
            if "imageinfo" not in p:
                raise SystemExit("No existe en Commons: " + p["title"])
            meta[p["title"]] = p["imageinfo"][0]

    imagenes = []
    for s in sel:
        ii = meta[s["archivo"]]
        em = ii.get("extmetadata", {})
        val = lambda k: limpiar(em.get(k, {}).get("value", ""))
        autor = val("Artist") or "Autor desconocido"
        autor = re.sub(r"^(Unknown author|Anonymous)\s+", "", autor)
        autor = AUTORES.get(autor, autor)
        imagenes.append({
            "titulo": s["titulo"],
            "fecha": s["fecha"],
            "desde": s["desde"],
            "hasta": s["hasta"],
            "lugar": s["lugar"],
            "autor": autor[:120],
            "licencia": val("LicenseShortName"),
            "licencia_url": val("LicenseUrl") or None,
            "miniatura": ii["thumburl"],
            "commons": ii["descriptionurl"],
        })

    ap = json.loads(APORTACIONES.read_text(encoding="utf-8"))
    worker = ap["worker_url"].rstrip("/")
    qids = [s["lugar"] for s in sel if s["lugar"]]
    propios = {}
    for f in ap["fotos"]:
        if f.get("desde") is None or f.get("hasta") is None:
            print("Aportación sin años, no se publica todavía:", f["id"], f["titulo"])
            continue
        clave = f.get("lugar")
        if clave:
            qids.append(clave)
        elif f.get("coordenadas"):
            clave = "ap-" + f["id"][:8]
            propios[clave] = {"nombre": f["lugar_nombre"], "lat": f["coordenadas"][0],
                              "lon": f["coordenadas"][1], "wikidata": None}
        imagenes.append({
            "titulo": f["titulo"],
            "fecha": f["fecha"],
            "desde": f["desde"],
            "hasta": f["hasta"],
            "lugar": clave,
            "autor": f["autor"],
            "licencia": "CC BY 4.0",
            "licencia_url": "https://creativecommons.org/licenses/by/4.0/deed.es",
            "miniatura": (f"/assets/img/fotos-antiguas/{f['archivo']}-mini.jpg" if f.get("archivo")
                          else f"{worker}/mini/{f['id']}"),
            "original": (f"/assets/img/fotos-antiguas/{f['archivo']}.jpg" if f.get("archivo")
                         else f"{worker}/foto/{f['id']}"),
            "commons": None,
            "aportacion": True,
            "descripcion": f.get("descripcion") or None,
        })

    datos = {
        "nota": "Fotografías antiguas de Salamanca con licencia libre o en dominio público, "
                "seleccionadas a mano en Wikimedia Commons, y fotos enviadas por vecinos con "
                "licencia CC BY 4.0. El lugar de cada foto de Commons es el del monumento que "
                "muestra, con coordenadas de Wikidata; las fotos sin lugar seguro no tienen "
                "coordenadas.",
        "fuente": "Wikimedia Commons, Wikidata y aportaciones de vecinos",
        "generado": date.today().isoformat(),
        "worker_url": ap["worker_url"],
        "lugares": {**lugares(qids), **propios},
        "imagenes": imagenes,
    }
    SALIDA.write_text(json.dumps(datos, ensure_ascii=False, indent=1), encoding="utf-8")
    print(len(imagenes), "imágenes,", len(datos["lugares"]), "lugares")


if __name__ == "__main__":
    main()
