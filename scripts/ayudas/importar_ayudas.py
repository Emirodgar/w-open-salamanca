#!/usr/bin/env python3
"""Copia el catálogo de ayudas de emirodgar.es a _data/ayudas.json.

La fuente de verdad es `w-emirodgar-es/ayudas-castilla-leon-salamanca/data.json`
(se mantiene con la skill `actualizar-catalogo-ayudas-cyl-salamanca` de ese
repo). Este script lo copia sin tocar cuantías ni requisitos y añade:

  - `verificado` (AAAA-MM-DD), a partir de `lastUpdated`.
  - `tramite_id` en las ayudas municipales que tienen su trámite en la sede
    electrónica, para enlazar con /tramites-salamanca (solo si el trámite
    existe en _data/tramites.json).

Uso (desde la raíz del repo):
    python3 scripts/ayudas/importar_ayudas.py [ruta/a/data.json]
"""
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
ORIGEN = ROOT.parents[1] / "w-emirodgar-es" / "ayudas-castilla-leon-salamanca" / "data.json"
SALIDA = ROOT / "_data" / "ayudas.json"
TRAMITES = ROOT / "_data" / "tramites.json"

# id de la ayuda → código del trámite en el catálogo de la sede municipal
TRAMITE_DE_AYUDA = {
    "nacimiento-salamanca": "0741",
    "material-escolar-salamanca": "1301",
    "aes-municipal-salamanca": "0700",
    "desahucio-salamanca": "0701",
    "bonotaxi-salamanca": "0723",
    "bono-bus-salamanca": "PGU_0165",
    "descuentos-deportes-salamanca": "PGU_0166",
}

MESES = {m: i for i, m in enumerate(
    "enero febrero marzo abril mayo junio julio agosto septiembre octubre noviembre diciembre".split(), 1)}


def fecha_iso(txt):
    m = re.match(r"(\d{1,2}) de (\w+),? (\d{4})", txt.strip(), flags=re.I)
    if not m:
        sys.exit(f"No entiendo lastUpdated: {txt!r}")
    return f"{m.group(3)}-{MESES[m.group(2).lower()]:02d}-{int(m.group(1)):02d}"


def main():
    origen = Path(sys.argv[1]) if len(sys.argv) > 1 else ORIGEN
    d = json.loads(origen.read_text(encoding="utf-8"))
    tram = {}
    if TRAMITES.exists():
        tram = {t["codigo"]: t for t in json.loads(TRAMITES.read_text(encoding="utf-8"))["tramites"]}
    for a in d["ayudas"]:
        cod = TRAMITE_DE_AYUDA.get(a["id"])
        if cod and cod in tram:
            a["tramite_id"] = tram[cod]["id"]
            # enlaces antiguos de la sede (/tramitesgestiones/tramite_XXXX) ya no llevan a la ficha
            for k in ("enlaceSolicitud", "enlaceInfo"):
                if "/tramitesgestiones/" in (a.get(k) or ""):
                    a[k] = tram[cod]["url"]
    salida = {
        "verificado": fecha_iso(d["lastUpdated"]),
        "origen": "https://emirodgar.es/ayudas-castilla-leon-salamanca/",
        "resumen": d.get("resumenEjecutivo", ""),
        "categorias": d["categorias"],
        "ayudas": d["ayudas"],
    }
    SALIDA.write_text(json.dumps(salida, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    enlazadas = sum(1 for a in d["ayudas"] if a.get("tramite_id"))
    print(f"Escrito {SALIDA}: {len(d['ayudas'])} ayudas, {enlazadas} enlazadas con su trámite")


if __name__ == "__main__":
    main()
