"""Genera versiones CSV de los datos publicados en Open Salamanca.

Los JSON del sitio tienen formas muy distintas (listas planas, diccionarios
por clave, series anidadas), así que no se convierten a ciegas: cada CSV está
declarado abajo en CATALOGO con su origen, la tabla que se extrae y la página
que lo explica. Solo se incluyen tablas con fuente identificada.

Salidas:
  datos/<archivo>.csv        UTF-8 con BOM (Excel lo abre con tildes), coma como
                             separador y punto decimal.
  _data/csv_catalogo.json    Catálogo que usan /periodistas, /api-datos y el
                             layout (enlaces de descarga y JSON-LD).

La fecha «actualizado» de cada CSV solo cambia cuando cambia su contenido, para
que el workflow diario no haga commits vacíos.

Uso: python scripts/csv/generar_csv.py
"""
import csv
import io
import json
from datetime import date
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[2]
SALIDA = RAIZ / "datos"
CATALOGO_JSON = RAIZ / "_data" / "csv_catalogo.json"


def leer(ruta):
    return json.loads((RAIZ / ruta).read_text(encoding="utf-8"))


def aplanar(fila, quitar=(), prefijo=""):
    """Un nivel de diccionarios -> columnas con prefijo; listas de escalares ->
    texto separado por « | »; listas de objetos se descartan."""
    out = {}
    for k, v in fila.items():
        if k in quitar:
            continue
        col = f"{prefijo}{k}"
        if isinstance(v, dict):
            out.update(aplanar(v, (), col + "_"))
        elif isinstance(v, list):
            if all(not isinstance(x, (dict, list)) for x in v):
                out[col] = " | ".join("" if x is None else str(x) for x in v)
        else:
            out[col] = v
    return out


def lista(ruta, clave, quitar=(), extra=None):
    def f():
        datos = leer(ruta)
        filas = datos[clave] if clave else datos
        return [dict(**(extra or {}), **aplanar(x, quitar)) for x in filas]
    return f


def dic(ruta, clave, nombre_clave, quitar=()):
    def f():
        datos = leer(ruta)[clave]
        return [{nombre_clave: k, **aplanar(v, quitar)} for k, v in datos.items()]
    return f


# --- Tablas con forma propia ------------------------------------------------

def elecciones(archivo):
    def f():
        d = leer(f"elecciones/{archivo}.json")
        partidos = list(d["totales_provincia"].keys())
        filas = []
        for cod, m in sorted(d["municipios"].items()):
            fila = {
                "codigo_ine": cod,
                "municipio": m.get("nombre"),
                "censo": m.get("censo"),
                "votantes": m.get("votantes"),
                "participacion_pct": round(100 * m["votantes"] / m["censo"], 2) if m.get("censo") else None,
                "blancos": m.get("blancos"),
                "nulos": m.get("nulos"),
            }
            votos = {r["siglas"]: r["votos"] for r in m.get("resultados", [])}
            for p in votos:
                if p not in partidos:
                    partidos.append(p)
            fila.update({f"votos_{p}": votos.get(p, 0) for p in partidos})
            filas.append(fila)
        # Columnas de partido iguales en todas las filas.
        for fila in filas:
            for p in partidos:
                fila.setdefault(f"votos_{p}", 0)
        return filas
    return f


def poblacion_municipios():
    d = leer("salamanca-2050-municipios.json")
    desde = d["serie_desde"]
    filas = []
    for m in d["municipios"]:
        fila = {"codigo_ine": m["c"], "municipio": m["n"], "lat": m["lat"], "lng": m["lng"]}
        for i, v in enumerate(m["s"]):
            fila[f"padron_{desde + i}"] = v
        filas.append(fila)
    return filas


def presupuestos():
    d = leer("presupuestos-salamanca.json")
    filas = []
    for anio, v in sorted(d["anios"].items()):
        fila = {"anio": anio}
        fila.update(aplanar(v, quitar=("politicas",)))
        filas.append(fila)
    return filas


def redondear(v, dec):
    """Redondeo convencional (la mitad hacia arriba), como toLocaleString en la página."""
    from decimal import Decimal, ROUND_HALF_UP
    q = Decimal(str(v)).quantize(Decimal(1).scaleb(-dec), rounding=ROUND_HALF_UP)
    return int(q) if dec == 0 else float(q)


