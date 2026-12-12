#!/usr/bin/env python3
"""Genera indice-open-salamanca.json: el Índice Open Salamanca de calidad de vida,
que compara Salamanca con Ávila, Zamora, León, Burgos, Cáceres y Segovia.

Uso (desde la raíz del repo, con conexión a internet):
    python3 scripts/indice/generar_indice.py [--entradas scripts/indice/entradas-2026.json]

Qué descarga y qué no:
  - INE, Indicadores Urbanos, nivel «Grandes municipios» (es el único que incluye
    Ávila y Segovia): 69329 demografía, 69331 aspectos económicos,
    69332 formación y educación, 69334 desplazamientos al trabajo.
  - INE, Atlas de distribución de renta de los hogares (ADRH): tabla de renta y
    tabla de umbrales relativos de cada provincia.
  - Gasto municipal: presupuestos-ciudades.json (CONPREL, ya en el repo).
  - Lo demás (AEAT, MIVAU, Interior, MITECO y la movilidad de Segovia de la ECEPOV)
    viene del fichero de entradas, copiado a mano de la fuente que se cita en él.

El cálculo de puntuaciones se repite en la página (JavaScript) para que cada
cual pueda cambiar los pesos; aquí se calcula solo para dejar los resultados de
las configuraciones predefinidas en el JSON. Solo usa la biblioteca estándar.
"""
import argparse
import csv
import io
import json
import urllib.request
from datetime import date

CIUDADES = [
    ("salamanca", "Salamanca", "37274", 31178),
    ("avila", "Ávila", "05019", 30869),
    ("zamora", "Zamora", "49275", 31268),
    ("leon", "León", "24089", 31070),
    ("burgos", "Burgos", "09059", 30926),
    ("caceres", "Cáceres", "10037", 30935),
    ("segovia", "Segovia", "40194", 31196),
]
UA_CSV = "https://www.ine.es/jaxiT3/files/t/es/csv_bdsc/{}.csv"
UA_TABLA = "https://www.ine.es/jaxiT3/Tabla.htm?t={}"
INE_JSON = "https://servicios.ine.es/wstempus/js/ES/DATOS_TABLA/{}?nult=2"
ADRH_URL = "https://www.ine.es/dyngs/INEbase/operacion.htm?c=Estadistica_C&cid=1254736177088&menu=ultiDatos&idp=1254735976608"
CONPREL_URL = "https://www.hacienda.gob.es/es-ES/CDI/Paginas/SistemasFinanciacionDeuda/InformacionEELLs/DatosPresupuestarios.aspx"
UA = "opensalamanca-datos"

DIMENSIONES = [
    ("economia", "Economía y empleo", 20,
     "Los ingresos y el empleo condicionan casi todo lo demás: qué vivienda te puedes permitir, si puedes quedarte en la ciudad y cuánto margen tiene un hogar. Por eso comparte el peso más alto con la vivienda."),
    ("vivienda", "Acceso a la vivienda", 20,
     "Es la partida más grande del gasto de los hogares y la que más ha cambiado en los últimos años. Se mide como esfuerzo (precio frente a la renta de la propia ciudad), no como precio a secas: una vivienda cara en una ciudad rica pesa menos que una algo más barata en una ciudad con rentas bajas."),
    ("salud", "Salud y servicios públicos", 15,
     "La esperanza de vida resume la salud de una población mejor que cualquier recuento de centros. Pesa algo menos que economía y vivienda porque buena parte de la sanidad depende de la comunidad autónoma, no de la ciudad, y las siete ciudades tienen hospital de referencia."),
    ("medio_ambiente", "Medio ambiente", 10,
     "La calidad del aire es la variable ambiental con efecto más directo y mejor medido sobre la salud. Las siete ciudades están muy por debajo de los límites legales, así que las diferencias entre ellas son pequeñas en términos absolutos."),
    ("educacion", "Educación", 10,
     "El nivel de estudios de la población adulta mide el capital humano de la ciudad, que se relaciona con empleo, renta y salud. No se incluyen resultados escolares porque no se publican por municipio."),
    ("movilidad", "Movilidad", 10,
     "Cuánta gente puede ir a trabajar a pie o en transporte público, y cuánto tarda, dice mucho de cómo está hecha una ciudad. Los datos son de 2021, el último censo que lo pregunta."),
    ("seguridad", "Seguridad", 10,
     "Las siete son ciudades seguras en comparación con la media española; las diferencias existen pero no son grandes. Se separa el total de infracciones de los delitos violentos, que son los que más afectan a la percepción de seguridad."),
    ("cultura", "Cultura y ocio", 5,
     "Es la dimensión peor medida: no hay una estadística municipal comparable de oferta cultural, así que se usa el gasto del ayuntamiento en cultura y deporte por habitante. Por eso pesa menos."),
]

