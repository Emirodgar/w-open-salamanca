#!/usr/bin/env python3
"""Genera los ficheros de descubrimiento del catálogo de datos de Open Salamanca
a partir del front matter de las páginas y de _data/csv_catalogo.json:

    _data/catalogo_datos.json   lista normalizada (la usa el layout en la portada)
    catalogo.jsonld             catálogo completo en schema.org (DataCatalog + Dataset)
    catalogo.rdf                catálogo en DCAT-AP-ES (RDF/XML), el perfil de datos.gob.es
    feed.xml                    Atom con investigaciones y datasets nuevos o actualizados
    openapi.json                descripción OpenAPI 3.1 de las rutas estables de /api-datos

Una página es un dataset si declara `dataset_files` en su front matter o si
alguna descarga de _data/csv_catalogo.json apunta a ella (campo `pagina`).

Uso (desde la raíz del repo):
    pip install pyyaml
    python3 scripts/catalogo/generar_catalogo.py
"""
import json
import re
import sys
from datetime import date, datetime, timezone
from pathlib import Path
from xml.sax.saxutils import escape

import yaml

ROOT = Path(__file__).resolve().parents[2]
BASE = "https://opensalamanca.es"
LICENCIA = "https://creativecommons.org/licenses/by/4.0/"
ORG_ID = BASE + "/#organization"
CATALOGO_ID = BASE + "/#datacatalog"
CIUDAD = {"nombre": "Salamanca (municipio), España", "wikidata": "http://www.wikidata.org/entity/Q15695",
          "lat": 40.9701, "lng": -5.6635}
PROVINCIA = {"nombre": "Provincia de Salamanca, España", "wikidata": "http://www.wikidata.org/entity/Q71080",
             "lat": 40.8, "lng": -6.0}
CARPETAS_PROVINCIA = {"municipios", "empresas", "elecciones"}
DCAT_PROVINCIA = "http://datos.gob.es/recurso/sector-publico/territorio/Provincia/Salamanca"

# Categorías del sitio -> sectores de la taxonomía de datos.gob.es (NTI-RISP)
SECTOR_NTI = "http://datos.gob.es/kos/sector-publico/sector/"
SECTORES = {
    "Cultura y Ocio": "cultura-ocio", "Demografia": "demografia", "Economia": "economia",
    "Educacion": "educacion", "Hacienda Local": "hacienda", "Medio Ambiente": "medio-ambiente",
    "Mercado Laboral": "empleo", "Movilidad": "transporte", "Politica": "sector-publico",
    "Salud": "salud", "Turismo": "turismo", "Urbanismo": "urbanismo-infraestructuras",
    # temas de csv_catalogo
    "Barrios": "demografia", "Provincia": "demografia", "Elecciones": "sector-publico",
    "Hacienda local": "hacienda", "Política": "sector-publico", "Economía": "economia",
    "Servicios sociales": "sociedad-bienestar", "Educación": "educacion", "Cultura": "cultura-ocio",
    "Administración": "sector-publico",
}
TEMA_LEGIBLE = {"Demografia": "Demografía", "Economia": "Economía", "Educacion": "Educación",
                "Politica": "Política", "Hacienda Local": "Hacienda local"}
MEDIA = {".csv": ("text/csv", "CSV"), ".json": ("application/json", "JSON"),
         ".xml": ("application/xml", "XML"), ".geojson": ("application/geo+json", "GeoJSON")}


def leer_front_matter(ruta):
    texto = ruta.read_text(encoding="utf-8")
    if not texto.startswith("---"):
        return None
    fin = texto.find("\n---", 3)
    if fin < 0:
        return None
    try:
        return yaml.safe_load(texto[3:fin]) or {}
    except yaml.YAMLError as e:
        print(f"Aviso: front matter ilegible en {ruta}: {e}", file=sys.stderr)
        return None


def a_fecha(valor):
    """Acepta date de YAML, 'AAAA-MM-DD' o 'DD-MM-AAAA'. Devuelve 'AAAA-MM-DD' o None."""
    if not valor:
        return None
    if isinstance(valor, datetime):
        return valor.date().isoformat()
    if isinstance(valor, date):
        return valor.isoformat()
    s = str(valor).strip()
    for fmt in ("%Y-%m-%d", "%d-%m-%Y", "%d/%m/%Y"):
        try:
            return datetime.strptime(s[:10], fmt).date().isoformat()
        except ValueError:
            pass
    return None


