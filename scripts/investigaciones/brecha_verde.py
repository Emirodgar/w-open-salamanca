#!/usr/bin/env python3
"""Investigación «¿Existe una brecha verde en Salamanca?».

Cruza, por sección censal y por barrio de la ciudad:
  - vegetación: NDVI de Sentinel-2 L2A (10 m), mediana de 7 escenas sin nubes del verano de 2025
  - temperatura de superficie: banda térmica de Landsat 8/9 Collection 2 L2 (ST_B10), 5 escenas del verano de 2025
  - renta neta media por persona (INE, ADRH, tabla 31178)
  - población, edad media y % de 65 y más años (INE, ADRH, tabla 31186)
  - límites de secciones censales (INE) y de barrios (barrios-poblacion.json, aproximados)

Las imágenes se piden ya recortadas a la API pública de Microsoft Planetary Computer
(titiler, formato .npy), así que solo hacen falta numpy, shapely, requests y Pillow.

Uso, desde la raíz del sitio (w-open-salamanca):
    python scripts/investigaciones/brecha_verde.py

Escribe:
  - investigaciones/brecha-verde-salamanca.json   datos por sección y barrio + estadísticos
  - investigaciones/brecha-verde-salamanca.csv    datos por sección censal (descarga)
  - assets/investigaciones/brecha-verde-ndvi.png  capa de vegetación para el mapa
"""
import csv
import io
import json
import os
import tempfile
import urllib.request
from datetime import date

import numpy as np
import requests
import shapely
from PIL import Image
from shapely.geometry import MultiPolygon, Polygon
from shapely.ops import unary_union

ANIO = 2024
MUN = "37274"
X0, Y0, X1, Y1 = -5.75, 40.90, -5.58, 41.02
W, H = 1430, 1330                         # ~10 m por píxel
UMBRAL = 0.4                              # NDVI a partir del cual un píxel cuenta como vegetación densa en verano
CACHE = os.path.join(tempfile.gettempdir(), "opensalamanca-brecha-verde")
API = "https://planetarycomputer.microsoft.com/api/data/v1/item/bbox/%s,%s,%s,%s/%dx%d.npy" % (X0, Y0, X1, Y1, W, H)

S2 = [  # tesela 30TTL, nubosidad < 0,1 %
    "S2B_MSIL2A_20250627T112119_R037_T30TTL_20250627T133415",
    "S2A_MSIL2A_20250701T110711_R137_T30TTL_20250701T153201",
    "S2A_MSIL2A_20250721T110711_R137_T30TTL_20250721T174012",
    "S2C_MSIL2A_20250722T112141_R037_T30TTL_20250722T145513",
    "S2C_MSIL2A_20250729T110641_R137_T30TTL_20250729T152017",
    "S2A_MSIL2A_20250731T110651_R137_T30TTL_20250731T163616",
    "S2C_MSIL2A_20250828T110641_R137_T30TTL_20250828T151013",
]
LANDSAT = [  # nubosidad de escena < 0,1 %
    "LC08_L2SP_203032_20250716_02_T1",
    "LC08_L2SP_202032_20250725_02_T1",
    "LC09_L2SP_203031_20250708_02_T1",
    "LC09_L2SP_203032_20250809_02_T1",
    "LC08_L2SP_202032_20250810_02_T1",
]


def raster(coll, item, expr):
    os.makedirs(CACHE, exist_ok=True)
    f = os.path.join(CACHE, item + ".npy")
    if not os.path.exists(f):
        r = requests.get(API, params={"collection": coll, "item": item, "expression": expr, "asset_as_band": "True"}, timeout=600)
        r.raise_for_status()
        with open(f, "wb") as o:
            o.write(r.content)
    a = np.load(f)
    v = a[0].astype("float64")
    v[a[-1] == 0] = np.nan                  # última banda: máscara de datos válidos
    return v


