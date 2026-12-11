#!/usr/bin/env python3
"""Genera salamanca-2050.json y salamanca-2050-municipios.json: los insumos del modelo de proyección de
población de /salamanca-2050 (ciudad de Salamanca y provincia).

Todo sale de tablas oficiales del INE, descargadas en CSV:
  68543  Censo anual: población por sexo y edad simple, capitales (ciudad, 2021-2026)
  56945  Estadística Continua de Población: provincia por sexo y edad simple
  67235  Tablas de mortalidad por provincia (riesgo de muerte por edad simple)
  30666  Tasas de fecundidad por grupo de edad de la madre, municipio
  29295  Tasas de fecundidad por grupo de edad de la madre, provincia
  30667  Indicador coyuntural de fecundidad, municipio
  30687  Esperanza de vida al nacimiento, municipio
  77117  Esperanza de vida al nacimiento, provincia
  36775  Proyección INE: esperanza de vida nacional 2026-2075
  36726  Proyección INE: población por provincia hasta 2041
  31186  Atlas de distribución de renta: tamaño medio del hogar (provincia de Salamanca)
  2891   Padrón: población de los municipios de Salamanca, 1996-2026
  Junta de Castilla y León: directorio de centros docentes (colegios con primaria)
  68542  Censo anual: población por municipio, sexo y edad simple (~600 MB, en streaming)

El modelo (en el navegador) es un modelo por componentes de cohorte anual:
la población de cada edad y sexo envejece un año, se le restan las muertes
(riesgo de muerte de la tabla provincial), se suman los nacimientos (tasas
de fecundidad por edad de la madre) y se suma el saldo migratorio por edad.
El saldo migratorio por edad se estima aquí como residuo: lo que no explican
nacimientos ni defunciones entre dos 1 de enero consecutivos.

Uso (desde w-open-salamanca/):
    python scripts/futuro/generar_salamanca_2050.py [--cache DIR]

Solo usa la biblioteca estándar. La descarga de la tabla 56945 pesa ~200 MB
y se lee en streaming.
"""
import argparse
import csv
import io
import json
import re
import sys
import urllib.request
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SALIDA = ROOT / "salamanca-2050.json"
URL = "https://www.ine.es/jaxiT3/files/t/es/csv_bdsc/{}.csv"
TABLA = "https://www.ine.es/jaxiT3/Tabla.htm?t={}"
MUNI = "37274 Salamanca"
PROV = "37 Salamanca"
EDADES = 101  # 0..99 y 100 o más
GRUPOS_FEC = ["De 15 a 19 años", "De 20 a 24 años", "De 25 a 29 años", "De 30 a 34 años",
              "De 35 a 39 años", "De 40 a 44 años", "De 45 a 49 años"]
ANIOS_Q = ["2023", "2024", "2025"]
VENTANA_MIG = 5  # años de saldo migratorio que se promedian (2022-2026)
PLAZAS_RESIDENCIA = {"plazas": 1785, "centros": 16,
                     "fuente": "Registro de Centros de Carácter Social, Junta de Castilla y León (consultado en septiembre de 2026)",
                     "pagina": "/residencias-mayores-salamanca"}


def num(s):
    s = s.strip()
    if s in ("", "..", "."):
        return None
    return float(s.replace(".", "").replace(",", "."))


def edad(s):
    m = re.match(r"(\d+)", s.strip())
    if not m:
        return None
    a = int(m.group(1))
    # la ECP mezcla edades simples con agregados como «85 y más años»
    if "y más" in s and a != 100:
        return None
    return min(a, 100)


def filas(tabla, filtro, cache):
    """Devuelve las filas (listas) del CSV del INE cuyo texto contiene filtro."""
    if cache:
        f = Path(cache) / f"{tabla}.csv"
        if f.exists():
            fh = open(f, encoding="utf-8-sig", newline="")
            return [r for r in csv.reader(fh, delimiter=";") if any(filtro in c for c in r)]
    req = urllib.request.Request(URL.format(tabla), headers={"User-Agent": "opensalamanca-datos"})
    out = []
    with urllib.request.urlopen(req, timeout=900) as resp:
        texto = io.TextIOWrapper(resp, encoding="utf-8-sig", newline="")
        for r in csv.reader(texto, delimiter=";"):
            if any(filtro in c for c in r):
                out.append(r)
    if not out:
        sys.exit(f"Tabla {tabla}: no hay filas con «{filtro}»")
    return out


