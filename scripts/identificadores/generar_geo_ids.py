#!/usr/bin/env python3
"""Identificadores permanentes y GeoJSON de las entidades de Open Salamanca.

Genera:
    geo/barrios.geojson         49 barrios de la capital (polígonos de la IDE municipal)
    geo/municipios.geojson      362 municipios de la provincia (puntos)
    geo/equipamientos.geojson   centros de salud, hospitales, colegios, museos,
                                bibliotecas, parques y paradas de autobús
    id/barrios.json             registro de identificadores de barrio
    id/municipios.json          registro de identificadores de municipio
    id/barrio/<slug>.html       página de cada identificador de barrio
    id/municipio/<ine>.html     página de cada identificador de municipio
    _data/wikidata_barrios.json correspondencias de barrios (las usa _layouts/barrio.html)
Lee _data/wikidata_municipios.json (caché; se renueva con --actualizar-wikidata).

Los identificadores son URIs que no cambian aunque cambie la ficha:
    https://opensalamanca.es/id/barrio/<slug>
    https://opensalamanca.es/id/municipio/<código INE de 5 cifras>
Cada uno se enlaza con Wikidata (sameAs) cuando hay correspondencia exacta.
Municipios: por código INE (Wikidata P772), automático y sin ambigüedad.
Barrios: tabla WIKIDATA_BARRIOS, revisada a mano (solo coincidencias claras).

Uso (desde la raíz del repo; solo librería estándar):
    python3 scripts/identificadores/generar_geo_ids.py
    python3 scripts/identificadores/generar_geo_ids.py --actualizar-wikidata
"""
import csv
import html
import json
import sys
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BASE = "https://opensalamanca.es"
CACHE_WD = ROOT / "_data/wikidata_municipios.json"
WD = "https://www.wikidata.org/wiki/"

# Revisado a mano el 12-12-2026: elementos de Wikidata con P131 = Salamanca (Q15695)
# que corresponden sin duda a un barrio de la IDE. «Barrio Garrido» (Q5720447)
# abarca Garrido Norte y Garrido Sur, así que no se asigna a ninguno.
WIKIDATA_BARRIOS = {
    "pizarrales": "Q24939503",
    "san-bernardo": "Q25413925",
    "oeste": "Q24027263",
    "chamberi": "Q76749877",
    "tejares": "Q5398126",
}
LICENCIA = "CC BY 4.0, citando «Open Salamanca» (https://opensalamanca.es)"


def leer(nombre):
    return json.loads((ROOT / nombre).read_text(encoding="utf-8"))


def escribir(ruta, texto):
    ruta = ROOT / ruta
    ruta.parent.mkdir(parents=True, exist_ok=True)
    ruta.write_text(texto, encoding="utf-8")


def escribir_json(ruta, obj, compacto=False):
    escribir(ruta, json.dumps(obj, ensure_ascii=False, indent=None if compacto else 1,
                              separators=(",", ":") if compacto else None) + "\n")


def actualizar_wikidata():
    q = ('SELECT ?item ?ine WHERE { ?item wdt:P772 ?ine . FILTER(STRSTARTS(?ine, "37")) '
         'FILTER(STRLEN(?ine)=5) }')
    url = "https://query.wikidata.org/sparql?" + urllib.parse.urlencode({"query": q})
    req = urllib.request.Request(url, headers={"Accept": "application/sparql-results+json",
                                               "User-Agent": "OpenSalamancaBot/1.0 (https://opensalamanca.es)"})
    with urllib.request.urlopen(req, timeout=60) as r:
        filas = json.load(r)["results"]["bindings"]
    m = {f["ine"]["value"]: f["item"]["value"].rsplit("/", 1)[-1] for f in filas}
    if len(m) < 350:
        sys.exit(f"Wikidata devolvió solo {len(m)} municipios; no se actualiza la caché.")
    escribir_json(CACHE_WD, {"fuente": "Wikidata, propiedad P772 (código INE de municipio)",
                             "consulta": q, "municipios": dict(sorted(m.items()))})
    print(f"Caché de Wikidata actualizada: {len(m)} municipios.")


