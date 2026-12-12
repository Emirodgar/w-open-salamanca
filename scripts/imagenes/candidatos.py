#!/usr/bin/env python3
"""Recorre categorías de Wikimedia Commons sobre la historia de Salamanca y
guarda un listado de candidatas (título, fecha, licencia, autor, coordenadas
y elementos de Wikidata que representan) para revisarlas a mano y elegir las
que pasan a seleccion.json.

Uso (desde la raíz del repo):
    python3 scripts/imagenes/candidatos.py > candidatos.json

Solo usa la librería estándar.
"""
import json
import re
import ssl
import sys
import time
import urllib.parse
import urllib.request

API = "https://commons.wikimedia.org/w/api.php"
try:  # algunos Python locales traen certificados raíz caducados
    import certifi
    CTX = ssl.create_default_context(cafile=certifi.where())
except ImportError:
    CTX = ssl.create_default_context()
UA = "OpenSalamanca/1.0 (portal de datos abiertos; https://opensalamanca.es)"

CATEGORIAS = [
    "Black and white photographs of Salamanca",
    "Photographs of Salamanca by Joaquim Morelló i Nart",
    "Sepia photographs of Salamanca",
    "Salamanca in the 19th century",
    "History of Salamanca",
    "History of Holy Week in Salamanca",
    "1932 in Salamanca",
    "1945 in Salamanca",
    "1967 in Salamanca",
    "Salamanca by date",
]


def api(**params):
    params.update(format="json", formatversion="2")
    url = API + "?" + urllib.parse.urlencode(params)
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    for intento in range(4):
        try:
            with urllib.request.urlopen(req, timeout=60, context=CTX) as r:
                return json.load(r)
        except Exception:
            time.sleep(2 + intento * 3)
    raise RuntimeError("Commons no responde: " + url)


def limpiar(html):
    texto = re.sub(r"<[^>]+>", " ", html or "")
    return re.sub(r"\s+", " ", texto).strip()


def miembros(categoria, tipo):
    salida, cont = [], {}
    while True:
        d = api(action="query", list="categorymembers", cmtitle="Category:" + categoria,
                cmtype=tipo, cmlimit="500", **cont)
        salida += [m["title"] for m in d["query"]["categorymembers"]]
        if "continue" not in d:
            return salida
        cont = d["continue"]


def depicts(mids):
    """Elementos de Wikidata que cada fichero dice representar (P180)."""
    res = {}
    for i in range(0, len(mids), 50):
        d = api(action="wbgetentities", ids="|".join(mids[i:i + 50]), props="claims",
                site="commonswiki")
        for mid, ent in d.get("entities", {}).items():
            stmts = (ent.get("statements") or ent.get("claims") or {}).get("P180", [])
            res[mid] = [s["mainsnak"]["datavalue"]["value"]["id"] for s in stmts
                        if s["mainsnak"].get("datavalue")]
    return res


def main():
    ficheros, vistos = [], set()
    pendientes = list(CATEGORIAS)
    # Un nivel de subcategorías para "Salamanca by date", que agrupa por año.
    for sub in miembros("Salamanca by date", "subcat"):
        nombre = sub.split(":", 1)[1]
        m = re.match(r"(\d{4})", nombre)
        if m and int(m.group(1)) < 1990:
            pendientes.append(nombre)
    for cat in pendientes:
        for t in miembros(cat, "file"):
            if t not in vistos:
                vistos.add(t)
                ficheros.append((t, cat))

    candidatos = []
    for i in range(0, len(ficheros), 40):
        lote = ficheros[i:i + 40]
        d = api(action="query", titles="|".join(t for t, _ in lote),
                prop="imageinfo|coordinates|info", iiprop="extmetadata|url|mime",
                iiurlwidth="480", coprop="type")
        cat_de = dict(lote)
        for p in d["query"]["pages"]:
            if "imageinfo" not in p:
                continue
            ii = p["imageinfo"][0]
            em = ii.get("extmetadata", {})
            val = lambda k: limpiar(em.get(k, {}).get("value", ""))
            coords = p.get("coordinates") or []
            candidatos.append({
                "titulo": p["title"],
                "mid": "M%d" % p["pageid"],
                "categoria": cat_de.get(p["title"]),
                "mime": ii.get("mime"),
                "fecha": val("DateTimeOriginal"),
                "descripcion": val("ImageDescription")[:300],
                "autor": val("Artist")[:150],
                "credito": val("Credit")[:150],
                "licencia": val("LicenseShortName"),
                "licencia_url": val("LicenseUrl"),
                "coordenadas": [coords[0]["lat"], coords[0]["lon"]] if coords else None,
                "miniatura": ii.get("thumburl"),
                "pagina": ii.get("descriptionurl"),
            })
    dep = depicts([c["mid"] for c in candidatos])
    for c in candidatos:
        c["representa"] = dep.get(c["mid"], [])
    json.dump(candidatos, sys.stdout, ensure_ascii=False, indent=1)


if __name__ == "__main__":
    main()
