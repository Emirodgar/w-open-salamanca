"""Hitos de cada año para la máquina del tiempo, desde Wikidata, comprobados con Wikipedia.

Escribe fuentes/hitos.json (versionado). Se vuelve a ejecutar a mano cuando se quiera
refrescar; construir.py solo lee el JSON.

Qué entra
- Declaraciones de patrimonio con fecha (P1435 con calificador P580) de elementos situados en
  Salamanca: bien de interés cultural, Patrimonio de la Humanidad, Lista Roja del Patrimonio.
- Inauguración (P1619), fundación o creación (P571) y disolución o cierre (P576, P3999) de
  elementos situados en Salamanca (P131 = Q15695).
- El título de Capital Europea de la Cultura (P166 de Q15695).
- Acontecimientos celebrados en la ciudad (P276 = Salamanca o un lugar de Salamanca, o P131) con
  fecha (P585) o fecha de inicio (P580): congresos, finales deportivas, exposiciones...

Filtro para no publicar fechas erróneas: el elemento tiene que tener artículo en la Wikipedia en
español, y el texto de ese artículo tiene que mencionar el año y la palabra «Salamanca». Lo que no pasa el filtro se
descarta (se lista al final para revisarlo a mano).

Uso: python hitos.py
"""
import json
import ssl
import time
import urllib.parse
import urllib.request
from pathlib import Path

import certifi

CTX = ssl.create_default_context(cafile=certifi.where())
UA = {"User-Agent": "opensalamanca-datos/1.0 (datos abiertos de Salamanca)"}
DESDE, HASTA = 1950, 2026
SALIDA = Path(__file__).resolve().parent / "fuentes" / "hitos.json"
# Elementos que Wikidata sitúa en Salamanca pero no son de la ciudad o no son un hito de ella.
EXCLUIR = {
    "Q4795974",   # vino Arribes (denominación de origen, no de la ciudad)
    "Q105381195", # Camino de la Lengua Castellana (ruta entre varias provincias)
}


def get(url):
    for intento in range(4):
        try:
            return json.loads(urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=120, context=CTX).read())
        except urllib.error.HTTPError as e:
            if e.code != 429 or intento == 3:
                raise
            time.sleep(20 * (intento + 1))


def sparql(q):
    return get("https://query.wikidata.org/sparql?format=json&query=" + urllib.parse.quote(q))["results"]["bindings"]


ART = "OPTIONAL { ?a schema:about ?item ; schema:isPartOf <https://es.wikipedia.org/> }"

Q_PATRIMONIO = f"""
SELECT ?item ?itemLabel ?desig ?desigLabel ?fecha ?prec (SAMPLE(?a) AS ?art) WHERE {{
  {{ ?item wdt:P131 wd:Q15695 }} UNION {{ ?item wdt:P131/wdt:P131 wd:Q15695 }}
  ?item p:P1435 ?st . ?st ps:P1435 ?desig ; pqv:P580 ?v . ?v wikibase:timeValue ?fecha ; wikibase:timePrecision ?prec .
  FILTER(YEAR(?fecha) >= {DESDE} && YEAR(?fecha) <= {HASTA})
  {ART}
  SERVICE wikibase:label {{ bd:serviceParam wikibase:language "es,en". }}
}} GROUP BY ?item ?itemLabel ?desig ?desigLabel ?fecha ?prec"""

Q_FECHAS = f"""
SELECT ?item ?itemLabel ?tipo ?fecha ?prec (SAMPLE(?a) AS ?art) WHERE {{
  ?item wdt:P131 wd:Q15695 .
  VALUES (?tipo ?ps ?psv) {{ ("creacion" p:P571 psv:P571) ("inauguracion" p:P1619 psv:P1619)
                             ("fin" p:P576 psv:P576) ("fin" p:P3999 psv:P3999) }}
  ?item ?ps ?st . ?st ?psv ?v . ?v wikibase:timeValue ?fecha ; wikibase:timePrecision ?prec .
  FILTER(YEAR(?fecha) >= {DESDE} && YEAR(?fecha) <= {HASTA} && ?prec >= 9)
  {ART}
  SERVICE wikibase:label {{ bd:serviceParam wikibase:language "es,en". }}
}} GROUP BY ?item ?itemLabel ?tipo ?fecha ?prec"""

Q_EVENTOS = f"""
SELECT ?item ?itemLabel ?fecha ?prec (SAMPLE(?a) AS ?art) WHERE {{
  {{ ?item wdt:P276 wd:Q15695 }} UNION {{ ?item wdt:P276/wdt:P131 wd:Q15695 }} UNION {{ ?item wdt:P131 wd:Q15695 }}
  ?item p:P585|p:P580 ?st . ?st psv:P585|psv:P580 ?v . ?v wikibase:timeValue ?fecha ; wikibase:timePrecision ?prec .
  FILTER(YEAR(?fecha) >= {DESDE} && YEAR(?fecha) <= {HASTA} && ?prec >= 9)
  {ART}
  SERVICE wikibase:label {{ bd:serviceParam wikibase:language "es,en". }}
}} GROUP BY ?item ?itemLabel ?fecha ?prec"""

