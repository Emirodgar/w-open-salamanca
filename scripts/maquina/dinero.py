"""Dinero en la máquina del tiempo: IPC desde 1961, valor tasado de la vivienda desde 2005 y renta desde 2015.

Fuentes
- IPC general nacional (INE):
  · tabla 24077, índice mensual (base 2021), publicado desde enero de 2002;
  · tabla 76134, tasas de variación desde 1961.
  Antes de 2002 el índice se reconstruye mes a mes hacia atrás con la variación anual de cada
  mes: I(m, a-1) = I(m, a) / (1 + v(m, a)/100). Como las tasas se publican con un decimal, el
  error acumulado puede llegar a un 1-2 % en los años sesenta.
- Valor tasado medio de la vivienda libre, municipios de más de 25.000 habitantes (Ministerio
  de Vivienda y Agenda Urbana), una hoja por trimestre desde 2005:
  https://cdn.transportes.gob.es/estadistica/BoletinOnline2/35103500.xls
- Empresas por municipio y actividad principal: INE, Directorio Central de Empresas (DIRCE),
  tabla 4721, desde 2012 (empresas con sede en el municipio a 1 de enero).
- Renta neta media por persona y por hogar: INE, ADRH (renta-salamanca-ine.json del sitio,
  generado por scripts/renta/generar_renta_salamanca_ine.py).
"""
import json
import re
import ssl
import urllib.request
from pathlib import Path

UA = {"User-Agent": "Mozilla/5.0 (opensalamanca-datos)"}
PESETAS_POR_EURO = 166.386


def _descargar(url, destino, ctx=None):
    destino = Path(destino)
    if not (destino.exists() and destino.stat().st_size > 0):
        destino.write_bytes(urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=180, context=ctx).read())
    return destino


def _num(s):
    s = s.strip().strip('"').replace(".", "").replace(",", ".")
    return float(s) if s else None


def ipc(cache):
    """{"mensual": {(año, mes): índice}, "anual": {año: media}, "ultimo": (año, mes, índice)}"""
    f1 = _descargar("https://www.ine.es/jaxiT3/files/t/es/csv_bdsc/24077.csv", Path(cache) / "24077.csv")
    f2 = _descargar("https://www.ine.es/jaxiT3/files/t/es/csv_bdsc/76134.csv", Path(cache) / "76134.csv")
    idx, var_anual = {}, {}
    for linea in f1.read_text(encoding="utf-8-sig").splitlines()[1:]:
        c = linea.split(";")
        m = re.match(r"(\d{4})M(\d{2})", c[2])
        v = _num(c[3])
        if m and v is not None:
            idx[(int(m.group(1)), int(m.group(2)))] = v
    for linea in f2.read_text(encoding="utf-8-sig").splitlines()[1:]:
        c = linea.split(";")
        m = re.match(r"(\d{4})M(\d{2})", c[2])
        v = _num(c[3])
        if not m or v is None:
            continue
        clave = (int(m.group(1)), int(m.group(2)))
        if c[0] == "Variación anual":
            var_anual[clave] = v
    ultimo = max(idx)
    # hacia atrás desde 2002 con la variación anual de cada mes
    primero = min(a for a, _ in idx)
    for mes in range(1, 13):
        a = primero
        while (a, mes) in idx and (a, mes) in var_anual:
            idx[(a - 1, mes)] = idx[(a, mes)] / (1 + var_anual[(a, mes)] / 100)
            a -= 1
    anual = {}
    for a in sorted({a for a, _ in idx}):
        meses = [idx[(a, m)] for m in range(1, 13) if (a, m) in idx]
        if len(meses) == 12:
            anual[a] = sum(meses) / 12
    return {"mensual": idx, "anual": anual, "ultimo": (ultimo[0], ultimo[1], idx[ultimo]),
            "reconstruido_antes_de": primero}


