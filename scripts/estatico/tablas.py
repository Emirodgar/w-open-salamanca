#!/usr/bin/env python3
"""Tablas HTML estáticas para las páginas que pintan sus datos solo con JavaScript.

Los rastreadores de los asistentes de IA (GPTBot, ClaudeBot, PerplexityBot…)
no ejecutan JavaScript: sin esto ven esas páginas vacías. Para cada página se
genera _includes/estatico/<pagina>.html con los mismos datos que carga el JS, en
tablas normales. El layout default las incluye, plegadas en un <details>, cuando
la página declara `tabla_estatica: <pagina>` en su front matter.

Uso (desde la raíz del repo; solo librería estándar):
    python3 scripts/estatico/tablas.py
"""
import html
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SALIDA = ROOT / "_includes/estatico"


def leer(nombre):
    return json.loads((ROOT / nombre).read_text(encoding="utf-8"))


def n(x, dec=0):
    """Número en formato español: 1.234.567,8"""
    if x is None or x == "":
        return ""
    s = f"{x:,.{dec}f}"
    return s.replace(",", "·").replace(".", ",").replace("·", ".")


def e(x):
    return html.escape("" if x is None else str(x))


def tabla(titulo, cabecera, filas, numericas=(), nota=None):
    """cabecera: lista de textos; filas: listas de celdas ya escapadas; numericas: índices alineados a la derecha."""
    out = [f'<h3 class="datos-tabla-h">{e(titulo)}</h3>', '<div class="datos-tabla-scroll"><table class="data-table">',
           "<thead><tr>" + "".join('<th scope="col"' + (' class="numeric"' if i in numericas else "") + f">{e(c)}</th>"
                                  for i, c in enumerate(cabecera)) + "</tr></thead><tbody>"]
    for f in filas:
        celdas = []
        for i, c in enumerate(f):
            tag = "th" if i == 0 else "td"
            attrs = ' scope="row"' if i == 0 else ""
            if i in numericas:
                attrs += ' class="numeric"'
            celdas.append(f"<{tag}{attrs}>{c}</{tag}>")
        out.append("<tr>" + "".join(celdas) + "</tr>")
    out.append("</tbody></table></div>")
    if nota:
        out.append(f'<p class="datos-tabla-nota">{nota}</p>')
    return "\n".join(out)


def guardar(pagina, bloques, filas_total):
    SALIDA.mkdir(parents=True, exist_ok=True)
    resumen = f"Ver los datos en tabla ({n(filas_total)} filas)"
    # {% raw %}: ningún texto de los datos debe interpretarse como Liquid
    contenido = (f'{{% raw %}}<details class="datos-tabla">\n<summary>{resumen}</summary>\n'
                 + "\n".join(bloques) + "\n</details>{% endraw %}\n")
    (SALIDA / f"{pagina}.html").write_text(
        "{%- comment -%} Generado por scripts/estatico/tablas.py a partir de los JSON de la página. No editar a mano. {%- endcomment -%}\n"
        + contenido, encoding="utf-8")
    return pagina


# ------------------------------------------------------------------ presupuestos

CAP_GASTOS = [("personal", "Personal"), ("bienes_servicios", "Bienes y servicios"), ("financieros", "Gastos financieros"),
              ("transf_corrientes", "Transferencias corrientes"), ("inversiones", "Inversiones"),
              ("transf_capital", "Transferencias de capital"), ("pasivos_fin", "Amortización de deuda")]