def vacio():
    return {"H": [0.0] * EDADES, "M": [0.0] * EDADES}


SEXO = {"Hombres": "H", "Mujeres": "M"}


def poblacion_ciudad(cache):
    """{año: {H: [...], M: [...]}} desde el Censo anual (68543)."""
    pob = {}
    for r in filas(68543, MUNI, cache):
        _, sexo, ed, nac, per, val = r
        if nac != "Total" or sexo not in SEXO:
            continue
        a = edad(ed)
        if a is None:
            continue
        pob.setdefault(int(per), vacio())[SEXO[sexo]][a] += num(val)
    return pob


def poblacion_provincia(cache):
    """{año: {...}} a 1 de enero desde la ECP (56945)."""
    pob = {}
    for r in filas(56945, PROV, cache):
        ed, _, sexo, per, val = r
        if sexo not in SEXO or not per.startswith("1 de enero de"):
            continue
        a = edad(ed)
        v = num(val)
        if a is None or v is None:
            continue
        anio = int(per[-4:])
        if anio < 2015:
            continue
        pob.setdefault(anio, vacio())[SEXO[sexo]][a] += v
    return pob


def rango_edad(s):
    """'0 años' -> (0, 0); 'De 5 a 9 años' -> (5, 9); '95 y más años' -> (95, 100)."""
    s = s.strip()
    m = re.match(r"De (\d+) a (\d+)", s)
    if m:
        return int(m.group(1)), int(m.group(2))
    m = re.match(r"(\d+) y más", s)
    if m:
        return int(m.group(1)), 100
    m = re.match(r"(\d+) años?$", s)
    if m:
        return int(m.group(1)), int(m.group(1))
    return None


def riesgo_muerte(cache):
    """Probabilidad anual de morir por edad simple (0-1), provincia, media 2023-2025.

    La tabla provincial del INE es abreviada (grupos de 5 años). Se toma la tasa
    central de mortalidad m de cada grupo (en tanto por mil), se aplica a cada
    edad del grupo y se convierte en probabilidad con q = m / (1 + m/2)."""
    acum = {"H": {}, "M": {}}
    for r in filas(67235, PROV, cache):
        _, sexo, ed, fun, per, val = r
        if fun != "Tasa de mortalidad" or sexo not in SEXO or per not in ANIOS_Q:
            continue
        rg = rango_edad(ed)
        v = num(val)
        if rg is None or v is None or rg == (90, 100):  # «90 y más» viene vacío; se usan 90-94 y 95+
            continue
        acum[SEXO[sexo]].setdefault(rg, []).append(v)
    q = vacio()
    for s in "HM":
        for (a0, a1), vals in acum[s].items():
            m = sum(vals) / len(vals) / 1000
            for a in range(a0, a1 + 1):
                q[s][a] = round(min(m / (1 + m / 2), 1.0), 6)
        if any(x == 0 for x in q[s][60:]):
            sys.exit("Tabla de mortalidad incompleta")
    return q


def fecundidad(tabla, filtro, cache):
    """{año: [7 tasas por mujer, 15-19 ... 45-49]}"""
    tasas = {}
    for r in filas(tabla, filtro, cache):
        nombre, grupo, per, val = r
        if not nombre.startswith(filtro) or grupo not in GRUPOS_FEC:
            continue
        v = num(val)
        tasas.setdefault(int(per), [0.0] * 7)[GRUPOS_FEC.index(grupo)] = (v or 0) / 1000
    return tasas


def serie_simple(tabla, filtro, cache, sexo_col=None):
    out = {}
    for r in filas(tabla, filtro, cache):
        if not r[0].startswith(filtro):
            continue
        if sexo_col is not None:
            if r[1] != "Ambos sexos":
                continue
        v = num(r[-1])
        if v is not None:
            out[int(r[-2])] = v
    return dict(sorted(out.items()))


