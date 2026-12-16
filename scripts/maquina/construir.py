"""Máquina del tiempo de Salamanca: datos por año y páginas /maquina-del-tiempo/<año>.

Fase 1: edificios del Catastro que siguen en pie, por año de construcción, y la foto
aérea del IGN más cercana a cada año. Las fases siguientes (población, gobierno,
precios...) añadirán bloques a cada año en este mismo script.

Fuentes
- Catastro, conjunto INSPIRE de edificios del municipio 37900 (Salamanca):
  https://www.catastro.hacienda.gob.es/INSPIRE/Buildings/37/37900-SALAMANCA/A.ES.SDGC.BU.37900.zip
  (se lee building.gml directamente del ZIP, sin descomprimir)
- Vuelos del PNOA histórico del IGN que cubren la capital (los mismos de /salamanca-desde-el-aire).

Fase 2: población de la capital (censos del INE hasta 1991, padrón desde 1996) y
estructura por edades (padrón 1998-2019, censo anual 2021-2026). Ver poblacion.py.

Fase 3: alcaldes (desde 1947) y composición del Pleno (desde 1979), de fuentes/gobierno.json
(Wikipedia y Ministerio del Interior; concejales comprobados con la ley D'Hondt).

Fase 4: dinero. IPC del INE desde 1961 (calculadora a euros de hoy), valor tasado de la vivienda
del Ministerio de Vivienda desde 2005 y renta media del INE (ADRH) desde 2015. Ver dinero.py.

Fase 5: hitos de cada año (fuentes/hitos.json, generado por hitos.py desde Wikidata y comprobado
con Wikipedia) y fotos fechadas de Wikimedia Commons (fuentes/fotos.json).

Fase 6: imagen para redes de cada año (imagenes_og.py, se ejecuta después de este script),
botones de compartir y «nací en este año».

Fase 7: empresas con sede en la ciudad (INE, DIRCE, desde 2012), la temporada de la UD Salamanca
(fuentes/uds.json, de cronica.py) y acontecimientos de Wikidata dentro de los hitos.

Uso
  python construir.py <zip_catastro> [<raíz_web>] [<caché_ine>]

Salida (en la raíz web)
  maquina-del-tiempo.json              datos de todos los años (descarga pública)
  maquina-del-tiempo/<año>.html        una página por año, de AÑO_INICIO a AÑO_FIN
"""
import html
import json
import re
import sys
import tempfile
import zipfile
from collections import Counter, defaultdict
from pathlib import Path

from shapely.geometry import Point, Polygon
from shapely.prepared import prep

RAIZ_SCRIPTS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ_SCRIPTS / "edificios"))
from procesar_edificios import leer_edificios, utm30_a_latlng  # noqa: E402
sys.path.insert(0, str(Path(__file__).resolve().parent))
import poblacion as pob
import dinero as din  # noqa: E402

AÑO_INICIO, AÑO_FIN = 1950, 2026
FECHA = "16-12-2026"
VERSION_CATASTRO = "agosto de 2026"
VENTANA_DECADA = 10  # "en los diez años anteriores"

# Vuelos que cubren la capital: (capa WMS, nombre, año inicial, año final, servicio)
HIST = "https://www.ign.es/wms/pnoa-historico"
VUELOS = [
    ("AMS_1956-1957", "vuelo americano de 1956-1957", 1956, 1957, HIST),
    ("Interministerial_1973-1986", "vuelo interministerial de 1973-1986", 1973, 1986, HIST),
    ("OLISTAT", "vuelo OLISTAT de 1998", 1998, 1998, HIST),
    ("SIGPAC", "vuelo SIGPAC de 2001", 2001, 2001, HIST),
    ("PNOA2005", "PNOA de 2005", 2005, 2005, HIST),
    ("PNOA2007", "PNOA de 2007", 2007, 2007, HIST),
    ("PNOA2011", "PNOA de 2011", 2011, 2011, HIST),
    ("PNOA2014", "PNOA de 2014", 2014, 2014, HIST),
    ("PNOA2017", "PNOA de 2017", 2017, 2017, HIST),
    ("PNOA2020", "PNOA de 2020", 2020, 2020, HIST),
    ("PNOA2023", "PNOA de 2023", 2023, 2023, HIST),
]


def vuelo_cercano(año):
    """Vuelo cuyo intervalo de fechas queda más cerca del año (a igualdad, el anterior)."""
    def dist(v):
        return 0 if v[2] <= año <= v[3] else min(abs(año - v[2]), abs(año - v[3]))
    v = min(VUELOS, key=lambda v: (dist(v), v[2]))
    return {"capa": v[0], "nombre": v[1], "desde": v[2], "hasta": v[3], "servicio": v[4], "distancia_anios": dist(v)}


def num(n):
    return f"{n:,}".replace(",", ".")


def pct(a, b):
    return f"{100 * a / b:.1f}".replace(".", ",") if b else "0"


def lista_es(items):
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " y " + items[-1]


def serie_poblacion(P):
    """Puntos con recuento oficial: censos (población de derecho) hasta 1991 y padrón desde 1996."""
    serie = [{"anio": a, "valor": c["derecho"], "tipo": "censo"}
             for a, c in sorted(P["censos"].items()) if 1900 <= a <= 1991 and c["derecho"]]
    serie += [{"anio": a, "valor": v["total"], "tipo": "padron"} for a, v in sorted(P["padron"].items())]
    return serie


def bloque_poblacion(a, P, serie):
    pad, censo = P["padron"].get(a), P["censos"].get(a)
    b = {"padron": pad, "censo": censo}
    if pad:
        prev = max((y for y in P["padron"] if y < a), default=None)
        b["padron_anterior"] = {"anio": prev, "total": P["padron"][prev]["total"]} if prev else None
    if not pad and not (censo and censo["derecho"]):
        antes = [x for x in serie if x["anio"] < a]
        despues = [x for x in serie if x["anio"] > a]
        b["recuento_anterior"] = antes[-1] if antes else None
        b["recuento_siguiente"] = despues[0] if despues else None
    e = P["edades"].get(a)
    b["edades"] = None if not e else {
        "fuente": e["fuente"], "grupos": pob.GRUPOS, "hombres": e["hombres"], "mujeres": e["mujeres"],
        "resumen": pob.resumen_edades(e),
    }
    b["sin_tejares"] = a < 1970
    return b


MESES = ["enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto", "septiembre",
         "octubre", "noviembre", "diciembre"]
COLORES = {"PP": "#1D84CE", "AP": "#C99700", "Coalición Popular (AP)": "#C99700", "PSOE": "#E30613", "Vox": "#63BE21",
           "Cs": "#EB6109", "UCD": "#2F8F4E", "PCE": "#9E1B1B", "CDS": "#3C9C5C", "IU": "#A50021",
           "Ganemos Salamanca": "#6E2C91", "Podemos-IU-Equo": "#6B2E68", "Podemos-IU-Alianza Verde": "#6B2E68"}


def fecha_es(iso):
    if not iso or len(iso) == 4:
        return iso or ""
    a, m, d = iso.split("-")
    return f"{int(d)} de {MESES[int(m) - 1]} de {a}"


def anio_de(iso, defecto):
    return int(iso[:4]) if iso else defecto