def presupuestos():
    p = leer("presupuestos-salamanca.json")
    anios = p["anios"]
    fuente = e(p["fuente"])
    hechas = []

    # Evolución: ingresos y gastos liquidados por año
    filas = []
    for y, d in sorted(anios.items()):
        pob = d.get("poblacion") or 0
        filas.append([y, n(pob), n(d["total_ingresos"] / 1e6, 1), n(d["total_gastos"] / 1e6, 1),
                      n(d["total_gastos"] / pob) if pob else "", n(d["gastos"].get("inversiones", 0) / 1e6, 1)])
    t_evol = tabla("Presupuesto liquidado del Ayuntamiento de Salamanca por año",
                   ["Año", "Población", "Ingresos (M€)", "Gastos (M€)", "Gasto por habitante (€)", "Inversiones (M€)"],
                   filas, numericas=(1, 2, 3, 4, 5), nota=f"Euros corrientes, presupuesto consolidado, derechos y obligaciones reconocidas netas. Fuente: {fuente}")
    hechas.append(guardar("presupuestos-salamanca-evolucion", [t_evol], len(filas)))

    # Ejecución: inicial frente a liquidado
    filas = []
    for y, d in sorted(anios.items()):
        ini = d.get("inicial")
        if not ini:
            continue
        g_i, g_l = ini["total_gastos"], d["total_gastos"]
        inv_i, inv_l = ini["gastos"].get("inversiones", 0), d["gastos"].get("inversiones", 0)
        filas.append([y, n(g_i / 1e6, 1), n(g_l / 1e6, 1), n(100 * g_l / g_i, 1) if g_i else "",
                      n(inv_i / 1e6, 1), n(inv_l / 1e6, 1), n(100 * inv_l / inv_i, 1) if inv_i else ""])
    t_ejec = tabla("Presupuesto inicial frente a gasto liquidado",
                   ["Año", "Gasto inicial (M€)", "Gasto liquidado (M€)", "Liquidado / inicial (%)",
                    "Inversión inicial (M€)", "Inversión liquidada (M€)", "Inversión liquidada / inicial (%)"],
                   filas, numericas=(1, 2, 3, 4, 5, 6),
                   nota=f"Inicial: créditos aprobados antes de modificaciones. Liquidado: obligaciones reconocidas netas. Fuente: {fuente}")
    ultimo = max(anios)
    d = anios[ultimo]
    filas_cap = [[e(nombre), n(d["gastos"].get(k, 0) / 1e6, 1), n(100 * d["gastos"].get(k, 0) / d["total_gastos"], 1)]
                 for k, nombre in CAP_GASTOS]
    t_cap = tabla(f"Gasto liquidado por capítulo en {ultimo}", ["Capítulo", "Millones de euros", "% del gasto"],
                  filas_cap, numericas=(1, 2), nota=f"Fuente: {fuente}")
    hechas.append(guardar("presupuestos-salamanca-ejecucion", [t_ejec, t_cap], len(filas) + len(filas_cap)))

    # Reparto por políticas de gasto (último año)
    pol = d.get("politicas") or {}
    pob = d.get("poblacion") or 1
    filas_pol = sorted(([e(p["politicas"].get(k, k)), n(v[0] / 1e6, 1), n(v[0] / pob), n(100 * v[0] / d["total_gastos"], 1)]
                        for k, v in pol.items()), key=lambda f: -float(f[1].replace(".", "").replace(",", ".")))
    t_pol = tabla(f"En qué gastó el Ayuntamiento de Salamanca en {ultimo}, por política de gasto",
                  ["Política de gasto", "Millones de euros", "Euros por habitante", "% del gasto"],
                  filas_pol, numericas=(1, 2, 3), nota=f"{e(p.get('nota_politicas', ''))} Población: {n(pob)} habitantes.")
    hechas.append(guardar("reparte-presupuesto-ayuntamiento-salamanca", [t_pol], len(filas_pol)))
    hechas.append(guardar("tus-impuestos-ayuntamiento-salamanca", [t_pol, t_cap], len(filas_pol) + len(filas_cap)))

    # Comparativa con las demás capitales de Castilla y León
    c = leer("presupuestos-ciudades.json")
    cyl = ("05", "09", "24", "34", "37", "40", "42", "47", "49")
    capitales = {"05019", "09059", "24089", "34120", "37274", "40194", "42173", "47186", "49275"}
    idx = len(c["anios"]) - 1
    anio = c["anios"][idx]
    filas = []
    for cod, ci in c["ciudades"].items():
        if cod[:2] not in cyl:
            continue
        pob, tot = ci["pob"][idx], ci["tot"][idx]
        if not pob or not tot:
            continue
        nombre = ci["n"] + (" (capital)" if cod in capitales else "")
        filas.append((tot / pob, [e(nombre), n(pob), n(tot / 1e6, 1), n(tot / pob)]))
    filas = [f for _, f in sorted(filas, key=lambda x: -x[0])]
    t_cmp = tabla(f"Gasto liquidado por habitante en {anio}: municipios de Castilla y León incluidos en la comparativa",
                  ["Municipio", "Población", "Gasto (M€)", "Gasto por habitante (€)"], filas, numericas=(1, 2, 3),
                  nota=f"Fuente: {e(c['fuente'])}")
    hechas.append(guardar("presupuestos-salamanca-comparativa", [t_cmp], len(filas)))
    return hechas