def e0_nacional(cache):
    out = {}
    for r in filas(36775, "0 años", cache):
        sexo, ed, per, val = r
        if ed.strip() != "0 años" or sexo not in SEXO or per not in ("2026", "2050"):
            continue
        out.setdefault(per, {})[SEXO[sexo]] = num(val)
    return out


def hogar_ciudad(cache):
    """Tamaño medio del hogar de la capital (Atlas de distribución de renta, tabla 31186)."""
    out = {}
    for r in filas(31186, MUNI, cache):
        muni, dist, secc, ind, per, val = r
        if muni == MUNI and not dist and not secc and ind == "Tamaño medio del hogar":
            v = num(val)
            if v is not None:
                out[int(per)] = v
    ult = max(out)
    return {"valor": out[ult], "anio": ult}


# Paro registrado: mismo dato que /desempleo-afiliacion (SEPE). Actualizar a mano al regenerar.
PARO = {"capital": 8305, "provincia": 16792, "mes": "noviembre de 2026",
        "fuente": "SEPE, paro registrado por municipios", "pagina": "/desempleo-afiliacion"}


def proyeccion_ine(cache):
    out = {}
    for r in filas(36726, PROV, cache):
        sexo, _, ed, per, val = r
        if sexo == "Total" and ed == "Todas las edades":
            out[int(per)] = round(num(val))
    return dict(sorted(out.items()))


def nacimientos(pob_m, tasas):
    """Nacimientos de un año con la población femenina a 1 de enero."""
    return sum(tasas[g] * sum(pob_m[15 + 5 * g + k] for k in range(5)) for g in range(7))


def saldo_migratorio(pob, q, tasas):
    """Saldo medio anual por edad (edad al final del año) estimado como residuo."""
    anios = sorted(pob)
    trans = [(t, t + 1) for t in anios if t + 1 in pob]
    acum = vacio()
    usadas = trans[-VENTANA_MIG:]  # misma ventana para ciudad y provincia
    por_anio = {}
    for t, t1 in trans:
        p0, p1 = pob[t], pob[t1]
        tf = tasas.get(t) or tasas[max(tasas)]
        b = nacimientos(p0["M"], tf)
        tot = 0
        for s in "HM":
            frac = 0.5122 if s == "H" else 0.4878  # 105 niños por cada 100 niñas
            m = [0.0] * EDADES
            m[0] = p1[s][0] - b * frac * (1 - q[s][0] / 2)
            for a in range(1, 100):
                m[a] = p1[s][a] - p0[s][a - 1] * (1 - q[s][a - 1])
            m[100] = p1[s][100] - p0[s][99] * (1 - q[s][99]) - p0[s][100] * (1 - q[s][100])
            for a in range(EDADES):
                if (t, t1) in usadas:
                    acum[s][a] += m[a]
            tot += sum(m)
        por_anio[t1] = round(tot)
    n = len(usadas)
    mig = {}
    for s in "HM":
        m = [x / n for x in acum[s]]
        # media móvil de 3 edades: la tabla de mortalidad por grupos quinquenales
        # deja saltos artificiales en el residuo; la edad 0 y el grupo 100+ se dejan igual
        suave = m[:]
        for a in range(1, 100):
            suave[a] = (m[a - 1] + m[a] + m[a + 1]) / 3
        ajuste = sum(m) - sum(suave)  # conservar el total
        suave = [x + ajuste / EDADES for x in suave]
        mig[s] = [round(x, 2) for x in suave]
    return mig, por_anio


def resumen(pob):
    return {a: round(sum(p["H"]) + sum(p["M"])) for a, p in sorted(pob.items())}


# ---------------------------------------------------------------- municipios
SALIDA_MUNI = ROOT / "salamanca-2050-municipios.json"
URL_DIRECTORIO = ("https://analisis.datosabiertos.jcyl.es/api/explore/v2.1/catalog/datasets/"
                  "directorio-de-centros-docentes/exports/json?refine=provincia:SALAMANCA")
PRIMARIA_JCYL = ("COLEGIO DE EDUCACION INFANTIL Y PRIMARIA", "CENTRO DE EDUCACIÓN OBLIGATORIA",
                 "CENTRO PRIVADO DE EDUCACION INFANTIL Y PRIMARIA",
                 "CENTRO PRIVADO DE EDUCACION INFANTIL PRIMARIA Y SECUNDARIA",
                 "CENTRO PRIVADO DE EDUCACION PRIMARIA Y SECUNDARIA")