def anillo(r):
    """[[lat, lng], ...] -> [[lng, lat], ...] cerrado."""
    c = [[p[1], p[0]] for p in r]
    if c and c[0] != c[-1]:
        c.append(c[0])
    return c


def barrios():
    pob = leer("barrios-poblacion.json")
    geo = dict((n, g) for n, g in pob["geo"])
    indice = {b["nombre"]: b for b in leer("_data/barrios_indice.json")["barrios"]}
    feats, registro = [], []
    for nombre, hab, h0, h15, h65, hom, muj, km2 in pob["barrios"]:
        ficha = indice.get(nombre)
        slug = ficha["slug"] if ficha else None
        props = {
            "nombre": nombre, "habitantes": hab, "menores_15": h0, "de_15_a_64": h15,
            "mayores_65": h65, "mujeres": muj, "hombres": hom, "superficie_km2": km2,
        }
        if slug:
            props.update({"id": f"{BASE}/id/barrio/{slug}", "slug": slug,
                          "ficha": f"{BASE}/barrios/{slug}"})
            if slug in WIKIDATA_BARRIOS:
                props["wikidata"] = WIKIDATA_BARRIOS[slug]
            if ficha.get("renta"):
                props["renta_neta_persona_2024"] = ficha["renta"]
        multi = [[anillo(r) for r in poly] for poly in geo.get(nombre, [])]
        feats.append({"type": "Feature", "id": slug or nombre,
                      "geometry": {"type": "MultiPolygon", "coordinates": multi} if multi else None,
                      "properties": props})
        if slug:
            registro.append({"id": props["id"], "slug": slug, "nombre": nombre,
                             "wikidata": WD + WIKIDATA_BARRIOS[slug] if slug in WIKIDATA_BARRIOS else None,
                             "ficha": props["ficha"], "ficha_json": f"{BASE}/barrios/{slug}.json",
                             "habitantes": hab, "centro": ficha and leer(f"_data/barrios/{slug}.json").get("centro")})
    escribir_json("geo/barrios.geojson", {
        "type": "FeatureCollection",
        "name": "Barrios de Salamanca",
        "fuente": "Capa de indicadores por barrio de la IDE del Ayuntamiento de Salamanca (límites, población por edad y sexo, superficie; la capa no indica el año) e INE, Atlas de distribución de renta de los hogares 2024 (renta)",
        "licencia": LICENCIA,
        "nota": "Coordenadas WGS84 (EPSG:4326) en orden longitud, latitud. Los barrios con menos de 500 habitantes no tienen ficha ni identificador.",
        "features": feats}, compacto=True)
    return sorted(registro, key=lambda r: r["slug"])