def ine(tabla, indicador):
    d = requests.get("https://servicios.ine.es/wstempus/js/ES/DATOS_TABLA/%d?nult=5&tip=A" % tabla, timeout=300).json()
    out = {}
    for x in d:
        n = x["Nombre"]
        if n.startswith("Salamanca secci") and indicador in n and "Dato base" in n:
            cod = n.split("n ")[1][:5]
            vals = {p["Anyo"]: p["Valor"] for p in x["Data"] if p["Valor"] is not None}
            if ANIO in vals:
                out[cod] = vals[ANIO]
    return out


def secciones():
    url = "https://www.ine.es/geoserver/ogc/features/v1/collections/WMS_INE_SECCIONES_G01:Secciones_%d/items" % ANIO
    # urllib usa el almacén de certificados del sistema; el de requests (certifi) no
    # reconoce a veces la cadena del geoserver del INE
    with urllib.request.urlopen("%s?f=json&limit=300&bbox=%s,%s,%s,%s" % (url, X0, Y0, X1, Y1), timeout=300) as r:
        g = json.load(r)
    out = {}
    for f in g["features"]:
        p = f["properties"]
        if p["CUMUN"] == MUN:
            out[p["CUSEC"][5:]] = shapely.geometry.shape(f["geometry"])
    return out


def barrios():
    with open("barrios-poblacion.json", encoding="utf8") as f:
        bp = json.load(f)
    geo = {}
    for nombre, multi in bp["geo"]:
        polys = [Polygon([(c[1], c[0]) for c in poly[0]], [[(c[1], c[0]) for c in h] for h in poly[1:]]) for poly in multi]
        geo[nombre] = shapely.make_valid(MultiPolygon(polys))
    pob = {x[0]: {"poblacion": x[1], "mayores65": x[4], "km2": x[7]} for x in bp["barrios"]}
    return geo, pob


def geojson_ll(g):
    """Polígonos simplificados como [[[lat, lng], …] anillo exterior, …] para Leaflet."""
    g = g.simplify(0.00004)
    polys = [g] if g.geom_type == "Polygon" else [p for p in getattr(g, "geoms", []) if p.geom_type == "Polygon"]
    return [[[round(y, 5), round(x, 5)] for x, y in p.exterior.coords] for p in polys if p.area > 1e-8]


def rangos(v):
    """Rangos medios (para la correlación de Spearman)."""
    o = np.argsort(v)
    r = np.empty(len(v))
    r[o] = np.arange(len(v))
    for u in np.unique(v):
        m = v == u
        r[m] = r[m].mean()
    return r


def spearman(x, y, perm=20000, seed=1):
    x, y = np.asarray(x, float), np.asarray(y, float)
    ok = ~(np.isnan(x) | np.isnan(y))
    rx, ry = rangos(x[ok]), rangos(y[ok])
    rho = np.corrcoef(rx, ry)[0, 1]
    rng = np.random.default_rng(seed)
    nulos = np.array([np.corrcoef(rx, rng.permutation(ry))[0, 1] for _ in range(perm)])
    p = (np.sum(np.abs(nulos) >= abs(rho)) + 1) / (perm + 1)
    return {"rho": round(float(rho), 3), "p": round(float(p), 4), "n": int(ok.sum())}