def directorio_centros(cache):
    """Centros de la provincia con primaria, del directorio de la Junta (curso actual)."""
    f = Path(cache) / "directorio-centros.json" if cache else None
    if f and f.exists():
        datos = json.loads(f.read_text(encoding="utf-8"))
    else:
        req = urllib.request.Request(URL_DIRECTORIO, headers={"User-Agent": "opensalamanca-datos"})
        with urllib.request.urlopen(req, timeout=300) as r:
            datos = json.loads(r.read().decode("utf-8"))
    out = {}
    for x in datos:
        if x.get("situacion") != "ALTA" or x.get("denominacion_generica") not in PRIMARIA_JCYL:
            continue
        cod = f"37{int(x['c_muni']):03d}"
        out.setdefault(cod, []).append({"n": x["denominacion_especifica"].title(), "cra": x.get("c_r_a") == "S",
                                        "pub": x.get("naturaleza") == "PÚBLICO"})
    curso = datos[0].get("curso_academico") if datos else None
    return out, curso


def dentro(lat, lng, poligono):
    """Punto en polígono (anillo exterior) por cruce de rayos; poligono = [[lat, lng], ...]."""
    c = False
    n = len(poligono)
    for i in range(n):
        y1, x1 = poligono[i]
        y2, x2 = poligono[(i + 1) % n]
        if (y1 > lat) != (y2 > lat) and lng < (x2 - x1) * (lat - y1) / (y2 - y1) + x1:
            c = not c
    return c


def escuelas_ciudad():
    """Colegios con primaria de la capital asignados al barrio que los contiene."""
    centros = json.loads((ROOT / "centros-educativos-salamanca.json").read_text(encoding="utf-8"))["centros"]
    geo = json.loads((ROOT / "barrios-poblacion.json").read_text(encoding="utf-8"))["geo"]
    out = []
    for c in centros:
        if "Primaria" not in c["etapas"]:
            continue
        barrio = None
        for nombre, multi in geo:
            if any(dentro(c["lat"], c["lon"], pol[0]) for pol in multi):
                barrio = nombre
                break
        out.append([c["nombre"], c["titularidad"], barrio])
    return out


GRUPOS_MUNI = [(0, 4), (5, 14), (15, 19), (20, 39), (40, 64), (65, 79), (80, 100)]