def bloque_gobierno(a, G):
    alc = [x for x in G["alcaldes"] if anio_de(x["desde"], 0) <= a <= anio_de(x["hasta"], 9999)]
    previas = [e for e in G["elecciones"] if e["anio"] <= a]
    return {
        "alcaldes": alc,
        "pleno": previas[-1] if previas else None,
        "eleccion_este_anio": bool(previas) and previas[-1]["anio"] == a,
        "laguna_alcaldia": a in (1968, 1969),
    }


M2_PISO = 90
PESETAS_POR_EURO = 166.386


def bloque_dinero(a, D):
    I = D["ipc"]
    ref = I["ultimo"][2]
    factor = None
    if a == AÑO_FIN:
        factor = 1.0
    elif a in I["anual"]:
        factor = ref / I["anual"][a]
    out = {
        "moneda": "pesetas" if a < 2002 else "euros",
        "ipc_factor": round(factor, 4) if factor else None,
        "ipc_reconstruido": a < I["reconstruido_antes_de"],
        "vivienda": None,
        "renta": None,
    }
    v = D["vivienda"].get(a)
    if v and v["media"]:
        out["vivienda"] = {
            "euros_m2": v["media"], "trimestres_con_dato": v["trimestres_con_dato"], "tasaciones": v["tasaciones_total"],
            "piso_90m2": round(v["media"] * M2_PISO, -2),
            "piso_90m2_euros_hoy": round(v["media"] * M2_PISO * factor, -2) if factor else None,
        }
    r = D["renta"].get(a)
    if r:
        out["renta"] = dict(r)
        if out["vivienda"] and r.get("hogar"):
            out["renta"]["anios_renta_piso"] = round(out["vivienda"]["piso_90m2"] / r["hogar"], 1)
    return out


def serie_vivienda(D):
    I = D["ipc"]
    ref = I["ultimo"][2]
    s = []
    for a in sorted(D["vivienda"]):
        m = D["vivienda"][a]["media"]
        if not m:
            continue
        f = 1.0 if a == AÑO_FIN else (ref / I["anual"][a] if a in I["anual"] else None)
        s.append([a, m, round(m * f, 1) if f else None])
    return s


def bloque_empresas(a, D):
    E = D["empresas"]["municipio"]
    if a not in E:
        return None
    b = dict(E[a])
    if a - 1 in E:
        b["total_anterior"] = E[a - 1]["total"]
    return b


def construir_datos(edificios, P, G, D, H, F, U):
    serie = serie_poblacion(P)
    con_anio = [e for e in edificios if e["anio"]]
    total_con_anio = len(con_anio)
    viv_total = sum(e["viviendas"] for e in con_anio)
    por_anio = Counter(e["anio"] for e in con_anio)
    viv_anio = Counter()
    for e in con_anio:
        viv_anio[e["anio"]] += e["viviendas"]

    anios = []
    for a in range(AÑO_INICIO, AÑO_FIN + 1):
        en_pie = [e for e in con_anio if e["anio"] <= a]
        ventana = [e for e in con_anio if a - VENTANA_DECADA < e["anio"] <= a]
        por_barrio = defaultdict(lambda: [0, 0])
        for e in ventana:
            if e["barrio"]:
                por_barrio[e["barrio"]][0] += 1
                por_barrio[e["barrio"]][1] += e["viviendas"]
        top = sorted(por_barrio.items(), key=lambda kv: (-kv[1][1], -kv[1][0], kv[0]))[:3]
        anios.append({
            "anio": a,
            "edificios": {
                "en_pie": len(en_pie),
                "pct_en_pie": round(100 * len(en_pie) / total_con_anio, 1),
                "viviendas": sum(e["viviendas"] for e in en_pie),
                "pct_viviendas": round(100 * sum(e["viviendas"] for e in en_pie) / viv_total, 1),
                "fechados_ese_anio": por_anio[a],
                "viviendas_ese_anio": viv_anio[a],
                "ventana_desde": a - VENTANA_DECADA + 1,
                "edificios_ventana": len(ventana),
                "viviendas_ventana": sum(e["viviendas"] for e in ventana),
                "barrios_ventana": [{"barrio": b, "edificios": v[0], "viviendas": v[1]} for b, v in top if v[1] > 0],
            },
            "vuelo": vuelo_cercano(a),
            "poblacion": bloque_poblacion(a, P, serie),
            "gobierno": bloque_gobierno(a, G),
            "dinero": bloque_dinero(a, D),
            "empresas": bloque_empresas(a, D),
            "uds": next((t for t in U["temporadas"] if t["inicio"] == a), None),
            "hitos": [h for h in H["hitos"] if h["anio"] == a],
            "fotos": [f for f in F["fotos"] if f["desde"] <= a <= f["hasta"]],
        })
    return {
        "titulo": "Máquina del tiempo de Salamanca",
        "fecha_proceso": FECHA,
        "fuente": {
            "edificios": f"Catastro (Dirección General del Catastro), conjunto INSPIRE de edificios del municipio 37900, versión de {VERSION_CATASTRO}",
            "fotos_aereas": "Instituto Geográfico Nacional, PNOA histórico y PNOA máxima actualidad (CC BY 4.0 scne.es)",
            "barrios": "Límites aproximados de barrios (OpenStreetMap), los mismos del mapa de capas",
            "censos": "INE, Alteraciones de los municipios en los Censos de Población desde 1842 (municipio 37274)",
            "padron": "INE, cifras oficiales de población de los municipios, tabla 2891 (1996-2026; en 1997 no hubo revisión del padrón)",
            "alcaldes": G["fuentes"]["alcaldes"],
            "resultados_municipales": G["fuentes"]["resultados"],
            "ipc": "INE, Índice de Precios de Consumo, índice general nacional: tabla 24077 (índice desde 2002) y tabla 76134 (tasas de variación desde 1961)",
            "vivienda": "Ministerio de Vivienda y Agenda Urbana, valor tasado medio de la vivienda libre en municipios de más de 25.000 habitantes (desde 2005)",
            "renta": "INE, Atlas de distribución de renta de los hogares (ADRH), renta neta media por persona y por hogar (desde 2015)",
            "hitos": H["fuente"],
            "empresas": "INE, Directorio Central de Empresas (DIRCE), empresas por municipio y actividad principal, tabla 4721 (a 1 de enero, desde 2012)",
            "uds": U["fuente"],
            "fotos": F["fuente"],
            "edades": "INE, Estadística del Padrón Continuo, población por sexo, municipios y edad en grupos quinquenales (1998-2019), y Censo anual de población, tabla 68543 (2021-2026)",
        },
        "metodo": {
            "en_pie": "Edificios que figuran hoy en el Catastro con año de construcción igual o anterior al año elegido. Los edificios derribados no están en el Catastro, así que no cuentan.",
            "anio": "Año de construcción del Catastro. En edificios rehabilitados por completo puede ser el de la rehabilitación. Antes de 1960 muchos años están redondeados a la década.",
            "ventana": f"Edificios fechados en los {VENTANA_DECADA} años que terminan en el año elegido, por barrio (ordenados por viviendas).",
            "vuelo": "Vuelo del IGN que cubre la capital con la fecha más cercana al año elegido.",
            "poblacion": "Hasta 1991, censos decenales (población de hecho: presentes el día del censo; de derecho: residentes). Desde 1996, padrón a 1 de enero. Los años sin recuento no se estiman.",
            "ipc": "Equivalencia en euros de hoy = cantidad × IPC del último mes publicado / IPC medio del año (las pesetas se pasan a euros a 166,386). Antes de 2002 el índice se reconstruye hacia atrás con la variación anual de cada mes publicada por el INE; el resultado puede desviarse un 1 % en los años sesenta. Es el IPC nacional: el INE no publica una serie provincial tan larga.",
            "vivienda": f"Media simple de los trimestres publicados del año, columna Total (vivienda libre). Piso de referencia de {M2_PISO} m². Es valor de tasación, no precio de compraventa.",
            "edades": "Grupos de cinco años; 85+ agrupa a partir de 85. En 2020 no hay fichero de edades por municipio publicado en la misma serie. Desde 2021 el censo anual da cifras algo distintas del padrón (unos cientos de personas).",
        },
        "totales": {
            "edificios_con_anio": total_con_anio,
            "edificios_sin_anio": len(edificios) - total_con_anio,
            "viviendas_con_anio": viv_total,
        },
        "serie_poblacion": serie,
        "serie_vivienda": serie_vivienda(D),
        "serie_empresas": {str(k): v for k, v in sorted(D["empresas"]["municipio"].items())},
        "empresas_nacional": {str(k): v for k, v in sorted(D["empresas"]["nacional"].items())},
        "uds_url": U["url"],
        "ipc_referencia": {"anio": D["ipc"]["ultimo"][0], "mes": D["ipc"]["ultimo"][1], "indice": D["ipc"]["ultimo"][2]},
        "censos": {str(k): v for k, v in sorted(P["censos"].items())},
        "nota_censos": P["nota_censos"],
        "anios": anios,
    }