def municipios():
    wd = leer("_data/wikidata_municipios.json")["municipios"]
    fichas = {}
    for p in (ROOT / "_data/municipios").glob("*.json"):
        d = json.loads(p.read_text(encoding="utf-8"))
        fichas[d["codigo_ine"]] = d["slug"]
    elec = leer("elecciones/municipales-2023-05.json")["municipios"]
    feats, registro = [], []
    with open(ROOT / "datos/padron-municipios-provincia.csv", encoding="utf-8-sig") as f:
        filas = list(csv.DictReader(f))
    if not any(r["codigo_ine"] == "37274" for r in filas):
        # El CSV del padrón provincial no incluye la capital: se añade con las
        # coordenadas del mapa electoral y la población del índice de municipios.
        co = leer("municipios-salamanca-coords.json")["37274"]
        filas.append({"codigo_ine": "37274", "municipio": "Salamanca", "lat": co["lat"], "lng": co["lng"],
                      "padron_2026": leer("_data/municipios_indice.json")["poblacion_capital"]})
    if True:
        for fila in sorted(filas, key=lambda r: r["codigo_ine"]):
            ine = fila["codigo_ine"]
            pob = int(fila["padron_2026"]) if fila.get("padron_2026") else None
            e = elec.get(ine)
            ganador = None
            if e and e.get("resultados"):
                ganador = max(e["resultados"], key=lambda r: r["votos"])["siglas"]
            props = {"id": f"{BASE}/id/municipio/{ine}", "codigo_ine": ine, "nombre": fila["municipio"],
                     "poblacion_2026": pob, "wikidata": wd.get(ine),
                     "ganador_municipales_2023": ganador}
            if ine in fichas:
                props["ficha"] = f"{BASE}/municipios/{fichas[ine]}"
            if ine == "37274":
                props["ficha"] = f"{BASE}/"  # la capital: todo el portal trata de ella
            lat, lng = float(fila["lat"]), float(fila["lng"])
            feats.append({"type": "Feature", "id": ine,
                          "geometry": {"type": "Point", "coordinates": [lng, lat]}, "properties": props})
            registro.append({"id": props["id"], "codigo_ine": ine, "nombre": fila["municipio"],
                             "wikidata": WD + wd[ine] if ine in wd else None,
                             "ficha": props.get("ficha"),
                             "ficha_json": f"{BASE}/municipios/{fichas[ine]}.json" if ine in fichas else None,
                             "poblacion_2026": pob, "ganador_municipales_2023": ganador,
                             "lat": lat, "lng": lng})
    escribir_json("geo/municipios.geojson", {
        "type": "FeatureCollection", "name": "Municipios de la provincia de Salamanca",
        "fuente": "INE (padrón municipal a 1 de enero de 2026 y códigos de municipio), Ministerio del Interior (municipales de 2023), Wikidata (identificadores)",
        "licencia": LICENCIA,
        "nota": "Un punto por municipio en su núcleo principal; no son límites municipales. WGS84, longitud y latitud.",
        "features": feats}, compacto=True)
    return registro


def equipamientos():
    feats = []

    def add(tipo, nombre, lat, lng, **extra):
        if lat is None or lng is None:
            return
        props = {"tipo": tipo, "nombre": nombre}
        props.update({k: v for k, v in extra.items() if v})
        feats.append({"type": "Feature", "geometry": {"type": "Point", "coordinates": [round(lng, 6), round(lat, 6)]},
                      "properties": props})

    for c in leer("centros-salud.json")["centros"]:
        add("centro de salud", c["nombre"], c.get("lat"), c.get("lng"), direccion=c.get("direccion"),
            zona_basica=c.get("zona_basica"), pagina=f"{BASE}/centros-salud-salamanca")
    for h in leer("hospitales-salamanca.json")["hospitales"]:
        co = h.get("coordenadas") or {}
        add("hospital", h["nombre_oficial"], co.get("lat"), co.get("lon"), direccion=h.get("direccion"),
            titularidad=h.get("titularidad"), pagina=f"{BASE}/hospitales-salamanca")
    for c in leer("centros-educativos-salamanca.json")["centros"]:
        add("centro educativo", c["nombre"], c.get("lat"), c.get("lon"), codigo_centro=c.get("codigo_centro"),
            titularidad=c.get("titularidad"), etapas=", ".join(c.get("etapas") or []),
            direccion=c.get("direccion"), pagina=f"{BASE}/listado-colegios-salamanca")
    museos = leer("museos-salamanca.json")
    for m in museos["capital"] + museos["provincia"]:
        co = m.get("coordenadas") or {}
        add("museo", m["nombre_oficial"], co.get("lat"), co.get("lon"), municipio=m.get("municipio", "Salamanca"),
            direccion=m.get("direccion"), tematica=m.get("tematica"), pagina=f"{BASE}/museos-salamanca")
    tipos = {"biblioteca": "biblioteca municipal", "parque": "parque", "bus": "parada de autobús urbano"}
    for cat, nombre, lat, lng in leer("servicios-proximidad-salamanca.json")["servicios"]:
        if cat in tipos:
            add(tipos[cat], nombre, lat, lng, pagina=f"{BASE}/ciudad-15-minutos-salamanca")
    escribir_json("geo/equipamientos.geojson", {
        "type": "FeatureCollection", "name": "Equipamientos públicos de Salamanca",
        "fuente": "Junta de Castilla y León y Sacyl (centros de salud, hospitales, centros educativos), IDE del Ayuntamiento de Salamanca (bibliotecas, parques, paradas), webs oficiales de cada museo. Detalle de fuentes en la página de cada tipo (propiedad «pagina»).",
        "licencia": LICENCIA,
        "nota": "Puntos WGS84 en orden longitud, latitud. La propiedad «tipo» distingue cada clase de equipamiento.",
        "features": feats}, compacto=True)
    return len(feats)


