#!/usr/bin/env python3
"""Investigación «¿Se está vaciando Salamanca hacia su alfoz?».

Fuentes (INE):
  - Padrón, cifras oficiales por municipio de la provincia de Salamanca, tabla 2891 (1996-2026).
  - Estadística de Migraciones y Cambios de Residencia, saldos por municipio y tipo, tabla 69767 (2021-2025).
  - Atlas de distribución de renta de los hogares: renta (31178) e indicadores demográficos (31186), 2015 y 2024.
  - investigaciones/jovenes-salamanca.json (saldo intermunicipal de la capital por edad, tablas 69747/69750).
  - municipios-salamanca-coords.json (coordenadas de cada municipio, del portal).

Uso, desde la raíz del sitio (w-open-salamanca):
    python scripts/investigaciones/alfoz.py
"""
import csv
import json
import math
import os
import re
import sys
import tempfile
import time
import unicodedata
from concurrent.futures import ThreadPoolExecutor
from datetime import date

import requests

sys.path.insert(0, os.path.dirname(__file__))
from brecha_verde import spearman  # noqa: E402

U = "https://servicios.ine.es/wstempus/js/ES/"
CACHE = os.path.join(tempfile.gettempdir(), "opensalamanca-alfoz")
CAPITAL = "37274"
RADIO = 15.0  # km: alfoz = municipios cuyo centro está a menos de 15 km del de la capital
os.makedirs(CACHE, exist_ok=True)


def norm(s):
    s = unicodedata.normalize("NFD", s or "")
    s = "".join(c for c in s if unicodedata.category(c) != "Mn").lower()
    s = re.sub(r",\s*(la|las|los|el)$", "", s.strip())
    s = re.sub(r"^(la|las|los|el)\s+", "", s)
    return re.sub(r"[^a-z0-9]", "", s)


def km(a, b):
    la1, lo1, la2, lo2 = map(math.radians, (a[0], a[1], b[0], b[1]))
    h = math.sin((la2 - la1) / 2) ** 2 + math.cos(la1) * math.cos(la2) * math.sin((lo2 - lo1) / 2) ** 2
    return 6371 * 2 * math.asin(math.sqrt(h))


def get(path, params=None, nombre=None):
    f = os.path.join(CACHE, (nombre or re.sub(r"\W", "_", path)) + ".json")
    if os.path.exists(f):
        with open(f, encoding="utf8") as h:
            return json.load(h)
    for intento in range(6):
        try:
            d = requests.get(U + path, params=params, timeout=600).json()
            break
        except (requests.ConnectionError, requests.Timeout, ValueError):
            if intento == 5:
                raise
            time.sleep(5 * (intento + 1))
    with open(f, "w", encoding="utf8") as h:
        json.dump(d, h, ensure_ascii=False)
    return d


def poblacion():
    """{nombre normalizado: {año: habitantes}} de la tabla 2891."""
    d = get("DATOS_TABLA/2891", {"nult": 40}, "t2891")
    out = {}
    for x in d:
        p = [s.strip() for s in x["Nombre"].split(".")]
        if len(p) < 3 or p[1] != "Total" or p[2] != "Total habitantes":
            continue
        out[norm(p[0])] = {y["Anyo"]: y["Valor"] for y in x["Data"] if y["Valor"] is not None}
    return out


def saldos(codigos):
    """{codigo INE: {año: {total, exterior, interior}}} de la tabla 69767, municipio a municipio."""
    vals = get("VALORES_GRUPOSTABLA/69767/145711", None, "g69767")
    ids = {v["Codigo"]: v["Id"] for v in vals if v["Codigo"] in codigos}

    def uno(cod):
        d = get("DATOS_TABLA/69767", {"tv": ["19:%d" % ids[cod], "18:451"], "nult": 5}, "s69767_" + cod)
        r = {}
        for x in d:
            tipo = x["Nombre"].split(".")[2].strip().replace("Saldo ", "")
            for y in x["Data"]:
                r.setdefault(y["Anyo"], {})[tipo] = y["Valor"]
        return cod, r

    with ThreadPoolExecutor(2) as ex:
        return dict(ex.map(uno, [c for c in codigos if c in ids]))