def texto_anio(d, totales):
    a, e, v = d["anio"], d["edificios"], d["vuelo"]
    total = totales["edificios_con_anio"]
    p = []
    p.append(
        f"De los {num(total)} edificios con año de construcción que siguen hoy en pie en Salamanca, "
        f"<b>{num(e['en_pie'])} ya estaban construidos en {a}</b> ({pct(e['en_pie'], total)} %). "
        f"Reúnen {num(e['viviendas'])} viviendas, el {pct(e['viviendas'], totales['viviendas_con_anio'])} % de las que hay en esos edificios hoy."
    )
    if e["fechados_ese_anio"]:
        n = e["fechados_ese_anio"]
        frase = (f"De los edificios que siguen en pie, {num(n)} {'tiene' if n == 1 else 'tienen'} {a} "
                 f"como año de construcción en el Catastro")
        if e["viviendas_ese_anio"]:
            frase += f", con {num(e['viviendas_ese_anio'])} {'vivienda' if e['viviendas_ese_anio'] == 1 else 'viviendas'}"
        p.append(frase + ".")
    else:
        p.append(f"El Catastro no fecha en {a} ninguno de los edificios que siguen en pie.")
    if e["barrios_ventana"]:
        nombres = [f"{b['barrio']} ({num(b['viviendas'])} viviendas)" for b in e["barrios_ventana"]]
        p.append(
            f"Entre {e['ventana_desde']} y {a} se levantaron {num(e['edificios_ventana'])} de los edificios actuales, "
            f"con {num(e['viviendas_ventana'])} viviendas. Donde más se construyó fue en {lista_es(nombres)}."
        )
    if v["distancia_anios"] == 0:
        fv = f"La foto aérea de esta página es la del <b>{v['nombre']}</b> del IGN, que incluye ese año."
    else:
        fv = (f"No hay vuelo de {a}: la foto aérea de esta página es la del <b>{v['nombre']}</b> del IGN, "
              f"la más cercana ({v['distancia_anios']} {'año' if v['distancia_anios'] == 1 else 'años'} de diferencia).")
    p.append(fv)
    return p


def coma(x):
    return f"{x:.1f}".replace(".", ",")


def recuento_txt(x):
    if x["tipo"] == "censo":
        return f"el censo de {x['anio']} contó {num(x['valor'])} residentes"
    return f"el padrón de {x['anio']} registraba {num(x['valor'])} empadronados"


def texto_poblacion(d, hoy):
    a, b = d["anio"], d["poblacion"]
    p = []
    pad, censo = b["padron"], b["censo"]
    if pad:
        frase = (f"<b>Salamanca tenía {num(pad['total'])} habitantes empadronados</b> el 1 de enero de {a}: "
                 f"{num(pad['mujeres'])} mujeres y {num(pad['hombres'])} hombres.")
        ant = b.get("padron_anterior")
        if ant:
            dif = pad["total"] - ant["total"]
            cuando = "el año anterior" if ant["anio"] == a - 1 else f"en {ant['anio']}"
            if dif:
                frase += f" Son {num(abs(dif))} {'más' if dif > 0 else 'menos'} que {cuando}."
            else:
                frase += f" Los mismos que {cuando}."
        p.append(frase)
        if censo and censo.get("hogares"):
            p.append(f"El censo de {a} contó {num(censo['hogares'])} hogares en la ciudad.")
    elif censo and censo["derecho"]:
        frase = f"<b>El censo de {a} contó {num(censo['derecho'])} residentes en Salamanca</b> (población de derecho)"
        if censo["hecho"]:
            frase += f" y {num(censo['hecho'])} personas presentes en la ciudad el día del censo (población de hecho)"
        if censo["hogares"]:
            frase += f", en {num(censo['hogares'])} hogares"
        p.append(frase + ".")
        if censo["hecho"] and censo["hecho"] - censo["derecho"] > 5000:
            p.append(f"La población de hecho supera a la de derecho en {num(censo['hecho'] - censo['derecho'])} personas: "
                     f"ese día había en la ciudad más gente de paso que vecinos fuera de ella.")
    else:
        ant, sig = b.get("recuento_anterior"), b.get("recuento_siguiente")
        frase = f"No hay un recuento oficial de población de {a}"
        if a == 1997:
            frase = "En 1997 no se hizo la revisión anual del padrón, así que no hay cifra oficial de ese año"
        partes = [x for x in (ant, sig) if x]
        if len(partes) == 2 and partes[0]["tipo"] == partes[1]["tipo"]:
            txt = f"{recuento_txt(partes[0])} y el de {partes[1]['anio']}, {num(partes[1]['valor'])}"
            frase += f". Como referencia, {txt}"
        elif partes:
            frase += f". Como referencia, {lista_es([recuento_txt(x) for x in partes])}"
        p.append(frase + ".")
    if a == 1970:
        p.append("Parte del aumento desde el censo de 1960 se debe a que Salamanca incorporó entre ambos censos el "
                 "municipio de Tejares.")
    if b["sin_tejares"]:
        p.append("Las cifras hasta el censo de 1960 no incluyen Tejares, que el municipio de Salamanca incorporó "
                 "antes del censo de 1970.")
    e = b["edades"]
    if e:
        r = e["resumen"]
        t, e2 = ("tiene", "son") if a == AÑO_FIN else ("tenía", "eran")
        frase = (f"El {coma(r['pct_65_y_mas'])} % de los vecinos {t} 65 años o más y el {coma(r['pct_menores_15'])} %, "
                 f"menos de 15: <b>{r['mayores_por_cada_100_menores']} mayores por cada 100 menores</b>. "
                 f"Los jóvenes de 20 a 29 años {e2} el {coma(r['pct_20_29'])} %.")
        if a != AÑO_FIN and hoy:
            frase += (f" En {AÑO_FIN}, los mayores de 65 son el {coma(hoy['pct_65_y_mas'])} % y hay "
                      f"{hoy['mayores_por_cada_100_menores']} por cada 100 menores.")
        p.append(frase)
    elif a >= 1998:
        p.append(f"No hay datos de edades por municipio publicados para {a} en la serie que usa esta página.")
    return p