def indice_indicadores():
    d = leer("indice-open-salamanca.json")
    dims = {x["id"]: x["nombre"] for x in d["dimensiones"]}
    filas = []
    for i in d["indicadores"]:
        fila = {"dimension": dims[i["dimension"]], "indicador": i["nombre"], "unidad": i["unidad"],
                "anio": i["anio"], "mejor_si": "alto" if i["sentido"] > 0 else "bajo"}
        for c in d["ciudades"]:
            v = i["valores"][c["id"]]
            fila[c["nombre"]] = None if v is None else redondear(v, i["decimales"])
        fila["fuente"] = i["fuente"]
        fila["fuente_url"] = i["fuente_url"]
        filas.append(fila)
    return filas


def indice_puntuaciones():
    d = leer("indice-open-salamanca.json")
    nombres = {c["id"]: c["nombre"] for c in d["ciudades"]}
    dims = {x["id"]: x["nombre"] for x in d["dimensiones"]}
    filas = []
    for p in d["presets"]:
        res = d["resultados"][p["id"]]["puntuaciones"]
        for c in sorted(res, key=lambda c: res[c]["puesto"]):
            fila = {"configuracion": p["nombre"], "ciudad": nombres[c], "puesto": res[c]["puesto"], "indice": res[c]["indice"]}
            fila.update({dims[k]: v for k, v in res[c]["dimensiones"].items()})
            filas.append(fila)
    return filas


def museos():
    d = leer("museos-salamanca.json")
    return ([{"ambito": "capital", **aplanar(x)} for x in d["capital"]] +
            [{"ambito": "provincia", **aplanar(x)} for x in d["provincia"]])


# --- Catálogo ---------------------------------------------------------------
# archivo, título, descripción, página que lo explica, fuente, generador.
ELEC = [
    ("municipales-2023-05", "Elecciones municipales de mayo de 2023"),
    ("municipales-2019-05", "Elecciones municipales de mayo de 2019"),
    ("generales-2026-11", "Elecciones generales de noviembre de 2026 (resultados provisionales)"),
    ("generales-2023-07", "Elecciones generales de julio de 2023 (Congreso)"),
    ("senado-2023-07", "Elecciones al Senado de julio de 2023"),
    ("generales-2019-11", "Elecciones generales de noviembre de 2019 (Congreso)"),
    ("autonomicas-2022-02", "Elecciones autonómicas de febrero de 2022"),
    ("autonomicas-2019-05", "Elecciones autonómicas de mayo de 2019"),
    ("europeas-2024-06", "Elecciones europeas de junio de 2024"),
]