def url_de(ruta, fm):
    perm = fm.get("permalink")
    if perm:
        perm = str(perm).strip()
        return perm if perm.startswith("/") else "/" + perm
    rel = ruta.relative_to(ROOT).as_posix()
    if rel.endswith("index.html"):
        return "/" + rel[: -len("index.html")]
    return "/" + rel[: -len(".html")]


def es_provincial(fm, csvs):
    if str(fm.get("dataset_spatial", "")).lower() == "provincia":
        return True
    if str(fm.get("dataset_spatial", "")).lower() == "ciudad":
        return False
    texto = " ".join(str(fm.get(k, "")) for k in ("title", "dataset_name")).lower()
    if "provincia" in texto or "municipios" in texto:
        return True
    return any(c.get("tema") == "Provincia" or "provincia" in c.get("archivo", "") for c in csvs)


def periodo(temporal):
    """'2024', '2021-2025', '2024/2025', '1996-2026' -> (inicio, fin) en años, o None."""
    if not temporal:
        return None
    anos = re.findall(r"(?<!\d)(1[89]\d\d|20\d\d)(?!\d)", str(temporal))
    if not anos:
        return None
    return min(anos), max(anos)


def cargar_datasets():
    csv_cat = json.loads((ROOT / "_data/csv_catalogo.json").read_text(encoding="utf-8"))
    csv_por_pagina = {}
    for c in csv_cat.get("datasets", []):
        csv_por_pagina.setdefault(c["pagina"], []).append(c)

    excluir = {"_site", "_includes", "_layouts", "node_modules", "vendor", "scripts", "cloudflare-worker"}
    datasets = []
    for ruta in sorted(ROOT.rglob("*.html")):
        partes = ruta.relative_to(ROOT).parts
        if partes[0] in excluir or partes[0].startswith("."):
            continue
        fm = leer_front_matter(ruta)
        if not fm or fm.get("noindex"):
            continue
        if "dataset_spatial" not in fm and partes[0] in CARPETAS_PROVINCIA:
            fm["dataset_spatial"] = "provincia"  # igual que los defaults de _config.yml
        url = url_de(ruta, fm)
        csvs = csv_por_pagina.get(url, [])
        archivos = fm.get("dataset_files") or []
        if not archivos and not csvs:
            continue

        distribuciones = []
        vistos = set()
        for f in archivos:
            f = str(f).lstrip("/")
            ext = Path(f).suffix.lower()
            tipo, formato = MEDIA.get(ext, ("application/octet-stream", ext.upper().lstrip(".")))
            u = f"{BASE}/{f}"
            if u in vistos:
                continue
            vistos.add(u)
            distribuciones.append({"titulo": f"{Path(f).name} ({formato})", "url": u,
                                   "media_type": tipo, "formato": formato})
        columnas = []
        for c in csvs:
            u = BASE + c["url"]
            if u in vistos:
                continue
            vistos.add(u)
            distribuciones.append({"titulo": c["titulo"], "descripcion": c.get("descripcion"),
                                   "url": u, "media_type": "text/csv", "formato": "CSV",
                                   "filas": c.get("filas"), "columnas": c.get("columnas", []),
                                   "actualizado": c.get("actualizado")})
            columnas += [x for x in c.get("columnas", []) if x not in columnas]

        emitido = a_fecha(fm.get("date"))
        modificado = a_fecha(fm.get("modified")) or emitido
        for c in csvs:  # la descarga CSV más reciente cuenta como modificación
            a = a_fecha(c.get("actualizado"))
            if a and (not modificado or a > modificado):
                modificado = a
        categoria = fm.get("folder") or (csvs[0]["tema"] if csvs else "") or ""
        provincial = es_provincial(fm, csvs)
        datasets.append({
            "id": f"{BASE}{url}#dataset",
            "pagina": BASE + url,
            "url": url,
            "titulo": str(fm.get("dataset_name") or fm.get("title") or "").strip(),
            "titulo_pagina": str(fm.get("title") or "").strip(),
            "descripcion": re.sub(r"\s+", " ", str(fm.get("description") or "")).strip(),
            "categoria": TEMA_LEGIBLE.get(categoria, categoria),
            "sector_nti": SECTORES.get(categoria, "sector-publico"),
            "emitido": emitido,
            "modificado": modificado,
            "fuente": fm.get("dataset_source"),
            "fuente_url": fm.get("dataset_source_url"),
            "cobertura_temporal": str(fm["dataset_temporal"]) if fm.get("dataset_temporal") else None,
            "ambito": "provincia" if provincial else "ciudad",
            "variables": columnas,
            "distribuciones": distribuciones,
        })
    return datasets


