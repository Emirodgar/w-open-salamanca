"""Edificios de Salamanca: antigüedad, altura y zonas inundables.

Fuentes
- Catastro, conjunto INSPIRE de edificios del municipio 37900 (Salamanca):
  https://www.catastro.hacienda.gob.es/INSPIRE/Buildings/37/37900-SALAMANCA/A.ES.SDGC.BU.37900.zip
  (building.gml: año de construcción, uso, viviendas; buildingpart.gml: plantas sobre rasante)
- Zonas inundables fluviales T10/T100/T500 del SNCZI (MITECO), servidas por el WMS INSPIRE del IGN/IDEE:
  https://servicios.idee.es/wms-inspire/riesgos-naturales/inundaciones
  Se descargan como imagen PNG de 2 m por píxel en EPSG:25830, en dos teselas por periodo:
  BBOX x0,4534800,x0+4800,4541600 con x0 = 269700 y 274500, WIDTH=2400, HEIGHT=3400.
  Nombres de fichero esperados: t10_0.png, t10_1.png, t100_0.png, ...

Uso
  python procesar_edificios.py <carpeta_gml> <carpeta_png> <carpeta_salida_web>

Salida
  edificios-salamanca.json        resumen (décadas, usos, plantas, barrios, inundación)
  edificios-salamanca-mapa.json   huellas simplificadas para el mapa de la publicación
  y añade métricas por barrio a barrios-metricas.json
"""
import json
import math
import re
import sys
import xml.etree.ElementTree as ET
from collections import Counter, defaultdict
from pathlib import Path

import numpy as np
from PIL import Image
from shapely import contains_xy
from shapely.geometry import Point, Polygon
from shapely.prepared import prep

NS = {
    "gml": "http://www.opengis.net/gml/3.2",
    "bu-core2d": "http://inspire.jrc.ec.europa.eu/schemas/bu-core2d/2.0",
    "bu-ext2d": "http://inspire.jrc.ec.europa.eu/schemas/bu-ext2d/2.0",
}
GML_ID = "{http://www.opengis.net/gml/3.2}id"
ANIO_ACTUAL = 2026
BUFFER_INUNDACION_M = 4  # la lámina de calado excluye la huella del edificio: se mira su entorno inmediato

USOS = {
    "1_residential": "Residencial",
    "2_agriculture": "Agrario",
    "3_industrial": "Industrial",
    "4_1_office": "Oficinas",
    "4_2_retail": "Comercial",
    "4_3_publicServices": "Servicios públicos",
}


def utm30_a_latlng(x, y):
    """ETRS89 / UTM 30N (EPSG:25830) a lat/lng (GRS80, equivalente a WGS84 a esta escala)."""
    a, f = 6378137.0, 1 / 298.257222101
    k0, e2 = 0.9996, f * (2 - f)
    ep2 = e2 / (1 - e2)
    x -= 500000.0
    m = y / k0
    mu = m / (a * (1 - e2 / 4 - 3 * e2**2 / 64 - 5 * e2**3 / 256))
    e1 = (1 - math.sqrt(1 - e2)) / (1 + math.sqrt(1 - e2))
    p1 = (mu + (3 * e1 / 2 - 27 * e1**3 / 32) * math.sin(2 * mu)
          + (21 * e1**2 / 16 - 55 * e1**4 / 32) * math.sin(4 * mu)
          + (151 * e1**3 / 96) * math.sin(6 * mu) + (1097 * e1**4 / 512) * math.sin(8 * mu))
    n1 = a / math.sqrt(1 - e2 * math.sin(p1) ** 2)
    t1 = math.tan(p1) ** 2
    c1 = ep2 * math.cos(p1) ** 2
    r1 = a * (1 - e2) / (1 - e2 * math.sin(p1) ** 2) ** 1.5
    d = x / (n1 * k0)
    lat = p1 - (n1 * math.tan(p1) / r1) * (
        d**2 / 2 - (5 + 3 * t1 + 10 * c1 - 4 * c1**2 - 9 * ep2) * d**4 / 24
        + (61 + 90 * t1 + 298 * c1 + 45 * t1**2 - 252 * ep2 - 3 * c1**2) * d**6 / 720)
    lng = (d - (1 + 2 * t1 + c1) * d**3 / 6
           + (5 - 2 * c1 + 28 * t1 - 3 * c1**2 + 8 * ep2 + 24 * t1**2) * d**5 / 120) / math.cos(p1)
    return math.degrees(lat), -3.0 + math.degrees(lng)


