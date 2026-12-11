#!/usr/bin/env python3
"""Investigación «¿Qué zonas de Salamanca son más vulnerables a las olas de calor?».

Índice de vulnerabilidad al calor por sección censal, con tres dimensiones de igual peso:
  - Exposición:  temperatura de superficie en verano frente a la media urbana (Landsat, de brecha-verde-salamanca.json)
  - Sensibilidad: % de 65 y más años y % de hogares unipersonales (INE, ADRH 2024, tabla 31186)
  - Falta de capacidad de adaptación: menos renta (INE, tabla 31178), menos vegetación (Sentinel-2, de brecha-verde)
    y más viviendas anteriores a 1980, antes de la primera norma de aislamiento térmico (NBE-CT-79) (Catastro, INSPIRE)

Cada indicador se convierte en percentil (0-100) entre las secciones con datos; cada dimensión es la media
de sus indicadores y el índice es la media de las tres dimensiones.

Requiere haber ejecutado antes scripts/investigaciones/brecha_verde.py.

Uso, desde la raíz del sitio (w-open-salamanca):
    python scripts/investigaciones/olas_calor.py

Escribe:
  - investigaciones/olas-calor-salamanca.json
  - investigaciones/olas-calor-salamanca.csv
"""
import csv
import io
import json
import math
import os
import re
import sys
import tempfile
import urllib.request
import zipfile
from datetime import date

import numpy as np
import shapely

sys.path.insert(0, os.path.dirname(__file__))
from brecha_verde import ine, secciones, spearman, rangos, barrios  # noqa: E402

CATASTRO = "https://www.catastro.hacienda.gob.es/INSPIRE/Buildings/37/37900-SALAMANCA/A.ES.SDGC.BU.37900.zip"
CACHE = os.path.join(tempfile.gettempdir(), "opensalamanca-brecha-verde")
ANIO_NORMA = 1980


def utm30_a_latlon(e, n):
    """ETRS89 / UTM 30N (EPSG:25830) a latitud y longitud (GRS80)."""
    a, f = 6378137.0, 1 / 298.257222101
    k0, e0 = 0.9996, 500000.0
    es = f * (2 - f)
    ep = es / (1 - es)
    x, y = e - e0, n
    m = y / k0
    mu = m / (a * (1 - es / 4 - 3 * es ** 2 / 64 - 5 * es ** 3 / 256))
    e1 = (1 - math.sqrt(1 - es)) / (1 + math.sqrt(1 - es))
    p1 = mu + (3 * e1 / 2 - 27 * e1 ** 3 / 32) * math.sin(2 * mu) + (21 * e1 ** 2 / 16 - 55 * e1 ** 4 / 32) * math.sin(4 * mu) \
        + (151 * e1 ** 3 / 96) * math.sin(6 * mu) + (1097 * e1 ** 4 / 512) * math.sin(8 * mu)
    c1 = ep * math.cos(p1) ** 2
    t1 = math.tan(p1) ** 2
    n1 = a / math.sqrt(1 - es * math.sin(p1) ** 2)
    r1 = a * (1 - es) / (1 - es * math.sin(p1) ** 2) ** 1.5
    d = x / (n1 * k0)
    lat = p1 - (n1 * math.tan(p1) / r1) * (d ** 2 / 2 - (5 + 3 * t1 + 10 * c1 - 4 * c1 ** 2 - 9 * ep) * d ** 4 / 24
                                           + (61 + 90 * t1 + 298 * c1 + 45 * t1 ** 2 - 252 * ep - 3 * c1 ** 2) * d ** 6 / 720)
    lon = (d - (1 + 2 * t1 + c1) * d ** 3 / 6 + (5 - 2 * c1 + 28 * t1 - 3 * c1 ** 2 + 8 * ep + 24 * t1 ** 2) * d ** 5 / 120) / math.cos(p1)
    return math.degrees(lat), -3.0 + math.degrees(lon)


def edificios():
    """(lat, lon, año de construcción, viviendas) de cada edificio con viviendas."""
    os.makedirs(CACHE, exist_ok=True)
    f = os.path.join(CACHE, "catastro-bu-37900.zip")
    if not os.path.exists(f):
        with urllib.request.urlopen(CATASTRO.replace(" ", "%20"), timeout=600) as r, open(f, "wb") as o:
            o.write(r.read())
    gml = zipfile.ZipFile(f).open("A.ES.SDGC.BU.37900.building.gml").read().decode("latin-1")
    out = []
    for b in gml.split("<bu-ext2d:Building ")[1:]:
        viv = re.search(r"<bu-ext2d:numberOfDwellings>(\d+)<", b)
        anio = re.search(r"<bu-core2d:beginning>(\d{4})-", b)
        env = re.search(r"<gml:lowerCorner>([\d.]+) ([\d.]+)</gml:lowerCorner>\s*<gml:upperCorner>([\d.]+) ([\d.]+)<", b)
        if not (viv and anio and env) or int(viv.group(1)) == 0:
            continue
        x0, y0, x1, y1 = map(float, env.groups())
        lat, lon = utm30_a_latlon((x0 + x1) / 2, (y0 + y1) / 2)
        out.append((lat, lon, int(anio.group(1)), int(viv.group(1))))
    return out


