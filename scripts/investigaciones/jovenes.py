#!/usr/bin/env python3
"""Investigación «¿Es Salamanca una ciudad que expulsa a sus jóvenes?».

Fuentes (todas del INE, API Tempus):
  - 69747 / 69750  Inmigraciones y emigraciones intermunicipales por capital de provincia y edad quinquenal (EMCR)
  - 69697 / 69712  Inmigraciones del extranjero y emigraciones al extranjero por capital y grandes grupos de edad (EMCR)
  - 69764          Saldos migratorios por provincia, edad quinquenal, nacionalidad y tipo de saldo (EMCR)
  - 2911 / 2852    Cifras oficiales de población de capitales y provincias (padrón)
  - 65349          EPA: tasas de actividad, paro y empleo por provincia
  - 59060          Índice de precios de vivienda en alquiler por municipio (IPVA)

Uso, desde la raíz del sitio (w-open-salamanca):
    python scripts/investigaciones/jovenes.py

Escribe investigaciones/jovenes-salamanca.json y investigaciones/jovenes-salamanca.csv
"""
import csv
import json
import os
import re
import tempfile
from datetime import date

import requests

CACHE = os.path.join(tempfile.gettempdir(), "opensalamanca-jovenes")
EDADES = ["De 0 a 4 años", "De 5 a 9 años", "De 10 a 14 años", "De 15 a 19 años", "De 20 a 24 años", "De 25 a 29 años", "De 30 a 34 años",
          "De 35 a 39 años", "De 40 a 44 años", "De 45 a 49 años", "De 50 a 54 años", "De 55 a 59 años", "De 60 a 64 años",
          "De 65 a 69 años", "De 70 a 74 años", "De 75 a 79 años", "De 80 a 84 años", "De 85 a 89 años", "De 90 a 94 años",
          "De 95 a 99 años", "100 y más años"]
JOVENES = ["De 25 a 29 años", "De 30 a 34 años"]
ESTUDIANTES = ["De 15 a 19 años", "De 20 a 24 años"]
CYL = ["Ávila", "Burgos", "León", "Palencia", "Salamanca", "Segovia", "Soria", "Valladolid", "Zamora"]


def tabla(t, nult=5):
    os.makedirs(CACHE, exist_ok=True)
    f = os.path.join(CACHE, "%d_%d.json" % (t, nult))
    if not os.path.exists(f):
        d = requests.get("https://servicios.ine.es/wstempus/js/ES/DATOS_TABLA/%d" % t, params={"nult": nult, "tip": "A"}, timeout=600).json()
        with open(f, "w", encoding="utf8") as o:
            json.dump(d, o)
    with open(f, encoding="utf8") as o:
        return json.load(o)


def valores(serie):
    return {p["Anyo"]: p["Valor"] for p in serie["Data"] if p["Valor"] is not None}


def partes(nombre):
    return [p.strip() for p in nombre.split(".") if p.strip()]


