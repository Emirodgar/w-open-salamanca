#!/usr/bin/env python3
"""Revisa las fotos que envían los vecinos desde /imagenes-antiguas-salamanca.

Necesita dos variables de entorno:
    FOTOS_ADMIN_TOKEN   el mismo valor que el secreto ADMIN_TOKEN del Worker
    FOTOS_WORKER_URL    opcional; si falta, se usa el worker_url de aportaciones.json

Uso (desde la raíz del repo):
    python3 scripts/imagenes/moderar.py pendientes        # lista y descarga las fotos
    python3 scripts/imagenes/moderar.py aprobar <id>      # publica y añade a aportaciones.json
    python3 scripts/imagenes/moderar.py rechazar <id>     # borra el envío
    python3 scripts/imagenes/moderar.py retirar <id>      # despublica una foto ya aprobada

Al aprobar, la foto se añade a aportaciones.json con "desde", "hasta" y "lugar"
vacíos: hay que rellenarlos a mano (años de la foto y elemento de Wikidata del
lugar, o bien "coordenadas": [lat, lon] y "lugar_nombre") y después ejecutar
construir.py. Una aportación sin años no se publica.
"""
import json
import os
import ssl
import sys
import tempfile
import urllib.request
from pathlib import Path

APORTACIONES = Path(__file__).with_name("aportaciones.json")
UA = "OpenSalamanca/1.0 (moderacion de fotos)"
try:  # algunos Python locales traen certificados raíz caducados
    import certifi
    CTX = ssl.create_default_context(cafile=certifi.where())
except ImportError:
    CTX = ssl.create_default_context()


def leer_aportaciones():
    return json.loads(APORTACIONES.read_text(encoding="utf-8"))


def guardar_aportaciones(datos):
    APORTACIONES.write_text(json.dumps(datos, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")


def peticion(ruta, metodo="GET"):
    token = os.environ.get("FOTOS_ADMIN_TOKEN")
    if not token:
        sys.exit("Falta la variable de entorno FOTOS_ADMIN_TOKEN.")
    base = os.environ.get("FOTOS_WORKER_URL") or leer_aportaciones()["worker_url"]
    if "TU-SUBDOMINIO" in base:
        sys.exit("Pon la URL real del Worker en aportaciones.json (worker_url) o en FOTOS_WORKER_URL.")
    req = urllib.request.Request(base.rstrip("/") + ruta, method=metodo, data=b"" if metodo == "POST" else None,
                                 headers={"Authorization": "Bearer " + token, "User-Agent": UA})
    with urllib.request.urlopen(req, timeout=60, context=CTX) as r:
        cuerpo = r.read()
        return cuerpo if r.headers.get_content_type() == "image/jpeg" else json.loads(cuerpo)


def pendientes():
    lista = peticion("/admin/pendientes")
    if not lista:
        print("No hay fotos pendientes.")
        return
    carpeta = Path(tempfile.gettempdir()) / "opensalamanca-fotos-pendientes"
    carpeta.mkdir(exist_ok=True)
    for p in lista:
        ruta = carpeta / (p["id"] + ".jpg")
        ruta.write_bytes(peticion("/admin/foto/" + p["id"]))
        print(f"\n{p['id']}  (recibida {p['recibido'][:16].replace('T', ' ')})")
        for campo in ("titulo", "fecha", "lugar", "descripcion", "autor", "email"):
            if p.get(campo):
                print(f"  {campo:12} {p[campo]}")
        print(f"  {'foto':12} {ruta}")


def aprobar(id_):
    datos = leer_aportaciones()
    if any(f["id"] == id_ for f in datos["fotos"]):
        sys.exit("Esa foto ya está en aportaciones.json.")
    p = peticion("/admin/aprobar/" + id_, "POST")
    datos["fotos"].append({
        "id": id_,
        "titulo": p["titulo"],
        "fecha": p["fecha"],
        "desde": None,
        "hasta": None,
        "lugar": None,
        "lugar_enviado": p["lugar"],
        "descripcion": p.get("descripcion") or "",
        "autor": p["autor"],
        "recibido": p["recibido"][:10],
    })
    guardar_aportaciones(datos)
    print("Aprobada. Rellena desde, hasta y lugar en scripts/imagenes/aportaciones.json y ejecuta construir.py.")


def borrar(accion, id_):
    peticion(f"/admin/{accion}/{id_}", "POST")
    if accion == "retirar":
        datos = leer_aportaciones()
        datos["fotos"] = [f for f in datos["fotos"] if f["id"] != id_]
        guardar_aportaciones(datos)
        print("Retirada del Worker y de aportaciones.json. Ejecuta construir.py para quitarla de la página.")
    else:
        print("Rechazada y borrada.")


def main():
    if len(sys.argv) < 2 or sys.argv[1] not in ("pendientes", "aprobar", "rechazar", "retirar"):
        sys.exit(__doc__)
    accion = sys.argv[1]
    if accion == "pendientes":
        return pendientes()
    if len(sys.argv) != 3:
        sys.exit("Indica el identificador de la foto.")
    if accion == "aprobar":
        aprobar(sys.argv[2])
    else:
        borrar(accion, sys.argv[2])


if __name__ == "__main__":
    main()