# ---------------------------------------------------------------- schema.org

def lugar_schema(ambito):
    p = PROVINCIA if ambito == "provincia" else CIUDAD
    return {"@type": "AdministrativeArea" if ambito == "provincia" else "City", "name": p["nombre"],
            "sameAs": p["wikidata"].replace("http://www.wikidata.org/entity/", "https://www.wikidata.org/wiki/"),
            "geo": {"@type": "GeoCoordinates", "latitude": p["lat"], "longitude": p["lng"]}}


def dataset_schema(d):
    o = {
        "@type": "Dataset", "@id": d["id"], "name": d["titulo"], "description": d["descripcion"],
        "url": d["pagina"], "inLanguage": "es", "isAccessibleForFree": True, "license": LICENCIA,
        "creator": {"@id": ORG_ID}, "publisher": {"@id": ORG_ID},
        "includedInDataCatalog": {"@id": CATALOGO_ID},
        "keywords": [k for k in (d["categoria"], "Salamanca", "datos abiertos") if k],
        "spatialCoverage": lugar_schema(d["ambito"]),
        "creditText": f"Open Salamanca ({BASE}), CC BY 4.0",
        "usageInfo": BASE + "/periodistas",
        "measurementTechnique": f"Datos de fuentes oficiales recopilados, depurados y verificados según la metodología pública: {BASE}/metodologia",
    }
    if d["fuente"]:
        o["isBasedOn"] = {"@type": "CreativeWork", "name": d["fuente"]}
        if d["fuente_url"]:
            o["isBasedOn"]["url"] = d["fuente_url"]
    if d["cobertura_temporal"]:
        o["temporalCoverage"] = d["cobertura_temporal"]
    if d["emitido"]:
        o["datePublished"] = d["emitido"]
    if d["modificado"]:
        o["dateModified"] = d["modificado"]
        o["version"] = d["modificado"]
    if d["variables"]:
        o["variableMeasured"] = [{"@type": "PropertyValue", "name": v} for v in d["variables"]]
    o["distribution"] = []
    for x in d["distribuciones"]:
        dd = {"@type": "DataDownload", "name": x["titulo"], "contentUrl": x["url"],
              "encodingFormat": x["media_type"]}
        if x.get("descripcion"):
            dd["description"] = x["descripcion"]
        o["distribution"].append(dd)
    return o