# ------------------------------------------------------------------ elecciones

def elecciones():
    bloques, total = [], 0
    for archivo in ("elecciones/municipales-2023-05.json", "elecciones/generales-2026-11.json"):
        el = leer(archivo)
        filas = []
        for ine, m in sorted(el["municipios"].items(), key=lambda kv: kv[1]["nombre"]):
            res = sorted(m.get("resultados") or [], key=lambda r: -r["votos"])
            validos = sum(r["votos"] for r in res) + (m.get("blancos") or 0)
            part = 100 * m["votantes"] / m["censo"] if m.get("censo") else None
            g1 = res[0] if res else None
            g2 = res[1] if len(res) > 1 else None
            filas.append([f'<a href="/id/municipio/{ine}">{e(m["nombre"])}</a>', ine, n(m.get("censo")), n(part, 1),
                          e(g1["siglas"]) if g1 else "", n(100 * g1["votos"] / validos, 1) if g1 and validos else "",
                          e(g2["siglas"]) if g2 else "", n(100 * g2["votos"] / validos, 1) if g2 and validos else ""])
        nota = f"Porcentajes sobre votos válidos. Fuente: {e(el['fuente'])}"
        if el.get("provisional"):
            nota = "Resultados provisionales del escrutinio. " + nota
        bloques.append(tabla(f"{el['etiqueta']}: resultado en cada municipio de la provincia",
                             ["Municipio", "Código INE", "Censo", "Participación (%)", "1.ª lista", "%", "2.ª lista", "%"],
                             filas, numericas=(2, 3, 5, 7), nota=nota))
        total += len(filas)
    return [guardar("elecciones-municipios-salamanca", bloques, total)]


# ------------------------------------------------------------------ equipamientos