def main():
    # --- 1. Capitales: entradas y salidas intermunicipales por edad ---
    flujo = {}   # flujo[capital][edad][año] = (entradas, salidas)
    for t, k in [(69747, 0), (69750, 1)]:
        for s in tabla(t):
            p = partes(s["Nombre"])
            if len(p) < 3 or p[1] != "Ambos sexos":
                continue
            cap, edad = p[0], p[2]
            for a, v in valores(s).items():
                flujo.setdefault(cap, {}).setdefault(edad, {}).setdefault(a, [0, 0])[k] = v
    anios = sorted({a for c in flujo.values() for e in c.values() for a in e})
    print("años EMCR:", anios)

    pob_cap = {}
    for s in tabla(2911, 1):
        p = partes(s["Nombre"])
        if "Total" in p and len(p) >= 2:
            v = valores(s)
            if v:
                pob_cap[p[0]] = (max(v), v[max(v)])
    pob_cap_anio = max(a for a, _ in pob_cap.values())

    def saldo(cap, edades, a):
        return sum(flujo[cap][e][a][0] - flujo[cap][e][a][1] for e in edades if e in flujo[cap] and a in flujo[cap][e])

    sal = {"por_edad": [], "por_anio": []}
    for e in EDADES:
        if e not in flujo["Salamanca"]:
            continue
        ent = sum(flujo["Salamanca"][e][a][0] for a in anios)
        sa = sum(flujo["Salamanca"][e][a][1] for a in anios)
        sal["por_edad"].append({"edad": e.replace("De ", "").replace(" años", "").replace(" a ", "-"), "entradas": ent, "salidas": sa, "saldo": ent - sa,
                                "saldo_anual": round((ent - sa) / len(anios))})
    for a in anios:
        sal["por_anio"].append({"anio": a, "saldo_15_24": saldo("Salamanca", ESTUDIANTES, a), "saldo_25_34": saldo("Salamanca", JOVENES, a)})

    # ranking de capitales: saldo intermunicipal 25-34 (media anual) por 1.000 habitantes
    ranking = []
    for cap in flujo:
        nom = re.sub(r"\s*\(.*\)", "", cap)
        pc = next((v for k, v in pob_cap.items() if k.startswith(nom.split("/")[0]) or nom.startswith(k.split("/")[0])), None)
        if cap.startswith("Total") or not pc:
            continue
        s25 = sum(saldo(cap, JOVENES, a) for a in anios) / len(anios)
        s15 = sum(saldo(cap, ESTUDIANTES, a) for a in anios) / len(anios)
        ranking.append({"capital": cap, "poblacion": pc[1], "saldo_25_34_anual": round(s25), "saldo_15_24_anual": round(s15),
                        "tasa_25_34": round(s25 / pc[1] * 1000, 2), "tasa_15_24": round(s15 / pc[1] * 1000, 2)})
    ranking.sort(key=lambda r: r["tasa_25_34"])
    for i, r in enumerate(ranking, 1):
        r["puesto"] = i
    print(len(ranking), "capitales en el ranking")

    # extranjero (capital, grandes grupos)
    ext = {}
    for t, k in [(69697, 0), (69712, 1)]:
        for s in tabla(t):
            p = partes(s["Nombre"])
            if len(p) >= 3 and p[0] == "Ambos sexos" and p[1] == "Salamanca":
                for a, v in valores(s).items():
                    ext.setdefault(p[2], {}).setdefault(a, [0, 0])[k] = v
    exterior = [{"edad": e, "entradas": sum(v[0] for v in ext[e].values()), "salidas": sum(v[1] for v in ext[e].values())}
                for e in ["De 16 a 24 años", "De 25 a 34 años"] if e in ext]
    for x in exterior:
        x["saldo"] = x["entradas"] - x["salidas"]

    # --- 2. Provincias: saldo con el resto de España (interior) por edad y nacionalidad ---
    prov = {}
    for s in tabla(69764):
        p = partes(s["Nombre"])
        if len(p) >= 5 and p[3] == "Ambos sexos":
            prov.setdefault(p[0], {}).setdefault((p[1], p[2], p[4]), valores(s))
    pob_prov = {}
    for s in tabla(2852, 1):
        p = partes(s["Nombre"])
        if "Total" in p:
            v = valores(s)
            if v:
                pob_prov[p[0]] = v[max(v)]

    def sp(pr, edad, nac, tipo):
        v = prov[pr].get((edad, nac, tipo), {})
        return sum(v.get(a, 0) for a in anios)
    provincia = []
    for e in EDADES:
        if ("Salamanca" in prov) and (e, "Total", "Saldo total") in prov["Salamanca"]:
            provincia.append({"edad": e.replace("De ", "").replace(" años", "").replace(" a ", "-"),
                              "interior_espanoles": sp("Salamanca", e, "Española", "Saldo interior"),
                              "interior_total": sp("Salamanca", e, "Total", "Saldo interior"),
                              "exterior_total": sp("Salamanca", e, "Total", "Saldo exterior"),
                              "total": sp("Salamanca", e, "Total", "Saldo total")})
    rank_prov = []
    for pr in prov:
        k = next((n for n in pob_prov if n.split("/")[0].split(",")[0] == pr.split("/")[0].split(",")[0]), None)
        if not k or pr.startswith("Total"):
            continue
        s = sum(sp(pr, e, "Española", "Saldo interior") for e in JOVENES) / len(anios)
        rank_prov.append({"provincia": pr, "poblacion": pob_prov[k], "saldo_interior_esp_25_34_anual": round(s), "tasa": round(s / pob_prov[k] * 1000, 2)})
    rank_prov.sort(key=lambda r: r["tasa"])
    for i, r in enumerate(rank_prov, 1):
        r["puesto"] = i
    print(len(rank_prov), "provincias en el ranking")

    # --- 3. Contexto: empleo y alquiler ---
    epa = {}
    for s in tabla(65349, 20):
        p = partes(s["Nombre"])
        zona = next((x for x in p if x in ("Salamanca", "Total Nacional", "Valladolid", "León")), None)
        if len(p) >= 3 and "Ambos sexos" in p and zona:
            ind = "actividad" if "actividad" in p[0] else "paro" if "paro" in p[0] else "empleo" if "empleo" in p[0] else None
            if ind:
                v = {}
                for d in s["Data"]:
                    if d["Valor"] is not None:
                        v.setdefault(d["Anyo"], []).append(d["Valor"])
                epa.setdefault(zona, {})[ind] = {a: round(sum(x) / len(x), 2) for a, x in v.items() if len(x) == 4}
    alquiler = {}
    for s in tabla(59060, 15):
        p = partes(s["Nombre"])
        if len(p) >= 2 and p[0] in ("Salamanca", "Valladolid", "León", "Burgos", "Total Nacional") and "Índice" in p:
            alquiler[p[0]] = dict(sorted(valores(s).items()))

    meta = {
        "titulo": "¿Es Salamanca una ciudad que expulsa a sus jóvenes? Migraciones por edad, empleo y alquiler",
        "generado": date.today().isoformat(),
        "anios_migraciones": anios,
        "fuentes": {
            "migraciones_capital": "INE, Estadística de Migraciones y Cambios de Residencia, tablas 69747 y 69750 (intermunicipales por capital y edad) y 69697 y 69712 (exterior por capital)",
            "migraciones_provincia": "INE, Estadística de Migraciones y Cambios de Residencia, tabla 69764 (saldos por provincia, edad, nacionalidad y tipo)",
            "poblacion": "INE, Cifras oficiales de población del padrón, tablas 2911 (capitales) y 2852 (provincias), %d (última disponible en esas tablas)" % pob_cap_anio,
            "empleo": "INE, Encuesta de Población Activa, tabla 65349 (medias anuales de las tasas trimestrales)",
            "alquiler": "INE, Índice de Precios de Vivienda en Alquiler, tabla 59060 (base 2015)",
        },
        "notas": [
            "Saldo intermunicipal de la capital = altas por llegada desde otro municipio español menos bajas por marcha a otro municipio español. Incluye los cambios al alfoz.",
            "Saldo interior de la provincia = intercambio con el resto de provincias españolas; los cambios dentro de la provincia (por ejemplo, de la capital al alfoz) se compensan.",
            "Las tasas por 1.000 habitantes usan la población total, no la del grupo de edad, porque el INE no publica en la API la población por edad de cada capital.",
        ],
    }
    out = {"metadata": meta, "capital": sal, "exterior_capital": exterior, "ranking_capitales": ranking, "provincia": provincia,
           "ranking_provincias": rank_prov, "epa": epa, "alquiler": alquiler}
    os.makedirs("investigaciones", exist_ok=True)
    with open("investigaciones/jovenes-salamanca.json", "w", encoding="utf8") as f:
        json.dump(out, f, ensure_ascii=False, indent=1)
    with open("investigaciones/jovenes-salamanca.csv", "w", encoding="utf8", newline="") as f:
        w = csv.writer(f)
        w.writerow(["capital", "poblacion", "saldo_intermunicipal_25_34_media_anual", "tasa_25_34_por_1000_hab", "saldo_intermunicipal_15_24_media_anual", "tasa_15_24_por_1000_hab", "puesto"])
        for r in ranking:
            w.writerow([r["capital"], r["poblacion"], r["saldo_25_34_anual"], r["tasa_25_34"], r["saldo_15_24_anual"], r["tasa_15_24"], r["puesto"]])
    print(json.dumps({k: out[k] for k in ("capital", "exterior_capital", "provincia")}, ensure_ascii=False))
    sr = next(r for r in ranking if r["capital"] == "Salamanca")
    print("Salamanca capital:", sr, "de", len(ranking))
    print("peores capitales:", [(r["capital"], r["tasa_25_34"]) for r in ranking[:8]])
    print("CyL:", [(r["capital"], r["tasa_25_34"], r["tasa_15_24"]) for r in ranking if r["capital"] in CYL])
    spv = next(r for r in rank_prov if r["provincia"] == "Salamanca")
    print("Salamanca provincia:", spv, "de", len(rank_prov))
    print("peores provincias:", [(r["provincia"], r["tasa"]) for r in rank_prov[:8]])
    print("epa:", json.dumps(epa, ensure_ascii=False)[:800])
    print("alquiler:", {k: (list(v.items())[0], list(v.items())[-1]) for k, v in alquiler.items()})


if __name__ == "__main__":
    main()