def nombre_alcalde(x):
    n = x["nombre"]
    return f'<a href="{x["ficha"]}">{n}</a>' if x.get("ficha") else n


def texto_gobierno(d):
    a, g = d["anio"], d["gobierno"]
    p = []
    alc = g["alcaldes"]
    if len(alc) == 1:
        x = alc[0]
        partido = f" ({x['partido']})" if x["partido"] else ""
        frase = f"<b>El alcalde era {nombre_alcalde(x)}</b>{partido}, en el cargo desde el {fecha_es(x['desde'])}"
        frase += f" hasta el {fecha_es(x['hasta'])}." if x["hasta"] and len(x["hasta"]) > 4 else "."
        if a == AÑO_FIN and not x["hasta"]:
            frase = frase.replace("El alcalde era", "El alcalde es")
        p.append(frase)
    elif len(alc) > 1:
        tramos = []
        for i, x in enumerate(alc):
            partido = f" ({x['partido']})" if x["partido"] else ""
            if i == 0 and x["hasta"] and len(x["hasta"]) > 4:
                cuando = f"hasta el {fecha_es(x['hasta'])}"
            elif i == len(alc) - 1:
                cuando = f"desde el {fecha_es(x['desde'])}"
            else:
                cuando = f"del {fecha_es(x['desde'])} al {fecha_es(x['hasta'])}"
            tramos.append(f"{nombre_alcalde(x)}{partido} {cuando}")
        p.append(f"<b>En {a} hubo {len(alc)} alcaldes</b>: {lista_es(tramos)}.")
    if g["laguna_alcaldia"]:
        p.append("La lista de alcaldes que usa esta página no precisa quién ocupó el cargo entre 1968 y mayo de 1969.")
    if a < 1979:
        p.append("Hasta las elecciones municipales de 1979 los alcaldes eran nombrados por el Gobierno, no elegidos por los vecinos.")
    e = g["pleno"]
    if e:
        reparto = lista_es([f"{x['partido']} {x['concejales']}" for x in e["partidos"] if x["concejales"]])
        if g["eleccion_este_anio"]:
            ganador = e["partidos"][0]
            p.append(f"En las elecciones municipales del {fecha_es(e['fecha'])} se eligieron los 27 concejales del Pleno: "
                     f"<b>{reparto}</b>. {ganador['partido']} logró el {coma(ganador['pct'])} % de los votos.")
            p.append(e["investidura"])
        else:
            verbo = "es" if a == AÑO_FIN else "era"
            p.append(f"El Pleno {verbo} el elegido en las municipales de {e['anio']}: {reparto}.")
    return p


def barra_pleno(e):
    if not e:
        return ""
    trozos = []
    for x in e["partidos"]:
        if not x["concejales"]:
            continue
        color = COLORES.get(x["partido"], "#888")
        trozos.append(f'<span style="flex:{x["concejales"]};background:{color}" title="{x["partido"]}: {x["concejales"]} concejales">'
                      f'{x["partido"] if x["concejales"] >= 3 else ""} {x["concejales"]}</span>')
    return (f'\t\t\t\t<div class="mt-pleno" role="img" aria-label="Reparto de los 27 concejales elegidos en {e["anio"]}">'
            + "".join(trozos) + "</div>\n"
            f'\t\t\t\t<p class="bus-map-nota">Concejales elegidos en las municipales de {e["anio"]}. La mayoría absoluta son 14.</p>\n')


def tarjeta_gobierno(g):
    alc = g["alcaldes"]
    if not alc:
        return "Sin dato", "la lista no lo precisa"
    x = alc[-1]
    apellido = x["nombre"]
    nota = x["partido"] or "nombrado por el Gobierno"
    if len(alc) > 1:
        nota += f" · {len(alc)} alcaldes ese año"
    return apellido, nota


def euros(x, dec=0):
    if dec:
        return f"{x:,.{dec}f}".replace(",", "X").replace(".", ",").replace("X", ".")
    return num(round(x))


def ref_ipc(datos):
    r = datos["ipc_referencia"]
    return f"{MESES[r['mes'] - 1]} de {r['anio']}"


def texto_dinero(d, datos):
    a, m = d["anio"], d["dinero"]
    p = []
    f = m["ipc_factor"]
    cuando = ref_ipc(datos)
    if a == AÑO_FIN:
        pass
    elif not f:
        p.append(f"El INE no publica el índice de precios de consumo antes de 1961, así que para {a} no se puede calcular "
                 "cuánto valdría hoy lo que entonces costaba algo.")
    elif m["moneda"] == "pesetas":
        e = 1000 / PESETAS_POR_EURO * f
        p.append(f"<b>1.000 pesetas de {a} equivalen a unos {euros(e)} euros de hoy</b> (precios de {cuando}). "
                 f"Al cambio fijo, 1.000 pesetas son 6,01 euros: desde {a}, los precios se han multiplicado por {coma(round(f, 1))}.")
    else:
        p.append(f"<b>100 euros de {a} equivalen a unos {euros(100 * f)} euros de hoy</b> (precios de {cuando}): "
                 f"los precios han subido un {coma(round(100 * (f - 1), 1))} % desde entonces.")
    v = m["vivienda"]
    if v:
        n = v["trimestres_con_dato"]
        base = "la media de los cuatro trimestres" if n == 4 else f"la media de los {n} trimestres publicados"
        verbo = "es" if a == AÑO_FIN else "fue"
        frase = (f"El valor tasado medio de la vivienda libre en Salamanca {verbo} de <b>{euros(v['euros_m2'])} euros el metro cuadrado</b> "
                 f"({base}, {num(v['tasaciones'])} tasaciones). Un piso de {M2_PISO} m² se {'tasa' if a == AÑO_FIN else 'tasaba'} en unos {euros(v['piso_90m2'])} euros")
        if a != AÑO_FIN and v["piso_90m2_euros_hoy"]:
            frase += f", que con la subida de los precios equivalen a {euros(v['piso_90m2_euros_hoy'])} euros de hoy"
        p.append(frase + ".")
    elif a < 2005:
        p.append(f"El Ministerio de Vivienda publica el valor tasado de la vivienda por municipio desde 2005: para {a} no hay "
                 "un precio oficial de la vivienda en Salamanca.")
    r = m["renta"]
    if r:
        frase = (f"La renta neta media fue de {euros(r['persona'])} euros por persona y {euros(r['hogar'])} euros por hogar.")
        if r.get("anios_renta_piso"):
            frase += (f" Comprar un piso de {M2_PISO} m² al valor de tasación costaba {coma(r['anios_renta_piso'])} años "
                      "de la renta completa de un hogar medio.")
        p.append(frase)
    elif a < 2015:
        p.append("El INE publica la renta media de los hogares por municipio desde 2015.")
    else:
        ult = max(datos_renta_anios(datos))
        p.append(f"La renta de los hogares de {a} aún no está publicada: el último dato del INE es de {ult}.")
    return p


def datos_renta_anios(datos):
    return [x["anio"] for x in datos["anios"] if x["dinero"]["renta"]]


