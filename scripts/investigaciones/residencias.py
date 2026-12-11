#!/usr/bin/env python3
"""Investigación «¿Dónde faltan plazas de residencia para mayores en Salamanca?».

Fuentes:
  - Junta de Castilla y León, registro de Centros de Carácter Social (datos abiertos, conjunto
    «centros-de-caracter-social»): residencias y centros de día de personas mayores, con plazas,
    titularidad y coordenadas.
  - INE, Atlas de distribución de renta de los hogares 2024, tabla 31186: población y % de 65 y más
    años por municipio y por sección censal.
  - INE, secciones censales 2024 (límites), vía brecha_verde.secciones().
  - municipios-salamanca-coords.json (coordenadas de cada municipio, del portal).

Uso, desde la raíz del sitio (w-open-salamanca):
    python scripts/investigaciones/residencias.py

Escribe investigaciones/residencias-mayores-salamanca.json y .csv
"""
import csv
import json
import math
import os
import re
import sys
import unicodedata
import urllib.parse
import urllib.request
from datetime import date

import requests
import shapely

sys.path.insert(0, os.path.dirname(__file__))
from brecha_verde import secciones, spearman  # noqa: E402

JCYL = "https://analisis.datosabiertos.jcyl.es/api/explore/v2.1/catalog/datasets/centros-de-caracter-social/records?"
CAPITAL = "37274"
RADIO_CIUDAD = 1.0      # km: residencia «cerca del barrio»
RADIO_2SFCA = 1.5       # km: área de influencia para el cálculo de plazas accesibles en la ciudad
# Tres residencias de la capital no tienen coordenadas en el registro: se usan las de la página
# /residencias-mayores-salamanca, geolocalizadas por Open Salamanca a partir de su dirección.
COORD_EXTRA = {
    "RESIDENCIA PERSONAS MAYORES NTRA. SRA. DE LAS MERCEDES": (40.9712087, -5.6591035),
    "RESIDENCIA DE PERSONAS MAYORES COSTA ZURGUEN": (40.9457934, -5.6704192),
    "HOGAR LOS ROSALES I": (40.9708947, -5.6588526),
}
PUBLICA = {"ADMINISTRACIÓN LOCAL", "ADMINISTRACIÓN AUTONÓMICA", "ADMINISTRACIÓN ESTATAL"}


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


def plazas(txt):
    return sum(int(n) for n in re.findall(r"\d+", str(txt or "")))


def centros():
    out, off = [], 0
    while True:
        q = urllib.parse.urlencode({"where": 'codigo_provincia="37" and sector="PERSONAS MAYORES"', "limit": 100, "offset": off})
        with urllib.request.urlopen(JCYL + q, timeout=120) as r:
            d = json.load(r)
        out += d["results"]
        off += 100
        if off >= d["total_count"]:
            return out


def adrh():
    d = requests.get("https://servicios.ine.es/wstempus/js/ES/DATOS_TABLA/31186", params={"nult": 1, "tip": "A"}, timeout=600).json()
    mun, sec = {}, {}
    for x in d:
        n = x["Nombre"]
        if not x["Data"] or x["Data"][0]["Valor"] is None or x["Data"][0]["Anyo"] != 2024:
            continue
        v = x["Data"][0]["Valor"]
        ind = "pob" if ". Población. " in n else "p65" if "65 y más" in n else None
        if not ind:
            continue
        lugar = n.split(".")[0]
        if " sección " in lugar:
            if lugar.startswith("Salamanca sección"):
                sec.setdefault(lugar.split("sección ")[1][:5], {})[ind] = v
        elif " distrito " not in lugar:
            mun.setdefault(lugar.strip(), {})[ind] = v
    return mun, sec