def texto(el, ruta):
    n = el.find(ruta, NS)
    return n.text.strip() if n is not None and n.text else None


def leer_plantas(ruta_partes):
    plantas = defaultdict(int)
    for _, el in ET.iterparse(ruta_partes, events=("end",)):
        if el.tag.endswith("}BuildingPart"):
            ref = el.get(GML_ID, "").replace("ES.SDGC.BU.", "").split("_part")[0]
            v = texto(el, "bu-ext2d:numberOfFloorsAboveGround")
            if v and v.isdigit():
                plantas[ref] = max(plantas[ref], int(v))
            el.clear()
    return plantas


def leer_edificios(ruta_edificios, plantas):
    edificios = []
    for _, el in ET.iterparse(ruta_edificios, events=("end",)):
        if not el.tag.endswith("}Building"):
            continue
        ref = el.get(GML_ID, "").replace("ES.SDGC.BU.", "")
        inicio = texto(el, ".//bu-core2d:beginning") or ""
        m = re.match(r"^(\d{4})-", inicio)
        anio = int(m.group(1)) if m else None
        if anio is not None and not (1000 <= anio <= ANIO_ACTUAL):
            anio = None
        uso = texto(el, "bu-ext2d:currentUse")
        viv = texto(el, "bu-ext2d:numberOfDwellings")
        poslist = el.find(".//gml:exterior//gml:posList", NS)
        if poslist is None:
            el.clear()
            continue
        nums = [float(v) for v in poslist.text.split()]
        anillo = list(zip(nums[0::2], nums[1::2]))
        poly = Polygon(anillo)
        if not poly.is_valid:
            poly = poly.buffer(0)
        edificios.append({
            "ref": ref,
            "anio": anio,
            "uso": USOS.get(uso),
            "viviendas": int(viv) if viv and viv.isdigit() else 0,
            "plantas": plantas.get(ref) or None,
            "poly": poly,
        })
        el.clear()
    return edificios


def cargar_inundacion(carpeta_png):
    """Devuelve, por periodo, una función que dice si un polígono UTM toca la lámina."""
    teselas = {}
    for T in (10, 100, 500):
        partes = []
        for i, x0 in enumerate((269700, 274500)):
            im = np.array(Image.open(Path(carpeta_png) / f"t{T}_{i}.png").convert("RGBA"))
            partes.append((x0, im[:, :, 3] > 0))
        teselas[T] = partes
    Y_TOP, RES = 4541600, 2.0

    def toca(poly, T):
        g = poly.buffer(BUFFER_INUNDACION_M)
        minx, miny, maxx, maxy = g.bounds
        for x0, mascara in teselas[T]:
            c0 = max(0, int((minx - x0) / RES)); c1 = min(mascara.shape[1] - 1, int((maxx - x0) / RES))
            r0 = max(0, int((Y_TOP - maxy) / RES)); r1 = min(mascara.shape[0] - 1, int((Y_TOP - miny) / RES))
            if c0 > c1 or r0 > r1:
                continue
            sub = mascara[r0:r1 + 1, c0:c1 + 1]
            if not sub.any():
                continue
            rr, cc = np.nonzero(sub)
            xs = x0 + (cc + c0 + 0.5) * RES
            ys = Y_TOP - (rr + r0 + 0.5) * RES
            if contains_xy(g, xs, ys).any():
                return True
        return False

    return toca