def equipamientos():
    hechas = []
    cs = leer("centros-salud.json")
    filas = [[e(c["nombre"]), e(c.get("zona_basica")), e(c.get("direccion")), e(c.get("telefono"))] for c in cs["centros"]]
    hechas.append(guardar("centros-salud-salamanca", [tabla(
        "Centros de salud públicos de Salamanca capital", ["Centro", "Zona básica de salud", "Dirección", "Teléfono"], filas,
        nota=f"Elaborado el {e(cs['metadata'].get('fecha_elaboracion'))}. {e(cs['metadata'].get('metodologia'))}")], len(filas)))

    ho = leer("hospitales-salamanca.json")
    filas = [[e(h["nombre_oficial"]), e(h.get("titularidad")), e(h.get("direccion")), e(h.get("año_apertura")),
              e(h.get("funcion_actual"))] for h in ho["hospitales"]]
    hechas.append(guardar("hospitales-salamanca", [tabla(
        "Hospitales de la ciudad de Salamanca", ["Hospital", "Titularidad", "Dirección", "Apertura", "Función"], filas,
        nota=e(ho["metadata"].get("metodologia")))], len(filas)))

    ce = leer("centros-educativos-salamanca.json")
    filas = [[e(c["nombre"]), e(c.get("titularidad")), e(", ".join(c.get("etapas") or [])), e(c.get("direccion")),
              e(c.get("telefono")), e(c.get("codigo_centro"))] for c in sorted(ce["centros"], key=lambda c: c["nombre"])]
    hechas.append(guardar("listado-colegios-salamanca", [tabla(
        f"Centros educativos no universitarios de Salamanca capital ({len(filas)})",
        ["Centro", "Titularidad", "Etapas", "Dirección", "Teléfono", "Código de centro"], filas,
        nota=e(ce["metadata"].get("notas")))], len(filas)))

    mu = leer("museos-salamanca.json")
    filas = [[e(m["nombre_oficial"]), e(m.get("municipio", "Salamanca")), e(m.get("tematica")), e(m.get("direccion")),
              e(m.get("titularidad"))] for m in mu["capital"] + mu["provincia"]]
    hechas.append(guardar("museos-salamanca", [tabla(
        "Museos de la ciudad y la provincia de Salamanca", ["Museo", "Municipio", "Temática", "Dirección", "Titularidad"],
        filas, nota=e(mu["metadata"].get("metodologia")))], len(filas)))

    ru = leer("rutas-senderismo-salamanca.json")
    filas = [[e(r["nombre"]), e(r.get("comarca")), e(r.get("municipio_inicio")), e(r.get("distancia_km_aprox")),
              e(r.get("desnivel_m_aprox")), e(r.get("dificultad")), e(r.get("duracion_aprox")), e(r.get("senalizacion"))]
             for r in ru["rutas"]]
    hechas.append(guardar("rutas-senderismo-salamanca", [tabla(
        "Rutas de senderismo de la provincia de Salamanca",
        ["Ruta", "Comarca", "Inicio", "Distancia", "Desnivel", "Dificultad", "Duración", "Señalización"], filas,
        nota="Distancias, desniveles y duraciones aproximadas; ver las fuentes en la página.")], len(filas)))

    li = leer("lineas-autobus.json")
    filas = [[e(f"Línea {l['id']}"), e(l["nombre"]), e(l.get("trayecto")), n(len(l.get("paradas") or []))] for l in li]
    hechas.append(guardar("cobertura-autobus-urbano-salamanca", [tabla(
        "Líneas del autobús urbano de Salamanca", ["Línea", "Nombre", "Trayecto", "Paradas"], filas, numericas=(3,))],
        len(filas)))
    return hechas


# ------------------------------------------------------------------ política

def concejales():
    c = leer("concejales-salamanca.json")
    m = c["mandatos"][-1]
    filas = [[e(x["nombre"]), e(x.get("partido")), e(", ".join(x.get("cargos") or [])), e(x.get("periodo"))]
             for x in m["concejales"]]
    r = m["resultado_electoral"]
    reparto = ", ".join(f"{e(k)} {v}" for k, v in r["reparto"].items())
    t = tabla(f"Concejales del Ayuntamiento de Salamanca, mandato {m['id']}", ["Concejal", "Partido", "Cargos", "Periodo"],
              filas, nota=f"Elecciones del {e(r['fecha_eleccion'])}: {r['escanos_totales']} concejales ({reparto}). {e(m.get('nota') or '')}")
    return [guardar("concejales-ayuntamiento-salamanca", [t], len(filas))]


# ------------------------------------------------------------------ edificios

def edificios():
    d = leer("edificios-salamanca.json")
    t0 = d["totales"]
    filas = []
    for b in sorted(d["barrios"], key=lambda b: b["barrio"]):
        filas.append([e(b["barrio"]), n(b["edificios"]), n(b["viviendas"]), e(b.get("anio_mediano")),
                      n(b.get("pct_antes_1960"), 1), n(b.get("plantas_media"), 1), e(b.get("plantas_max")),
                      n(b["inundacion"]["T100"]["viviendas"]), n(b["inundacion"]["T500"]["viviendas"])])
    t = tabla("Edificios por barrio: antigüedad, altura y zonas inundables",
              ["Barrio", "Edificios", "Viviendas", "Año mediano", "% anteriores a 1960", "Plantas (media)",
               "Plantas (máx.)", "Viviendas en zona T100", "Viviendas en zona T500"], filas,
              numericas=(1, 2, 3, 4, 5, 6, 7, 8),
              nota=f"Total: {n(t0['edificios'])} edificios y {n(t0['viviendas'])} viviendas; año mediano {t0['anio_mediano']}. "
                   f"T100 y T500: zonas inundables con periodo de retorno de 100 y 500 años. Fuentes: {e(d['fuente']['edificios'])}; {e(d['fuente']['inundacion'])}.")
    dec = tabla("Edificios y viviendas por década de construcción", ["Década", "Edificios", "Viviendas"],
                [[e(x["decada"]), n(x["edificios"]), n(x["viviendas"])] for x in d["decadas"]], numericas=(1, 2))
    return [guardar("edificios-salamanca", [t, dec], len(filas) + len(d["decadas"]))]


