#!/usr/bin/env python3
"""Auditoría de calidad de los datasets de Open Salamanca.

Revisa las páginas del catálogo (las .html de la raíz con `folder` en el
front matter) y escribe el resultado en _data/calidad.json, que pinta la
página /calidad. No corrige nada: señala lo que hay que mirar a mano.

Comprobaciones:
  - fuente: la página declara `dataset_source` (y `dataset_source_url`) o,
    al menos, cita una fuente enlazada en el texto.
  - no verificado: cuántos avisos «No verificado» lleva la página.
  - antigüedad: días desde `modified` (o `date` si no hay `modified`).
  - series a revisar: arrays de gráficos con todos los valores redondos o
    con saltos idénticos, la huella típica de una serie inventada. Es un
    aviso, no una prueba: hay series reales redondas.
  - enlaces internos rotos: href="/algo" que no corresponde a ninguna página
    ni archivo del sitio.
  - plazos vencidos que siguen en _data/plazos.json (no se muestran, pero
    conviene limpiarlos y revisar si hay plazo nuevo).
  - con --red: si la URL de la fuente responde (HEAD/GET, 15 s).

Uso (desde la raíz del repo):
    python3 scripts/auditoria/auditar.py          # sin red
    python3 scripts/auditoria/auditar.py --red    # comprueba también las fuentes

Solo usa la librería estándar.
"""
import json
import re
import sys
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SALIDA = ROOT / "_data" / "calidad.json"
HOY = date.today()
DIAS_ANTIGUA = 365          # una página sin tocar en más de un año se marca
EXCLUIR_DIRS = {".git", ".github", "_site", "node_modules", "scripts", "cloudflare-worker", ".impeccable"}

FM_RE = re.compile(r"^---\s*\n(.*?)\n---\s*\n", re.S)
HREF_RE = re.compile(r'href="(/[^"#?]*)')
DATA_RE = re.compile(r"\bdata\s*:\s*\[([^\[\]]{10,}?)\]")
NOVERIF_RE = re.compile(r"no verificad[oa]s?", re.I)
# «Fuente: ... <a href="http...">» en el texto, aunque no esté en el front matter
FUENTE_TEXTO_RE = re.compile(r"fuentes?\s*:?.{0,300}?href=\"https?://", re.I | re.S)


def front_matter(texto):
    m = FM_RE.match(texto)
    if not m:
        return None, texto
    fm = {}
    for linea in m.group(1).splitlines():
        k = re.match(r"^([A-Za-z_]+):\s*(.*)$", linea)
        if k:
            fm[k.group(1)] = k.group(2).strip().strip('"').strip("'")
    return fm, texto[m.end():]


def leer_fecha(valor):
    for fmt in ("%d-%m-%Y", "%Y-%m-%d", "%d/%m/%Y"):
        try:
            return datetime.strptime(valor[:10], fmt).date()
        except (ValueError, TypeError):
            pass
    return None


def rutas_del_sitio():
    """Todas las URL que sirve el sitio: permalinks y archivos estáticos."""
    rutas = set()
    for f in ROOT.rglob("*"):
        if not f.is_file() or set(f.relative_to(ROOT).parts) & EXCLUIR_DIRS:
            continue
        rel = f.relative_to(ROOT).as_posix()
        if rel.startswith("_"):
            continue
        rutas.add("/" + rel)
        if f.suffix in (".html", ".md"):
            sin_ext = "/" + rel[: -len(f.suffix)]
            rutas.add(sin_ext)
            if sin_ext.endswith("/index"):
                rutas.add(sin_ext[: -len("index")])
                rutas.add(sin_ext[: -len("/index")] or "/")
        if f.suffix in (".html", ".md", ".json", ".xml", ".txt"):
            try:
                fm, _ = front_matter(f.read_text(encoding="utf-8"))
            except UnicodeDecodeError:
                fm = None
            if fm and fm.get("permalink"):
                p = "/" + fm["permalink"].strip("/")
                rutas.update({p, p + "/", p.rstrip("/") or "/"})
    rutas.add("/")
    return rutas


def numeros(cadena):
    out = []
    for t in cadena.split(","):
        t = t.strip()
        if not t or t == "null":
            continue
        try:
            out.append(float(t))
        except ValueError:
            return None   # array de etiquetas u objetos: no es una serie numérica
    return out


def serie_sospechosa(vals):
    """Devuelve el motivo si la serie parece fabricada, o None."""
    if len(vals) < 6:
        return None
    if any(v != int(v) for v in vals):
        return None
    mx = max(abs(v) for v in vals)
    if mx >= 1000 and all(v % 100 == 0 for v in vals) and len(set(vals)) > 2:
        return "todos los valores son múltiplos de 100"
    difs = [b - a for a, b in zip(vals, vals[1:])]
    if mx >= 100 and len(set(difs)) == 1 and difs[0] != 0:
        return "crece o baja siempre lo mismo"
    return None


def comprobar_url(url):
    cab = {"User-Agent": "OpenSalamanca-auditoria/1.0 (+https://opensalamanca.es/calidad)"}
    for metodo in ("HEAD", "GET"):
        try:
            req = urllib.request.Request(url, method=metodo, headers=cab)
            with urllib.request.urlopen(req, timeout=15) as r:
                return r.status
        except urllib.error.HTTPError as e:
            if metodo == "HEAD" and e.code in (403, 405, 501):
                continue
            return e.code
        except Exception:
            if metodo == "HEAD":
                continue
            return 0
    return 0