PRESETS = [
    ("open", "Propuesta Open Salamanca", {"economia": 20, "vivienda": 20, "salud": 15, "medio_ambiente": 10, "educacion": 10, "movilidad": 10, "seguridad": 10, "cultura": 5}),
    ("iguales", "Todas pesan lo mismo", {d[0]: 12.5 for d in DIMENSIONES}),
    ("familia", "Familia con hijos", {"economia": 20, "vivienda": 25, "salud": 10, "medio_ambiente": 5, "educacion": 20, "movilidad": 5, "seguridad": 10, "cultura": 5}),
    ("mayores", "Personas mayores", {"economia": 5, "vivienda": 10, "salud": 30, "medio_ambiente": 15, "educacion": 5, "movilidad": 15, "seguridad": 15, "cultura": 5}),
    ("joven", "Joven que busca su primer empleo", {"economia": 30, "vivienda": 30, "salud": 5, "medio_ambiente": 5, "educacion": 5, "movilidad": 10, "seguridad": 5, "cultura": 10}),
]


def descargar(url):
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=600) as r:
        return r.read()


def num(s):
    s = (s or "").strip()
    if not s or s in ("..", "."):
        return None
    return float(s.replace(".", "").replace(",", "."))


def ua_tabla(tabla):
    """{indicador: {codigo_ine: (periodo, valor)}} con el último periodo con dato."""
    raw = descargar(UA_CSV.format(tabla))
    txt = raw.decode("utf-8-sig") if raw[:3] == b"\xef\xbb\xbf" else raw.decode("latin-1")
    filas = list(csv.reader(io.StringIO(txt), delimiter=";"))
    cab = filas[0]
    i_ind, i_per = cab.index("Indicadores"), cab.index("Periodo")
    i_sexo = cab.index("Sexo") if "Sexo" in cab else None
    nombres = {n: c for _, n, c, _ in CIUDADES}
    out = {}
    for r in filas[1:]:
        if i_sexo is not None and r[i_sexo] != "Total":
            continue
        mun = r[1].strip()
        cod = mun[:5] if mun[:5].isdigit() else nombres.get(mun)
        if cod not in nombres.values():
            continue
        v = num(r[-1])
        if v is None:
            continue
        per = r[i_per]
        prev = out.setdefault(r[i_ind], {}).get(cod)
        if prev is None or per > prev[0]:
            out[r[i_ind]][cod] = (per, v)
    return out


def ua_ind(tabla, empieza):
    for k, v in tabla.items():
        if k.startswith(empieza):
            return v
    raise SystemExit(f"No encuentro el indicador «{empieza}»")


def adrh():
    """Renta 2024 (o último año) de cada capital, de las tablas provinciales del ADRH."""
    out = {}
    for cid, nombre, _, t in CIUDADES:
        o = out[cid] = {}
        for tabla, filtro in ((t, nombre + ". Dato base. "), (t + 5, nombre + ". Total. ")):
            for s in json.loads(descargar(INE_JSON.format(tabla))):
                n = s["Nombre"]
                if not n.startswith(filtro) or not s["Data"]:
                    continue
                d = max(s["Data"], key=lambda x: x["Anyo"])
                clave = n[len(filtro):].replace("Dato base. ", "").strip(" .")
                o[clave] = (d["Anyo"], d["Valor"])
    return out


def indicador(id_, dim, nombre, unidad, sentido, valores, anio, fuente, url, nota="", decimales=1):
    return {"id": id_, "dimension": dim, "nombre": nombre, "unidad": unidad,
            "sentido": sentido, "anio": anio, "fuente": fuente, "fuente_url": url,
            "nota": nota, "decimales": decimales,
            "valores": {k: (None if v is None else round(v, 4)) for k, v in valores.items()}}


