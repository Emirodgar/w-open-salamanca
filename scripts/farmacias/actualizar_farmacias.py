#!/usr/bin/env python3
"""Descarga las oficinas de farmacia de la provincia de Salamanca del Registro
de establecimientos farmacéuticos de Castilla y León (datos abiertos de la
Junta) y genera _data/farmacias.json para /farmacias-guardia-salamanca.

Uso (desde la raíz del repo):
    python3 scripts/farmacias/actualizar_farmacias.py

Solo usa la librería estándar. El registro se actualiza pocas veces al año:
basta con ejecutarlo de vez en cuando. Las guardias del día NO salen de aquí:
la página las pide en directo al Worker salamanca-ahora.
"""
import json
import re
import urllib.parse
import urllib.request
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SALIDA = ROOT / "_data" / "farmacias.json"
DATASET = "registro-de-establecimientos-farmaceuticos-de-castilla-y-leon"
API = f"https://analisis.datosabiertos.jcyl.es/api/explore/v2.1/catalog/datasets/{DATASET}"
FICHA = f"https://analisis.datosabiertos.jcyl.es/explore/dataset/{DATASET}/"

MINUSCULAS = {"de", "del", "la", "las", "los", "el", "y", "e", "en", "a"}
ABREVIATURAS = {"avda": "Avda.", "avd": "Avda.", "avenida": "Avda.", "ctra": "Ctra.", "cmno": "Camino", "plzla": "Plazuela", "pza": "Pza.", "pº": "P.º", "c/": "C/", "dr": "Dr.", "sta": "Sta.", "sto": "Sto."}
SIGLAS = {"ii", "iii", "iv", "vi", "xiii", "xxiii"}


def capitaliza(texto):
    """«PLAZA OESTE (DEL)» → «Plaza del Oeste»; «AVDA  CAMPOAMOR» → «Avda. Campoamor»."""
    t = re.sub(r"\s+", " ", (texto or "").strip())
    t = re.sub(r"^CALLE (AVENIDA|AVDA\.?|PLAZA|PASEO) ", r"\1 ", t, flags=re.I)  # «CALLE AVENIDA PORTUGAL»
    m = re.match(r"^(.*?)\s*\((DEL|DE LA|DE LOS|DE LAS|DE|LA|LOS|LAS|EL)\)\s*(.*)$", t, re.I)
    if m:  # el artículo entre paréntesis va delante del nombre: «PLAZA OESTE (DEL)»
        partes = m.group(1).split(" ", 1)
        if len(partes) == 2:
            t = f"{partes[0]} {m.group(2)} {partes[1]} {m.group(3)}".strip()
    palabras = []
    for i, p in enumerate(t.split(" ")):
        b = p.lower()
        if b in ABREVIATURAS:
            palabras.append(ABREVIATURAS[b])
        elif b in SIGLAS:
            palabras.append(p.upper())
        elif i > 0 and b in MINUSCULAS:
            palabras.append(b)
        else:
            palabras.append("-".join(x[:1].upper() + x[1:] for x in b.split("-")))
    return " ".join(palabras)


def titular(nombre):
    """«GARCIA GOMEZ, M. PILAR» → «García Gómez, M. Pilar» (sin inventar tildes: solo capitaliza)."""
    return " / ".join(capitaliza(x) for x in (nombre or "").split("/")).replace(" ,", ",")


def descargar():
    where = urllib.parse.quote('provincia="SALAMANCA"')
    req = urllib.request.Request(f"{API}/exports/json?where={where}", headers={"User-Agent": "opensalamanca.es"})
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.load(r)


def main():
    filas = descargar()
    farmacias = []
    for f in filas:
        numero = (f.get("numero") or "").strip()
        if numero in ("", "0", "S/N"):
            numero = "s/n"
        calle = capitaliza(f.get("calle"))
        farmacias.append({
            "registro": f.get("num_reg"),
            "titular": titular(f.get("nombre_comercial")),
            "calle": calle,
            "numero": numero,
            "direccion": f"{calle}, {numero}",
            "cp": f.get("codigo_postal") or "",
            "localidad": capitaliza(f.get("localidad")),
            "municipio": capitaliza(f.get("municipio")),
            "telefono": str(f["telefono"]) if f.get("telefono") else "",
        })
    if len(farmacias) < 100:
        raise SystemExit(f"Solo {len(farmacias)} farmacias: el registro ha cambiado, no se sobrescribe")
    # Capital primero; después por municipio y calle.
    farmacias.sort(key=lambda x: (x["municipio"] != "Salamanca", x["municipio"], x["calle"], x["numero"]))
    salida = {
        "actualizado": date.today().isoformat(),
        "fuente": "Registro de establecimientos farmacéuticos de Castilla y León (Junta de Castilla y León)",
        "fuente_url": FICHA,
        "total": len(farmacias),
        "capital": sum(1 for x in farmacias if x["municipio"] == "Salamanca"),
        "municipios": len({x["municipio"] for x in farmacias}),
        "farmacias": farmacias,
    }
    SALIDA.write_text(json.dumps(salida, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(f"{len(farmacias)} farmacias ({salida['capital']} en la capital, {salida['municipios']} municipios) -> {SALIDA}")


if __name__ == "__main__":
    main()