CATALOGO = [
    {
        "archivo": "barrios",
        "tema": "Barrios",
        "titulo": "Indicadores de los 44 barrios de Salamanca",
        "descripcion": "Habitantes, superficie, densidad, porcentaje de mayores de 65 y menores de 15, renta neta media por persona y su diferencia con la media de la ciudad, colegios, parques, centros de salud, bibliotecas, paradas y líneas de autobús por barrio.",
        "pagina": "/barrios",
        "fuente": "Ayuntamiento de Salamanca (IDE), INE (Atlas de renta 2024), Junta de Castilla y León y Sacyl",
        "filas": lista("_data/barrios_indice.json", "barrios", quitar=("limite",)),
    },
    {
        "archivo": "renta-barrios-2024",
        "tema": "Barrios",
        "titulo": "Renta neta media por persona en cada barrio (2024)",
        "descripcion": "Renta neta media por persona, número de secciones censales y habitantes de cada barrio, agregando las secciones censales del Atlas de Distribución de Renta del INE.",
        "pagina": "/renta-barrios",
        "fuente": "INE, Atlas de Distribución de Renta de los Hogares, 2024",
        "filas": dic("renta-barrios-ine-2024.json", "barrios", "barrio"),
    },
    {
        "archivo": "padron-municipios-provincia",
        "tema": "Provincia",
        "titulo": "Padrón de cada municipio de la provincia desde 1996",
        "descripcion": "Población a 1 de enero de los 361 municipios de la provincia de Salamanca (sin la capital), con código INE y coordenadas. Una columna por año; 1997 no tiene dato porque el INE no publicó cifras oficiales ese año.",
        "pagina": "/salamanca-2050",
        "fuente": "INE, cifras oficiales de población de los municipios (tabla 2891)",
        "filas": poblacion_municipios,
    },
    *[
        {
            "archivo": f"elecciones-{a}",
            "tema": "Elecciones",
            "titulo": t + " por municipio",
            "descripcion": "Censo, votantes, participación, votos en blanco, nulos y votos de cada candidatura en los 362 municipios de la provincia de Salamanca." +
                           (" Escrutinio provisional: se sustituirá por los datos definitivos de Infoelectoral." if "2026" in a else ""),
            "pagina": "/elecciones/",
            "fuente": "Ministerio del Interior (Infoelectoral), datos oficiales por municipio" if "2026" not in a else "Ministerio del Interior, escrutinio provisional (100 % escrutado)",
            "filas": elecciones(a),
        }
        for a, t in ELEC
    ],
    {
        "archivo": "presupuesto-ayuntamiento-evolucion",
        "tema": "Hacienda local",
        "titulo": "Presupuesto liquidado del Ayuntamiento de Salamanca por año",
        "descripcion": "Ingresos y gastos liquidados por capítulo económico, totales y gasto por áreas de cada año desde 2005, en euros corrientes y con la población del año. Las columnas «inicial_» recogen el presupuesto aprobado, solo en los años en que está disponible.",
        "pagina": "/presupuestos-salamanca",
        "fuente": "Ministerio de Hacienda, CONPREL (presupuestos y liquidaciones de las entidades locales)",
        "filas": presupuestos,
    },
    {
        "archivo": "contratos-ayuntamiento-salamanca",
        "tema": "Hacienda local",
        "titulo": "Contratos adjudicados por el Ayuntamiento de Salamanca desde 2023",
        "descripcion": "Cada adjudicación (contrato o lote) publicada en la Plataforma de Contratación del Sector Público por el Ayuntamiento de Salamanca y sus entidades: fecha, expediente, objeto, tipo, procedimiento, adjudicatario, importe sin IVA, número de ofertas, si es pyme y enlace a la Plataforma. Sin contratos menores; las personas físicas figuran como «Persona física».",
        "pagina": "/contratacion-licitaciones-publicas",
        "fuente": "Ministerio de Hacienda, datos abiertos de la Plataforma de Contratación del Sector Público",
        "filas": lista("contratacion-salamanca.json", "contratos"),
    },
    {
        "archivo": "contratos-diputacion-salamanca",
        "tema": "Hacienda local",
        "titulo": "Contratos adjudicados por la Diputación de Salamanca desde 2023",
        "descripcion": "Cada adjudicación (contrato o lote) publicada en la Plataforma de Contratación del Sector Público por la Diputación de Salamanca y sus organismos (CIPSA, REGTSA, Patronato de Turismo): fecha, expediente, objeto, tipo, procedimiento, órgano, adjudicatario, importe sin IVA, número de ofertas, si es pyme y enlace a la Plataforma. Sin contratos menores; las personas físicas figuran como «Persona física».",
        "pagina": "/contratacion-diputacion-municipios-salamanca",
        "fuente": "Ministerio de Hacienda, datos abiertos de la Plataforma de Contratación del Sector Público",
        "filas": lista("contratacion-diputacion-salamanca.json", "contratos"),
    },
    {
        "archivo": "contratos-municipios-salamanca",
        "tema": "Hacienda local",
        "titulo": "Contratos adjudicados por los ayuntamientos de la provincia de Salamanca desde 2023",
        "descripcion": "Cada adjudicación (contrato o lote) publicada en la Plataforma de Contratación del Sector Público por los ayuntamientos de la provincia (salvo la capital) y las mancomunidades: entidad, fecha, expediente, objeto, tipo, procedimiento, adjudicatario, importe sin IVA, número de ofertas, si es pyme y enlace a la Plataforma. Sin contratos menores; las personas físicas figuran como «Persona física».",
        "pagina": "/contratacion-diputacion-municipios-salamanca",
        "fuente": "Ministerio de Hacienda, datos abiertos de la Plataforma de Contratación del Sector Público",
        "filas": lista("contratacion-municipios-salamanca.json", "contratos"),
    },
    {
        "archivo": "concejales-retribuciones",
        "tema": "Política",
        "titulo": "Concejales del Ayuntamiento de Salamanca y sus retribuciones de 2025",
        "descripcion": "Nombre, grupo municipal, cargo y retribución bruta percibida en 2025 por cada miembro de la Corporación, y si el documento oficial le marca dedicación. El documento no detalla pagas, retenciones ni si incluye dietas.",
        "pagina": "/concejales-ayuntamiento-salamanca",
        "fuente": "Ayuntamiento de Salamanca, «Retribuciones percibidas por los miembros de la Corporación en 2025» (PDF de transparencia)",
        "filas": lista("_data/concejales_indice.json", "concejales", quitar=("retribucion_2025_texto",)),
    },
    {
        "archivo": "compromisos-gobierno-municipal",
        "tema": "Política",
        "titulo": "Compromisos electorales del gobierno municipal (2023-2027) y su estado",
        "descripcion": "Cada promesa del programa con el que gobierna el PP en Salamanca, su área, el estado actual (cumplido, en ejecución, sin iniciar…) y la justificación con fuentes.",
        "pagina": "/observatorio-compromisos-salamanca",
        "fuente": "Programa electoral del PP de Salamanca 2023 y seguimiento de Open Salamanca",
        "filas": lista("_data/compromisos.json", "compromisos"),
    },
    {
        "archivo": "autobus-viajeros-anuales",
        "tema": "Movilidad",
        "titulo": "Viajeros del autobús urbano por año",
        "descripcion": "Viajeros anuales del autobús urbano de Salamanca desde 2019, con la fuente de cada cifra.",
        "pagina": "/autobus-urbano",
        "fuente": "Ayuntamiento de Salamanca (balances anuales) y prensa local que cita a la concejalía",
        "filas": lista("autobus-urbano-viajeros.json", "anual"),
    },
    {
        "archivo": "autobus-viajeros-lineas-2025",
        "tema": "Movilidad",
        "titulo": "Viajeros del autobús urbano por línea en 2025",
        "descripcion": "Viajeros de cada línea del autobús urbano en 2025 y su variación respecto a 2024.",
        "pagina": "/autobus-urbano",
        "fuente": "Ayuntamiento de Salamanca (balance del servicio, enero de 2026)",
        "filas": lista("autobus-urbano-viajeros.json", "lineas_2025"),
    },
    {
        "archivo": "empresas-mayor-facturacion",
        "tema": "Economía",
        "titulo": "Las 100 empresas de la provincia que más facturan",
        "descripcion": "Razón social, municipio, sector, puesto en el ranking nacional por ventas de 2024 y cifra de ventas con su fuente.",
        "pagina": "/ranking-empresas-facturacion",
        "fuente": "InfoNIF (Economía3), ranking de ventas de empresas de Salamanca 2024; cifras de ventas de elEconomista y otras fuentes citadas en cada fila",
        "filas": lista("_data/empresas_indice.json", "empresas"),
    },
    {
        "archivo": "indice-calidad-vida-indicadores",
        "tema": "Economía",
        "titulo": "Índice de calidad de vida: los 16 indicadores de Salamanca y seis capitales",
        "descripcion": "Valor de cada indicador del Índice Open Salamanca (renta, paro, esfuerzo de la vivienda, esperanza de vida, calidad del aire, estudios, movilidad, delitos y gasto municipal) en Salamanca, Ávila, Zamora, León, Burgos, Cáceres y Segovia, con año, unidad y fuente.",
        "pagina": "/indice-calidad-vida-salamanca",
        "fuente": "INE (Indicadores Urbanos y ADRH), Agencia Tributaria, Ministerio de Vivienda, Ministerio del Interior, MITECO y Ministerio de Hacienda (CONPREL)",
        "filas": indice_indicadores,
    },
    {
        "archivo": "indice-calidad-vida-puntuaciones",
        "tema": "Economía",
        "titulo": "Índice de calidad de vida: puntuación y puesto de cada ciudad",
        "descripcion": "Puntuación de 0 a 100 por dimensión, índice y puesto de las siete ciudades con los pesos propuestos por Open Salamanca y con las cuatro configuraciones alternativas.",
        "pagina": "/indice-calidad-vida-salamanca",
        "fuente": "Open Salamanca, a partir de los indicadores oficiales del índice",
        "filas": indice_puntuaciones,
    },
    {
        "archivo": "residencias-mayores-provincia",
        "tema": "Servicios sociales",
        "titulo": "Residencias de mayores de la provincia",
        "descripcion": "Nombre, municipio, plazas, titularidad y ubicación de las residencias de personas mayores de la provincia de Salamanca.",
        "pagina": "/investigaciones/residencias-mayores-salamanca",
        "fuente": "Junta de Castilla y León, registro de Centros de Carácter Social (datos abiertos)",
        "filas": lista("investigaciones/residencias-mayores-salamanca.json", "residencias"),
    },
    {
        "archivo": "centros-educativos-capital",
        "tema": "Educación",
        "titulo": "Colegios e institutos de Salamanca capital",
        "descripcion": "Código de centro, nombre, dirección, titularidad, etapas que imparte, coordenadas y contacto.",
        "pagina": "/colegios-centros-educativos-salamanca",
        "fuente": "Junta de Castilla y León, directorio de centros docentes (datos abiertos)",
        "filas": lista("centros-educativos-salamanca.json", "centros"),
    },
    {
        "archivo": "centros-salud-capital",
        "tema": "Salud",
        "titulo": "Centros de salud de Salamanca capital",
        "descripcion": "Nombre, zona básica de salud, dirección, teléfono y coordenadas.",
        "pagina": "/centros-salud-salamanca",
        "fuente": "Sacyl y Junta de Castilla y León",
        "filas": lista("centros-salud.json", "centros"),
    },
    {
        "archivo": "farmacias-provincia",
        "tema": "Salud",
        "titulo": "Farmacias de la provincia de Salamanca",
        "descripcion": "Número de registro, titular, dirección, código postal, localidad y municipio de cada oficina de farmacia.",
        "pagina": "/farmacias-guardia-salamanca",
        "fuente": "Junta de Castilla y León, registro de establecimientos farmacéuticos",
        "filas": lista("_data/farmacias.json", "farmacias"),
    },
    {
        "archivo": "museos",
        "tema": "Cultura",
        "titulo": "Museos de Salamanca capital y provincia",
        "descripcion": "Museos, casas-museo y colecciones abiertas al público en la capital y la provincia: dirección, temática, titularidad, web y coordenadas.",
        "pagina": "/museos-salamanca",
        "fuente": "Elaboración de Open Salamanca con verificación cruzada de fuentes oficiales y webs de cada museo",
        "filas": museos,
    },
    {
        "archivo": "tramites-ayuntamiento",
        "tema": "Administración",
        "titulo": "Trámites de la sede electrónica del Ayuntamiento",
        "descripcion": "Código, nombre, familia, ámbitos, canales de presentación y enlace de cada procedimiento de la sede electrónica.",
        "pagina": "/tramites-salamanca",
        "fuente": "Sede electrónica del Ayuntamiento de Salamanca",
        "filas": lista("_data/tramites.json", "tramites", quitar=("descripcion",)),
    },
]