def main():
    con_red = "--red" in sys.argv
    rutas = rutas_del_sitio()
    paginas = []

    for f in sorted(ROOT.glob("*.html")):
        texto = f.read_text(encoding="utf-8")
        fm, cuerpo = front_matter(texto)
        if not fm or not fm.get("folder"):
            continue
        url = "/" + fm.get("permalink", f.stem).strip("/")
        fecha = leer_fecha(fm.get("modified") or fm.get("date") or "")
        series = []
        for m in DATA_RE.finditer(cuerpo):
            vals = numeros(m.group(1))
            if vals:
                motivo = serie_sospechosa(vals)
                if motivo:
                    series.append(motivo)
        rotos = sorted({h.rstrip("/") or "/" for h in HREF_RE.findall(cuerpo)
                        if "{{" not in h and "${" not in h and h not in rutas and (h.rstrip("/") or "/") not in rutas})
        paginas.append({
            "url": url,
            "titulo": fm.get("title", f.stem),
            "categoria": fm.get("folder"),
            "fuente": fm.get("dataset_source") or None,
            "fuente_en_texto": bool(FUENTE_TEXTO_RE.search(cuerpo)),
            "fuente_url": fm.get("dataset_source_url") or None,
            "actualizada": fecha.isoformat() if fecha else None,
            "dias": (HOY - fecha).days if fecha else None,
            "avisos_no_verificado": len(NOVERIF_RE.findall(cuerpo)),
            "series_a_revisar": len(series),
            "motivos_series": sorted(set(series)),
            "enlaces_rotos": rotos,
        })

    if con_red:
        urls = sorted({p["fuente_url"] for p in paginas if p["fuente_url"]})
        with ThreadPoolExecutor(8) as ex:
            estados = dict(zip(urls, ex.map(comprobar_url, urls)))
        for p in paginas:
            if p["fuente_url"]:
                p["fuente_estado"] = estados[p["fuente_url"]]

    plazos = json.loads((ROOT / "_data" / "plazos.json").read_text(encoding="utf-8"))
    vencidos = [{"titulo": i["titulo"], "fecha": i["fecha"]}
                for i in plazos.get("items", []) if i["fecha"] < HOY.isoformat()]

    for p in paginas:
        alertas = []
        if not p["fuente"] and not p["fuente_en_texto"]:
            alertas.append("sin fuente")
        elif not p["fuente"]:
            alertas.append("fuente solo en el texto, no en los metadatos")
        if p["avisos_no_verificado"]:
            alertas.append("contiene datos no verificados")
        if p["series_a_revisar"]:
            alertas.append("series con patrón sospechoso")
        if p["enlaces_rotos"]:
            alertas.append("enlaces internos rotos")
        if p["dias"] is not None and p["dias"] > DIAS_ANTIGUA:
            alertas.append("sin revisar en más de un año")
        if p.get("fuente_estado") not in (None, 200, 301, 302):
            alertas.append("la fuente no responde")
        p["alertas"] = alertas
        # Estado: verificado = tiene fuente y ningún aviso de contenido.
        if p["avisos_no_verificado"] or p["series_a_revisar"]:
            p["estado"] = "revisar"
        elif p["fuente"]:
            p["estado"] = "verificado"
        elif p["fuente_en_texto"]:
            p["estado"] = "fuente_en_texto"
        else:
            p["estado"] = "sin_fuente"

    total = len(paginas)
    resumen = {
        "datasets": total,
        "verificados": sum(p["estado"] == "verificado" for p in paginas),
        "fuente_en_texto": sum(p["estado"] == "fuente_en_texto" for p in paginas),
        "sin_fuente": sum(p["estado"] == "sin_fuente" for p in paginas),
        "a_revisar": sum(p["estado"] == "revisar" for p in paginas),
        "con_no_verificado": sum(bool(p["avisos_no_verificado"]) for p in paginas),
        "con_series_sospechosas": sum(bool(p["series_a_revisar"]) for p in paginas),
        "con_enlaces_rotos": sum(bool(p["enlaces_rotos"]) for p in paginas),
        "antiguos": sum(p["dias"] is not None and p["dias"] > DIAS_ANTIGUA for p in paginas),
        "plazos_vencidos": len(vencidos),
    }
    if con_red:
        resumen["fuentes_caidas"] = sum("la fuente no responde" in p["alertas"] for p in paginas)

    orden = {"revisar": 0, "sin_fuente": 1, "fuente_en_texto": 2, "verificado": 3}
    paginas.sort(key=lambda p: (orden[p["estado"]], -len(p["alertas"]), p["titulo"]))
    salida = {
        "generado": HOY.isoformat(),
        "con_red": con_red,
        "resumen": resumen,
        "plazos_vencidos": vencidos,
        "paginas": paginas,
    }
    SALIDA.write_text(json.dumps(salida, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")

    print(f"Datasets: {total}")
    for k, v in resumen.items():
        print(f"  {k}: {v}")
    for p in paginas:
        if p["enlaces_rotos"]:
            print(f"  enlaces rotos en {p['url']}: {', '.join(p['enlaces_rotos'])}")
    print(f"Escrito {SALIDA.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