def puntuar(indicadores, pesos):
    """Min-max entre las siete ciudades: 100 = mejor valor, 0 = peor.
    La dimensión es la media de sus indicadores con dato; el índice, la media
    ponderada de las dimensiones."""
    ids = [c[0] for c in CIUDADES]
    nota_ind = {}
    for ind in indicadores:
        vals = [v for v in ind["valores"].values() if v is not None]
        lo, hi = min(vals), max(vals)
        for c in ids:
            v = ind["valores"][c]
            if v is None or hi == lo:
                s = None if v is None else 50.0
            else:
                s = (v - lo) / (hi - lo) * 100
                if ind["sentido"] < 0:
                    s = 100 - s
            nota_ind[(ind["id"], c)] = s
    res = {}
    for c in ids:
        dims = {}
        for d, *_ in DIMENSIONES:
            ss = [nota_ind[(i["id"], c)] for i in indicadores if i["dimension"] == d and nota_ind[(i["id"], c)] is not None]
            dims[d] = sum(ss) / len(ss)
        tot = sum(pesos[d] for d in dims)
        res[c] = {"indice": sum(dims[d] * pesos[d] for d in dims) / tot, "dimensiones": dims}
    return res


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--entradas", default="scripts/indice/entradas-2026.json")
    ap.add_argument("--salida", default="indice-open-salamanca.json")
    ap.add_argument("--edicion", default="2026")
    a = ap.parse_args()
    E = json.load(open(a.entradas, encoding="utf8"))
    cod = {c[0]: c[2] for c in CIUDADES}

    def por_cod(d):
        return {c: d.get(cod[c], (None, None))[1] for c in cod}

    def anio_de(d):
        anios = sorted({p for p, _ in d.values()})
        return anios[-1] if len(anios) == 1 else f"{anios[0]}-{anios[-1]}"

    # INE, Indicadores Urbanos (grandes municipios)
    t29, t31, t32, t34 = (ua_tabla(t) for t in (69329, 69331, 69332, 69334))
    pob = ua_ind(t29, "Población residente")
    esp = ua_ind(t29, "Esperanza de vida")
    paro = ua_ind(t31, "Tasa de desempleo")
    sup = ua_ind(t32, "Proporción de población entre 25-64 años con máximo nivel de educación ISCED 5")
    bas = ua_ind(t32, "Proporción de población entre 25-64 años con máximo nivel educación ISCED 0")
    pie = ua_ind(t34, "Porcentaje de desplazamientos al trabajo a pie")
    pub = ua_ind(t34, "Porcentaje de desplazamientos al trabajo en transporte público")
    dur = ua_ind(t34, "Duración media del desplazamiento")
    poblacion = por_cod(pob)

    R = adrh()
    renta_uc = {c: R[c]["Media de la renta por unidad de consumo"][1] for c in cod}
    renta_hogar = {c: R[c]["Renta neta media por hogar"][1] for c in cod}
    pobreza = {c: R[c]["Población con ingresos por unidad de consumo por debajo 60% de la mediana"][1] for c in cod}
    anio_adrh = R["salamanca"]["Renta neta media por hogar"][0]

    # CONPREL (gasto liquidado, último año) por habitante
    P = json.load(open("presupuestos-ciudades.json", encoding="utf8"))
    an_c = P["anios"][-1]

    def gasto(pols):
        out = {}
        for c in cod:
            x = P["ciudades"][cod[c]]
            out[c] = sum(x["p"].get(p, [0] * len(P["anios"]))[-1] or 0 for p in pols) / x["pob"][-1]
        return out

    ali = E["alquiler_aeat"]
    tas = E["valor_tasado_mivau"]
    cri = E["criminalidad_interior"]
    air = E["aire_miteco"]
    seg = E["movilidad_segovia_ecepov"]
    m2 = 90
    violentos = {c: sum(cri[k][c] for k in ("robos_violencia_intimidacion", "lesiones_rina", "homicidios_consumados_tentativa", "libertad_sexual")) for c in cod}
    sost = {c: (pie[cod[c]][1] + pub[cod[c]][1]) if cod[c] in pie and cod[c] in pub else None for c in cod}
    sost["segovia"] = sost["segovia"] if sost["segovia"] is not None else seg["pie_pct"] + seg["publico_pct"]
    ua_fuente = "INE, Indicadores Urbanos (grandes municipios)"
    adrh_fuente = f"INE, Atlas de distribución de renta de los hogares {anio_adrh}"

    I = [
        indicador("paro", "economia", "Tasa de paro", "% de la población activa", -1, por_cod(paro), anio_de(paro),
                  ua_fuente + ", tabla 69331", UA_TABLA.format(69331),
                  "Estimación del INE para cada municipio a partir de la EPA y de registros administrativos. No es el paro registrado en el SEPE."),
        indicador("renta", "economia", "Renta neta media por unidad de consumo", "euros al año", 1, renta_uc, anio_adrh,
                  adrh_fuente, ADRH_URL,
                  "Renta del hogar dividida por la escala de la OCDE modificada (1 por el primer adulto, 0,5 por cada otra persona de 14 o más años y 0,3 por cada menor), para comparar hogares de distinto tamaño.", 0),
        indicador("pobreza", "economia", "Población con ingresos bajos", "% con ingresos por unidad de consumo por debajo del 60 % de la mediana", -1, pobreza, anio_adrh,
                  adrh_fuente, ADRH_URL,
                  "El umbral es el 60 % de la mediana nacional, el mismo para las siete ciudades. Es la medida habitual de riesgo de pobreza relativa."),
        indicador("esfuerzo_alquiler", "vivienda", "Esfuerzo del alquiler", "% de la renta media del hogar", -1,
                  {c: ali["valores"][c] * 12 / renta_hogar[c] * 100 for c in cod}, ali["anio"],
                  f"Agencia Tributaria (alquiler medio declarado en el IRPF {ali['anio']}) e INE (ADRH {anio_adrh}, renta neta media por hogar)", ali["fuente_url"],
                  "Alquiler medio anual de los contratos de vivienda habitual en vigor, dividido por la renta neta media de los hogares de la ciudad. Incluye contratos antiguos: el alquiler de un contrato nuevo es más alto."),
        indicador("esfuerzo_compra", "vivienda", "Años de renta para comprar una vivienda de 90 m²", "años de renta neta media del hogar", -1,
                  {c: sum(tas["trimestres_2025"][c]) / 4 * m2 / renta_hogar[c] for c in cod}, tas["anio"],
                  f"Ministerio de Vivienda (valor tasado de la vivienda libre, media de 2025) e INE (ADRH {anio_adrh})", tas["fuente_url"],
                  "Valor tasado medio por m² (media de los cuatro trimestres de 2025, cálculo propio) × 90 m², dividido por la renta neta media del hogar. En Segovia hay pocas tasaciones por trimestre (130-178) y el valor oscila más.", 1),
        indicador("esperanza_vida", "salud", "Esperanza de vida al nacer", "años", 1, por_cod(esp), anio_de(esp),
                  ua_fuente + ", tabla 69329", UA_TABLA.format(69329),
                  "Último año publicado por el INE para cada ciudad: 2023 salvo Ávila (2021). Segovia no tiene dato y su puntuación de salud sale solo del otro indicador.", 2),
        indicador("gasto_social", "salud", "Gasto municipal en servicios sociales por habitante", "euros por habitante", 1, gasto(["23"]), an_c,
                  f"Ministerio de Hacienda, CONPREL: liquidación del presupuesto municipal consolidado {an_c}, política de gasto 23", CONPREL_URL,
                  "Obligaciones reconocidas netas del ayuntamiento en servicios sociales y promoción social. Mide el esfuerzo municipal, no la calidad del servicio, y no incluye lo que pagan la comunidad autónoma o la Diputación.", 0),
        indicador("no2", "medio_ambiente", "Dióxido de nitrógeno (NO₂)", "µg/m³, media anual", -1, air["no2"], air["anio"],
                  air["fuente"], air["fuente_url"], "Estaciones: " + "; ".join(f"{n}: {air['estaciones'][c]}" for c, n, *_ in CIUDADES) + ". " + air["nota"]),
        indicador("pm10", "medio_ambiente", "Partículas PM10", "µg/m³, media anual", -1, air["pm10"], air["anio"],
                  air["fuente"], air["fuente_url"], "Mismas estaciones que el NO₂. El PM2,5 no se usa porque Ávila, Zamora, Cáceres y Segovia no lo midieron en 2024."),
        indicador("estudios_superiores", "educacion", "Adultos con estudios superiores", "% de la población de 25 a 64 años", 1, por_cod(sup), anio_de(sup),
                  ua_fuente + ", tabla 69332", UA_TABLA.format(69332), "Formación profesional de grado superior, grado universitario, máster o doctorado (CINE 5-8)."),
        indicador("estudios_basicos", "educacion", "Adultos con estudios básicos como máximo", "% de la población de 25 a 64 años", -1, por_cod(bas), anio_de(bas),
                  ua_fuente + ", tabla 69332", UA_TABLA.format(69332), "Como mucho la ESO o equivalente (CINE 0-2)."),
        indicador("movilidad_sostenible", "movilidad", "Van a trabajar a pie o en transporte público", "% de los desplazamientos al trabajo", 1, sost, 2021,
                  ua_fuente + ", tabla 69334; Segovia: " + seg["fuente"], UA_TABLA.format(69334), seg["nota"]),
        indicador("duracion_desplazamiento", "movilidad", "Duración media del desplazamiento al trabajo", "minutos", -1, por_cod(dur), anio_de(dur),
                  ua_fuente + ", tabla 69334", UA_TABLA.format(69334),
                  "Segovia no tiene dato (la ECEPOV solo publica tramos de tiempo) y su puntuación de movilidad sale solo del otro indicador."),
        indicador("criminalidad", "seguridad", "Infracciones penales", "por cada 1.000 habitantes", -1,
                  {c: cri["total_infracciones"][c] / poblacion[c] * 1000 for c in cod}, cri["anio"],
                  cri["fuente"], cri["fuente_url"],
                  "Total de infracciones penales conocidas (incluida la cibercriminalidad) dividido por la población a 1 de enero de 2025. Una ciudad con mucho turismo o muchos estudiantes suma hechos de personas que no están empadronadas.", 1),
        indicador("violencia", "seguridad", "Delitos violentos", "por cada 1.000 habitantes", -1,
                  {c: violentos[c] / poblacion[c] * 1000 for c in cod}, cri["anio"],
                  cri["fuente"], cri["fuente_url"],
                  "Suma de robos con violencia o intimidación, lesiones y riña tumultuaria, homicidios y asesinatos (consumados y en tentativa) y delitos contra la libertad sexual. Son cifras pequeñas: unas decenas de casos más o menos mueven mucho la tasa.", 2),
        indicador("gasto_cultura", "cultura", "Gasto municipal en cultura y deporte por habitante", "euros por habitante", 1, gasto(["33", "34"]), an_c,
                  f"Ministerio de Hacienda, CONPREL: liquidación del presupuesto municipal consolidado {an_c}, políticas de gasto 33 y 34", CONPREL_URL,
                  "Mide lo que gasta el ayuntamiento, no la oferta cultural total de la ciudad (universidad, Junta, iniciativa privada).", 0),
    ]

    contexto = {
        "poblacion": {"anio": anio_de(pob), "valores": poblacion, "fuente": ua_fuente + ", tabla 69329"},
        "alquiler_mensual": {"anio": ali["anio"], "valores": ali["valores"], "fuente": ali["fuente"]},
        "renta_hogar": {"anio": anio_adrh, "valores": renta_hogar, "fuente": adrh_fuente},
        "valor_tasado_ultimo": tas["ultimo_trimestre"],
        "infracciones_2024": cri["total_infracciones_2024"],
    }
    resultados = {p: {"nombre": n, "pesos": w, "puntuaciones": puntuar(I, w)} for p, n, w in PRESETS}
    for p in resultados.values():
        orden = sorted(p["puntuaciones"], key=lambda c: -p["puntuaciones"][c]["indice"])
        for i, c in enumerate(orden):
            p["puntuaciones"][c]["puesto"] = i + 1
            p["puntuaciones"][c]["indice"] = round(p["puntuaciones"][c]["indice"], 1)
            p["puntuaciones"][c]["dimensiones"] = {k: round(v, 1) for k, v in p["puntuaciones"][c]["dimensiones"].items()}

    salida = {
        "metadata": {
            "titulo": f"Índice Open Salamanca de calidad de vida, edición {a.edicion}",
            "descripcion": "Compara Salamanca con seis capitales de tamaño y perfil parecidos (Ávila, Zamora, León, Burgos, Cáceres y Segovia) en 16 indicadores oficiales agrupados en 8 dimensiones.",
            "metodo": "Cada indicador se pasa a una escala de 0 a 100 entre las siete ciudades (100 = mejor valor de las siete, 0 = peor). La puntuación de una dimensión es la media de sus indicadores con dato; el índice es la media ponderada de las dimensiones. Es una comparación relativa entre estas siete ciudades: un 0 no significa que la ciudad esté mal en términos absolutos.",
            "edicion": a.edicion,
            "generado": date.today().isoformat(),
            "licencia": "CC BY 4.0, citando Open Salamanca",
        },
        "ciudades": [{"id": c, "nombre": n, "ine": k} for c, n, k, _ in CIUDADES],
        "dimensiones": [{"id": d, "nombre": n, "peso": p, "justificacion": j} for d, n, p, j in DIMENSIONES],
        "presets": [{"id": p, "nombre": n, "pesos": w} for p, n, w in PRESETS],
        "indicadores": I,
        "contexto": contexto,
        "resultados": resultados,
    }
    with open(a.salida, "w", encoding="utf8") as f:
        json.dump(salida, f, ensure_ascii=False, indent=1)
    r = resultados["open"]["puntuaciones"]
    for c in sorted(r, key=lambda c: r[c]["puesto"]):
        print(r[c]["puesto"], c, r[c]["indice"], r[c]["dimensiones"])
    for p in resultados.values():
        print(p["nombre"], "-> Salamanca puesto", p["puntuaciones"]["salamanca"]["puesto"])


if __name__ == "__main__":
    main()
