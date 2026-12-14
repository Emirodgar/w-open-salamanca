"""Población de Salamanca capital (código INE 37274) para la máquina del tiempo.

Fuentes (todas del INE, descargadas con urllib: requests falla con el certificado de www.ine.es)
- Censos de 1842 a 2021: «Alteraciones de los municipios en los Censos de Población desde 1842»
  https://www.ine.es/intercensal/intercensal.do?search=3&codigoProvincia=37&codigoMunicipio=274
  Población de hecho, de derecho y hogares de cada censo.
- Padrón, cifras oficiales a 1 de enero, tabla 2891 (1996-2026; en 1997 no hubo revisión).
- Edades por grupos quinquenales y sexo:
  · 1998-2019: Estadística del Padrón Continuo, fichero 00037001 de cada año
    https://www.ine.es/jaxi/files/_px/es/csv_bdsc/t20/e245/p05/a<año>/l0/00037001.csv_bdsc
    (el de 2020 no está publicado en esa ruta)
  · 2021-2026: Censo anual de población, tabla 68543 (capitales, edad simple), agrupada aquí en quinquenios.

Los ficheros se guardan en una caché fuera del repositorio.
"""
import html
import json
import re
import time
import urllib.request
from pathlib import Path

UA = {"User-Agent": "Mozilla/5.0 (opensalamanca-datos)"}
GRUPOS = ["0-4", "5-9", "10-14", "15-19", "20-24", "25-29", "30-34", "35-39", "40-44", "45-49",
          "50-54", "55-59", "60-64", "65-69", "70-74", "75-79", "80-84", "85+"]


def descargar(url, destino, binario=True):
    destino = Path(destino)
    if destino.exists() and destino.stat().st_size > 0:
        return destino.read_bytes()
    for intento in range(3):
        try:
            b = urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=180).read()
            destino.write_bytes(b)
            time.sleep(0.5)
            return b
        except Exception as e:  # el INE corta a veces; se reintenta
            if intento == 2:
                raise RuntimeError(f"No se pudo descargar {url}: {e}")
            time.sleep(3)


def num(s):
    s = s.strip().replace(".", "").replace(",", "")  # 2019 usa coma de miles
    return int(s) if s.isdigit() else None


def censos(cache):
    """{año_censo: {"hecho": n|None, "derecho": n|None, "hogares": n|None}} y la nota de alteraciones."""
    url = "https://www.ine.es/intercensal/intercensal.do?search=3&codigoProvincia=37&codigoMunicipio=274&btnBuscarCod=Consultar+selecci%F3n"
    destino = Path(cache) / "intercensal_37274.html"
    if not destino.exists():
        # la aplicación necesita una sesión: se abre la portada antes de la consulta
        import http.cookiejar
        op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
        op.open(urllib.request.Request("https://www.ine.es/intercensal/", headers=UA), timeout=60).read()
        destino.write_bytes(op.open(urllib.request.Request(url, headers=UA), timeout=60).read())
    t = html.unescape(re.sub(r"<[^>]+>", " ", destino.read_bytes().decode("utf-8", "replace")))
    t = re.sub(r"\s+", " ", t)
    m = re.search(r"Censo ((?:\d{4} )+)Población de Hecho ((?:[\d.]+ |\.\. )+)Población de Derecho ((?:[\d.]+ |\.\. )+)Hogares ((?:[\d.]+ |\.\. )+)", t)
    if not m:
        raise RuntimeError("No se reconoce la tabla de censos del INE")
    años = [int(x) for x in m.group(1).split()]
    filas = [m.group(i).split() for i in (2, 3, 4)]
    out = {a: {"hecho": num(filas[0][i]), "derecho": num(filas[1][i]), "hogares": num(filas[2][i])}
           for i, a in enumerate(años)}
    nota = re.search(r"(Entre el Censo de \d{4} y el anterior[^.]*?\(\w+\))", t)
    return out, (nota.group(1) if nota else None)