def calculadora(d, datos):
    m = d["dinero"]
    if d["anio"] == AÑO_FIN or not m["ipc_factor"]:
        return ""
    mon = m["moneda"]
    defecto = 1000 if mon == "pesetas" else 100
    return (f'\t\t\t\t<form class="mt-calc" id="mtCalc" data-factor="{m["ipc_factor"]}" data-moneda="{mon}" onsubmit="return false">\n'
            f'\t\t\t\t\t<label for="mtCalcCant">¿Cuánto serían hoy</label>\n'
            f'\t\t\t\t\t<input id="mtCalcCant" type="number" min="0" step="any" value="{defecto}" inputmode="decimal">\n'
            f'\t\t\t\t\t<span>{mon} de {d["anio"]}?</span>\n'
            f'\t\t\t\t\t<output for="mtCalcCant" id="mtCalcRes" aria-live="polite"></output>\n'
            f'\t\t\t\t</form>\n'
            f'\t\t\t\t<p class="bus-map-nota">Euros de {ref_ipc(datos)} según el IPC general nacional del INE.</p>\n')


def grafico_vivienda(d, datos):
    if d["anio"] < 2005:
        return ""
    sj = html.escape(json.dumps(datos["serie_vivienda"]), quote=True)
    return (f'\t\t\t\t<canvas id="mtViviendaChart" width="800" height="280" data-anio="{d["anio"]}" data-serie="{sj}" '
            f'aria-label="Valor tasado de la vivienda en Salamanca desde 2005 con el año {d["anio"]} marcado"></canvas>\n'
            f'\t\t\t\t<p class="bus-map-nota">Euros por metro cuadrado, media anual del valor tasado de la vivienda libre (Ministerio de Vivienda). '
            f'La línea discontinua pasa cada año a euros de {ref_ipc(datos)} con el IPC.</p>\n')


def tarjeta_vivienda(m):
    v = m["vivienda"]
    if not v:
        return "Sin dato", "el Ministerio la publica desde 2005"
    return f"{euros(v['euros_m2'])} €/m²", "valor tasado medio"


def tarjeta_ipc(d, datos):
    m, a = d["dinero"], d["anio"]
    if a == AÑO_FIN:
        return "Referencia", "los demás años se pasan a precios de hoy"
    if not m["ipc_factor"]:
        return "Sin dato", "el IPC empieza en 1961"
    if m["moneda"] == "pesetas":
        return f"{euros(1000 / PESETAS_POR_EURO * m['ipc_factor'])} €", "de hoy valen 1.000 pesetas"
    return f"{euros(100 * m['ipc_factor'])} €", "de hoy valen 100 euros"


def parrafo_uds(d, datos):
    a, t = d["anio"], d["uds"]
    enlace = f'<a href="{datos["uds_url"]}" target="_blank" rel="noopener">Wikipedia</a>'
    if t:
        puesto = f" y acabó en el puesto {t['puesto']}" if t.get("puesto") and re.match(r"\d+\.º$", t["puesto"]) else ""
        return (f"<b>Fútbol:</b> en la temporada {t['temporada']} la UD Salamanca jugó en {t['categoria_texto']}{puesto}. "
                f"Más en la <a href=\"/historia-union-deportiva-salamanca\">historia de la UD Salamanca</a> · {enlace}.")
    if a == 2013:
        return ("<b>Fútbol:</b> la temporada 2012-13 fue la última de la UD Salamanca: en junio de 2013 el juzgado de lo mercantil "
                f"de Salamanca dictó la disolución del club. Más en la <a href=\"/historia-union-deportiva-salamanca\">historia de la UD Salamanca</a> · {enlace}.")
    return ""


def bloque_hitos_html(d, datos):
    a = d["anio"]
    uds = parrafo_uds(d, datos)
    items = []
    for h in d["hitos"]:
        cuando = f" ({fecha_es(h['fecha'])})" if len(h["fecha"]) == 10 else ""
        nombre = h["nombre"][0].upper() + h["nombre"][1:]
        items.append(f'\t\t\t\t\t<li><b>{nombre}</b>: {h["accion"]}{cuando}. '
                     f'<a href="{h["articulo"]}" target="_blank" rel="noopener">Wikipedia</a> · '
                     f'<a href="{h["wikidata"]}" target="_blank" rel="noopener">Wikidata</a></li>')
    fotos = []
    for f in d["fotos"]:
        fotos.append(f'\t\t\t\t\t<figure><a href="{f["commons"]}" target="_blank" rel="noopener">'
                     f'<img src="{html.escape(f["miniatura"], quote=True)}" alt="{html.escape(f["titulo"], quote=True)}" loading="lazy"></a>'
                     f'<figcaption>{html.escape(f["titulo"])} ({html.escape(f["fecha"])}). {html.escape(f["autor"])}, '
                     f'<a href="{f["licencia_url"]}" target="_blank" rel="noopener">{html.escape(f["licencia"])}</a></figcaption></figure>')
    if not items and not fotos and not uds:
        return (f"\t\t\t\t<h2>Qué pasó en {a}</h2>\n\t\t\t\t<p>No hay hitos ni fotos de {a} que cumplan nuestros criterios: "
                "fecha en Wikidata confirmada por Wikipedia y foto con fecha y licencia libre en Wikimedia Commons. "
                "Si tienes fotos de Salamanca de ese año, puedes <a href=\"/imagenes-antiguas-salamanca\">enviarlas</a>.</p>\n")
    out = f"\t\t\t\t<h2>Qué pasó en {a}</h2>\n"
    if uds:
        out += f"\t\t\t\t<p>{uds}</p>\n"
    if items:
        out += "\t\t\t\t<ul class=\"mt-hitos\">\n" + "\n".join(items) + "\n\t\t\t\t</ul>\n"
    else:
        out += f"\t\t\t\t<p>No hay hitos de {a} con fecha en Wikidata confirmada por Wikipedia.</p>\n"
    if fotos:
        out += (f"\t\t\t\t<h3>Fotos de {a}</h3>\n\t\t\t\t<div class=\"mt-fotos\">\n" + "\n".join(fotos) + "\n\t\t\t\t</div>\n")
    out += ("\t\t\t\t<p class=\"bus-map-nota\">Hitos con fecha en Wikidata que aparece también en el artículo de Wikipedia. "
            "No es una cronología completa: solo recoge lo que está documentado así.</p>\n")
    return out


def texto_compartir(d, datos):
    """Frase corta con los datos del año para compartir (solo datos que están en la página)."""
    a, partes = d["anio"], []
    p = d["poblacion"]
    if p.get("padron"):
        partes.append(f"{num(p['padron']['total'])} habitantes")
    elif p.get("censo"):
        partes.append(f"{num(p['censo']['derecho'])} habitantes según el censo")
    if d["gobierno"]["alcaldes"]:
        partes.append(f"alcalde: {d['gobierno']['alcaldes'][-1]['nombre']}")
    m = d["dinero"]
    if m["ipc_factor"] and a != AÑO_FIN:
        if m["moneda"] == "pesetas":
            partes.append(f"1.000 pesetas eran {euros(1000 / PESETAS_POR_EURO * m['ipc_factor'])} € de hoy")
        else:
            partes.append(f"100 euros eran {euros(100 * m['ipc_factor'])} € de hoy")
    return "; ".join(partes)


def bloque_compartir(d, datos):
    a = d["anio"]
    resumen = html.escape(texto_compartir(d, datos), quote=True)
    naci = "" if a == AÑO_FIN else (
        f'<button type="button" class="edif-boton mt-compartir-btn" data-modo="naci">Nací en {a}: compartir</button>')
    return (f'\t\t\t\t<div class="mt-compartir" id="mtCompartir" data-anio="{a}" data-resumen="{resumen}" '
            f'data-url="https://opensalamanca.es/maquina-del-tiempo/{a}">\n'
            f'\t\t\t\t\t<button type="button" class="edif-boton mt-compartir-btn" data-modo="anio">Compartir {a}</button>\n'
            f'\t\t\t\t\t{naci}\n'
            f'\t\t\t\t\t<span class="mt-compartir-aviso" aria-live="polite"></span>\n'
            f'\t\t\t\t</div>\n')