PAGINA = """---
layout: default
title: {titulo}
description: {descripcion}
noindex: true
sitemap: false
permalink: {permalink}
---
<section class="featured dataset">
  <div class="container">
    <div class="section-header">
      <h1 class="section-title">{h1}</h1>
      <p class="section-description">Identificador permanente de Open Salamanca: <code>{uri}</code></p>
    </div>
    <table class="data-table id-tabla">
      <tbody>
{filas}
      </tbody>
    </table>
    <p>{enlace}</p>
    <p>Esta dirección no cambiará aunque cambie la ficha. Úsala para enlazar o citar esta entidad. Registro completo: <a href="{registro}">{registro}</a>.</p>
  </div>
</section>
<script type="application/ld+json">
{jsonld}
</script>
"""


def fila(k, v):
    return f"        <tr><th scope=\"row\">{html.escape(k)}</th><td>{v}</td></tr>"


def paginas_id(reg_b, reg_m):
    for d in (ROOT / "id/barrio", ROOT / "id/municipio"):
        if d.exists():
            for p in d.glob("*.html"):
                p.unlink()
    for b in reg_b:
        filas = [fila("Nombre", html.escape(b["nombre"])), fila("Tipo", "Barrio de Salamanca (capital)"),
                 fila("Habitantes", f"{b['habitantes']:,}".replace(",", ".") + " (IDE municipal)")]
        same = [b["ficha"]]
        if b["wikidata"]:
            filas.append(fila("Wikidata", f'<a href="{b["wikidata"]}">{b["wikidata"].rsplit("/", 1)[-1]}</a>'))
            same.append(b["wikidata"])
        filas.append(fila("Datos", f'<a href="{b["ficha_json"]}">JSON</a> · <a href="/geo/barrios.geojson">GeoJSON</a>'))
        ld = {"@context": "https://schema.org", "@type": "Place", "@id": b["id"], "name": f"{b['nombre']}, Salamanca",
              "url": b["ficha"], "sameAs": same,
              "containedInPlace": {"@type": "City", "@id": f"{BASE}/id/municipio/37274", "name": "Salamanca",
                                   "sameAs": WD + "Q15695"}}
        if b.get("centro"):
            ld["geo"] = {"@type": "GeoCoordinates", "latitude": b["centro"][0], "longitude": b["centro"][1]}
        escribir(f"id/barrio/{b['slug']}.html", PAGINA.format(
            titulo=json.dumps(f"{b['nombre']}: identificador de barrio", ensure_ascii=False),
            descripcion=json.dumps(f"Identificador permanente del barrio {b['nombre']} de Salamanca en Open Salamanca, con su correspondencia en Wikidata.", ensure_ascii=False),
            permalink=f"id/barrio/{b['slug']}", h1=html.escape(b["nombre"]), uri=b["id"], filas="\n".join(filas),
            enlace=f'Ficha completa: <a href="{b["ficha"]}">{b["ficha"]}</a>', registro=f"{BASE}/id/barrios.json",
            jsonld=json.dumps(ld, ensure_ascii=False, indent=1)))
    for m in reg_m:
        filas = [fila("Nombre", html.escape(m["nombre"])), fila("Código INE", m["codigo_ine"]),
                 fila("Provincia", "Salamanca (Castilla y León)")]
        if m["poblacion_2026"] is not None:
            filas.append(fila("Población", f"{m['poblacion_2026']:,}".replace(",", ".") + " habitantes (INE, 1 de enero de 2026)"))
        if m["ganador_municipales_2023"]:
            filas.append(fila("Lista más votada en las municipales de 2023", html.escape(m["ganador_municipales_2023"])))
        filas.append(fila("Coordenadas", f"{m['lat']}, {m['lng']}"))
        same = []
        if m["wikidata"]:
            filas.append(fila("Wikidata", f'<a href="{m["wikidata"]}">{m["wikidata"].rsplit("/", 1)[-1]}</a>'))
            same.append(m["wikidata"])
        if m["ficha"]:
            same.insert(0, m["ficha"])
        enlace = (f'Ficha completa: <a href="{m["ficha"]}">{m["ficha"]}</a>' if m["ficha"] else
                  'Este municipio aún no tiene ficha. Sus resultados electorales están en <a href="/elecciones/">Elecciones en Salamanca</a> y su padrón desde 1996 en <a href="/datos/padron-municipios-provincia.csv">padron-municipios-provincia.csv</a>.')
        ld = {"@context": "https://schema.org", "@type": ["City", "AdministrativeArea"], "@id": m["id"],
              "name": m["nombre"],
              "identifier": {"@type": "PropertyValue", "propertyID": "Código INE de municipio", "value": m["codigo_ine"]},
              "geo": {"@type": "GeoCoordinates", "latitude": m["lat"], "longitude": m["lng"]},
              "containedInPlace": {"@type": "AdministrativeArea", "name": "Provincia de Salamanca", "sameAs": WD + "Q71080"}}
        if m["ficha"]:
            ld["url"] = m["ficha"]
        if same:
            ld["sameAs"] = same
        if m["poblacion_2026"] is not None:
            ld["population"] = m["poblacion_2026"]
        escribir(f"id/municipio/{m['codigo_ine']}.html", PAGINA.format(
            titulo=json.dumps(f"{m['nombre']}: identificador de municipio", ensure_ascii=False),
            descripcion=json.dumps(f"Identificador permanente del municipio de {m['nombre']} (Salamanca), código INE {m['codigo_ine']}, en Open Salamanca, con su correspondencia en Wikidata.", ensure_ascii=False),
            permalink=f"id/municipio/{m['codigo_ine']}", h1=html.escape(m["nombre"]), uri=m["id"], filas="\n".join(filas),
            enlace=enlace, registro=f"{BASE}/id/municipios.json", jsonld=json.dumps(ld, ensure_ascii=False, indent=1)))


def main():
    if "--actualizar-wikidata" in sys.argv:
        actualizar_wikidata()
    reg_b = barrios()
    reg_m = municipios()
    n_eq = equipamientos()
    nota = ("Identificadores permanentes de Open Salamanca. La URI de «id» no cambia aunque cambie la ficha; "
            "úsala para enlazar entidades. «wikidata» solo se rellena cuando la correspondencia es exacta.")
    escribir_json("id/barrios.json", {"nota": nota, "licencia": LICENCIA, "barrios": reg_b})
    escribir_json("id/municipios.json", {"nota": nota + " Municipios enlazados con Wikidata por código INE (P772).",
                                         "licencia": LICENCIA, "municipios": reg_m})
    escribir_json("_data/wikidata_barrios.json", {"nota": "Generado desde WIKIDATA_BARRIOS en scripts/identificadores/generar_geo_ids.py", "barrios": WIKIDATA_BARRIOS})
    paginas_id(reg_b, reg_m)
    print(f"{len(reg_b)} barrios, {len(reg_m)} municipios "
          f"({sum(1 for m in reg_m if m['wikidata'])} con Wikidata), {n_eq} equipamientos.")


if __name__ == "__main__":
    main()