def padron(cache):
    """{año: {"total", "hombres", "mujeres"}} de la tabla 2891, solo la capital."""
    b = descargar("https://servicios.ine.es/wstempus/js/ES/DATOS_TABLA/2891?nult=40&tip=AM", Path(cache) / "t2891.json")
    out = {}
    for s in json.loads(b):
        codigos = {m.get("Codigo") for m in s.get("MetaData", [])}
        if "37274" not in codigos:
            continue
        nombre = s["Nombre"]
        campo = "hombres" if "Hombres" in nombre else "mujeres" if "Mujeres" in nombre else "total"
        for x in s["Data"]:
            if x.get("Valor") is not None:
                out.setdefault(int(x["Anyo"]), {})[campo] = int(x["Valor"])
    if not out:
        raise RuntimeError("La tabla 2891 no trae la serie de la capital (37274)")
    return out


def grupo(edad):
    return GRUPOS[min(edad // 5, 17)]


def _vacia():
    return {"hombres": [0] * 18, "mujeres": [0] * 18}


def edades(cache):
    """{año: {"hombres": [18 grupos], "mujeres": [18 grupos], "fuente": ...}}"""
    out = {}
    patron_mun = re.compile(r"^(?:37)?274[\s-]+Salamanca$")
    for a in range(1998, 2020):
        url = f"https://www.ine.es/jaxi/files/_px/es/csv_bdsc/t20/e245/p05/a{a}/l0/00037001.csv_bdsc"
        b = descargar(url, Path(cache) / f"padron_edades_{a}.csv")
        p, totales = _vacia(), {}
        for linea in b.decode("utf-8-sig").splitlines()[1:]:
            sexo, mun, ed, val = linea.split(";")
            sexo = {"Hombres": "hombres", "Varones": "hombres", "Mujeres": "mujeres"}.get(sexo)
            if not sexo or not patron_mun.match(mun.strip()):
                continue
            if ed == "Total":
                totales[sexo] = num(val)
                continue
            ini = 85 if ed.startswith(("85", "90", "95", "100")) else int(ed.split("-")[0])
            p[sexo][GRUPOS.index(grupo(ini))] += num(val) or 0
        for sx in ("hombres", "mujeres"):
            # el propio INE descuadra a veces en una persona (mujeres de 1999): se tolera un 0,1 %
            if not totales.get(sx) or abs(sum(p[sx]) - totales[sx]) > max(5, totales[sx] / 1000):
                raise RuntimeError(f"Edades {a}: la suma por edades de {sx} ({sum(p[sx])}) no cuadra con el total ({totales.get(sx)})")
        p["fuente"] = "padron"
        out[a] = p
    b = descargar("https://www.ine.es/jaxiT3/files/t/es/csv_bdsc/68543.csv", Path(cache) / "68543.csv")
    for linea in b.decode("utf-8-sig").splitlines()[1:]:
        c = linea.split(";")
        if not c[0].startswith("37274") or c[1] not in ("Hombres", "Mujeres") or c[3] != "Total":
            continue
        m = re.match(r"(\d+)", c[2])
        if not m:
            continue
        a = int(c[4])
        p = out.setdefault(a, dict(_vacia(), fuente="censo_anual"))
        p[c[1].lower()][GRUPOS.index(grupo(int(m.group(1))))] += num(c[5]) or 0
    return out


def resumen_edades(p):
    tot = [h + m for h, m in zip(p["hombres"], p["mujeres"])]
    n = sum(tot)
    menores15 = sum(tot[:3])
    mayores65 = sum(tot[13:])
    return {
        "total": n,
        "pct_menores_15": round(100 * menores15 / n, 1),
        "pct_20_29": round(100 * sum(tot[4:6]) / n, 1),
        "pct_65_y_mas": round(100 * mayores65 / n, 1),
        "pct_85_y_mas": round(100 * tot[17] / n, 1),
        "mayores_por_cada_100_menores": round(100 * mayores65 / menores15) if menores15 else None,
    }


def cargar(cache):
    Path(cache).mkdir(parents=True, exist_ok=True)
    c, nota = censos(cache)
    return {"censos": c, "nota_censos": nota, "padron": padron(cache), "edades": edades(cache)}