def main():
    lon = X0 + (np.arange(W) + 0.5) * (X1 - X0) / W
    lat = Y1 - (np.arange(H) + 0.5) * (Y1 - Y0) / H
    LON, LAT = np.meshgrid(lon, lat)

    print("Sentinel-2…")
    ndvi = np.nanmedian(np.stack([raster("sentinel-2-l2a", i, "(B08-B04)/(B08+B04)") for i in S2]), axis=0)
    print("Landsat…")
    lst = []
    for i in LANDSAT:
        t = raster("landsat-c2-l2", i, "lwir11*0.00341802+149.0-273.15")
        t[(t < -50) | (t > 80)] = np.nan
        lst.append(t)

    geo_b, pob_b = barrios()
    urbano = unary_union(list(geo_b.values()))
    agua = ndvi < 0                                   # río Tormes y láminas de agua: fuera de los promedios

    def medir(g):
        g = g.intersection(urbano)
        if g.is_empty:
            return None
        a, b, c, d = g.bounds
        cs = (lon >= a) & (lon <= c)
        rs = (lat >= b) & (lat <= d)
        sub = np.ix_(rs, cs)
        m = shapely.contains_xy(g, LON[sub], LAT[sub]) & ~agua[sub] & ~np.isnan(ndvi[sub])
        if m.sum() < 30:
            return None
        v = ndvi[sub][m]
        # temperatura: anomalía frente a la media urbana de cada escena, promediada
        an, ab = [], []
        for t in lst:
            tt = t[sub][m]
            if np.isnan(tt).mean() > 0.2:
                continue
            an.append(np.nanmean(tt) - medias_urbanas[id(t)])
            ab.append(np.nanmean(tt))
        return {
            "pixeles": int(m.sum()),
            "km2_urbano": round(m.sum() * 1e-4, 3),
            "ndvi_medio": round(float(v.mean()), 3),
            "pct_vegetacion": round(float((v >= UMBRAL).mean() * 100), 1),
            "pct_vegetacion_03": round(float((v >= 0.3).mean() * 100), 1),
            "pct_vegetacion_05": round(float((v >= 0.5).mean() * 100), 1),
            "anomalia_temp": round(float(np.mean(an)), 2) if an else None,
            "temp_superficie": round(float(np.mean(ab)), 1) if ab else None,
        }

    mu = shapely.contains_xy(urbano, LON, LAT) & ~agua
    medias_urbanas = {id(t): float(np.nanmean(t[mu])) for t in lst}
    print("medias urbanas de temperatura por escena:", [round(v, 1) for v in medias_urbanas.values()])

    print("INE…")
    renta = ine(31178, "Renta neta media por persona")
    pobl = ine(31186, "Población. ")
    may = ine(31186, "Porcentaje de población de 65 y más años")
    edad = ine(31186, "Edad media de la población")
    secs = secciones()
    print(len(secs), "secciones;", len(renta), "con renta;", len(pobl), "con población")

    filas = []
    for cod, g in sorted(secs.items()):
        r = medir(g)
        if not r:
            continue
        # área total de la sección en km² (aprox. equirrectangular)
        k = 111.32 * np.cos(np.radians(40.96))
        area = shapely.area(shapely.transform(g, lambda c: c * [k, 111.32]))
        p = pobl.get(cod)
        filas.append(dict(seccion=cod, distrito=cod[:2], renta=renta.get(cod), poblacion=p, pct_65=may.get(cod), edad_media=edad.get(cod),
                          densidad=round(p / area) if p else None, **r, geo=geojson_ll(g.intersection(urbano))))
    print(len(filas), "secciones dentro del área urbana")

    con = [f for f in filas if f["renta"] and f["poblacion"]]
    x = lambda k: [f[k] if f[k] is not None else np.nan for f in con]
    est = {
        "renta_vs_vegetacion": spearman(x("renta"), x("pct_vegetacion")),
        "renta_vs_vegetacion_03": spearman(x("renta"), x("pct_vegetacion_03")),
        "renta_vs_vegetacion_05": spearman(x("renta"), x("pct_vegetacion_05")),
        "renta_vs_ndvi": spearman(x("renta"), x("ndvi_medio")),
        "renta_vs_temperatura": spearman(x("renta"), x("anomalia_temp")),
        "vegetacion_vs_temperatura": spearman(x("pct_vegetacion"), x("anomalia_temp")),
        "densidad_vs_vegetacion": spearman(x("densidad"), x("pct_vegetacion")),
        "mayores_vs_vegetacion": spearman(x("pct_65"), x("pct_vegetacion")),
        "mayores_vs_temperatura": spearman(x("pct_65"), x("anomalia_temp")),
    }

    # quintiles de renta ponderados por población: cada grupo reúne ~1/5 de los vecinos
    con.sort(key=lambda f: f["renta"])
    tot = sum(f["poblacion"] for f in con)
    acc, quint = 0, []
    for f in con:
        q = min(4, int(acc / tot * 5))
        acc += f["poblacion"]
        f["quintil_renta"] = q + 1
    for q in range(1, 6):
        g = [f for f in con if f["quintil_renta"] == q]
        pw = sum(f["poblacion"] for f in g)
        quint.append({
            "quintil": q,
            "secciones": len(g),
            "poblacion": pw,
            "renta_min": min(f["renta"] for f in g),
            "renta_max": max(f["renta"] for f in g),
            "pct_vegetacion": round(sum(f["pct_vegetacion"] * f["poblacion"] for f in g) / pw, 1),
            "anomalia_temp": round(sum((f["anomalia_temp"] or 0) * f["poblacion"] for f in g) / pw, 2),
            "densidad": round(sum(f["densidad"] * f["poblacion"] for f in g) / pw),
            "pct_65": round(sum((f["pct_65"] or 0) * f["poblacion"] for f in g) / pw, 1),
        })

    # quintiles de densidad de población, con el mismo criterio
    con.sort(key=lambda f: f["densidad"])
    acc, quint_d = 0, []
    for f in con:
        f["_qd"] = min(4, int(acc / tot * 5)) + 1
        acc += f["poblacion"]
    for q in range(1, 6):
        g = [f for f in con if f["_qd"] == q]
        pw = sum(f["poblacion"] for f in g)
        quint_d.append({
            "quintil": q, "secciones": len(g), "poblacion": pw,
            "densidad_min": min(f["densidad"] for f in g), "densidad_max": max(f["densidad"] for f in g),
            "pct_vegetacion": round(sum(f["pct_vegetacion"] * f["poblacion"] for f in g) / pw, 1),
            "anomalia_temp": round(sum((f["anomalia_temp"] or 0) * f["poblacion"] for f in g) / pw, 2),
            "renta": round(sum(f["renta"] * f["poblacion"] for f in g) / pw),
        })
    for f in con:
        del f["_qd"]
    poco_verde = sum(f["poblacion"] for f in con if f["pct_vegetacion"] < 2) / tot

    # barrios (para lectura; límites aproximados)
    with open("renta-barrios-ine-2024.json", encoding="utf8") as f:
        rb = json.load(f)["barrios"]
    bar = []
    for nombre, g in geo_b.items():
        r = medir(g)
        pb = pob_b.get(nombre, {})
        if not r or pb.get("poblacion", 0) < 300:
            continue
        bar.append(dict(barrio=nombre, renta=rb.get(nombre, {}).get("renta_neta_media_persona"), poblacion=pb.get("poblacion"),
                        pct_65=round(pb["mayores65"] / pb["poblacion"] * 100, 1) if pb.get("poblacion") else None, **r))
    bar.sort(key=lambda b: -b["pct_vegetacion"])
    est["barrios_renta_vs_vegetacion"] = spearman([b["renta"] or np.nan for b in bar], [b["pct_vegetacion"] for b in bar])
    est["barrios_renta_vs_temperatura"] = spearman([b["renta"] or np.nan for b in bar], [b["anomalia_temp"] if b["anomalia_temp"] is not None else np.nan for b in bar])

    # ciudad
    vu = ndvi[mu]
    ciudad = {"pct_vegetacion": round(float(np.nanmean(vu >= UMBRAL) * 100), 1), "ndvi_medio": round(float(np.nanmean(vu)), 3),
              "km2_urbano": round(mu.sum() * 1e-4, 2)}

    # capa de vegetación para el mapa (verde donde NDVI >= 0,3; transparente el resto)
    os.makedirs("assets/investigaciones", exist_ok=True)
    img = np.zeros((H, W, 4), dtype=np.uint8)
    t = np.clip((np.nan_to_num(ndvi) - 0.3) / 0.4, 0, 1)
    vis = np.nan_to_num(ndvi) >= 0.3
    img[..., 0] = (120 - 100 * t).astype(np.uint8)
    img[..., 1] = (190 - 70 * t).astype(np.uint8)
    img[..., 2] = (90 - 60 * t).astype(np.uint8)
    img[..., 3] = np.where(vis, 200, 0).astype(np.uint8)
    Image.fromarray(img).save("assets/investigaciones/brecha-verde-ndvi.png", optimize=True)

    os.makedirs("investigaciones", exist_ok=True)
    meta = {
        "titulo": "¿Existe una brecha verde en Salamanca? Vegetación, temperatura y renta por sección censal",
        "generado": date.today().isoformat(),
        "fuentes": {
            "vegetacion": "Copernicus Sentinel-2 L2A (ESA), NDVI = (B08-B04)/(B08+B04), mediana de %d escenas del 27-06-2025 al 28-08-2025, vía Microsoft Planetary Computer" % len(S2),
            "temperatura": "USGS Landsat 8 y 9 Collection 2 Level-2, temperatura de superficie (ST_B10), %d escenas del 08-07-2025 al 10-08-2025 (paso hacia las 11:00 UTC, las 13:00 en horario de verano), vía Microsoft Planetary Computer" % len(LANDSAT),
            "renta": "INE, Atlas de distribución de renta de los hogares, tabla 31178, renta neta media por persona, %d" % ANIO,
            "demografia": "INE, Atlas de distribución de renta de los hogares, tabla 31186 (población, edad media, %% de 65 y más años), %d" % ANIO,
            "cartografia": "INE, secciones censales %d; barrios de barrios-poblacion.json (OpenStreetMap, aproximados)" % ANIO,
        },
        "escenas_sentinel2": S2,
        "escenas_landsat": LANDSAT,
        "metodo": [
            "Solo se mide la parte de cada sección que cae dentro de los barrios de la ciudad (área urbana); se excluyen los píxeles de agua (NDVI < 0).",
            "Vegetación densa = píxeles de 10 m con NDVI de verano >= %.1f. En pleno verano el césped sin riego y los solares se secan, así que ese umbral recoge sobre todo arbolado y zonas verdes regadas." % UMBRAL,
            "Temperatura = diferencia entre la temperatura media de superficie de la sección y la media urbana de cada escena, promediada en las escenas. Es la temperatura del suelo y los tejados hacia las 13:00, no la del aire.",
            "Correlación de Spearman con p-valor por permutación (20.000). Quintiles de renta ponderados por población.",
        ],
        "umbral_ndvi": UMBRAL,
    }
    with open("investigaciones/brecha-verde-salamanca.json", "w", encoding="utf8") as f:
        json.dump({"metadata": meta, "ciudad": dict(ciudad, pct_poblacion_menos_2_vegetacion=round(poco_verde * 100, 1)), "estadisticos": est, "quintiles": quint, "quintiles_densidad": quint_d,
                   "imagen": {"url": "/assets/investigaciones/brecha-verde-ndvi.png", "bounds": [[Y0, X0], [Y1, X1]]},
                   "secciones": filas, "barrios": bar}, f, ensure_ascii=False, indent=1)
    campos = ["seccion", "distrito", "renta", "poblacion", "densidad", "pct_65", "edad_media", "km2_urbano", "ndvi_medio",
              "pct_vegetacion", "pct_vegetacion_03", "pct_vegetacion_05", "temp_superficie", "anomalia_temp", "quintil_renta"]
    with open("investigaciones/brecha-verde-salamanca.csv", "w", encoding="utf8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=campos, extrasaction="ignore")
        w.writeheader()
        for r in filas:
            w.writerow(r)
    print(json.dumps({"ciudad": ciudad, "estadisticos": est, "quintiles": quint}, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