def a_csv(filas):
    cols = []
    for f in filas:
        for k in f:
            if k not in cols:
                cols.append(k)
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=cols, lineterminator="\n", extrasaction="ignore")
    w.writeheader()
    for f in filas:
        w.writerow({k: ("" if f.get(k) is None else f.get(k)) for k in cols})
    return cols, buf.getvalue()


def main():
    SALIDA.mkdir(exist_ok=True)
    previo = {}
    if CATALOGO_JSON.exists():
        previo = {d["archivo"]: d for d in json.loads(CATALOGO_JSON.read_text(encoding="utf-8"))["datasets"]}

    hoy = date.today().isoformat()
    salida = []
    for d in CATALOGO:
        filas = d["filas"]()
        cols, texto = a_csv(filas)
        ruta = SALIDA / f"{d['archivo']}.csv"
        anterior = None
        if ruta.exists():
            with open(ruta, encoding="utf-8-sig", newline="") as fh:
                anterior = fh.read()
        cambiado = anterior != texto
        if cambiado:
            with open(ruta, "w", encoding="utf-8-sig", newline="") as fh:
                fh.write(texto)
        actualizado = hoy if cambiado or d["archivo"] not in previo else previo[d["archivo"]]["actualizado"]
        salida.append({
            "archivo": d["archivo"],
            "url": f"/datos/{d['archivo']}.csv",
            "tema": d["tema"],
            "titulo": d["titulo"],
            "descripcion": d["descripcion"],
            "pagina": d["pagina"],
            "fuente": d["fuente"],
            "filas": len(filas),
            "columnas": cols,
            "actualizado": actualizado,
        })
        print(f"{'escrito ' if cambiado else 'igual   '} {ruta.relative_to(RAIZ)}  {len(filas)} filas, {len(cols)} columnas")

    nuevo = {"generado_por": "scripts/csv/generar_csv.py", "licencia": "CC BY 4.0", "datasets": salida}
    texto = json.dumps(nuevo, ensure_ascii=False, indent=1) + "\n"
    if not CATALOGO_JSON.exists() or CATALOGO_JSON.read_text(encoding="utf-8") != texto:
        CATALOGO_JSON.write_text(texto, encoding="utf-8")

    # CSV que ya no están en el catálogo
    vivos = {f"{d['archivo']}.csv" for d in CATALOGO}
    for p in SALIDA.glob("*.csv"):
        if p.name not in vivos:
            p.unlink()
            print("borrado ", p.relative_to(RAIZ))


if __name__ == "__main__":
    main()
