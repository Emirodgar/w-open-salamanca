"""Métricas de ruido y densidad por barrio para el mapa de capas.

Ruido
  Capa "Exposición de ruido en edificios" de la IDE municipal (campo gen, en dB):
  https://ide.aytosalamanca.es/geoserver/ide_salamanca_movilidad/ows?service=WFS&version=1.0.0&request=GetFeature&typeName=ide_salamanca_movilidad%3At0102_exposicion_de_ruido_en_edificios&outputFormat=application%2Fjson&srsName=EPSG:4326
  Mismo criterio que /ruido-edificios-salamanca: un valor por referencia catastral (el más alto),
  sin registros vacíos o a 0. Se calcula el % de viviendas en edificios con 65 dB o más.
  Además extrae las cuadrículas de 150 m publicadas en ruido-edificios-salamanca.html a
  ruido-cuadriculas.json, para que el mapa de capas muestre exactamente lo mismo que esa página.

Densidad
  Población de la métrica "poblacion" de barrios-metricas.json dividida entre la superficie
  del polígono aproximado del barrio (barrios-salamanca.json).

Uso
  python metricas_ruido_densidad.py <ruido.geojson> <carpeta_web>
"""
import json
import math
import re
import sys
from pathlib import Path

from shapely.geometry import Point, Polygon, shape
from shapely.prepared import prep

UMBRAL_DB = 65
MIN_VIVIENDAS = 100  # barrios con menos viviendas con dato de ruido no se colorean


def area_km2(coords_latlng):
    """Superficie aproximada de un polígono lat/lng (proyección equirrectangular local)."""
    lat0 = sum(c[0] for c in coords_latlng) / len(coords_latlng)
    kx = 111.320 * math.cos(math.radians(lat0))
    ky = 110.574
    return Polygon([(lng * kx, lat * ky) for lat, lng in coords_latlng]).area


def main(ruta_ruido, carpeta):
    carpeta = Path(carpeta)
    barrios = json.loads((carpeta / "barrios-salamanca.json").read_text(encoding="utf-8"))["barrios"]
    barrios_poly = [(b["nombre"], prep(Polygon([(lng, lat) for lat, lng in b["coordenadas"]]))) for b in barrios]

    # --- Ruido por edificio (máximo por referencia) ---
    feats = json.loads(Path(ruta_ruido).read_text(encoding="utf-8"))["features"]
    por_ref = {}
    for f in feats:
        p = f["properties"]
        db = p.get("gen")
        if not db or not f.get("geometry"):
            continue
        ref = p.get("reference") or p.get("localid")
        prev = por_ref.get(ref)
        if prev is None or db > prev["db"]:
            por_ref[ref] = {"db": db, "viv": int(p.get("numberofdw") or 0), "geom": f["geometry"]}
    print("edificios con dato de ruido:", len(por_ref))

    acum = {}
    for e in por_ref.values():
        c = shape(e["geom"]).representative_point()
        nombre = next((n for n, bp in barrios_poly if bp.contains(Point(c.x, c.y))), None)
        if not nombre or not e["viv"]:
            continue
        a = acum.setdefault(nombre, [0, 0])
        a[0] += e["viv"]
        if e["db"] >= UMBRAL_DB:
            a[1] += e["viv"]

    ruido = {n: round(100 * alto / tot, 1) for n, (tot, alto) in sorted(acum.items()) if tot >= MIN_VIVIENDAS}

    # --- Densidad ---
    met = json.loads((carpeta / "barrios-metricas.json").read_text(encoding="utf-8"))
    pob = met["metricas"]["poblacion"]["valores"]
    densidad = {}
    for b in barrios:
        if b["nombre"] in pob:
            densidad[b["nombre"]] = round(pob[b["nombre"]] / area_km2(b["coordenadas"]))

    met["metricas"]["ruido_65"] = {
        "etiqueta": "Viviendas en edificios con 65 dB o más (IDE municipal)",
        "unidad": "%", "fuente": "/ruido-edificios-salamanca",
        "valores": ruido,
    }
    met["metricas"]["densidad"] = {
        "etiqueta": "Densidad de población (aproximada)",
        "unidad": "hab./km²", "fuente": "/poblacion-demografia",
        "valores": densidad,
    }
    (carpeta / "barrios-metricas.json").write_text(json.dumps(met, ensure_ascii=False, indent=2), encoding="utf-8")

    # --- Cuadrículas publicadas en la página de ruido ---
    html = (carpeta / "ruido-edificios-salamanca.html").read_text(encoding="utf-8")
    celdas = json.loads(re.search(r"const celdas = (\[\[.*?\]\]);", html, re.S).group(1))
    (carpeta / "ruido-cuadriculas.json").write_text(json.dumps({
        "nota": "Cuadrículas de 150 m de /ruido-edificios-salamanca (IDE municipal, capa de exposición de ruido en edificios). Solo cuadrículas con 4 o más edificios.",
        "campos": ["lat_sur", "lng_oeste", "edificios", "db_mediano", "pct_65db"],
        "tamano_grados": [0.00135, 0.00178],
        "celdas": celdas,
    }, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")

    print("ruido:", len(ruido), "barrios; densidad:", len(densidad), "barrios; cuadrículas:", len(celdas))
    for n in sorted(densidad, key=lambda k: -densidad[k])[:8]:
        print(f"  {n}: {densidad[n]} hab/km2, ruido {ruido.get(n)} %")


if __name__ == "__main__":
    main(*sys.argv[1:3])
