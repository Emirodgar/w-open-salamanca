#!/usr/bin/env python3
"""Genera las fichas de barrio (/barrios/<slug>) a partir de datos que ya
publica el portal. Solo usa la librería estándar.

Uso (desde la raíz del repo):
    python3 scripts/barrios/generar_fichas_barrios.py

Escribe, por cada barrio con 100 habitantes o más:
  - _data/barrios/<slug>.json        datos de la ficha (fuente única)
  - barrios/<slug>.html              página (layout: barrio)
  - barrios/<slug>-json.json         descarga en /barrios/<slug>.json
y además _data/barrios_indice.json para el índice /barrios.

Fuentes (todas ya en el portal):
  - barrios-poblacion.json: población, edades, sexo, superficie y límites
    (capa de indicadores por barrio de la IDE municipal, sin año declarado).
  - renta-barrios-ine-2024.json: renta neta media por persona 2024 (INE ADRH),
    agregada de secciones censales a barrios; renta-salamanca-ine.json para
    la media de la ciudad.
  - centros-educativos-salamanca.json (Junta de CyL), centros-salud.json
    (Sacyl), servicios-proximidad-salamanca.json (parques y bibliotecas de la
    IDE) y paradas-bus.json (paradas del autobús urbano).

No incluye el precio de la vivienda: el que tiene el portal no está verificado.
"""
import json
import math
import re
import shutil
import unicodedata
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
MIN_HAB = 100           # por debajo no hay barrio residencial que describir
VECINO_M = 60           # dos barrios son vecinos si sus límites se acercan a menos de esto
MESES = ["enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto",
         "septiembre", "octubre", "noviembre", "diciembre"]


def carga(n):
    return json.loads((ROOT / n).read_text(encoding="utf-8"))


def slug(s):
    s = unicodedata.normalize("NFD", s)
    s = "".join(c for c in s if unicodedata.category(c) != "Mn").lower()
    return re.sub(r"[^a-z0-9]+", "-", s).strip("-")


def miles(n):
    return f"{round(n):,}".replace(",", ".")


def dec(n, d=1):
    return f"{n:.{d}f}".replace(".", ",")


def metros(a, b):
    r = 6371000
    p1, p2 = math.radians(a[0]), math.radians(b[0])
    dp, dl = p2 - p1, math.radians(b[1] - a[1])
    h = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(h))


def pip(lat, lng, ring):
    ins, j = False, len(ring) - 1
    for i in range(len(ring)):
        yi, xi = ring[i]
        yj, xj = ring[j]
        if (yi > lat) != (yj > lat) and lng < (xj - xi) * (lat - yi) / (yj - yi) + xi:
            ins = not ins
        j = i
    return ins


def dentro(lat, lng, multi):
    return any(pip(lat, lng, poly[0]) and not any(pip(lat, lng, h) for h in poly[1:]) for poly in multi)


def centroide(multi):
    pts = [p for poly in multi for p in poly[0]]
    return (sum(p[0] for p in pts) / len(pts), sum(p[1] for p in pts) / len(pts))


def puesto(valor, valores, mayor_primero=True):
    orden = sorted(valores, reverse=mayor_primero)
    return orden.index(valor) + 1


def percentil(valor, valores, mayor_mejor=True):
    """Parte (0-100) de los demás barrios que quedan por detrás; los empates cuentan la mitad."""
    otros = list(valores)
    otros.remove(valor)
    peor = sum(1 for v in otros if (v < valor if mayor_mejor else v > valor))
    igual = sum(1 for v in otros if v == valor)
    return round(100 * (peor + igual / 2) / len(otros))


# Indicadores de la radiografía: (clave, etiqueta, mayor_mejor, texto del valor, enlace)
RADIOGRAFIA = [
    ("renta", "Renta por persona", True, lambda v: f"{miles(v)} €", "/renta-barrios"),
    ("lineas", "Autobús urbano", True, lambda v: f"{v} {'línea' if v == 1 else 'líneas'}", "/transporte-urbano-bus"),
    ("colegios", "Colegios e institutos", True, lambda v: f"{v} en el barrio", "/colegios-centros-educativos-salamanca"),
    ("salud_m", "Cercanía a un centro de salud", False, lambda v: f"{miles(v)} m", "/centros-salud-salamanca"),
    ("parques", "Parques", True, lambda v: f"{v} en el barrio", "/zonas-verdes"),
    ("pct_0_14", "Población joven (0-14 años)", True, lambda v: f"{dec(v)} %", "/poblacion-demografia"),
]