# ------------------------------------------------------------------ simulador 2050 y coste de vida

def salamanca_2050():
    d = leer("salamanca-2050.json")
    filas = []
    for clave in ("ciudad", "provincia"):
        a = d["ambitos"][clave]
        tot = [h + m for h, m in zip(a["base"]["H"], a["base"]["M"])]
        t = sum(tot)
        g0, g1, g2 = sum(tot[:15]), sum(tot[15:65]), sum(tot[65:])
        filas.append([e(a["nombre"]), n(t), n(100 * g0 / t, 1), n(100 * g1 / t, 1), n(100 * g2 / t, 1),
                      n(100 * sum(tot[80:]) / t, 1), e(a["base_anio"])])
    t1 = tabla("Población de partida del simulador por grandes grupos de edad",
               ["Ámbito", "Habitantes", "% 0-14 años", "% 15-64 años", "% 65 o más", "% 80 o más", "Año"], filas,
               numericas=(1, 2, 3, 4, 5),
               nota="Población a 1 de enero. Fuente: INE, Censo anual de población y Estadística continua de población. Las proyecciones dependen de las hipótesis que elijas en el simulador.")
    r = d["residencias"]
    t2 = tabla("Otros datos de partida", ["Dato", "Valor", "Fuente"], [
        ["Plazas en residencias de mayores (capital)", n(r["plazas"]), e(r["fuente"])],
        ["Paro registrado en la capital", n(d["paro"]["capital"]) + f" ({e(d['paro']['mes'])})", e(d["paro"]["fuente"])],
        ["Paro registrado en la provincia", n(d["paro"]["provincia"]), e(d["paro"]["fuente"])],
        ["Personas por hogar (capital)", n(d["hogar_ciudad"]["valor"], 1) + f" ({d['hogar_ciudad']['anio']})", "INE"],
    ], numericas=(1,))
    return [guardar("salamanca-2050", [t1, t2], len(filas) + 4)]


def coste_vida():
    d = leer("coste-vida-salamanca.json")
    al, g, b = d["alquiler"], d["gasto_epf_cyl"], d["autobus_2026"]
    filas = [
        ["Alquiler medio declarado", f"{n(al['renta_media_mensual_eur'])} €/mes ({al['anio']})", e(al["fuente"])],
        ["Alquiler medio por metro cuadrado", f"{n(al['renta_media_eur_m2_mes'], 1)} €/m² al mes", e(al["fuente"])],
        ["Superficie media de la vivienda alquilada", f"{n(al['superficie_media_m2'])} m²", e(al["fuente"])],
        ["Gasto medio por hogar en Castilla y León", f"{n(g['gasto_total_por_hogar'])} €/año ({g['anio']})", e(g["fuente"])],
        ["Gasto medio por persona en Castilla y León", f"{n(g['gasto_total_por_persona'])} €/año ({g['anio']})", e(g["fuente"])],
        ["Billete ordinario de autobús urbano", f"{n(b['billete_ordinario'], 2)} €", e(b["fuente"])],
        ["Abono mensual de autobús urbano", f"{n(b['abono_mensual'], 2)} €", e(b["fuente"])],
    ]
    t1 = tabla("Cifras de partida de la calculadora", ["Concepto", "Valor", "Fuente"], filas)
    nombres = {k: k[3:].replace("_", " ").capitalize() for k in g["por_persona"]}
    t2 = tabla(f"Gasto medio por persona y año en Castilla y León por grupo de gasto ({g['anio']})",
               ["Grupo de gasto", "Euros por persona y año"],
               [[e(nombres[k]), n(v)] for k, v in g["por_persona"].items()], numericas=(1,), nota=e(g["fuente"]))
    return [guardar("coste-vida-salamanca", [t1, t2], len(filas) + len(g["por_persona"]))]