Q_PREMIOS = f"""
SELECT ?premio ?premioLabel ?fecha ?prec WHERE {{
  wd:Q15695 p:P166 ?st . ?st ps:P166 ?premio ; pqv:P585 ?v . ?v wikibase:timeValue ?fecha ; wikibase:timePrecision ?prec .
  SERVICE wikibase:label {{ bd:serviceParam wikibase:language "es,en". }}
}}"""

DESIGNACIONES = {
    "Q23712": "declaración como bien de interés cultural",          # bien de interés cultural
    "Q9259": "declaración como Patrimonio de la Humanidad por la UNESCO",  # sitio Patrimonio de la Humanidad
    "Q69873044": "entrada en la Lista Roja del Patrimonio de Hispania Nostra",
}
VERBOS = {"inauguracion": "inauguración", "creacion": "creación o construcción", "fin": "cierre o desaparición"}


def qid(uri):
    return uri.rsplit("/", 1)[1]


def texto_articulo(url):
    titulo = urllib.parse.unquote(url.rsplit("/wiki/", 1)[1])
    r = get("https://es.wikipedia.org/w/api.php?format=json&action=query&prop=extracts&explaintext=1&redirects=1&titles="
            + urllib.parse.quote(titulo))
    return next(iter(r["query"]["pages"].values())).get("extract", "")


def main():
    candidatos = []
    for x in sparql(Q_PATRIMONIO):
        d = qid(x["desig"]["value"])
        if d not in DESIGNACIONES:
            continue
        candidatos.append({"qid": qid(x["item"]["value"]), "nombre": x["itemLabel"]["value"], "tipo": "patrimonio",
                           "accion": DESIGNACIONES[d], "fecha": x["fecha"]["value"][:10], "precision": int(x["prec"]["value"]),
                           "articulo": x.get("art", {}).get("value")})
    for x in sparql(Q_FECHAS):
        candidatos.append({"qid": qid(x["item"]["value"]), "nombre": x["itemLabel"]["value"], "tipo": x["tipo"]["value"],
                           "accion": VERBOS[x["tipo"]["value"]], "fecha": x["fecha"]["value"][:10], "precision": int(x["prec"]["value"]),
                           "articulo": x.get("art", {}).get("value")})
    for x in sparql(Q_EVENTOS):
        candidatos.append({"qid": qid(x["item"]["value"]), "nombre": x["itemLabel"]["value"], "tipo": "acontecimiento",
                           "accion": "se celebra en Salamanca", "fecha": x["fecha"]["value"][:10],
                           "precision": int(x["prec"]["value"]), "articulo": x.get("art", {}).get("value")})
    for x in sparql(Q_PREMIOS):
        candidatos.append({"qid": "Q15695", "nombre": "Salamanca", "tipo": "premio",
                           "accion": x["premioLabel"]["value"], "fecha": x["fecha"]["value"][:10],
                           "precision": int(x["prec"]["value"]), "articulo": "https://es.wikipedia.org/wiki/Salamanca"})

    # Un elemento con creación e inauguración el mismo año: queda la inauguración.
    inaug = {(c["qid"], c["fecha"][:4]) for c in candidatos if c["tipo"] == "inauguracion"}
    candidatos = [c for c in candidatos if not (c["tipo"] == "creacion" and (c["qid"], c["fecha"][:4]) in inaug)]
    vistos, unicos = set(), []
    for c in sorted(candidatos, key=lambda c: (c["fecha"], c["nombre"])):
        k = (c["qid"], c["tipo"], c["fecha"][:4], c["accion"])
        if c["tipo"] == "acontecimiento" and any(u["qid"] == c["qid"] and u["fecha"][:4] == c["fecha"][:4] for u in unicos):
            continue
        if k not in vistos and int(c["fecha"][:4]) >= DESDE:
            vistos.add(k)
            unicos.append(c)

    textos, hitos, descartes = {}, [], []
    for c in unicos:
        if c["qid"] in EXCLUIR or not c["articulo"]:
            descartes.append((c, "sin artículo" if not c["articulo"] else "excluido"))
            continue
        if c["articulo"] not in textos:
            textos[c["articulo"]] = texto_articulo(c["articulo"])
            time.sleep(0.5)
        if c["fecha"][:4] not in textos[c["articulo"]]:
            descartes.append((c, "el año no aparece en el artículo"))
            continue
        if "Salamanca" not in textos[c["articulo"]]:
            descartes.append((c, "el artículo no menciona Salamanca"))
            continue
        c["anio"] = int(c["fecha"][:4])
        if c["precision"] < 11:
            c["fecha"] = c["fecha"][:4]
        c["wikidata"] = f"https://www.wikidata.org/wiki/{c['qid']}"
        hitos.append(c)

    SALIDA.write_text(json.dumps({
        "fuente": "Wikidata (fechas de inauguración, creación, cierre y declaraciones de patrimonio de elementos situados en Salamanca), "
                  "comprobadas con el texto del artículo de la Wikipedia en español",
        "metodo": "Solo entran elementos con artículo en la Wikipedia en español cuyo texto menciona el año. "
                  "Fechas con precisión de año cuando Wikidata no da el día.",
        "generado": time.strftime("%Y-%m-%d"),
        "hitos": hitos,
    }, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"{len(hitos)} hitos en {SALIDA}; {len(descartes)} descartados")
    for c, motivo in descartes:
        if motivo != "sin artículo":
            print("  descartado:", c["fecha"], c["nombre"], "·", c["accion"], "·", motivo)


if __name__ == "__main__":
    main()