def texto_empresas(d, datos):
    a, e = d["anio"], d["empresas"]
    serie = {int(k): v for k, v in datos["serie_empresas"].items()}
    inicio, fin = min(serie), max(serie)
    if not e:
        if a < inicio:
            return [f"El INE publica el número de empresas por municipio desde {inicio}. Para {a} no hay un recuento oficial "
                    "de las empresas ni de los comercios de la ciudad."]
        u = serie[fin]
        return [f"La cifra de empresas de {a} aún no está publicada. La última es la de {fin}: {num(u['total'])} empresas con sede "
                f"en Salamanca, {num(u['comercio'])} de ellas de comercio, transporte y hostelería."]
    nota = ('<span class="bus-map-nota">Empresas con sede social en el municipio según el Directorio Central de Empresas del INE. '
            'No cuenta los locales de empresas con sede en otro sitio (cadenas, bancos...).</span>')
    p = [f"A 1 de enero de {a} tenían su sede en Salamanca <b>{num(e['total'])} empresas</b>: {num(e['comercio'])} de comercio, "
         f"transporte y hostelería, {num(e['construccion'])} de construcción y {num(e['industria'])} de industria."]
    if a > inicio:
        b = serie[inicio]
        dif = e["total"] - b["total"]
        p.append(f"Son {num(abs(dif))} {'menos' if dif < 0 else 'más'} que en {inicio} ({coma(round(100 * dif / b['total'], 1)).replace('-', '−')} %), "
                 f"y las de comercio, transporte y hostelería, {num(abs(e['comercio'] - b['comercio']))} "
                 f"{'menos' if e['comercio'] < b['comercio'] else 'más'}.")
    n = {int(k): v for k, v in datos["empresas_nacional"].items()}
    if a >= 2023 and 2022 in n and 2023 in n:
        caida = round(100 * (n[2023] / n[2022] - 1), 1)
        p.append(f"Entre 2022 y 2023 la serie cae también en el conjunto de España ({coma(caida).replace('-', '−')} %), así que esa bajada no se debe "
                 "leer solo como cierres de empresas en Salamanca.")
    return p + [nota]


def tarjeta_poblacion(b):
    if b["padron"]:
        return num(b["padron"]["total"]), "empadronados a 1 de enero"
    if b["censo"] and b["censo"]["derecho"]:
        return num(b["censo"]["derecho"]), "residentes según el censo"
    ant, sig = b.get("recuento_anterior"), b.get("recuento_siguiente")
    rango = " y ".join(str(x["anio"]) for x in (ant, sig) if x)
    return "Sin dato", f"hay recuento de {rango}" if rango else "sin recuento cercano"