def _tablas_contratacion(fichero, quien, entidades=False):
    d = leer(fichero)
    fuente = e(d["fuente"])
    filas = []
    for y, a in d["anios"].items():
        o, p = a["ofertas"], a["pyme"]
        filas.append([y, n(a["adjudicaciones"]), n(a["importe_sin_iva"] / 1e6, 2),
                      n(100 * o["una"] / o["con_dato"], 1) if o["con_dato"] else "", n(o["media"], 1) if o["media"] else "",
                      n(100 * p["n"] / p["con_dato"], 1) if p["con_dato"] else ""])
    t1 = tabla(f"Contratos adjudicados por {quien} por año",
               ["Año", "Adjudicaciones", "Importe (M€, sin IVA)", "Con una sola oferta (%)", "Ofertas por adjudicación (media)", "A pymes (%)"],
               filas, numericas=(1, 2, 3, 4, 5),
               nota=f"Sin contratos menores. Cada adjudicación es un contrato o un lote. Fuente: {fuente}")
    adj = [[f'<a href="{e(a["ficha"])}">{e(a["nombre"])}</a>' if a["ficha"] else e(a["nombre"]), n(a["contratos"]),
            n(a["importe_sin_iva"]), n(a["con_una_oferta"])] for a in d["adjudicatarios"][:25]]
    t2 = tabla("Empresas con mayor importe adjudicado", ["Empresa", "Contratos", "Importe (€, sin IVA)", "Con una sola oferta"],
               adj, numericas=(1, 2, 3))
    ult = [[e(c["fecha"])] + ([e(c["entidad"])] if entidades else []) +
           [f'<a href="{e(c["url"])}">{e(c["objeto"])}</a>', e(c["adjudicatario"]), e(c["procedimiento"]),
            n(c["ofertas"]) if c["ofertas"] else "", n(c["importe_sin_iva"]) if c["importe_sin_iva"] else ""]
           for c in d["contratos"][:100]]
    k = 1 if entidades else 0
    t3 = tabla(f"Últimas 100 adjudicaciones de {quien}",
               ["Fecha"] + (["Ayuntamiento"] if entidades else []) + ["Objeto", "Adjudicatario", "Procedimiento", "Ofertas", "Importe (€, sin IVA)"],
               ult, numericas=(4 + k, 5 + k), nota="La lista completa está en el CSV y el JSON de esta página.")
    tablas = [t1, t2, t3]
    total = len(filas) + len(adj) + len(ult)
    if entidades:
        ent = [[f'<a href="{e(x["ficha"])}">{e(x["entidad"])}</a>' if x["ficha"] else e(x["entidad"]), n(x["adjudicaciones"]),
                n(x["importe_sin_iva"]), n(100 * x["una_oferta"] / x["con_ofertas"], 1) if x["con_ofertas"] else ""]
               for x in d["entidades"]]
        tablas.insert(1, tabla("Adjudicaciones por ayuntamiento o mancomunidad",
                               ["Ayuntamiento o mancomunidad", "Adjudicaciones", "Importe (€, sin IVA)", "Con una sola oferta (%)"],
                               ent, numericas=(1, 2, 3)))
        total += len(ent)
    return tablas, total


def contratacion():
    t, n_ = _tablas_contratacion("contratacion-salamanca.json", "el Ayuntamiento de Salamanca")
    t2, n2 = _tablas_contratacion("contratacion-diputacion-salamanca.json", "la Diputación de Salamanca")
    t3, n3 = _tablas_contratacion("contratacion-municipios-salamanca.json",
                                  "los ayuntamientos y mancomunidades de la provincia", entidades=True)
    return [guardar("contratacion-licitaciones-publicas", t, n_),
            guardar("contratacion-diputacion-municipios-salamanca", t2 + t3, n2 + n3)]


def main():
    hechas = []
    for f in (presupuestos, elecciones, equipamientos, concejales, edificios, salamanca_2050, coste_vida, contratacion):
        hechas += f()
    print(f"{len(hechas)} tablas estáticas: " + ", ".join(hechas))


if __name__ == "__main__":
    main()