def decada(anio):
    return None if anio is None else (anio // 10) * 10


def main(carpeta_gml, carpeta_png, salida):
    carpeta_gml, salida = Path(carpeta_gml), Path(salida)
    plantas = leer_plantas(carpeta_gml / "A.ES.SDGC.BU.37900.buildingpart.gml")
    edificios = leer_edificios(carpeta_gml / "A.ES.SDGC.BU.37900.building.gml", plantas)
    toca = cargar_inundacion(carpeta_png)

    barrios = json.loads((salida / "barrios-salamanca.json").read_text(encoding="utf-8"))["barrios"]
    barrios_poly = [(b["nombre"], prep(Polygon([(lng, lat) for lat, lng in b["coordenadas"]]))) for b in barrios]

    for e in edificios:
        c = e["poly"].representative_point()
        e["lat"], e["lng"] = utm30_a_latlng(c.x, c.y)
        p = Point(e["lng"], e["lat"])
        e["barrio"] = next((n for n, bp in barrios_poly if bp.contains(p)), None)
        e["superficie"] = e["poly"].area
        # T500 contiene a T100 y T100 a T10: se guarda el periodo más frecuente que lo alcanza
        e["inund"] = None
        if toca(e["poly"], 500):
            e["inund"] = 500
            if toca(e["poly"], 100):
                e["inund"] = 100
                if toca(e["poly"], 10):
                    e["inund"] = 10

    # --- Resumen general ---
    con_anio = [e for e in edificios if e["anio"]]
    por_decada = Counter(decada(e["anio"]) for e in con_anio)
    viv_decada = Counter()
    for e in con_anio:
        viv_decada[decada(e["anio"])] += e["viviendas"]
    decadas = sorted(d for d in por_decada if d >= 1900)
    serie_decadas = [{"decada": "Antes de 1900", "edificios": sum(v for d, v in por_decada.items() if d < 1900),
                      "viviendas": sum(v for d, v in viv_decada.items() if d < 1900)}]
    serie_decadas += [{"decada": f"{d}s", "edificios": por_decada[d], "viviendas": viv_decada[d]} for d in decadas]

    redondos = sum(1 for e in con_anio if e["anio"] < 1960 and e["anio"] % 10 == 0)
    antes_1960 = sum(1 for e in con_anio if e["anio"] < 1960)

    con_plantas = [e for e in edificios if e["plantas"]]
    dist_plantas = Counter(min(e["plantas"], 10) for e in con_plantas)
    mas_altos = sorted(con_plantas, key=lambda e: -e["plantas"])[:10]

    def inund_resumen(sub):
        r = {}
        for T in (10, 100, 500):
            dentro = [e for e in sub if e["inund"] is not None and e["inund"] <= T]
            r[f"T{T}"] = {"edificios": len(dentro), "viviendas": sum(e["viviendas"] for e in dentro)}
        return r

    # --- Por barrio ---
    por_barrio = defaultdict(list)
    for e in edificios:
        if e["barrio"]:
            por_barrio[e["barrio"]].append(e)
    tabla_barrios = []
    for nombre, sub in sorted(por_barrio.items()):
        anios = sorted(e["anio"] for e in sub if e["anio"])
        pl = [e["plantas"] for e in sub if e["plantas"]]
        # altura media ponderada por superficie de huella, para que los garajes y casetas no la hundan
        pl_pond = [(e["plantas"], e["superficie"]) for e in sub if e["plantas"]]
        tot_sup = sum(s for _, s in pl_pond)
        inu = inund_resumen(sub)
        viv = sum(e["viviendas"] for e in sub)
        tabla_barrios.append({
            "barrio": nombre,
            "edificios": len(sub),
            "viviendas": viv,
            "anio_mediano": anios[len(anios) // 2] if anios else None,
            "pct_antes_1960": round(100 * sum(1 for a in anios if a < 1960) / len(anios), 1) if anios else None,
            "pct_desde_2000": round(100 * sum(1 for a in anios if a >= 2000) / len(anios), 1) if anios else None,
            "plantas_media": round(sum(p * s for p, s in pl_pond) / tot_sup, 1) if tot_sup else None,
            "plantas_max": max(pl) if pl else None,
            "inundacion": inu,
            "pct_viviendas_T100": round(100 * inu["T100"]["viviendas"] / viv, 1) if viv else 0,
            "pct_viviendas_T500": round(100 * inu["T500"]["viviendas"] / viv, 1) if viv else 0,
        })

    resumen = {
        "fuente": {
            "edificios": "Catastro (Dirección General del Catastro), conjunto INSPIRE de edificios del municipio 37900, versión de agosto de 2026",
            "inundacion": "Sistema Nacional de Cartografía de Zonas Inundables (MITECO), zonas inundables fluviales T10, T100 y T500 vía WMS INSPIRE de IDEE",
            "barrios": "Límites aproximados de barrios (OpenStreetMap), los mismos del mapa de capas",
            "fecha_proceso": "2026-12-11",
        },
        "metodo": {
            "anio": "Año de construcción del Catastro. Para edificios reformados por completo puede reflejar el año de la reforma. Antes de 1960 muchos años están redondeados a la década.",
            "plantas": "Máximo de plantas sobre rasante entre las partes del edificio.",
            "inundacion": f"Un edificio cuenta como afectado si la lámina de inundación aparece a menos de {BUFFER_INUNDACION_M} m de su huella (la capa de calados excluye el interior de los edificios). Imagen de 2 m por píxel.",
            "barrio": "Barrio asignado por el punto interior de la huella; los edificios fuera de los límites aproximados quedan sin barrio.",
        },
        "totales": {
            "edificios": len(edificios),
            "viviendas": sum(e["viviendas"] for e in edificios),
            "con_anio": len(con_anio),
            "con_plantas": len(con_plantas),
            "sin_barrio": sum(1 for e in edificios if not e["barrio"]),
            "anio_mediano": sorted(e["anio"] for e in con_anio)[len(con_anio) // 2],
            "pct_antes_1960": round(100 * antes_1960 / len(con_anio), 1),
            "pct_anios_redondos_antes_1960": round(100 * redondos / antes_1960, 1) if antes_1960 else None,
            "pct_viviendas_antes_1980": round(100 * sum(e["viviendas"] for e in con_anio if e["anio"] < 1980)
                                              / max(1, sum(e["viviendas"] for e in con_anio)), 1),
        },
        "decadas": serie_decadas,
        "usos": [{"uso": u, "edificios": n} for u, n in Counter(e["uso"] or "Sin dato" for e in edificios).most_common()],
        "plantas": [{"plantas": ("10 o más" if p == 10 else str(p)), "edificios": dist_plantas[p]} for p in sorted(dist_plantas)],
        "mas_altos": [{"ref": e["ref"], "plantas": e["plantas"], "anio": e["anio"], "barrio": e["barrio"],
                       "lat": round(e["lat"], 5), "lng": round(e["lng"], 5)} for e in mas_altos],
        "inundacion": inund_resumen(edificios),
        "barrios": tabla_barrios,
    }
    (salida / "edificios-salamanca.json").write_text(json.dumps(resumen, ensure_ascii=False, indent=1), encoding="utf-8")

    # --- Huellas para el mapa: [anio, plantas, inund, [lat,lng,lat,lng,...]] ---
    huellas = []
    for e in edificios:
        g = e["poly"].simplify(0.8, preserve_topology=True)
        if g.geom_type != "Polygon":
            g = max(g.geoms, key=lambda q: q.area)
        coords = []
        for x, y in list(g.exterior.coords)[:-1]:
            la, ln = utm30_a_latlng(x, y)
            coords += [round(la, 5), round(ln, 5)]
        huellas.append([e["anio"] or 0, e["plantas"] or 0, e["inund"] or 0, coords])
    (salida / "edificios-salamanca-mapa.json").write_text(
        json.dumps({"campos": ["anio", "plantas", "inundacion", "coords"], "edificios": huellas},
                   ensure_ascii=False, separators=(",", ":")), encoding="utf-8")

    # --- Métricas por barrio para el mapa de capas ---
    ruta_m = salida / "barrios-metricas.json"
    met = json.loads(ruta_m.read_text(encoding="utf-8"))
    validos = [b for b in tabla_barrios if b["edificios"] >= 20]
    met["metricas"]["edificios_anio"] = {
        "etiqueta": "Año mediano de construcción de los edificios (Catastro)",
        "unidad": "", "fuente": "/edificios-salamanca",
        "valores": {b["barrio"]: b["anio_mediano"] for b in validos if b["anio_mediano"]},
    }
    met["metricas"]["edificios_plantas"] = {
        "etiqueta": "Plantas medias de los edificios (Catastro)",
        "unidad": "plantas", "fuente": "/edificios-salamanca",
        "valores": {b["barrio"]: b["plantas_media"] for b in validos if b["plantas_media"]},
    }
    met["metricas"]["inundacion_t100"] = {
        "etiqueta": "Viviendas en zona inundable de 100 años (SNCZI)",
        "unidad": "%", "fuente": "/edificios-salamanca",
        "valores": {b["barrio"]: b["pct_viviendas_T100"] for b in validos},
    }
    ruta_m.write_text(json.dumps(met, ensure_ascii=False, indent=2), encoding="utf-8")

    print(json.dumps(resumen["totales"], ensure_ascii=False))
    print(json.dumps(resumen["inundacion"], ensure_ascii=False))


if __name__ == "__main__":
    main(*sys.argv[1:4])