PLANTILLA = """---
layout: default
title: "Salamanca en {a}: población, alcalde, precios, edificios y foto aérea"
description: "Cuántos habitantes tenía Salamanca en {a}, quién era el alcalde, cuánto costaban la vivienda y el dinero de entonces en euros de hoy, qué edificios de los que siguen en pie ya estaban construidos, dónde se construía y cómo se veía la ciudad en la foto aérea del IGN más cercana a ese año"
date: {fecha}
modified: {fecha}
folder: Cultura y Ocio
parent_url: /maquina-del-tiempo-salamanca
parent_title: Máquina del tiempo de Salamanca
permalink: maquina-del-tiempo/{a}
image: /assets/img/maquina/{a}.jpg
dataset_source: "INE (censos, padrón y censo anual), Ministerio del Interior y Wikipedia (alcaldes y concejales), INE (IPC y renta), Ministerio de Vivienda (valor tasado), Dirección General del Catastro (INSPIRE, {version}) e Instituto Geográfico Nacional (PNOA histórico, CC BY 4.0 scne.es)"
---
<!-- Página generada por scripts/maquina/construir.py: no editar a mano. -->
    <section class="featured dataset maquina" id="datos">
        <div class="container">
            <div class="section-header">
                <h1 class="section-title">Salamanca en {a}</h1>
                <p class="section-description">{{{{ page.description }}}}</p>
            </div>

			<div id="section-content">

				<nav class="mt-nav" aria-label="Cambiar de año">
					{prev}
					<label class="mt-nav-sel">Ir a otro año <select id="mtSelAnio" class="capas-select">{opciones}</select></label>
					{next}
				</nav>

				<dl class="mt-cifras">
					<div><dt>Habitantes</dt><dd>{hab}</dd><span>{hab_nota}</span></div>
					<div><dt>Alcalde</dt><dd class="mt-alcalde">{alc}</dd><span>{alc_nota}</span></div>
					<div><dt>Vivienda</dt><dd>{viv_m2}</dd><span>{viv_m2_nota}</span></div>
					<div><dt>{ipc_dt}</dt><dd>{ipc_val}</dd><span>{ipc_nota}</span></div>
					<div><dt>Edificios de hoy ya en pie</dt><dd>{en_pie}</dd><span>{pct_en_pie} % de los actuales</span></div>
					<div><dt>Viviendas en esos edificios</dt><dd>{viviendas}</dd><span>{pct_viv} % de las actuales</span></div>
					<div><dt>Edificios fechados en {a}</dt><dd>{fechados}</dd><span>{viv_anio} viviendas</span></div>
					<div><dt>Foto aérea más cercana</dt><dd class="mt-vuelo">{vuelo_corto}</dd><span>{vuelo_dif}</span></div>
				</dl>

{compartir}
				<h2>Cuántos eran</h2>
{parrafos_pob}
				<canvas id="mtPoblacionChart" width="800" height="300" data-anio="{a}" data-serie="{serie_json}" aria-label="Población de Salamanca de 1900 a {fin} con el año {a} marcado"></canvas>
				<p class="bus-map-nota">Hasta 1991, residentes según los censos (uno cada diez años); desde 1996, empadronados a 1 de enero. La línea vertical marca {a}.</p>
{piramide}
				<h2>Quién gobernaba</h2>
{parrafos_gob}
{barra_pleno}
{bloque_hitos}
				<h2>Lo que costaban las cosas</h2>
{parrafos_din}
{calculadora}{grafico_viv}
				<h2>Empresas y comercios</h2>
{parrafos_emp}

				<h2>La ciudad que ya estaba en pie</h2>
{parrafos}

				<h2>La ciudad construida hasta {a}</h2>
				<div class="capas-controles">
					<div class="capas-grupo">
						<h3 class="capas-grupo-title">Fondo</h3>
						<label class="capas-check"><input type="radio" name="mtFondo" value="vuelo" checked> Foto aérea: {vuelo_corto}</label>
						<label class="capas-check"><input type="radio" name="mtFondo" value="mapa"> Mapa actual</label>
					</div>
					<div class="capas-grupo">
						<h3 class="capas-grupo-title">Edificios</h3>
						<div class="edif-leyenda"><span><i style="background:#E63946"></i>Fechados entre {desde} y {a}</span><span><i style="background:#2C5F2D"></i>Anteriores a {desde}</span></div>
						<button type="button" id="mtPlay" class="edif-boton">&#9654; Ver cómo crece hasta {a}</button>
					</div>
				</div>
				<div id="mtMapa" class="bus-map-canvas" data-anio="{a}" data-desde="{desde}" data-vuelo="{capa}" data-servicio="{servicio}"></div>
				<p class="bus-map-nota">Cada edificio es su huella en el Catastro, simplificada. Pulsa uno para ver su año. Para ver la foto sin edificios encima, usa el comparador de abajo.</p>

				<h2>Antes y ahora</h2>
				<div class="aereo-marco" id="mtMarco">
					<div id="mtAereo" class="aereo-mapa"></div>
					<span class="aereo-etiqueta aereo-etiqueta-izq">{vuelo_corto}</span>
					<span class="aereo-etiqueta aereo-etiqueta-der">Actual</span>
					<div class="aereo-divisor" id="mtDivisor" role="slider" tabindex="0" aria-label="Separación entre la foto antigua y la actual" aria-valuemin="0" aria-valuemax="100" aria-valuenow="50">
						<span class="aereo-asa" aria-hidden="true">&#8596;</span>
					</div>
				</div>
				<p>Arrastra la barra central (o usa las flechas del teclado sobre ella) para pasar de la foto antigua a la actual.</p>

				<h2>Cómo leer estos datos</h2>
				<ul>
					<li><b>Población.</b> Hasta 1991 solo hay censos, uno cada diez años: la población de hecho cuenta a quienes estaban en la ciudad el día del censo y la de derecho, a quienes residían en ella. Desde 1996 la cifra es la del padrón a 1 de enero. Los años sin recuento no se estiman.</li>
					<li><b>Alcaldes y concejales.</b> La lista de alcaldes es la de Wikipedia, basada en el blog Salamanca en el ayer, y sus fechas coinciden con Wikidata donde esta las tiene. Los concejales de 1979 a 2015 son los de Wikipedia y se han comprobado recalculando el reparto con la ley D'Hondt; los votos de 2019 y 2023 son los oficiales del Ministerio del Interior.</li>
					<li><b>Empresas.</b> El INE cuenta las empresas con sede en el municipio a 1 de enero desde 2012; no hay una serie oficial anterior de comercios por ciudad. La temporada de la UD Salamanca sale de la tabla de Wikipedia, cuyos totales se comprueban con el resumen del propio artículo.</li>
					<li><b>Hitos y fotos.</b> Los hitos salen de Wikidata y solo se publican si el año aparece también en el artículo de Wikipedia; no son una cronología completa. Las fotos son de Wikimedia Commons, con fecha y licencia libre, y llevan su autor y licencia.</li>
					<li><b>Precios.</b> La equivalencia en euros de hoy usa el IPC general nacional del INE, porque no hay una serie tan larga para la provincia. Antes de 2002 el índice se reconstruye con las tasas de variación publicadas y puede desviarse un 1 %. El precio de la vivienda es el valor de tasación que publica el Ministerio de Vivienda, no el precio de compraventa.</li>
					<li><b>Edades.</b> De 1998 a 2019 salen del padrón; desde 2021, del censo anual del INE, que da cifras algo distintas del padrón (unos cientos de personas). En 2020 no hay datos de edades por municipio en esa serie.</li>
					<li><b>Solo cuentan los edificios que siguen en pie.</b> Lo que se derribó no está en el Catastro, así que la ciudad de {a} que dibuja el mapa es más pequeña que la real. La foto aérea sirve para ver lo que falta.</li>
{aviso_redondeo}					<li><b>El año es el que figura en el Catastro.</b> En edificios rehabilitados por completo puede ser el de la rehabilitación, no el de la obra original.</li>
					<li><b>Las fotos aéreas antiguas</b> se rectificaron a partir de fotos con otra técnica y otra escala: algunos edificios pueden aparecer desplazados unos metros.</li>
					<li><b>Barrios</b> con los límites aproximados del <a href="/mapa-capas">mapa de capas</a>, que no son oficiales.</li>
				</ul>

				<p>Todos los años están en la <a href="/maquina-del-tiempo-salamanca">máquina del tiempo de Salamanca</a>. La historia de la alcaldía está en <a href="/alcaldes-salamanca">alcaldes de Salamanca</a> y el Pleno actual, en <a href="/concejales-ayuntamiento-salamanca">concejales del Ayuntamiento</a>. Para comparar dos vuelos cualesquiera, usa <a href="/salamanca-desde-el-aire">Salamanca desde el aire</a>; para la edad y la altura de cada edificio, <a href="/edificios-salamanca">edificios de Salamanca</a>; y para la ciudad a pie de calle, las <a href="/imagenes-antiguas-salamanca">fotos antiguas de Salamanca</a>.</p>

				<p class="bus-map-nota">Fuentes: Wikipedia, <a href="https://es.wikipedia.org/wiki/Anexo:Alcaldes_de_Salamanca" target="_blank" rel="noopener">alcaldes de Salamanca</a> y <a href="https://es.wikipedia.org/wiki/Ayuntamiento_de_Salamanca" target="_blank" rel="noopener">Ayuntamiento de Salamanca</a> (CC BY-SA); Ministerio del Interior, resultados municipales de 2019 y 2023; Ministerio de Vivienda y Agenda Urbana, <a href="https://cdn.transportes.gob.es/estadistica/BoletinOnline2/35103500.xls" target="_blank" rel="noopener">valor tasado medio de la vivienda libre</a>; INE, <a href="https://www.ine.es/jaxiT3/Tabla.htm?t=24077" target="_blank" rel="noopener">IPC desde 1961</a>, <a href="/renta-per-capita">atlas de distribución de renta de los hogares</a>, <a href="https://www.ine.es/intercensal/" target="_blank" rel="noopener">alteraciones de los municipios en los censos de población desde 1842</a>, <a href="https://www.ine.es/jaxiT3/Tabla.htm?t=2891" target="_blank" rel="noopener">cifras oficiales del padrón</a>, estadística del padrón continuo y <a href="https://www.ine.es/jaxiT3/Tabla.htm?t=68543" target="_blank" rel="noopener">censo anual de población</a>; Dirección General del Catastro, conjunto INSPIRE de edificios del municipio 37900 (versión de {version}); Instituto Geográfico Nacional, <a href="https://www.ign.es/wms/pnoa-historico?service=WMS&amp;request=GetCapabilities" target="_blank" rel="noopener">PNOA histórico</a> y <a href="https://www.ign.es/wms-inspire/pnoa-ma?service=WMS&amp;request=GetCapabilities" target="_blank" rel="noopener">PNOA máxima actualidad</a>, CC BY 4.0 scne.es. Cálculos de Open Salamanca con <a href="https://github.com/Emirodgar/w-open-salamanca/tree/main/scripts/maquina">este script</a>; los datos de todos los años se pueden <a href="/maquina-del-tiempo.json">descargar en JSON</a>.</p>

			</div>

			{{% include categories.html %}}

        </div>
    </section>

	<link rel="stylesheet" href="/assets/css/maquina-tiempo.css" />
	<link rel="stylesheet" href="https://unpkg.com/leaflet@1.9.4/dist/leaflet.css" />
	<script src="https://unpkg.com/leaflet@1.9.4/dist/leaflet.js"></script><script>L.Map.addInitHook(function(){{var m=this;if(!m.scrollWheelZoom)return;m.scrollWheelZoom.disable();m.on("click",function(){{m.scrollWheelZoom.enable()}});m.on("mouseout",function(){{m.scrollWheelZoom.disable()}})}});</script>
	<script src="/assets/js/maquina-tiempo.js"></script>
"""