def percentil(v):
    """Percentil 0-100 de cada valor (rango medio), NaN se mantiene."""
    v = np.asarray(v, float)
    ok = ~np.isnan(v)
    r = np.full(len(v), np.nan)
    r[ok] = rangos(v[ok]) / max(1, ok.sum() - 1) * 100
    return r


def main():
    with open("investigaciones/brecha-verde-salamanca.json", encoding="utf8") as f:
        bv = json.load(f)
    base = {s["seccion"]: s for s in bv["secciones"]}

    print("INE…")
    unip = ine(31186, "Porcentaje de hogares unipersonales")
    secs = secciones()

    print("Catastro…")
    ed = edificios()
    print(len(ed), "edificios con viviendas")
    lat = np.array([e[0] for e in ed])
    lon = np.array([e[1] for e in ed])
    anio = np.array([e[2] for e in ed])
    viv = np.array([e[3] for e in ed])
    por_sec = {}
    for cod, g in secs.items():
        m = shapely.contains_xy(g, lon, lat)
        if viv[m].sum():
            a, v = anio[m], viv[m]
            o = np.argsort(a)
            mediana = int(a[o][np.searchsorted(np.cumsum(v[o]), v.sum() / 2)])
            por_sec[cod] = {"viviendas": int(v.sum()), "pct_antes_1980": round(float(v[a < ANIO_NORMA].sum() / v.sum() * 100), 1),
                            "anio_mediano": mediana}
    print(len(por_sec), "secciones con viviendas del Catastro;", int(viv.sum()), "viviendas en total")

    filas = []
    for cod, s in sorted(base.items()):
        if not s.get("renta") or not s.get("poblacion"):
            continue
        c = por_sec.get(cod, {})
        filas.append({
            "seccion": cod, "distrito": cod[:2], "poblacion": s["poblacion"], "renta": s["renta"], "pct_65": s["pct_65"],
            "pct_unipersonal": unip.get(cod), "pct_vegetacion": s["pct_vegetacion"], "anomalia_temp": s["anomalia_temp"],
            "viviendas": c.get("viviendas"), "pct_antes_1980": c.get("pct_antes_1980"), "anio_mediano": c.get("anio_mediano"),
            "geo": s["geo"],
        })
    col = lambda k: [f[k] if f[k] is not None else np.nan for f in filas]
    p = {
        "temp": percentil(col("anomalia_temp")),
        "mayores": percentil(col("pct_65")),
        "unip": percentil(col("pct_unipersonal")),
        "renta": percentil([-x for x in col("renta")]),
        "veg": percentil([-x for x in col("pct_vegetacion")]),
        "antig": percentil(col("pct_antes_1980")),
    }
    E = p["temp"]
    S = np.nanmean([p["mayores"], p["unip"]], axis=0)
    C = np.nanmean([p["renta"], p["veg"], p["antig"]], axis=0)
    idx = np.mean([E, S, C], axis=0)

    def top(v, k=20):
        return set(np.argsort(-np.asarray(v))[:k])
    ref = top(idx)
    alternativas = {
        "sin_exposicion": np.mean([S, C], axis=0),
        "sin_sensibilidad": np.mean([E, C], axis=0),
        "sin_capacidad": np.mean([E, S], axis=0),
        "exposicion_doble": np.average([E, S, C], axis=0, weights=[2, 1, 1]),
        "indicadores_igual_peso": np.nanmean([p[k] for k in p], axis=0),
    }
    robustez = {k: round(len(ref & top(v)) / 20 * 100) for k, v in alternativas.items()}

    for i, f in enumerate(filas):
        f.update(exposicion=round(float(E[i]), 1), sensibilidad=round(float(S[i]), 1), capacidad=round(float(C[i]), 1), indice=round(float(idx[i]), 1))
    orden = sorted(filas, key=lambda f: -f["indice"])
    for r, f in enumerate(orden, 1):
        f["puesto"] = r

    # quintiles del índice ponderados por población
    tot = sum(f["poblacion"] for f in filas)
    acc = 0
    for f in sorted(filas, key=lambda f: f["indice"]):
        f["quintil"] = min(4, int(acc / tot * 5)) + 1
        acc += f["poblacion"]
    quint = []
    for q in range(1, 6):
        g = [f for f in filas if f["quintil"] == q]
        pw = sum(f["poblacion"] for f in g)
        wm = lambda k: round(sum((f[k] or 0) * f["poblacion"] for f in g) / pw, 1)
        quint.append({"quintil": q, "secciones": len(g), "poblacion": pw, "mayores65": round(sum(f["poblacion"] * (f["pct_65"] or 0) / 100 for f in g)),
                      "anomalia_temp": round(sum((f["anomalia_temp"] or 0) * f["poblacion"] for f in g) / pw, 2), "pct_65": wm("pct_65"),
                      "pct_unipersonal": wm("pct_unipersonal"), "renta": round(sum(f["renta"] * f["poblacion"] for f in g) / pw),
                      "pct_vegetacion": wm("pct_vegetacion"), "pct_antes_1980": wm("pct_antes_1980")})

    # barrio de cada sección: el que reúne más viviendas de la sección según el Catastro
    # (por superficie, una sección con un polígono industrial grande quedaría en un barrio sin vecinos)
    geo_b, _ = barrios()
    for f in filas:
        m = shapely.contains_xy(secs[f["seccion"]], lon, lat)
        cuenta = {n: int(viv[m][shapely.contains_xy(gb, lon[m], lat[m])].sum()) for n, gb in geo_b.items()}
        n, c = max(cuenta.items(), key=lambda kv: kv[1])
        f["barrio"] = n if c > 0 else None

    x = lambda k: col(k)
    est = {
        "temp_vs_mayores": spearman(x("anomalia_temp"), x("pct_65")),
        "temp_vs_unipersonal": spearman(x("anomalia_temp"), x("pct_unipersonal")),
        "temp_vs_antes_1980": spearman(x("anomalia_temp"), x("pct_antes_1980")),
        "temp_vs_renta": spearman(x("anomalia_temp"), x("renta")),
        "mayores_vs_antes_1980": spearman(x("pct_65"), x("pct_antes_1980")),
        "mayores_vs_renta": spearman(x("pct_65"), x("renta")),
    }
    tot_v = sum(f["viviendas"] or 0 for f in filas)
    ciudad = {
        "secciones": len(filas), "poblacion": tot, "viviendas_catastro": int(viv.sum()),
        "pct_viviendas_antes_1980": round(float(viv[anio < ANIO_NORMA].sum() / viv.sum() * 100), 1),
        "mayores65": round(sum(f["poblacion"] * (f["pct_65"] or 0) / 100 for f in filas)),
        "viviendas_en_secciones": tot_v,
    }

    meta = {
        "titulo": "¿Qué zonas de Salamanca son más vulnerables a las olas de calor? Índice por sección censal",
        "generado": date.today().isoformat(),
        "fuentes": {
            "temperatura_y_vegetacion": "brecha-verde-salamanca.json (Landsat 8/9 y Sentinel-2, verano de 2025)",
            "demografia": "INE, Atlas de distribución de renta de los hogares 2024, tabla 31186 (% de 65 y más años, % de hogares unipersonales)",
            "renta": "INE, Atlas de distribución de renta de los hogares 2024, tabla 31178 (renta neta media por persona)",
            "edificios": "Dirección General del Catastro, edificios INSPIRE de Salamanca (37900): año de construcción y número de viviendas",
        },
        "metodo": [
            "Cada indicador se convierte en percentil (0 = el valor menos desfavorable de la ciudad, 100 = el más desfavorable).",
            "Exposición = percentil de temperatura de superficie. Sensibilidad = media de los percentiles de %% de 65 y más años y %% de hogares unipersonales. "
            "Capacidad = media de los percentiles de renta (invertida), vegetación densa (invertida) y %% de viviendas anteriores a %d." % ANIO_NORMA,
            "Índice = media de las tres dimensiones. Es un índice relativo: ordena las secciones de Salamanca entre sí, no mide un riesgo absoluto.",
            "Cada edificio del Catastro se asigna a la sección censal que contiene el centro de su envolvente.",
        ],
        "robustez_top20": robustez,
    }
    with open("investigaciones/olas-calor-salamanca.json", "w", encoding="utf8") as f:
        json.dump({"metadata": meta, "ciudad": ciudad, "estadisticos": est, "quintiles": quint, "secciones": filas}, f, ensure_ascii=False, indent=1)
    campos = ["puesto", "seccion", "barrio", "distrito", "poblacion", "renta", "pct_65", "pct_unipersonal", "pct_vegetacion", "anomalia_temp",
              "viviendas", "pct_antes_1980", "anio_mediano", "exposicion", "sensibilidad", "capacidad", "indice", "quintil"]
    with open("investigaciones/olas-calor-salamanca.csv", "w", encoding="utf8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=campos, extrasaction="ignore")
        w.writeheader()
        for r in orden:
            w.writerow(r)
    print(json.dumps({"ciudad": ciudad, "estadisticos": est, "robustez": robustez, "quintiles": quint}, ensure_ascii=False, indent=1))
    for f in orden[:15]:
        print(f["puesto"], f["seccion"], f["barrio"], f["indice"], "E%.0f S%.0f C%.0f" % (f["exposicion"], f["sensibilidad"], f["capacidad"]),
              f["anomalia_temp"], f["pct_65"], f["pct_unipersonal"], f["renta"], f["pct_vegetacion"], f["pct_antes_1980"], f["poblacion"])


if __name__ == "__main__":
    main()