def adrh():
    """{nombre normalizado: {indicador: {año: valor}}} por municipio (31178 renta, 31186 demografía)."""
    out = {}
    for t, inds in ((31178, {"Renta neta media por persona": "renta"}),
                    (31186, {"Población. ": "pob", "Porcentaje de población menor de 18 años": "p18",
                             "Porcentaje de población de 65 y más años": "p65", "Tamaño medio del hogar": "hogar",
                             "Edad media de la población": "edad"})):
        for x in get("DATOS_TABLA/%d" % t, {"nult": 10, "tip": "A"}, "t%d" % t):
            n = x["Nombre"]
            lugar = n.split(".")[0]
            if " sección " in lugar or " distrito " in lugar:
                continue
            for k, ind in inds.items():
                if k in n:
                    out.setdefault(norm(lugar), {})[ind] = {y["Anyo"]: y["Valor"] for y in x["Data"] if y["Valor"] is not None}
    return out


def suma(ms, campo, anio):
    return sum(m[campo].get(anio, 0) for m in ms)


def main():
    with open("municipios-salamanca-coords.json", encoding="utf8") as f:
        coords = json.load(f)
    cap_ll = (coords[CAPITAL]["lat"], coords[CAPITAL]["lng"])
    print("Padrón…")
    pob = poblacion()
    print("ADRH…")
    ad = adrh()
    print("Saldos por municipio…")
    sal = saldos(set(coords))

    munis = []
    for cod, c in coords.items():
        n = norm(c["nombre"])
        if n not in pob:
            print("sin padrón:", c["nombre"])
            continue
        d = km(cap_ll, (c["lat"], c["lng"]))
        zona = "Capital" if cod == CAPITAL else "Alfoz" if d <= RADIO else "Resto"
        a = ad.get(n, {})
        s = sal.get(cod, {})
        m = {"codigo": cod, "municipio": c["nombre"], "zona": zona, "km_capital": round(d, 1), "lat": c["lat"], "lng": c["lng"],
             "pob": {int(k): int(v) for k, v in pob[n].items()},
             "saldo": {int(k): v for k, v in s.items()}}
        for ind in ("renta", "p18", "p65", "hogar", "edad"):
            m[ind] = {int(k): v for k, v in a.get(ind, {}).items()}
        munis.append(m)
    anios = sorted(set().union(*[m["pob"].keys() for m in munis]))
    a0, a1 = anios[0], anios[-1]
    print("años", a0, a1, len(munis), "municipios")
    zonas = {z: [m for m in munis if m["zona"] == z] for z in ("Capital", "Alfoz", "Resto")}

    serie = []
    for y in anios:
        r = {"anio": y}
        for z, ms in zonas.items():
            r[z.lower()] = suma(ms, "pob", y)
        r["pct_alfoz_area"] = round(r["alfoz"] / (r["alfoz"] + r["capital"]) * 100, 2)
        serie.append(r)
    pico = max(serie, key=lambda r: r["capital"])

    def perfil(ms, y):
        pobs = [m["pob"].get(y) or m["pob"].get(max(k for k in m["pob"] if k <= y)) for m in ms]
        tot = sum(pobs)
        out = {}
        for ind in ("p18", "p65", "hogar", "edad", "renta"):
            vals = [(m[ind].get(y), p) for m, p in zip(ms, pobs) if m[ind].get(y) is not None]
            w = sum(p for _, p in vals)
            out[ind] = round(sum(v * p for v, p in vals) / w, 2) if w else None
        return out

    perfiles = {z: {y: perfil(ms, y) for y in (2015, 2024)} for z, ms in zonas.items()}

    s_anios = sorted({y for m in munis for y in m["saldo"]})
    saldos_z = []
    for y in s_anios:
        r = {"anio": y}
        for z, ms in zonas.items():
            for t in ("interior", "exterior", "total"):
                r["%s_%s" % (z.lower(), t)] = sum((m["saldo"].get(y, {}).get(t) or 0) for m in ms)
        saldos_z.append(r)

    alfoz = []
    for m in sorted(zonas["Alfoz"], key=lambda m: -m["pob"][a1]):
        p0 = m["pob"].get(a0) or m["pob"][min(m["pob"])]
        si = sum((v.get("interior") or 0) for v in m["saldo"].values())
        alfoz.append({"codigo": m["codigo"], "municipio": m["municipio"], "km_capital": m["km_capital"], "lat": m["lat"], "lng": m["lng"],
                      "pob_inicio": p0, "pob_fin": m["pob"][a1], "crecimiento_pct": round((m["pob"][a1] / p0 - 1) * 100, 1),
                      "saldo_interior_5a": si, "saldo_interior_1000": round(si / 5 / m["pob"][a1] * 1000, 1),
                      "p18": m["p18"].get(2024), "p65": m["p65"].get(2024), "renta": m["renta"].get(2024), "hogar": m["hogar"].get(2024)})

    with open("investigaciones/jovenes-salamanca.json", encoding="utf8") as f:
        edad_cap = json.load(f)["capital"]["por_edad"]
    capital = next(m for m in munis if m["codigo"] == CAPITAL)
    corr = spearman([a["km_capital"] for a in alfoz], [a["crecimiento_pct"] for a in alfoz])

    def tasa(z):
        return round(sum(r["%s_interior" % z] for r in saldos_z) / len(saldos_z) / serie[-1][z] * 1000, 2)

    res = {
        "anio_inicio": a0, "anio_fin": a1,
        "capital_pico": {"anio": pico["anio"], "pob": pico["capital"]},
        "capital": {"inicio": serie[0]["capital"], "fin": serie[-1]["capital"], "cambio": serie[-1]["capital"] - serie[0]["capital"],
                    "desde_pico": serie[-1]["capital"] - pico["capital"]},
        "alfoz": {"municipios": len(zonas["Alfoz"]), "inicio": serie[0]["alfoz"], "fin": serie[-1]["alfoz"],
                  "cambio": serie[-1]["alfoz"] - serie[0]["alfoz"], "crecimiento_pct": round((serie[-1]["alfoz"] / serie[0]["alfoz"] - 1) * 100, 1)},
        "resto": {"inicio": serie[0]["resto"], "fin": serie[-1]["resto"], "cambio": serie[-1]["resto"] - serie[0]["resto"]},
        "area": {"inicio": serie[0]["capital"] + serie[0]["alfoz"], "fin": serie[-1]["capital"] + serie[-1]["alfoz"]},
        "pct_alfoz_area": {"inicio": serie[0]["pct_alfoz_area"], "fin": serie[-1]["pct_alfoz_area"]},
        "saldo_interior_medio_anual": {z: round(sum(r["%s_interior" % z] for r in saldos_z) / len(saldos_z)) for z in ("capital", "alfoz", "resto")},
        "saldo_interior_por_1000": {z: tasa(z) for z in ("capital", "alfoz", "resto")},
        "corr_distancia_crecimiento": corr,
    }
    meta = {
        "titulo": "¿Se está vaciando Salamanca hacia su alfoz? Población, migraciones y perfil de la capital y su entorno",
        "generado": date.today().isoformat(),
        "fuentes": {
            "padron": "INE, cifras oficiales de población por municipio, tabla 2891 (%d-%d)" % (a0, a1),
            "migraciones": "INE, Estadística de Migraciones y Cambios de Residencia, saldos por municipio, tabla 69767 (%d-%d); capital por edad, tablas 69747 y 69750" % (s_anios[0], s_anios[-1]),
            "perfil": "INE, Atlas de distribución de renta de los hogares, tablas 31178 y 31186 (2015 y 2024)",
        },
        "alfoz": "Municipios cuyo centro está a menos de %.0f km del centro de la capital" % RADIO,
    }
    with open("investigaciones/alfoz-salamanca.json", "w", encoding="utf8") as f:
        json.dump({"metadata": meta, "resumen": res, "serie": serie, "saldos": saldos_z, "perfiles": perfiles,
                   "capital_por_edad": edad_cap, "alfoz": alfoz,
                   "capital_pob": capital["pob"]}, f, ensure_ascii=False, indent=1)
    with open("investigaciones/alfoz-salamanca.csv", "w", encoding="utf8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["codigo", "municipio", "km_capital", "pob_inicio", "pob_fin", "crecimiento_pct", "saldo_interior_5a",
                                          "saldo_interior_1000", "p18", "p65", "renta", "hogar"], extrasaction="ignore")
        w.writeheader()
        for a in alfoz:
            w.writerow(a)
    print(json.dumps(res, ensure_ascii=False, indent=1))
    print(json.dumps(perfiles, ensure_ascii=False))
    print([(s["anio"], s["capital_interior"], s["alfoz_interior"], s["resto_interior"]) for s in saldos_z])
    for a in alfoz:
        print(a["municipio"], a["km_capital"], a["pob_inicio"], a["pob_fin"], a["crecimiento_pct"], a["saldo_interior_1000"], a["p18"], a["renta"])
    print([(r["anio"], r["capital"], r["alfoz"], r["pct_alfoz_area"]) for r in serie[::5]] + [(serie[-1]["anio"], serie[-1]["capital"], serie[-1]["alfoz"])])


if __name__ == "__main__":
    main()