def municipios(cache, q, asfr, colegios):
    """Indicadores de despoblación de los municipios de la provincia.

    serie: padrón a 1 de enero 1996-2026 (tabla 2891, cifras oficiales).
    edades: Censo anual 2026 por edad simple (tabla 68542), agrupadas.
    inercia: población de 2036 y 2050 si nadie llegase ni se fuese
    (mortalidad y fecundidad de la provincia), para medir cuánto del
    futuro está ya escrito en la pirámide de hoy."""
    serie = {}
    for r in filas(2891, "37", cache):
        nombre, sexo, per, val = r
        if sexo != "Total" or not re.match(r"37\d{3} ", nombre) or nombre.startswith("37274"):
            continue
        v = num(val)
        if v is not None:
            serie.setdefault(nombre, {})[int(per)] = int(v)
    pir = {}
    for r in filas(68542, PROV, cache):
        _, _, muni, sexo, ed, per, val = r
        if not muni or per != "2026" or sexo not in SEXO:
            continue
        a = edad(ed)
        v = num(val)
        if a is None or v is None:
            continue
        pir.setdefault(muni, vacio())[SEXO[sexo]][a] += v
    coords = json.loads((ROOT / "municipios-salamanca-coords.json").read_text(encoding="utf-8"))
    fichas = {}
    for f in (ROOT / "_data" / "municipios").glob("*.json"):
        d = json.loads(f.read_text(encoding="utf-8"))
        fichas[d["codigo_ine"]] = d["slug"]
    lista = []
    for nombre, ser in sorted(serie.items()):
        cod, nom = nombre.split(" ", 1)
        p = pir.get(nombre)
        if p is None or cod not in coords:
            print("Sin edades o coordenadas:", nombre)
            continue
        anios = sorted(ser)
        grupos = [round(sum(p["H"][a0:a1 + 1]) + sum(p["M"][a0:a1 + 1])) for a0, a1 in GRUPOS_MUNI]
        h2039, m2039 = round(sum(p["H"][20:40])), round(sum(p["M"][20:40]))
        # inercia sin migración
        pp = {"H": p["H"][:], "M": p["M"][:]}
        inercia = {}
        for t in range(2026, 2050):
            b = nacimientos(pp["M"], asfr)
            n = {}
            for sx in "HM":
                v = [0.0] * EDADES
                v[0] = b * (0.5122 if sx == "H" else 0.4878) * (1 - q[sx][0] / 2)
                for a in range(1, EDADES):
                    v[a] = pp[sx][a - 1] * (1 - q[sx][a - 1])
                v[100] += pp[sx][100] * (1 - q[sx][100])
                n[sx] = v
            pp = n
            if t + 1 in (2036, 2050):
                inercia[t + 1] = round(sum(pp["H"]) + sum(pp["M"]))
        lista.append({
            "c": cod, "n": coords[cod]["nombre"], "lat": coords[cod]["lat"], "lng": coords[cod]["lng"],
            "s": [ser.get(a) for a in range(anios[0], anios[-1] + 1)],
            "g": grupos, "h2039": h2039, "m2039": m2039,
            "e": [round(p["H"][a] + p["M"][a]) for a in range(15)],
            "col": colegios.get(cod, []),
            "i36": inercia[2036], "i50": inercia[2050],
            "f": fichas.get(cod),
        })
    return {
        "generado": date.today().isoformat(),
        "nota": "Municipios de la provincia de Salamanca salvo la capital. s = padrón a 1 de enero desde serie_desde (INE, cifras oficiales, tabla 2891). g = población por edad del Censo anual 2026 (tabla 68542) en los grupos de grupos_edad. h2039/m2039 = hombres y mujeres de 20 a 39 años. i36/i50 = población en 2036 y 2050 sin migración, con la mortalidad y la fecundidad de la provincia. e = población de 0 a 14 años por edad simple (Censo anual 2026). col = centros con primaria con sede en el municipio según el directorio de la Junta (cra = colegio rural agrupado, que tiene aulas en otros pueblos). f = slug de la ficha en /municipios/ si existe. El padrón y el Censo anual son fuentes distintas: sus totales de 2026 pueden no coincidir.",
        "serie_desde": min(min(x) for x in serie.values()),
        "grupos_edad": [f"{a0}-{a1}" if a1 < 100 else f"{a0}+" for a0, a1 in GRUPOS_MUNI],
        "municipios": lista,
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--cache", help="carpeta con los CSV del INE ya descargados (NNNNN.csv)")
    args = ap.parse_args()
    c = args.cache

    q = riesgo_muerte(c)

    ambitos = {}
    for clave, nombre, pob, tab_fec, filtro_fec in (
        ("ciudad", "Salamanca (municipio)", poblacion_ciudad(c), 30666, MUNI),
        ("provincia", "Provincia de Salamanca", poblacion_provincia(c), 29295, PROV),
    ):
        tasas = fecundidad(tab_fec, filtro_fec, c)
        ult = max(tasas)
        recientes = [tasas[a] for a in sorted(tasas)[-3:]]
        fec_media = [round(sum(x[g] for x in recientes) / len(recientes), 5) for g in range(7)]
        icf_base = round(5 * sum(fec_media), 3)
        mig, mig_anual = saldo_migratorio(pob, q, tasas)
        base_anio = max(pob)
        base = {s: [round(x) for x in pob[base_anio][s]] for s in "HM"}
        ambitos[clave] = {
            "nombre": nombre,
            "base_anio": base_anio,
            "base": base,
            "serie": resumen(pob),
            "fecundidad_por_edad": fec_media,
            "fecundidad_anios": [min(sorted(tasas)[-3:]), ult],
            "icf_base": icf_base,
            "mig": mig,
            "mig_total": round(sum(mig["H"]) + sum(mig["M"])),
            "mig_ventana": [min(mig_anual) if len(mig_anual) <= VENTANA_MIG else sorted(mig_anual)[-VENTANA_MIG], max(mig_anual)],
            "mig_por_anio": mig_anual,
        }

    ambitos["ciudad"]["icf_serie"] = serie_simple(30667, MUNI, c)
    ambitos["ciudad"]["e0_serie"] = serie_simple(30687, MUNI, c, sexo_col=1)
    ambitos["provincia"]["e0_serie"] = serie_simple(77117, PROV, c, sexo_col=1)
    ambitos["provincia"]["proyeccion_ine"] = proyeccion_ine(c)

    datos = {
        "generado": date.today().isoformat(),
        "nota": "Insumos del modelo por componentes de cohorte de /salamanca-2050. Poblaciones a 1 de enero; edades 0-99 y 100 o más (índice 100). H = hombres, M = mujeres. qx = probabilidad anual de morir por edad simple, derivada de la tasa de mortalidad por grupos de 5 años de la tabla de la provincia (media 2023-2025), aplicada también a la ciudad; el índice 100 es el grupo abierto. fecundidad_por_edad = nacimientos por mujer y año en los grupos 15-19 ... 45-49 (media de los tres últimos años publicados). mig = saldo migratorio medio anual por edad alcanzada a final de año en los años de mig_ventana, estimado como residuo entre censos o estimaciones consecutivas: incluye por tanto los errores de medida de esas fuentes.",
        "qx": q,
        "e0_nacional_proyectada": e0_nacional(c),
        "ambitos": ambitos,
        "residencias": PLAZAS_RESIDENCIA,
        "escuelas_ciudad": escuelas_ciudad(),
        "hogar_ciudad": hogar_ciudad(c),
        "paro": PARO,
        "fuentes": [
            {"dato": "Población de la ciudad por sexo y edad simple (2021-2026)", "fuente": "INE, Censo anual de población", "url": TABLA.format(68543)},
            {"dato": "Población de la provincia por sexo y edad simple", "fuente": "INE, Estadística Continua de Población", "url": TABLA.format(56945)},
            {"dato": "Riesgo de muerte por edad y sexo (provincia, 2023-2025)", "fuente": "INE, Tablas de mortalidad", "url": TABLA.format(67235)},
            {"dato": "Tasas de fecundidad por edad de la madre (ciudad)", "fuente": "INE, Indicadores Demográficos Básicos", "url": TABLA.format(30666)},
            {"dato": "Tasas de fecundidad por edad de la madre (provincia)", "fuente": "INE, Indicadores Demográficos Básicos", "url": TABLA.format(29295)},
            {"dato": "Indicador coyuntural de fecundidad (ciudad)", "fuente": "INE, Indicadores Demográficos Básicos", "url": TABLA.format(30667)},
            {"dato": "Esperanza de vida al nacer (ciudad y provincia)", "fuente": "INE, Indicadores Demográficos Básicos", "url": TABLA.format(30687)},
            {"dato": "Esperanza de vida proyectada (España, 2026 y 2050)", "fuente": "INE, Proyecciones de población 2026-2075", "url": TABLA.format(36775)},
            {"dato": "Proyección oficial de la provincia hasta 2041", "fuente": "INE, Proyecciones de población", "url": TABLA.format(36726)},
            {"dato": "Plazas en residencias de mayores de la capital", "fuente": PLAZAS_RESIDENCIA["fuente"], "url": "/residencias-mayores-salamanca"},
        ],
    }
    SALIDA.write_text(json.dumps(datos, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    fec_prov = ambitos["provincia"]["fecundidad_por_edad"]
    colegios, curso = directorio_centros(c)
    mun = municipios(c, q, fec_prov, colegios)
    mun["curso_directorio"] = curso
    SALIDA_MUNI.write_text(json.dumps(mun, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"Municipios: {len(mun['municipios'])} escritos en {SALIDA_MUNI.name}")
    for k, a in ambitos.items():
        print(f"{k}: base {a['base_anio']} = {sum(a['base']['H']) + sum(a['base']['M']):,} hab; "
              f"ICF {a['icf_base']}; saldo migratorio medio {a['mig_total']:+,}/año {a['mig_por_anio']}")
    print("e0 nacional proyectada:", datos["e0_nacional_proyectada"])
    print("Escrito", SALIDA)


if __name__ == "__main__":
    main()
