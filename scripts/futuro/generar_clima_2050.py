#!/usr/bin/env python3
"""Genera salamanca-2050-clima.json: cómo podría cambiar el calor, las heladas
y la lluvia en la ciudad de Salamanca hasta 2050.

Fuentes (Open-Meteo, CC BY 4.0):
  - Clima observado: reanálisis ERA5 (Copernicus/ECMWF), diario 1950-2025,
    celda que contiene la ciudad.
  - Proyecciones: los 7 modelos de alta resolución de CMIP6 HighResMIP que
    sirve la Climate API de Open-Meteo, diario 1950-2050. El periodo futuro
    de HighResMIP sigue un escenario de emisiones altas (SSP5-8.5).

Método "delta change": los modelos tienen sesgos (no reproducen bien el
clima local), así que no se usan sus valores absolutos sino cuánto cambian.
Para cada modelo y mes se calcula la diferencia entre la media de un
periodo futuro y la de 1991-2020 (temperaturas) o el cociente (lluvia), y
se aplica a los días observados de ERA5 1991-2020. Después se cuentan los
días que superan cada umbral.

Uso (desde w-open-salamanca/):
    python scripts/futuro/generar_clima_2050.py [--cache DIR]

La Climate API limita las peticiones por minuto: el script espera entre
modelos y reintenta.
"""
import argparse
import json
import statistics
import subprocess
import time
import urllib.error
import urllib.request
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SALIDA = ROOT / "salamanca-2050-clima.json"
LAT, LON = 40.965, -5.664
MODELOS = ["CMCC_CM2_VHR4", "FGOALS_f3_H", "HiRAM_SIT_HR", "MRI_AGCM3_2_S",
           "EC_Earth3P_HR", "MPI_ESM1_2_XR", "NICAM16_8S"]
VARS = "temperature_2m_max,temperature_2m_min,precipitation_sum"
URL_ERA5 = ("https://archive-api.open-meteo.com/v1/archive?latitude={}&longitude={}"
            "&start_date=1950-01-01&end_date=2025-12-31&daily={}&models=era5&timezone=Europe%2FMadrid")
URL_MOD = ("https://climate-api.open-meteo.com/v1/climate?latitude={}&longitude={}"
           "&start_date={}-01-01&end_date={}-12-31&models={}&daily={}")
# La API pondera las peticiones por días pedidos: tramos de 20 años con pausa
TRAMOS = [(1991, 2010), (2011, 2030), (2031, 2050)]
BASE = (1991, 2020)
PERIODOS = [(2021, 2035), (2036, 2050)]
UMBRAL_MAX = list(range(30, 43))   # días con máxima >= u
UMBRAL_MIN = list(range(16, 25))   # noches con mínima >= u
UMBRAL_HELADA = [0, -4]            # días con mínima < u


def descarga(url, nombre, cache):
    f = Path(cache) / f"{nombre}.json" if cache else None
    if f and f.exists():
        d = json.loads(f.read_text(encoding="utf-8"))
        if "daily" in d:
            return d
    for intento in range(30):
        try:
            try:
                req = urllib.request.Request(url, headers={"User-Agent": "opensalamanca-datos"})
                with urllib.request.urlopen(req, timeout=300) as r:
                    texto = r.read().decode("utf-8")
            except urllib.error.URLError as e:
                if "CERTIFICATE" not in str(e):
                    raise
                # Python con certificados raíz caducados: se descarga con curl
                texto = subprocess.run(["curl", "-s", "-m", "300", url], capture_output=True,
                                       text=True, encoding="utf-8", check=True).stdout
            d = json.loads(texto)
            if "daily" not in d:
                raise RuntimeError(d.get("reason", "respuesta sin datos"))
            if f:
                f.write_text(json.dumps(d), encoding="utf-8")
            return d
        except Exception as e:  # 429 por límite por minuto
            print(f"  {nombre}: {e}; reintento en 5 min", flush=True)
            time.sleep(300)
    raise SystemExit(f"No se pudo descargar {nombre}")


def serie(d):
    """[(año, mes, tmax, tmin, prec)] sin días incompletos."""
    dd = d["daily"]
    tx = next(v for v in dd if v.startswith("temperature_2m_max"))
    tn = next(v for v in dd if v.startswith("temperature_2m_min"))
    pr = next(v for v in dd if v.startswith("precipitation_sum"))
    out = []
    for t, a, b, c in zip(dd["time"], dd[tx], dd[tn], dd[pr]):
        if a is None or b is None:
            continue
        out.append((int(t[:4]), int(t[5:7]), a, b, c or 0.0))
    return out