def radiografia(fichas):
    n = len(fichas)
    vals = {k: [f["_r"][k] for f in fichas if f["_r"].get(k) is not None] for k, *_ in RADIOGRAFIA}
    for f in fichas:
        filas = []
        for k, etiqueta, mayor, fmt, url in RADIOGRAFIA:
            v = f["_r"].get(k)
            if v is None:
                continue
            filas.append({"clave": k, "etiqueta": etiqueta, "valor": fmt(v),
                          "puesto": puesto(v, vals[k], mayor), "de": len(vals[k]),
                          "percentil": percentil(v, vals[k], mayor), "url": url})
        f["radiografia"] = {
            "indicadores": filas,
            "sobre_mediana": sum(1 for x in filas if x["percentil"] > 50),
            "nota": (f"Cada barra indica qué parte de los {n} barrios con ficha queda por detrás en ese indicador "
                     "(los empates cuentan la mitad). No hay nota global: cada indicador se lee por separado. "
                     "Los servicios se cuentan dentro del límite del barrio y la distancia al centro de salud se mide en línea recta."),
        }
        del f["_r"]


def main():
    pob = carga("barrios-poblacion.json")
    geo = dict((n, g) for n, g in pob["geo"])
    renta = carga("renta-barrios-ine-2024.json")
    renta_b = renta["barrios"]
    renta_ciudad = carga("renta-salamanca-ine.json")["renta"]["Renta neta media por persona"]["2024"]
    educ = carga("centros-educativos-salamanca.json")["centros"]
    salud = carga("centros-salud.json")["centros"]
    prox = carga("servicios-proximidad-salamanca.json")["servicios"]
    paradas = carga("paradas-bus.json")

    tot = {k: 0 for k in ("hab", "h0", "h15", "h65", "muj")}
    for _, hab, h0, h15, h65, _, muj, _ in pob["barrios"]:
        tot["hab"] += hab; tot["h0"] += h0; tot["h15"] += h15; tot["h65"] += h65; tot["muj"] += muj
    ciudad = {
        "habitantes": tot["hab"],
        "pct_0_14": round(100 * tot["h0"] / tot["hab"], 1),
        "pct_65": round(100 * tot["h65"] / tot["hab"], 1),
        "pct_mujeres": round(100 * tot["muj"] / tot["hab"], 1),
        "renta_2024": round(renta_ciudad),
    }

    filas = [b for b in pob["barrios"] if b[1] >= MIN_HAB]
    excluidos = sorted(b[0] for b in pob["barrios"] if b[1] < MIN_HAB)
    n = len(filas)
    v_hab = [b[1] for b in filas]
    v_dens = [round(b[1] / b[7]) for b in filas if b[7] > 0.05]
    v_65 = [round(100 * b[4] / b[1], 1) for b in filas]
    v_renta = [renta_b[b[0]]["renta_neta_media_persona"] for b in filas if b[0] in renta_b]

    # Vecinos: vértices de ambos límites a menos de VECINO_M metros
    verts = {b[0]: [p for poly in geo[b[0]] for p in poly[0]] for b in filas}
    vecinos = {b[0]: set() for b in filas}
    nombres = list(verts)
    for i, a in enumerate(nombres):
        for b in nombres[i + 1:]:
            if any(metros(p, q) < VECINO_M for p in verts[a][::2] for q in verts[b][::2]
                   if abs(p[0] - q[0]) < 0.001 and abs(p[1] - q[1]) < 0.0013):
                vecinos[a].add(b); vecinos[b].add(a)

    hoy = date.today()
    hoy_txt = f"{hoy.day} de {MESES[hoy.month - 1]} de {hoy.year}"
    dir_data = ROOT / "_data" / "barrios"
    dir_pag = ROOT / "barrios"
    for d in (dir_data, dir_pag):
        if d.exists():
            shutil.rmtree(d)
        d.mkdir(parents=True)

    indice = []
    fichas = []
    for nombre, hab, h0, h15, h65, hom, muj, km2 in filas:
        s = slug(nombre)
        multi = geo[nombre]
        c = centroide(multi)
        dens = round(hab / km2) if km2 > 0.05 else None
        p65 = round(100 * h65 / hab, 1)
        p0 = round(100 * h0 / hab, 1)

        colegios = [{"nombre": e["nombre"], "titularidad": e["titularidad"], "etapas": e["etapas"],
                     "direccion": e["direccion"], "lat": e["lat"], "lng": e["lon"]}
                    for e in educ if e.get("lat") and dentro(e["lat"], e["lon"], multi)]
        salud_d = [{"nombre": x["nombre"], "lat": x["lat"], "lng": x["lng"]}
                   for x in salud if dentro(x["lat"], x["lng"], multi)]
        cerc = min(salud, key=lambda x: metros(c, (x["lat"], x["lng"])))
        parques = [{"nombre": x[1], "lat": x[2], "lng": x[3]} for x in prox
                   if x[0] == "parque" and dentro(x[2], x[3], multi)]
        biblios = [{"nombre": x[1], "lat": x[2], "lng": x[3]} for x in prox
                   if x[0] == "biblioteca" and dentro(x[2], x[3], multi)]
        par = [p for p in paradas if dentro(p[3], p[4], multi)]
        lineas = sorted({l for p in par for l in p[1]}, key=lambda l: (len(l), l))
        lineas = [{"linea": l, "url": f"/linea-{l}-autobus-salamanca"
                   if (ROOT / f"linea-{l}-autobus-salamanca.html").exists() else None} for l in lineas]

        r = renta_b.get(nombre)
        renta_info = None
        if r:
            rv = r["renta_neta_media_persona"]
            renta_info = {
                "valor": rv,
                "puesto": puesto(rv, v_renta),
                "de": len(v_renta),
                "vs_ciudad_pct": round(100 * (rv - renta_ciudad) / renta_ciudad, 1),
                "secciones": r["secciones_censales"],
            }

        # Resumen: frase de respuesta directa, solo con cifras de la ficha
        ph = puesto(hab, v_hab)
        orden_txt = "el más poblado" if ph == 1 else f"el {ph}.º más poblado"
        partes = [f"{nombre} es un barrio de Salamanca con {miles(hab)} habitantes según la capa de indicadores por barrio de la IDE municipal, {orden_txt} de los {n} barrios con ficha."]
        comp65 = "por encima" if p65 > ciudad["pct_65"] else "por debajo"
        partes.append(f"El {dec(p65)} % de sus vecinos tiene 65 años o más, {comp65} del {dec(ciudad['pct_65'])} % del conjunto de la ciudad.")
        if renta_info:
            comp = "más" if renta_info["vs_ciudad_pct"] > 0 else "menos"
            partes.append(f"Su renta neta media por persona fue de {miles(renta_info['valor'])} euros en 2024 (INE), un {dec(abs(renta_info['vs_ciudad_pct']))} % {comp} que la media de la ciudad.")
        resumen = " ".join(partes)

        # Textos ya formateados (miles con punto, decimales con coma) para el layout
        txt_pob = (f"{nombre} tiene {miles(hab)} habitantes: {miles(muj)} mujeres y {miles(hom)} hombres. "
                   f"Es {orden_txt} de los {n} barrios con ficha y "
                   + ("el que tiene más peso de mayores de 65 años." if puesto(p65, v_65) == 1 else f"el {puesto(p65, v_65)}.º con más peso de mayores de 65 años."))
        if dens:
            txt_pob += f" Con unos {dec(km2, 2)} km², su densidad ronda los {miles(dens)} habitantes por km²."
        leyenda = {
            "p0": dec(p0), "p15": dec(round(100 * h15 / hab, 1)), "p65": dec(p65),
            "c0": dec(ciudad["pct_0_14"]), "c65": dec(ciudad["pct_65"]),
        }
        txt_renta = None
        if renta_info:
            signo = "+" if renta_info["vs_ciudad_pct"] > 0 else "−"
            txt_renta = (f"La renta neta media por persona de {nombre} fue de <b>{miles(renta_info['valor'])} euros</b> en 2024, "
                         f"frente a los {miles(renta_ciudad)} euros del conjunto de la ciudad ({signo}{dec(abs(renta_info['vs_ciudad_pct']))} %). "
                         f"Ocupa el puesto {renta_info['puesto']} de {renta_info['de']} barrios.")

        rapida = [
            {"k": "Habitantes", "v": f"{miles(hab)} ({puesto(hab, v_hab)}.º de {n})"},
            {"k": "Superficie", "v": f"{dec(km2, 2)} km² (aproximada)"},
        ]
        if dens:
            rapida.append({"k": "Densidad", "v": f"{miles(dens)} hab./km² ({puesto(dens, v_dens)}.º de {len(v_dens)})"})
        rapida += [
            {"k": "Menores de 15 años", "v": f"{dec(p0)} % (ciudad: {dec(ciudad['pct_0_14'])} %)"},
            {"k": "65 años o más", "v": f"{dec(p65)} % (ciudad: {dec(ciudad['pct_65'])} %)"},
        ]
        if renta_info:
            rapida.append({"k": "Renta neta media por persona (2024)", "v": f"{miles(renta_info['valor'])} € ({renta_info['puesto']}.º de {renta_info['de']})"})
        rapida.append({"k": "Barrios vecinos", "v": ", ".join(sorted(vecinos[nombre])) or "—"})

        ficha = {
            "slug": s,
            "nombre": nombre,
            "url_canonica": f"https://opensalamanca.es/barrios/{s}",
            "actualizado": hoy.isoformat(),
            "actualizado_texto": hoy_txt,
            "resumen": resumen,
            "rapida": rapida,
            "poblacion": {
                "habitantes": hab, "hombres": hom, "mujeres": muj,
                "edad_0_14": h0, "edad_15_64": h15, "edad_65_mas": h65,
                "pct_0_14": p0, "pct_15_64": round(100 * h15 / hab, 1), "pct_65": p65,
                "pct_mujeres": round(100 * muj / hab, 1),
                "km2": km2, "densidad": dens,
                "puesto_habitantes": puesto(hab, v_hab),
                "puesto_envejecimiento": puesto(p65, v_65),
                "de": n,
            },
            "ciudad": ciudad,
            "renta": renta_info,
            "textos": {"poblacion": txt_pob, "renta": txt_renta, "leyenda": leyenda},
            "servicios": {
                "colegios": colegios,
                "centros_salud": salud_d,
                "centro_salud_cercano": {"nombre": cerc["nombre"], "metros": miles(round(metros(c, (cerc["lat"], cerc["lng"])), -1))},
                "parques": parques,
                "bibliotecas": biblios,
                "paradas_bus": len(par),
                "lineas_bus": lineas,
            },
            "vecinos": [{"nombre": v, "slug": slug(v)} for v in sorted(vecinos[nombre])],
            "centro": [round(c[0], 5), round(c[1], 5)],
            "limite": multi,
            "_r": {"renta": renta_info["valor"] if renta_info else None, "lineas": len(lineas),
                   "colegios": len(colegios), "salud_m": round(metros(c, (cerc["lat"], cerc["lng"])), -1),
                   "parques": len(parques), "pct_0_14": p0},
            "fuentes": [
                {"dato": "Población, edades, sexo, superficie y límites", "fuente": "Capa de indicadores por barrio de la IDE del Ayuntamiento de Salamanca (no indica el año)", "url": "https://ide.aytosalamanca.es", "pagina": "/poblacion-demografia"},
                {"dato": "Renta neta media por persona", "fuente": renta["metadata"]["fuente"], "url": renta["metadata"]["fuente_url"], "pagina": "/renta-barrios"},
                {"dato": "Colegios e institutos", "fuente": "Directorio de centros docentes, datos abiertos de la Junta de Castilla y León", "url": "https://analisis.datosabiertos.jcyl.es/explore/dataset/directorio-de-centros-docentes/", "pagina": "/colegios-centros-educativos-salamanca"},
                {"dato": "Centros de salud", "fuente": "Sacyl (centros de salud públicos de atención primaria)", "url": "https://www.saludcastillayleon.es", "pagina": "/centros-salud-salamanca"},
                {"dato": "Parques y bibliotecas", "fuente": "Capas «Parques y jardines» y «Bibliotecas» de la IDE municipal", "url": "https://ide.aytosalamanca.es", "pagina": "/ciudad-15-minutos-salamanca"},
                {"dato": "Paradas y líneas de autobús", "fuente": "Paradas del autobús urbano de Salamanca publicadas en el portal", "url": None, "pagina": "/transporte-urbano-bus"},
            ],
            "limitaciones": [
                "Los límites de barrio son los de la capa de la IDE municipal y no coinciden exactamente con las secciones censales, por eso la renta es una aproximación (ver /renta-barrios).",
                "La capa de población no indica el año y su total (143.660) queda por debajo del padrón más reciente: las proporciones son orientativas.",
                "Los servicios se cuentan si su punto cae dentro del límite del barrio; uno situado justo al otro lado de la calle cuenta para el barrio vecino.",
                "El centro de salud «más cercano» se mide en línea recta desde el centro aproximado del barrio; no indica qué centro le corresponde por zona básica de salud.",
                "No se incluye el precio de la vivienda: el disponible en el portal no tiene fuente verificada.",
            ],
        }
        fichas.append(ficha)

        desc = (f"Ficha del barrio {nombre} de Salamanca: {miles(hab)} habitantes, edad, densidad"
                + (", renta media" if renta_info else "") + ", colegios, centros de salud, parques y autobús, con la fuente de cada dato")
        (dir_pag / f"{s}.html").write_text(f"""---
layout: barrio
slug: {s}
title: "{nombre} (Salamanca): población, renta y servicios del barrio"
seo_title: "{nombre}, barrio de Salamanca: población y renta"
description: "{desc}"
date: {hoy.strftime('%d-%m-%Y')}
modified: {hoy.strftime('%d-%m-%Y')}
folder: Demografia
parent_url: /barrios
parent_title: Barrios de Salamanca
permalink: barrios/{s}
dataset_name: "Ficha de datos del barrio {nombre} (Salamanca)"
dataset_source: "Ayuntamiento de Salamanca (IDE), INE, Junta de Castilla y León y Sacyl"
dataset_source_url: https://ide.aytosalamanca.es
dataset_files:
  - barrios/{s}.json
---
""", encoding="utf-8")
        (dir_pag / f"{s}-json.json").write_text(
            f'---\npermalink: barrios/{s}.json\nsitemap: false\n---\n{{{{ site.data.barrios["{s}"] | jsonify }}}}\n', encoding="utf-8")

        indice.append({
            "nombre": nombre, "slug": s, "habitantes": hab, "densidad": dens,
            "pct_65": p65, "pct_0_14": p0,
            "renta": renta_info["valor"] if renta_info else None,
            "colegios": len(colegios), "parques": len(parques), "paradas": len(par),
            "km2": km2, "centros_salud": len(salud_d), "bibliotecas": len(biblios),
            "lineas": len(lineas), "salud_cercano_m": round(metros(c, (cerc["lat"], cerc["lng"])), -1),
            "renta_vs_ciudad_pct": renta_info["vs_ciudad_pct"] if renta_info else None,
            "puesto_renta": renta_info["puesto"] if renta_info else None,
            "limite": multi,
        })

    radiografia(fichas)
    for ficha in fichas:
        (dir_data / f"{ficha['slug']}.json").write_text(json.dumps(ficha, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")

    indice.sort(key=lambda x: x["nombre"])
    (ROOT / "_data" / "barrios_indice.json").write_text(json.dumps({
        "generado": hoy.isoformat(),
        "ciudad": ciudad,
        "excluidos": excluidos,
        "barrios": indice,
    }, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(f"{len(indice)} fichas; sin ficha (menos de {MIN_HAB} hab.): {', '.join(excluidos)}")


if __name__ == "__main__":
    main()