def vuelo_corto(v):
    return f"{v['desde']}" if v["desde"] == v["hasta"] else f"{v['desde']}-{v['hasta']}"


def pagina(d, datos):
    a, e, v = d["anio"], d["edificios"], d["vuelo"]
    opciones = "".join(f'<option value="{x}"{" selected" if x == a else ""}>{x}</option>'
                       for x in range(AÑO_INICIO, AÑO_FIN + 1))
    prev = (f'<a class="mt-nav-paso" href="/maquina-del-tiempo/{a - 1}" rel="prev">&larr; {a - 1}</a>'
            if a > AÑO_INICIO else '<span class="mt-nav-paso"></span>')
    nxt = (f'<a class="mt-nav-paso" href="/maquina-del-tiempo/{a + 1}" rel="next">{a + 1} &rarr;</a>'
           if a < AÑO_FIN else '<span class="mt-nav-paso"></span>')
    parrafos = "\n".join(f"\t\t\t\t<p>{t}</p>" for t in texto_anio(d, datos["totales"]))
    hoy = datos["anios"][-1]["poblacion"]["edades"]
    parrafos_pob = "\n".join(f"\t\t\t\t<p>{t}</p>" for t in texto_poblacion(d, hoy["resumen"] if hoy else None))
    hab, hab_nota = tarjeta_poblacion(d["poblacion"])
    alc, alc_nota = tarjeta_gobierno(d["gobierno"])
    parrafos_gob = "\n".join(f"\t\t\t\t<p>{t}</p>" for t in texto_gobierno(d))
    parrafos_din = "\n".join(f"\t\t\t\t<p>{t}</p>" for t in texto_dinero(d, datos))
    viv_m2, viv_m2_nota = tarjeta_vivienda(d["dinero"])
    ipc_val, ipc_nota = tarjeta_ipc(d, datos)
    ipc_dt = "Dinero de entonces" if a != AÑO_FIN else "Precios"
    serie_json = html.escape(json.dumps([[x["anio"], x["valor"]] for x in datos["serie_poblacion"]]), quote=True)
    ed = d["poblacion"]["edades"]
    piramide = ""
    if ed:
        fuente_ed = "padrón a 1 de enero" if ed["fuente"] == "padron" else "censo anual de población a 1 de enero"
        datos_pir = html.escape(json.dumps({"grupos": ed["grupos"], "hombres": ed["hombres"], "mujeres": ed["mujeres"]}), quote=True)
        piramide = (f'\t\t\t\t<h3>Pirámide de edades en {a}</h3>\n'
                    f'\t\t\t\t<canvas id="mtPiramideChart" width="800" height="420" data-piramide="{datos_pir}" '
                    f'aria-label="Pirámide de edades de Salamanca en {a}"></canvas>\n'
                    f'\t\t\t\t<p class="bus-map-nota">Habitantes por sexo y grupos de cinco años, según el {fuente_ed} (INE).</p>\n')
    aviso = ""
    if a <= 1960:
        aviso = (f"\t\t\t\t\t<li><b>Hasta 1960 los años son aproximados.</b> Casi la mitad de los edificios anteriores a 1960 "
                 f"tiene en el Catastro un año acabado en cero (1940, 1950...), así que muchos fechados en un año redondo "
                 f"son en realidad de esa década o de antes.</li>\n")
    dif = "incluye este año" if v["distancia_anios"] == 0 else f"{v['distancia_anios']} {'año' if v['distancia_anios'] == 1 else 'años'} de diferencia"
    return PLANTILLA.format(
        a=a, fecha=FECHA, version=VERSION_CATASTRO, prev=prev, next=nxt, opciones=opciones,
        en_pie=num(e["en_pie"]), pct_en_pie=pct(e["en_pie"], datos["totales"]["edificios_con_anio"]),
        viviendas=num(e["viviendas"]), pct_viv=pct(e["viviendas"], datos["totales"]["viviendas_con_anio"]),
        fechados=num(e["fechados_ese_anio"]), viv_anio=num(e["viviendas_ese_anio"]),
        vuelo_corto=vuelo_corto(v), vuelo_dif=dif, parrafos=parrafos, desde=e["ventana_desde"],
        capa=v["capa"], servicio=v["servicio"], aviso_redondeo=aviso,
        compartir=bloque_compartir(d, datos), bloque_hitos=bloque_hitos_html(d, datos),
        parrafos_emp="\n".join(f"\t\t\t\t<p>{t}</p>" for t in texto_empresas(d, datos)), parrafos_din=parrafos_din, calculadora=calculadora(d, datos), grafico_viv=grafico_vivienda(d, datos),
        viv_m2=viv_m2, viv_m2_nota=viv_m2_nota, ipc_dt=ipc_dt, ipc_val=ipc_val, ipc_nota=ipc_nota,
        alc=alc, alc_nota=alc_nota, parrafos_gob=parrafos_gob, barra_pleno=barra_pleno(d["gobierno"]["pleno"]),
        hab=hab, hab_nota=hab_nota, parrafos_pob=parrafos_pob, serie_json=serie_json, fin=AÑO_FIN, piramide=piramide,
    )


def main(zip_catastro, raiz, cache):
    raiz = Path(raiz)
    P = pob.cargar(cache)
    D = din.cargar(cache, raiz)
    fuentes = Path(__file__).resolve().parent / "fuentes"
    H = json.loads((fuentes / "hitos.json").read_text(encoding="utf-8"))
    F = json.loads((fuentes / "fotos.json").read_text(encoding="utf-8"))
    U = json.loads((fuentes / "uds.json").read_text(encoding="utf-8"))
    G = json.loads((Path(__file__).resolve().parent / "fuentes" / "gobierno.json").read_text(encoding="utf-8"))
    with zipfile.ZipFile(zip_catastro) as z, z.open("A.ES.SDGC.BU.37900.building.gml") as f:
        edificios = leer_edificios(f, {})
    barrios = json.loads((raiz / "barrios-salamanca.json").read_text(encoding="utf-8"))["barrios"]
    barrios_poly = [(b["nombre"], prep(Polygon([(lng, lat) for lat, lng in b["coordenadas"]]))) for b in barrios]
    for e in edificios:
        c = e["poly"].representative_point()
        lat, lng = utm30_a_latlng(c.x, c.y)
        e["barrio"] = next((n for n, bp in barrios_poly if bp.contains(Point(lng, lat))), None)

    datos = construir_datos(edificios, P, G, D, H, F, U)
    (raiz / "maquina-del-tiempo.json").write_text(json.dumps(datos, ensure_ascii=False, indent=1), encoding="utf-8")
    carpeta = raiz / "maquina-del-tiempo"
    carpeta.mkdir(exist_ok=True)
    for d in datos["anios"]:
        (carpeta / f"{d['anio']}.html").write_text(pagina(d, datos), encoding="utf-8")
    print(f"{len(edificios)} edificios, {len(datos['anios'])} páginas en {carpeta}")


if __name__ == "__main__":
    raiz_web = sys.argv[2] if len(sys.argv) > 2 else str(RAIZ_SCRIPTS.parent)
    cache_ine = sys.argv[3] if len(sys.argv) > 3 else str(Path(tempfile.gettempdir()) / "opensalamanca-maquina")
    main(sys.argv[1], raiz_web, cache_ine)