def medias_mensuales(s, a0, a1):
    acc = {m: [[], [], []] for m in range(1, 13)}
    for y, m, tx, tn, p in s:
        if a0 <= y <= a1:
            acc[m][0].append(tx)
            acc[m][1].append(tn)
            acc[m][2].append(p)
    return {m: (statistics.fmean(v[0]), statistics.fmean(v[1]), statistics.fmean(v[2])) for m, v in acc.items()}


def indicadores(dias, anios):
    """Medias anuales de los indicadores sobre una lista de días (y, m, tx, tn, p)."""
    n = anios
    return {
        "tmedia": round(statistics.fmean((d[2] + d[3]) / 2 for d in dias), 2),
        "tmax_media_verano": round(statistics.fmean(d[2] for d in dias if d[1] in (6, 7, 8)), 2),
        "dias_max": [round(sum(1 for d in dias if d[2] >= u) / n, 1) for u in UMBRAL_MAX],
        "noches_min": [round(sum(1 for d in dias if d[3] >= u) / n, 1) for u in UMBRAL_MIN],
        "heladas": [round(sum(1 for d in dias if d[3] < u) / n, 1) for u in UMBRAL_HELADA],
        "lluvia": round(sum(d[4] for d in dias) / n),
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--cache", help="carpeta donde guardar o leer las descargas")
    c = ap.parse_args().cache

    era5 = serie(descarga(URL_ERA5.format(LAT, LON, VARS), "era5", c))
    base_dias = [d for d in era5 if BASE[0] <= d[0] <= BASE[1]]
    n_base = BASE[1] - BASE[0] + 1

    # serie observada año a año
    obs = {}
    for y in sorted({d[0] for d in era5}):
        dias = [d for d in era5 if d[0] == y]
        if len(dias) < 360:
            continue
        obs[y] = indicadores(dias, 1)

    proy = {f"{a}-{b}": {} for a, b in PERIODOS}
    modelos_ok = []
    for i, m in enumerate(MODELOS):
        s = []
        for a0, a1 in TRAMOS:
            nombre = f"{m}_{a0}_{a1}"
            if not (c and (Path(c) / f"{nombre}.json").exists()):
                time.sleep(75)
            s += serie(descarga(URL_MOD.format(LAT, LON, a0, a1, m, VARS), nombre, c))
        mb = medias_mensuales(s, *BASE)
        for a, b in PERIODOS:
            mf = medias_mensuales(s, a, b)
            dx = {k: mf[k][0] - mb[k][0] for k in mb}
            dn = {k: mf[k][1] - mb[k][1] for k in mb}
            rp = {k: (mf[k][2] / mb[k][2]) if mb[k][2] > 0 else 1 for k in mb}
            ajust = [(y, mm, tx + dx[mm], tn + dn[mm], p * rp[mm]) for y, mm, tx, tn, p in base_dias]
            proy[f"{a}-{b}"][m] = indicadores(ajust, n_base)
        modelos_ok.append(m)
        print(f"{m}: 2036-2050 tmedia {proy['2036-2050'][m]['tmedia']} °C, "
              f"días >=35 {proy['2036-2050'][m]['dias_max'][UMBRAL_MAX.index(35)]}")

    datos = {
        "generado": date.today().isoformat(),
        "punto": {"lat": LAT, "lon": LON, "nota": "Celda de la malla de ERA5 y de cada modelo que contiene la ciudad."},
        "base": f"{BASE[0]}-{BASE[1]}",
        "umbrales_max": UMBRAL_MAX,
        "umbrales_min": UMBRAL_MIN,
        "umbrales_helada": UMBRAL_HELADA,
        "observado_base": indicadores(base_dias, n_base),
        "observado_anual": obs,
        "proyecciones": proy,
        "modelos": modelos_ok,
        "escenario": "CMIP6 HighResMIP (periodo futuro con emisiones altas, SSP5-8.5)",
        "fuentes": [
            {"dato": "Clima observado 1950-2025", "fuente": "Reanálisis ERA5 (Copernicus, ECMWF) servido por Open-Meteo", "url": "https://open-meteo.com/en/docs/historical-weather-api"},
            {"dato": "Proyecciones 1950-2050", "fuente": "Modelos CMIP6 HighResMIP servidos por la Climate API de Open-Meteo", "url": "https://open-meteo.com/en/docs/climate-api"},
        ],
        "licencia": "Datos de Open-Meteo bajo CC BY 4.0",
    }
    SALIDA.write_text(json.dumps(datos, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    ob = datos["observado_base"]
    print(f"ERA5 {datos['base']}: tmedia {ob['tmedia']} °C, días >=35 {ob['dias_max'][UMBRAL_MAX.index(35)]}, "
          f"noches >=20 {ob['noches_min'][UMBRAL_MIN.index(20)]}, heladas {ob['heladas'][0]}, lluvia {ob['lluvia']} mm")
    print("Escrito", SALIDA)


if __name__ == "__main__":
    main()