def escribir_jsonld(datasets, hoy):
    doc = {
        "@context": "https://schema.org",
        "@type": "DataCatalog", "@id": CATALOGO_ID,
        "name": "Catálogo de datos abiertos de Open Salamanca",
        "description": "Conjuntos de datos sobre la ciudad y la provincia de Salamanca, reunidos de fuentes oficiales, depurados y publicados con licencia CC BY 4.0.",
        "url": BASE + "/", "inLanguage": "es", "license": LICENCIA, "dateModified": hoy,
        "publisher": {"@type": "Organization", "@id": ORG_ID, "name": "Open Salamanca", "url": BASE + "/"},
        "creator": {"@id": ORG_ID},
        "spatialCoverage": lugar_schema("provincia"),
        "subjectOf": [
            {"@type": "WebPage", "name": "API de datos abiertos", "url": BASE + "/api-datos"},
            {"@type": "WebPage", "name": "Metodología", "url": BASE + "/metodologia"},
        ],
        "dataset": [dataset_schema(d) for d in datasets],
    }
    (ROOT / "catalogo.jsonld").write_text(json.dumps(doc, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")


# ---------------------------------------------------------------- DCAT-AP-ES

def x(s):
    return escape(str(s), {'"': "&quot;"})


def escribir_dcat(datasets, hoy):
    L = []
    a = L.append
    a('<?xml version="1.0" encoding="UTF-8"?>')
    a("<!-- Catálogo de Open Salamanca en DCAT-AP-ES (perfil de datos.gob.es). Generado por scripts/catalogo/generar_catalogo.py -->")
    a('<rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#"'
      ' xmlns:rdfs="http://www.w3.org/2000/01/rdf-schema#"'
      ' xmlns:dcat="http://www.w3.org/ns/dcat#"'
      ' xmlns:dct="http://purl.org/dc/terms/"'
      ' xmlns:foaf="http://xmlns.com/foaf/0.1/"'
      ' xmlns:vcard="http://www.w3.org/2006/vcard/ns#"'
      ' xmlns:schema="http://schema.org/"'
      ' xmlns:xsd="http://www.w3.org/2001/XMLSchema#">')
    a(f'<dcat:Catalog rdf:about="{BASE}/catalogo">')
    a(f"  <dct:identifier>{BASE}/catalogo</dct:identifier>")
    a('  <dct:title xml:lang="es">Catálogo de datos abiertos de Open Salamanca</dct:title>')
    a('  <dct:description xml:lang="es">Conjuntos de datos sobre la ciudad y la provincia de Salamanca, reunidos de fuentes oficiales, depurados y publicados con licencia CC BY 4.0.</dct:description>')
    a(f'  <dct:publisher><foaf:Agent rdf:about="{ORG_ID}"><foaf:name>Open Salamanca</foaf:name><foaf:homepage rdf:resource="{BASE}/"/></foaf:Agent></dct:publisher>')
    a('  <dct:issued rdf:datatype="http://www.w3.org/2001/XMLSchema#date">2025-01-01</dct:issued>')
    a(f'  <dct:modified rdf:datatype="http://www.w3.org/2001/XMLSchema#date">{hoy}</dct:modified>')
    a('  <dct:language rdf:resource="http://publications.europa.eu/resource/authority/language/SPA"/>')
    a(f'  <dct:spatial rdf:resource="{DCAT_PROVINCIA}"/>')
    a(f'  <foaf:homepage rdf:resource="{BASE}/"/>')
    a(f'  <dct:license rdf:resource="{LICENCIA}"/>')
    a('  <dcat:themeTaxonomy rdf:resource="http://datos.gob.es/kos/sector-publico/sector/"/>')
    for d in datasets:
        a(f'  <dcat:dataset><dcat:Dataset rdf:about="{x(d["id"])}">')
        a(f'    <dct:identifier>{x(d["id"])}</dct:identifier>')
        a(f'    <dct:title xml:lang="es">{x(d["titulo"])}</dct:title>')
        a(f'    <dct:description xml:lang="es">{x(d["descripcion"] or d["titulo"])}</dct:description>')
        a(f'    <dcat:theme rdf:resource="{SECTOR_NTI}{d["sector_nti"]}"/>')
        for k in (d["categoria"], "Salamanca", "datos abiertos"):
            if k:
                a(f'    <dcat:keyword xml:lang="es">{x(k)}</dcat:keyword>')
        if d["emitido"]:
            a(f'    <dct:issued rdf:datatype="http://www.w3.org/2001/XMLSchema#date">{d["emitido"]}</dct:issued>')
        if d["modificado"]:
            a(f'    <dct:modified rdf:datatype="http://www.w3.org/2001/XMLSchema#date">{d["modificado"]}</dct:modified>')
        a('    <dct:language rdf:resource="http://publications.europa.eu/resource/authority/language/SPA"/>')
        a(f'    <dct:publisher rdf:resource="{ORG_ID}"/>')
        a(f'    <dct:spatial rdf:resource="{DCAT_PROVINCIA}"/>')
        lugar = PROVINCIA if d["ambito"] == "provincia" else CIUDAD
        a(f'    <dct:spatial rdf:resource="{lugar["wikidata"]}"/>')
        p = periodo(d["cobertura_temporal"])
        if p:
            a('    <dct:temporal><dct:PeriodOfTime>'
              f'<schema:startDate rdf:datatype="http://www.w3.org/2001/XMLSchema#date">{p[0]}-01-01</schema:startDate>'
              f'<schema:endDate rdf:datatype="http://www.w3.org/2001/XMLSchema#date">{p[1]}-12-31</schema:endDate>'
              '</dct:PeriodOfTime></dct:temporal>')
        if d["fuente_url"]:
            a(f'    <dct:source rdf:resource="{x(d["fuente_url"])}"/>')
        a(f'    <dct:license rdf:resource="{LICENCIA}"/>')
        a(f'    <dcat:landingPage rdf:resource="{x(d["pagina"])}"/>')
        for di in d["distribuciones"]:
            a(f'    <dcat:distribution><dcat:Distribution rdf:about="{x(di["url"])}">')
            a(f'      <dct:title xml:lang="es">{x(di["titulo"])}</dct:title>')
            a(f'      <dcat:accessURL rdf:resource="{x(d["pagina"])}"/>')
            a(f'      <dcat:downloadURL rdf:resource="{x(di["url"])}"/>')
            a(f'      <dcat:mediaType rdf:resource="http://www.iana.org/assignments/media-types/{di["media_type"]}"/>')
            a(f'      <dct:format><dct:IMT><rdf:value>{di["media_type"]}</rdf:value><rdfs:label>{di["formato"]}</rdfs:label></dct:IMT></dct:format>')
            a(f'      <dct:license rdf:resource="{LICENCIA}"/>')
            a("    </dcat:Distribution></dcat:distribution>")
        a("  </dcat:Dataset></dcat:dataset>")
    a("</dcat:Catalog>")
    a("</rdf:RDF>")
    (ROOT / "catalogo.rdf").write_text("\n".join(L) + "\n", encoding="utf-8")


# ---------------------------------------------------------------- Atom

def escribir_feed(datasets, ahora):
    entradas = {}
    for d in datasets:
        if not d["modificado"]:
            continue
        nuevo = d["modificado"] == d["emitido"]
        entradas[d["url"]] = {
            "id": f"tag:opensalamanca.es,{d['modificado']}:{d['url']}",
            "titulo": ("Nuevo: " if nuevo else "Actualizado: ") + d["titulo_pagina"],
            "url": d["pagina"], "fecha": d["modificado"], "publicado": d["emitido"] or d["modificado"],
            "resumen": d["descripcion"], "categoria": d["categoria"],
            "fuente": d["fuente"],
        }
    inv = json.loads((ROOT / "_data/investigaciones.json").read_text(encoding="utf-8"))
    for i in inv:
        f = a_fecha(i.get("fecha"))
        if not f:
            continue
        entradas[i["url"]] = {
            "id": f"tag:opensalamanca.es,{f}:{i['url']}",
            "titulo": "Investigación: " + i["titulo"], "url": BASE + i["url"],
            "fecha": max(f, entradas.get(i["url"], {}).get("fecha", f)), "publicado": f,
            "resumen": i.get("hallazgo", ""), "categoria": i.get("tema", "Investigaciones"),
            "fuente": i.get("cruza"),
        }
    lista = sorted(entradas.values(), key=lambda e: (e["fecha"], e["url"]), reverse=True)[:60]
    actualizado = lista[0]["fecha"] if lista else ahora[:10]

    L = []
    a = L.append
    a('<?xml version="1.0" encoding="utf-8"?>')
    a('<feed xmlns="http://www.w3.org/2005/Atom" xml:lang="es">')
    a("  <title>Open Salamanca: datos e investigaciones nuevos y actualizados</title>")
    a("  <subtitle>Conjuntos de datos abiertos sobre Salamanca que se publican o actualizan, e investigaciones originales. Licencia CC BY 4.0.</subtitle>")
    a(f'  <link rel="self" type="application/atom+xml" href="{BASE}/feed.xml"/>')
    a(f'  <link rel="alternate" type="text/html" href="{BASE}/"/>')
    a(f"  <id>{BASE}/feed.xml</id>")
    a(f"  <updated>{actualizado}T00:00:00Z</updated>")
    a("  <author><name>Open Salamanca</name><uri>https://opensalamanca.es/acerca-de</uri></author>")
    a(f"  <rights>CC BY 4.0 - {LICENCIA}</rights>")
    for e in lista:
        resumen = (e["resumen"] or "").strip()
        if resumen and resumen[-1] not in ".!?)":
            resumen += "."
        if e.get("fuente"):
            resumen += f" Fuente: {e['fuente'].rstrip('.')}."
        a("  <entry>")
        a(f"    <title>{x(e['titulo'])}</title>")
        a(f'    <link rel="alternate" type="text/html" href="{x(e["url"])}"/>')
        a(f"    <id>{x(e['id'])}</id>")
        a(f"    <published>{e['publicado']}T00:00:00Z</published>")
        a(f"    <updated>{e['fecha']}T00:00:00Z</updated>")
        if e["categoria"]:
            a(f'    <category term="{x(e["categoria"])}"/>')
        a(f"    <summary>{x(resumen.strip())}</summary>")
        a("  </entry>")
    a("</feed>")
    (ROOT / "feed.xml").write_text("\n".join(L) + "\n", encoding="utf-8")


# ---------------------------------------------------------------- OpenAPI

def slugs(carpeta, sufijo="-json.json"):
    return sorted(p.name[: -len(sufijo)] for p in (ROOT / carpeta).glob("*" + sufijo))


def escribir_openapi(hoy):
    csv_cat = json.loads((ROOT / "_data/csv_catalogo.json").read_text(encoding="utf-8"))
    archivos = sorted(c["archivo"] for c in csv_cat.get("datasets", []))
    elecciones = sorted(p.stem for p in (ROOT / "elecciones").glob("*.json") if p.stem not in ("index",))

    def ruta(resumen, descripcion, tipo, parametro=None, ejemplo=None, enum=None):
        op = {"summary": resumen, "description": descripcion,
              "responses": {"200": {"description": "Fichero completo.", "content": {tipo: {}}},
                            "404": {"description": "No existe ese recurso."}}}
        if tipo == "text/csv":
            op["responses"]["200"]["content"][tipo] = {"schema": {"type": "string"}}
        elif tipo in ("application/json", "application/ld+json"):
            op["responses"]["200"]["content"][tipo] = {"schema": {"type": ["object", "array"]}}
        if parametro:
            sch = {"type": "string"}
            if enum:
                sch["enum"] = enum
            op["parameters"] = [{"name": parametro, "in": "path", "required": True, "schema": sch,
                                 **({"example": ejemplo} if ejemplo else {})}]
        return {"get": op}

    paths = {
        "/datos/catalogo.json": ruta("Catálogo de descargas CSV", "Título, descripción, fuente, página, filas, columnas y fecha de actualización de cada CSV.", "application/json"),
        "/datos/{archivo}.csv": ruta("Tabla en CSV", "UTF-8, separada por comas y con punto decimal. Los nombres de archivo están en /datos/catalogo.json.", "text/csv", "archivo", "barrios", archivos),
        "/datasets.json": ruta("Páginas de datos del sitio", "Título, descripción, categoría, URL y fecha de cada página de datos.", "application/json"),
        "/catalogo.jsonld": ruta("Catálogo completo en schema.org", "DataCatalog con todos los Dataset del sitio, sus descargas, fuentes, cobertura y fechas.", "application/ld+json"),
        "/catalogo.rdf": ruta("Catálogo completo en DCAT-AP-ES", "El mismo catálogo en RDF/XML con el perfil DCAT-AP-ES de datos.gob.es.", "application/rdf+xml"),
        "/feed.xml": ruta("Novedades (Atom)", "Datasets nuevos o actualizados e investigaciones, de más reciente a más antiguo.", "application/atom+xml"),
        "/barrios.json": ruta("Indicadores de los barrios", "Indicadores de los barrios de Salamanca capital.", "application/json"),
        "/barrios/{barrio}.json": ruta("Ficha de un barrio", "Resumen, datos y fuentes de un barrio.", "application/json", "barrio", "garrido-norte", slugs("barrios")),
        "/municipios-salamanca.json": ruta("Municipios principales", "Población, renta, variación y ganador de las municipales de los municipios principales de la provincia.", "application/json"),
        "/municipios/{municipio}.json": ruta("Ficha de un municipio", "Ficha de un municipio con código INE, población, renta, paro, elecciones y servicios.", "application/json", "municipio", "guijuelo", slugs("municipios")),
        "/elecciones/index.json": ruta("Elecciones disponibles", "Lista de elecciones con su identificador.", "application/json"),
        "/elecciones/{eleccion}.json": ruta("Resultados de una elección", "Resultados en los municipios de la provincia.", "application/json", "eleccion", "municipales-2023-05", elecciones),
        "/elecciones/politicos/{persona}.json": ruta("Ficha de un cargo político", "Ficha de un concejal o cargo político.", "application/json", "persona", "carlos-garcia-carbayo", slugs("elecciones/politicos")),
        "/empresas/{empresa}.json": ruta("Ficha de una empresa", "Ficha de una de las empresas con mayor facturación de la provincia.", "application/json", "empresa", None, slugs("empresas")),
        "/geo/{capa}.geojson": ruta("Capa geográfica en GeoJSON", "barrios: polígonos de los barrios de la capital; municipios: un punto por municipio de la provincia; equipamientos: servicios públicos. WGS84, longitud y latitud.", "application/geo+json", "capa", "barrios", ["barrios", "equipamientos", "municipios"]),
        "/id/barrios.json": ruta("Registro de identificadores de barrio", "URI permanente, nombre, Wikidata, ficha y centro de cada barrio.", "application/json"),
        "/id/municipios.json": ruta("Registro de identificadores de municipio", "URI permanente, código INE, Wikidata, ficha, población y coordenadas de los 362 municipios.", "application/json"),
        "/id/municipio/{ine}": ruta("Identificador permanente de un municipio", "Página del identificador con JSON-LD (schema.org) y enlaces a la ficha y a Wikidata.", "text/html", "ine", "37156"),
        "/id/barrio/{barrio}": ruta("Identificador permanente de un barrio", "Página del identificador con JSON-LD (schema.org) y enlaces a la ficha y a Wikidata.", "text/html", "barrio", "oeste", slugs("barrios")),
        "/llms.txt": ruta("Resumen para asistentes de IA", "Índice en texto de todo el sitio.", "text/plain"),
    }
    doc = {
        "openapi": "3.1.0",
        "info": {
            "title": "API de datos abiertos de Open Salamanca",
            "version": hoy,
            "summary": "Ficheros estáticos JSON, CSV y RDF sobre la ciudad y la provincia de Salamanca.",
            "description": "Solo lectura, sin registro ni clave. Todas las rutas son ficheros estáticos con CORS abierto según el alojamiento. Licencia de los datos: CC BY 4.0, citando «Open Salamanca» y enlazando la página de origen.",
            "license": {"name": "CC BY 4.0", "url": LICENCIA},
            "contact": {"name": "Open Salamanca", "url": BASE + "/contacto"},
        },
        "externalDocs": {"description": "Documentación de la API", "url": BASE + "/api-datos"},
        "servers": [{"url": BASE}],
        "paths": paths,
    }
    (ROOT / "openapi.json").write_text(json.dumps(doc, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")


def main():
    ahora = datetime.now(timezone.utc).isoformat(timespec="seconds")
    datasets = cargar_datasets()
    # Fecha del catálogo = la del dataset más reciente, no la de hoy: así el
    # workflow diario no genera commits si no ha cambiado nada.
    hoy = max((d["modificado"] for d in datasets if d["modificado"]), default=ahora[:10])
    datasets.sort(key=lambda d: d["url"])
    (ROOT / "_data/catalogo_datos.json").write_text(
        json.dumps([{"id": d["id"], "nombre": d["titulo"], "descripcion": d["descripcion"] or d["titulo"],
                     "url": d["pagina"]} for d in datasets],
                   ensure_ascii=False, indent=0) + "\n", encoding="utf-8")
    escribir_jsonld(datasets, hoy)
    escribir_dcat(datasets, hoy)
    escribir_feed(datasets, ahora)
    escribir_openapi(hoy)
    print(f"{len(datasets)} datasets, {sum(len(d['distribuciones']) for d in datasets)} descargas.")


if __name__ == "__main__":
    main()
