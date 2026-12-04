#!/usr/bin/env python3
"""Genera _data/municipios_indice.json: los municipios principales de la provincia
de Salamanca (fuera de la capital) con los datos que ya cruza Open Salamanca.
Solo usa la librería estándar.

Uso (desde la raíz del repo, con conexión a internet):
    python3 scripts/municipios/generar_indice_municipios.py

Criterio de inclusión: municipios con 2.000 habitantes o más según la última cifra
oficial del INE, más los seis de «Los Pueblos más Bonitos de España». La capital
queda fuera porque el resto del portal ya trata sobre ella.

Fuentes que cruza (clave: código INE del municipio, 37xxx):
  - INE, tabla 2891 (cifras oficiales de población, municipios de Salamanca), por API.
  - elecciones/municipales-2023-05.json (Ministerio del Interior).
  - municipios-mayor-renta-salamanca.html (Agencia Tributaria, IRPF 2024; solo > 1.000 hab.).
  - _data/empresas_indice.json (99 mayores empresas por ventas 2024, InfoNIF).
  - municipios-salamanca-coords.json (coordenadas y nombre).
  - _data/municipios/<slug>.json (si existe, el municipio tiene ficha).
"""
import json
import re
import unicodedata
import urllib.request
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
INE_URL = "https://servicios.ine.es/wstempus/js/ES/DATOS_TABLA/2891?nult=22&tip=AM"
CAPITAL = "37274"
UMBRAL = 2000
# Los seis municipios de la asociación Los Pueblos más Bonitos de España (ver /pueblos-mas-bonitos-salamanca).
BONITOS = {"La Alberca", "Candelario", "Mogarraz", "Miranda del Castañar", "Ledesma", "Ciudad Rodrigo"}


def leer(rel):
    return json.loads((ROOT / rel).read_text(encoding="utf-8"))


def slug(nombre):
    s = unicodedata.normalize("NFKD", nombre).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", "-", s).strip("-")


def miles(n):
    return f"{n:,}".replace(",", ".")


def poblacion_ine():
    with urllib.request.urlopen(INE_URL, timeout=120) as r:
        series = json.load(r)
    pob, anio = {}, None
    for s in series:
        meta = {m["T3_Variable"]: m for m in s.get("MetaData", [])}
        mun, sexo = meta.get("Municipios"), meta.get("Sexo")
        if not mun or not sexo or sexo["Nombre"] != "Total":
            continue
        datos = {d["Anyo"]: int(d["Valor"]) for d in s["Data"] if d.get("Valor") is not None}
        pob[mun["Codigo"]] = datos
        anio = max(anio or 0, max(datos))
    return pob, anio


def renta_aeat():
    html = (ROOT / "municipios-mayor-renta-salamanca.html").read_text(encoding="utf-8")
    filas = re.findall(r'<tr[^>]*><td data-v="([^"]+)">.*?</td><td data-v="(\d+)">', html)
    return {n: int(v) for n, v in filas}


def main():
    coords = leer("municipios-salamanca-coords.json")
    pob, anio = poblacion_ine()
    hace10 = anio - 10
    muni23 = leer("elecciones/municipales-2023-05.json")["municipios"]
    renta = renta_aeat()
    empresas = {}
    for e in leer("_data/empresas_indice.json")["empresas"]:
        empresas[slug(e["municipio_infonif"])] = empresas.get(slug(e["municipio_infonif"]), 0) + 1

    # Puesto provincial por población (capital incluida).
    orden = sorted((c for c in pob if anio in pob[c]), key=lambda c: -pob[c][anio])
    puesto = {c: i + 1 for i, c in enumerate(orden)}

    filas = []
    for cod, c in coords.items():
        if cod == CAPITAL or cod not in pob or anio not in pob[cod]:
            continue
        p = pob[cod][anio]
        if p < UMBRAL and c["nombre"] not in BONITOS:
            continue
        sl = slug(c["nombre"])
        fila = {
            "codigo_ine": cod, "nombre": c["nombre"], "slug": sl,
            "lat": c["lat"], "lng": c["lng"],
            "poblacion": p, "poblacion_texto": miles(p), "puesto_poblacion": puesto[cod],
            "pueblo_mas_bonito": c["nombre"] in BONITOS,
            "ficha": (ROOT / "_data" / "municipios" / f"{sl}.json").exists(),
            "empresas_top99": empresas.get(sl, 0),
        }
        if hace10 in pob[cod]:
            v = (p - pob[cod][hace10]) / pob[cod][hace10] * 100
            fila["variacion_10_anios"] = round(v, 1)
            fila["variacion_10_anios_texto"] = f"{v:+.1f} %".replace(".", ",")
        r = renta.get(c["nombre"])
        if r:
            fila["renta_bruta_2024"] = r
            fila["renta_bruta_2024_texto"] = miles(r) + " €"
        m = muni23.get(cod)
        if m and m.get("resultados"):
            validos = sum(x["votos"] for x in m["resultados"]) + m.get("blancos", 0)
            g = max(m["resultados"], key=lambda x: x["votos"])
            fila["ganador_municipales_2023"] = g["siglas"]
            fila["ganador_municipales_2023_pct"] = round(g["votos"] / validos * 100, 1)
        filas.append(fila)

    filas.sort(key=lambda f: -f["poblacion"])
    total_prov = pob[CAPITAL].get(anio, 0) + sum(pob[c][anio] for c in pob if c != CAPITAL and anio in pob[c])
    salida = {
        "actualizado": date.today().isoformat(),
        "anio_poblacion": anio,
        "anio_variacion": hace10,
        "criterio": f"Municipios de la provincia de Salamanca con {miles(UMBRAL)} habitantes o más a 1 de enero de {anio} según el INE, más los seis de Los Pueblos más Bonitos de España. La capital no se incluye.",
        "municipios_provincia": len([c for c in pob if anio in pob[c]]),
        "poblacion_provincia": total_prov,
        "poblacion_capital": pob[CAPITAL][anio],
        "poblacion_provincia_texto": miles(total_prov),
        "poblacion_capital_texto": miles(pob[CAPITAL][anio]),
        "poblacion_incluida": sum(f["poblacion"] for f in filas),
        # Serie de la provincia (suma de sus municipios) para el gráfico de las fichas.
        "serie_provincia": [{"anio": y, "habitantes": sum(pob[c].get(y, 0) for c in pob)}
                            for y in sorted({y for c in pob for y in pob[c]})
                            if all(y in pob[c] for c in pob)],
        "fuentes": [
            {"t": f"INE, Cifras oficiales de población de los municipios españoles a 1 de enero de {anio} (tabla 2891)", "u": "https://www.ine.es/jaxiT3/Tabla.htm?t=2891"},
            {"t": "Agencia Tributaria, Estadística de los declarantes del IRPF por municipios 2024", "u": "https://sede.agenciatributaria.gob.es/AEAT/Contenidos_Comunes/La_Agencia_Tributaria/Estadisticas/Publicaciones/sites/irpfmunicipios/2024/home.html"},
            {"t": "Ministerio del Interior, elecciones municipales de 28 de mayo de 2023", "u": "https://infoelectoral.interior.gob.es/"},
            {"t": "InfoNIF (Economía3), ranking de ventas de empresas de Salamanca, 2024", "u": "https://infonif.economia3.com/ranking/ventas-empresas/salamanca"},
        ],
        "municipios": filas,
    }
    destino = ROOT / "_data" / "municipios_indice.json"
    destino.write_text(json.dumps(salida, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(f"{len(filas)} municipios -> {destino.relative_to(ROOT)} (población {anio})")


if __name__ == "__main__":
    main()