def vivienda(cache):
    """{año: {"trimestres": [€/m² o None]*4, "media": €/m², "tasaciones": n}} de Salamanca capital."""
    import certifi
    import xlrd
    ctx = ssl.create_default_context(cafile=certifi.where())
    f = _descargar("https://cdn.transportes.gob.es/estadistica/BoletinOnline2/35103500.xls",
                   Path(cache) / "mivau_35103500.xls", ctx)
    wb = xlrd.open_workbook(str(f))
    out = {}
    for sh in wb.sheets():
        m = re.match(r"T(\d)A(\d{4})", sh.name.strip())
        if not m:
            continue
        t, a = int(m.group(1)), int(m.group(2))
        col_valor = col_tas = None
        for r in range(10, 20):
            fila = [str(c).strip() for c in sh.row_values(r)]
            totales = [i for i, c in enumerate(fila) if c == "Total"]
            if len(totales) >= 2:
                col_valor, col_tas = totales[0], totales[1]
                break
        if col_valor is None:
            raise RuntimeError(f"Hoja {sh.name}: no se encuentran las columnas Total")
        provincia = ""
        for r in range(sh.nrows):
            fila = sh.row_values(r)
            if str(fila[1]).strip():
                provincia = str(fila[1]).strip()
            if provincia == "Salamanca" and str(fila[2]).strip() == "Salamanca":
                v = fila[col_valor]
                d = out.setdefault(a, {"trimestres": [None] * 4, "tasaciones": [None] * 4})
                d["trimestres"][t - 1] = float(v) if isinstance(v, float) else None
                d["tasaciones"][t - 1] = int(fila[col_tas]) if isinstance(fila[col_tas], float) else None
                break
    for a, d in out.items():
        vals = [v for v in d["trimestres"] if v]
        d["media"] = round(sum(vals) / len(vals), 1) if vals else None
        d["trimestres_con_dato"] = len(vals)
        d["tasaciones_total"] = sum(x for x in d["tasaciones"] if x)
    if not out:
        raise RuntimeError("No se encuentra Salamanca en la tabla del valor tasado")
    return out


def renta(raiz):
    d = json.loads((Path(raiz) / "renta-salamanca-ine.json").read_text(encoding="utf-8"))
    per, hog = d["renta"]["Renta neta media por persona"], d["renta"]["Renta neta media por hogar"]
    return {int(a): {"persona": per[a], "hogar": hog.get(a)} for a in per}


def empresas(cache):
    """Empresas con sede en el municipio a 1 de enero (INE, DIRCE, tabla 4721), total y por sector.

    {"municipio": {año: {"total", "comercio", "construccion", "industria"}}, "nacional": {año: total}}. Fichero grande (~60 MB):
    se descarga una vez a la caché.
    """
    f = _descargar("https://www.ine.es/jaxiT3/files/t/es/csv_bdsc/4721.csv", Path(cache) / "4721.csv")
    claves = {"Total": "total", "Comercio, transporte y hostelería": "comercio", "F Construcción": "construccion",
              "Industria": "industria"}
    out, nacional = {}, {}
    with open(f, encoding="utf-8-sig") as fh:
        for linea in fh:
            if linea.startswith("Total Nacional;;;Total;"):
                c = linea.rstrip("\n").split(";")
                nacional[int(c[4])] = int(_num(c[5]))
                continue
            if "37274 Salamanca" not in linea:
                continue
            c = linea.rstrip("\n").split(";")
            if c[3] in claves and c[5].strip('"'):
                out.setdefault(int(c[4]), {})[claves[c[3]]] = int(_num(c[5]))
    if not out:
        raise RuntimeError("No encuentro Salamanca (37274) en la tabla 4721 del INE")
    return {"municipio": out, "nacional": nacional}


def cargar(cache, raiz):
    return {"ipc": ipc(cache), "vivienda": vivienda(cache), "renta": renta(raiz), "empresas": empresas(cache)}