def main():
    print("Junta…")
    cs = centros()
    with open("municipios-salamanca-coords.json", encoding="utf8") as f:
        coords = json.load(f)
    res = []
    for c in cs:
        if c["tipo"] != "Residencia":
            continue
        cod = str(c["codigo_municipioine"])[:5]
        ll = (c["latitud"], c["longitud"]) if c["latitud"] else COORD_EXTRA.get(c["denominacion"])
        aprox = False
        if not ll and cod in coords:
            ll, aprox = (coords[cod]["lat"], coords[cod]["lng"]), True
        res.append({"nombre": c["denominacion"].title(), "municipio": cod, "localidad": (c["localidad"] or "").title(), "plazas": plazas(c["plazas"]),
                    "titularidad": "Pública" if c["naturaleza"] in PUBLICA else "Privada", "naturaleza": c["naturaleza"],
                    "lat": round(ll[0], 6) if ll else None, "lng": round(ll[1], 6) if ll else None, "ubicacion_aproximada": aprox,
                    "actualizado": c["fecha_ultima_modificacion"]})
    dia = [c for c in cs if c["tipo"] == "Centro de día"]
    print(len(res), "residencias,", sum(r["plazas"] for r in res), "plazas;", len(dia), "centros de día")

    print("INE…")
    mun_ine, sec_ine = adrh()
    por_nombre = {norm(k): v for k, v in mun_ine.items()}

    # --- Provincia, por municipio ---
    munis = []
    sin = []
    for cod, m in coords.items():
        v = por_nombre.get(norm(m["nombre"]))
        if not v or "pob" not in v or "p65" not in v:
            sin.append(m["nombre"])
            continue
        mayores = v["pob"] * v["p65"] / 100
        r_m = [r for r in res if r["municipio"] == cod]
        pl = sum(r["plazas"] for r in r_m)
        pl_pub = sum(r["plazas"] for r in r_m if r["titularidad"] == "Pública")
        cerca = min((km((m["lat"], m["lng"]), (r["lat"], r["lng"])) for r in res if r["lat"]), default=None)
        munis.append({"codigo": cod, "municipio": m["nombre"], "lat": m["lat"], "lng": m["lng"], "poblacion": v["pob"], "pct_65": v["p65"],
                      "mayores": round(mayores), "residencias": len(r_m), "plazas": pl, "plazas_publicas": pl_pub,
                      "plazas_100_mayores": round(pl / mayores * 100, 1) if mayores else None,
                      "km_residencia_mas_cercana": 0 if r_m else round(cerca, 1)})
    print(len(munis), "municipios con datos; sin cruce:", sin[:10], len(sin))

    may_prov = sum(m["mayores"] for m in munis)
    pl_prov = sum(r["plazas"] for r in res)
    cap = next(m for m in munis if m["codigo"] == CAPITAL)
    resto = [m for m in munis if m["codigo"] != CAPITAL]
    may_resto = sum(m["mayores"] for m in resto)
    pl_resto = sum(m["plazas"] for m in resto)
    pub = sum(r["plazas"] for r in res if r["titularidad"] == "Pública")
    bandas = {"en_su_municipio": 0, "hasta_10_km": 0, "10_a_20_km": 0, "mas_de_20_km": 0}
    for m in munis:
        d = m["km_residencia_mas_cercana"]
        k = "en_su_municipio" if d == 0 else "hasta_10_km" if d <= 10 else "10_a_20_km" if d <= 20 else "mas_de_20_km"
        bandas[k] += m["mayores"]
    alfoz = [m for m in munis if m["codigo"] != CAPITAL and km((m["lat"], m["lng"]), (cap["lat"], cap["lng"])) <= 15]
    may_alfoz = sum(m["mayores"] for m in alfoz)
    def grupo(nombre, ms):
        may, pl = sum(m["mayores"] for m in ms), sum(m["plazas"] for m in ms)
        pp = sum(m["plazas_publicas"] for m in ms)
        return {"grupo": nombre, "mayores": may, "plazas": pl, "plazas_publicas": pp,
                "plazas_100": round(pl / may * 100, 2), "publicas_100": round(pp / may * 100, 2)}
    cod_alfoz = {m["codigo"] for m in alfoz}
    comparativa = [grupo("Capital", [cap]), grupo("Alfoz (a menos de 15 km)", alfoz),
                   grupo("Capital y alfoz", [cap] + alfoz),
                   grupo("Resto de la provincia", [m for m in resto if m["codigo"] not in cod_alfoz]),
                   grupo("Provincia", munis)]
    provincia = {
        "residencias": len(res), "plazas": pl_prov, "plazas_publicas": pub, "pct_publicas": round(pub / pl_prov * 100, 1),
        "centros_de_dia": len(dia), "mayores": may_prov, "plazas_100_mayores": round(pl_prov / may_prov * 100, 2),
        "capital": {"mayores": cap["mayores"], "plazas": cap["plazas"], "plazas_100": cap["plazas_100_mayores"], "plazas_publicas": cap["plazas_publicas"]},
        "resto": {"mayores": may_resto, "plazas": pl_resto, "plazas_100": round(pl_resto / may_resto * 100, 2)},
        "alfoz_15km": {"municipios": len(alfoz), "mayores": may_alfoz, "plazas": sum(m["plazas"] for m in alfoz),
                       "plazas_100": round(sum(m["plazas"] for m in alfoz) / may_alfoz * 100, 2)},
        "mayores_por_distancia": bandas,
        "municipios_con_residencia": sum(1 for m in munis if m["residencias"]),
        "municipios": len(munis),
    }

    # --- Capital, por sección censal ---
    secs = secciones()
    res_cap = [r for r in res if r["municipio"] == CAPITAL]
    filas = []
    for cod, g in sorted(secs.items()):
        v = sec_ine.get(cod)
        if not v or "pob" not in v or "p65" not in v:
            continue
        p = g.representative_point()
        ll = (p.y, p.x)
        dist = min(km(ll, (r["lat"], r["lng"])) for r in res_cap)
        filas.append({"seccion": cod, "poblacion": v["pob"], "pct_65": v["p65"], "mayores": round(v["pob"] * v["p65"] / 100),
                      "km_residencia": round(dist, 2), "lat": round(p.y, 5), "lng": round(p.x, 5),
                      "geo": [[[round(y, 5), round(x, 5)] for x, y in pol.exterior.simplify(0.00004).coords]
                              for pol in (g.geoms if g.geom_type == "MultiPolygon" else [g])]})
    # 2SFCA: cada residencia reparte sus plazas entre los mayores a menos de RADIO_2SFCA; cada sección suma lo que le toca
    for r in res_cap:
        dem = sum(f["mayores"] for f in filas if km((f["lat"], f["lng"]), (r["lat"], r["lng"])) <= RADIO_2SFCA)
        r["ratio"] = r["plazas"] / dem if dem else 0
    for f in filas:
        f["plazas_accesibles_100"] = round(100 * sum(r["ratio"] for r in res_cap if km((f["lat"], f["lng"]), (r["lat"], r["lng"])) <= RADIO_2SFCA), 2)
    for r in res_cap:
        r.pop("ratio", None)
    with open("investigaciones/olas-calor-salamanca.json", encoding="utf8") as f:
        barrio = {x["seccion"]: x["barrio"] for x in json.load(f)["secciones"]}
    for f in filas:
        f["barrio"] = barrio.get(f["seccion"])
    may_cap = sum(f["mayores"] for f in filas)
    lejos = [f for f in filas if f["km_residencia"] > RADIO_CIUDAD]
    ciudad = {
        "secciones": len(filas), "mayores": may_cap, "plazas": sum(r["plazas"] for r in res_cap),
        "plazas_100_mayores": round(sum(r["plazas"] for r in res_cap) / may_cap * 100, 2),
        "mayores_a_mas_de_1km": sum(f["mayores"] for f in lejos), "secciones_a_mas_de_1km": len(lejos),
        "pct_mayores_a_mas_de_1km": round(sum(f["mayores"] for f in lejos) / may_cap * 100, 1),
        "mayores_sin_plazas_en_1_5km": sum(f["mayores"] for f in filas if f["plazas_accesibles_100"] == 0),
        "corr_mayores_vs_plazas_accesibles": spearman([f["pct_65"] for f in filas], [f["plazas_accesibles_100"] for f in filas]),
    }
    # zonas candidatas: secciones contiguas con muchos mayores y lejos de toda residencia
    candidatas = sorted(lejos, key=lambda f: -f["mayores"])[:12]

    meta = {
        "titulo": "¿Dónde faltan plazas de residencia para mayores en Salamanca? Plazas, envejecimiento y distancia",
        "generado": date.today().isoformat(),
        "fuentes": {
            "residencias": "Junta de Castilla y León, registro de Centros de Carácter Social, datos abiertos (centros-de-caracter-social), sector personas mayores",
            "poblacion": "INE, Atlas de distribución de renta de los hogares 2024, tabla 31186 (población y % de 65 y más años por municipio y sección censal)",
            "cartografia": "INE, secciones censales 2024; coordenadas de municipios del portal",
        },
        "metodo": [
            "Plazas = suma de plazas autorizadas (válidos, asistidos o dependientes) que figuran en el registro.",
            "Mayores = población × % de 65 y más años (INE, 2024).",
            "Pública = titularidad de una administración (local, autonómica o estatal). Las plazas concertadas en centros privados no se distinguen en el registro.",
            "Distancia en línea recta desde el centro de cada municipio o sección hasta la residencia más cercana.",
            "Plazas accesibles (ciudad): método de áreas de influencia flotantes en dos pasos (2SFCA) con radio de %.1f km." % RADIO_2SFCA,
        ],
    }
    with open("investigaciones/residencias-mayores-salamanca.json", "w", encoding="utf8") as f:
        json.dump({"metadata": meta, "provincia": provincia, "comparativa": comparativa, "ciudad": ciudad, "residencias": res, "municipios": munis,
                   "secciones": filas, "candidatas": [c["seccion"] for c in candidatas]}, f, ensure_ascii=False, indent=1)
    with open("investigaciones/residencias-mayores-salamanca.csv", "w", encoding="utf8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["codigo", "municipio", "poblacion", "pct_65", "mayores", "residencias", "plazas", "plazas_publicas",
                                          "plazas_100_mayores", "km_residencia_mas_cercana"], extrasaction="ignore")
        w.writeheader()
        for m in sorted(munis, key=lambda m: -m["mayores"]):
            w.writerow(m)
    print(json.dumps({"comparativa": comparativa, "ciudad": ciudad}, ensure_ascii=False, indent=1))
    print("candidatas:", [(c["seccion"], c["mayores"], c["km_residencia"], c["pct_65"]) for c in candidatas])
    print("municipios grandes sin residencia:", sorted([(m["municipio"], m["mayores"], m["km_residencia_mas_cercana"]) for m in munis if not m["residencias"]], key=lambda x: -x[1])[:12])
    print("municipios con más mayores:", [(m["municipio"], m["mayores"], m["plazas"], m["plazas_100_mayores"]) for m in sorted(munis, key=lambda m: -m["mayores"])[:15]])


if __name__ == "__main__":
    main()
