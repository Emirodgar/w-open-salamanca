#!/usr/bin/env python3
"""Catálogo de trámites del Ayuntamiento de Salamanca → _data/tramites.json.

Lee el «Catálogo de servicios» de la sede electrónica municipal
(www.aytosalamanca.gob.es/sta), que lleva todos los procedimientos en un
JSON incrustado (`dataset_CATSERV`), y después la ficha de cada trámite
visible para sacar la documentación a presentar, plazos, órgano gestor,
formularios, etc. No inventa nada: si la ficha no trae un apartado, el campo
queda vacío y la página lo omite.

El HTML de cada apartado se reduce a etiquetas seguras (p, ul, ol, li,
strong, br, a con http/https) para poder pintarlo tal cual en Jekyll.

Uso (desde la raíz del repo):
    python3 scripts/tramites/actualizar_tramites.py
    python3 scripts/tramites/actualizar_tramites.py --limite 5   # prueba

Pide una ficha por segundo para no cargar la sede. Solo librería estándar.
"""
import argparse
import html
import json
import re
import sys
import time
import urllib.request
from datetime import date
from html.parser import HTMLParser
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SALIDA = ROOT / "_data" / "tramites.json"
BASE = "https://www.aytosalamanca.gob.es"
CATALOGO = BASE + "/sta/CarpetaPublic/doEvent?APP_CODE=STA&PAGE_CODE=CATALOGO"
FICHA = BASE + "/sta/CarpetaPublic/?APP_CODE=STA&PAGE_CODE=CATALOGO&DETALLE={}"
UA = "Mozilla/5.0 (compatible; OpenSalamancaBot/1.0; +https://opensalamanca.es)"

# Apartados de la ficha que se guardan (etiqueta en la sede → clave)
APARTADOS = {
    "Descripción": "descripcion",
    "Destinatario": "destinatario",
    "Plazos de presentación": "plazo_presentacion",
    "Dónde": "donde",
    "Órgano gestor": "organo",
    "Plazo de resolución": "plazo_resolucion",
    "Efecto del silencio administrativo": "silencio",
    "Normativa": "normativa",
    "Tasas": "tasas",
    "Información adicional": "info_adicional",
}

# Nombre corto de los ámbitos de la sede (filtro de la página)
AMBITOS = {
    "Atención ciudadana": "Atención ciudadana",
    "Cultura, educación y bibliotecas": "Cultura y educación",
    "Derechos sociales e inclusión": "Servicios sociales",
    "Impuestos y tasas": "Impuestos y tasas",
    "Innovación y desarrollo económico local": "Empresas y empleo",
    "Juventud y deportes": "Juventud y deportes",
    "Medio ambiente, salud y consumo": "Medio ambiente y consumo",
    "Participación ciudadana": "Participación",
    "Protección ciudadana y movilidad": "Movilidad y seguridad",
    "Vivienda, urbanismo y obras": "Vivienda, urbanismo y obras",
}


def get(url):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept-Language": "es"})
    with urllib.request.urlopen(req, timeout=40) as r:
        return r.read().decode("utf-8", errors="replace")


class Limpiador(HTMLParser):
    """Deja solo etiquetas seguras; div y p pasan a <p>."""

    BLOQUE = {"p", "div"}
    PERMITIDAS = {"ul", "ol", "li", "strong", "b", "br", "a", "em", "i"}

    def __init__(self, base):
        super().__init__(convert_charrefs=True)
        self.base = base
        self.out = []
        self.abiertas = []

    def handle_starttag(self, tag, attrs):
        if tag in self.BLOQUE:
            self.out.append("\n<p>")
            self.abiertas.append("p")
        elif tag == "a":
            href = dict(attrs).get("href") or ""
            if href.startswith("/"):
                href = self.base + href
            if href.startswith(("http://", "https://")):
                self.out.append('<a href="%s" rel="noopener">' % html.escape(href, quote=True))
                self.abiertas.append("a")
            else:
                self.abiertas.append(None)
        elif tag in self.PERMITIDAS:
            tag = {"b": "strong", "i": "em"}.get(tag, tag)
            if tag == "br":
                self.out.append("<br>")
                return
            self.out.append("<%s>" % tag)
            self.abiertas.append(tag)

    def handle_endtag(self, tag):
        if tag in self.BLOQUE or tag == "a" or tag in self.PERMITIDAS - {"br"}:
            if self.abiertas:
                t = self.abiertas.pop()
                if t:
                    self.out.append("</%s>" % t)

    def handle_data(self, data):
        self.out.append(html.escape(data, quote=False))

    def resultado(self):
        s = "".join(self.out)
        s = s.replace("\xa0", " ")
        s = re.sub(r"[ \t\r]+", " ", s)
        # párrafos vacíos y anidados
        for _ in range(3):
            s = re.sub(r"<p>\s*(<br>\s*)*</p>", "", s)
            s = re.sub(r"<p>\s*<p>", "<p>", s)
            s = re.sub(r"</p>\s*</p>", "</p>", s)
            s = re.sub(r"<p>\s*(<(?:ul|ol)>)", r"\1", s)
            s = re.sub(r"(</(?:ul|ol)>)\s*</p>", r"\1", s)
            s = re.sub(r"<strong>\s*</strong>", "", s)
        s = re.sub(r"\s*\n\s*", "\n", s).strip()
        return s


def limpiar(fragmento):
    p = Limpiador(BASE)
    p.feed(fragmento)
    p.close()
    return p.resultado()


def texto(fragmento):
    t = re.sub(r"<[^>]+>", " ", fragmento)
    return re.sub(r"\s+", " ", html.unescape(t)).strip()


def leer_catalogo():
    s = get(CATALOGO)
    i = s.find("var dataset_CATSERV")
    if i < 0:
        sys.exit("No encuentro dataset_CATSERV en el catálogo: ¿ha cambiado la sede?")
    j = s.find("[", i)
    datos, _ = json.JSONDecoder().raw_decode(s[j:])
    return datos


def leer_ficha(dboid):
    s = get(FICHA.format(dboid))
    ficha = {}
    for m in re.finditer(
        r'<dt class="entry-label\s*">(.*?)</dt>\s*<dd class="entry-value[^"]*">(.*?)</dd>\s*</div>',
        s, flags=re.S,
    ):
        etiqueta = texto(m.group(1))
        cuerpo = m.group(2)
        if etiqueta == "Formularios descargables":
            forms = []
            for a in re.finditer(r'<a class="link-icon[^"]*"[^>]*href="([^"]+)"[^>]*>(.*?)</a>', cuerpo, flags=re.S):
                nombre = texto(a.group(2))
                url = html.unescape(a.group(1))
                if url.startswith("/"):
                    url = BASE + url
                if nombre:
                    forms.append({"nombre": nombre, "url": url})
            ficha["formularios"] = forms
        elif etiqueta == "Documentos a presentar":
            grupos = []
            for g in re.finditer(r'<dt class="level0">(.*?)</dt>\s*<dd>(.*?)</dd>\s*</dl>', cuerpo, flags=re.S):
                docs = [texto(d) for d in re.findall(r"<dt>(.*?)</dt>", g.group(2), flags=re.S)]
                docs = [d for d in docs if d]
                if docs:
                    grupos.append({"grupo": texto(g.group(1)), "documentos": docs})
            ficha["documentos"] = grupos
        elif etiqueta == "Nivel de identificación del solicitante":
            ficha["identificacion"] = texto(cuerpo)
        elif etiqueta in APARTADOS:
            limpio = limpiar(cuerpo)
            # avisos genéricos que la sede repite en todas las fichas
            limpio = re.sub(r"<p>Le recomendamos que se suscriba.*?</p>", "", limpio, flags=re.S)
            limpio = re.sub(r"<p>NOTA: Los PDF aportados no pueden estar protegidos</p>", "", limpio)
            limpio = re.sub(r"^(?:\s*<br>\s*)+|(?:\s*<br>\s*)+$", "", limpio.strip())
            if texto(limpio):
                ficha[APARTADOS[etiqueta]] = limpio
    ficha["online"] = "enterNewReg(" in s
    return ficha


def slug(t):
    t = t.lower()
    for a, b in zip("áéíóúüñ", "aeiouun"):
        t = t.replace(a, b)
    return re.sub(r"[^a-z0-9]+", "-", t).strip("-")[:80]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--limite", type=int, default=0, help="solo las N primeras fichas (pruebas)")
    ap.add_argument("--pausa", type=float, default=1.0)
    args = ap.parse_args()

    catalogo = [c for c in leer_catalogo() if c.get("showProcInList")]
    catalogo.sort(key=lambda c: c["name"].strip().lower())
    if args.limite:
        catalogo = catalogo[: args.limite]
    print(f"{len(catalogo)} trámites visibles en el catálogo", file=sys.stderr)

    tramites, fallos, ids = [], [], set()
    for n, c in enumerate(catalogo, 1):
        nombre = re.sub(r"\s+", " ", c["name"]).strip()
        try:
            ficha = leer_ficha(c["dboid"])
        except Exception as e:  # la sede falla a ratos: se apunta y se sigue
            fallos.append(nombre)
            print(f"  [{n}] ERROR {nombre}: {e}", file=sys.stderr)
            ficha = {}
        ambitos = [AMBITOS.get(k["description"], k["description"]) for k in c.get("keywordList") or []]
        canales = [x for x, ok in (("presencial", c.get("presential")), ("online", c.get("telematic")),
                                   ("teléfono", c.get("telefonic"))) if ok]
        tid = slug(nombre)
        while tid in ids:
            tid += "-2"
        ids.add(tid)
        t = {
            "id": tid,
            "codigo": c.get("code", "").strip(),
            "nombre": nombre,
            "familia": (c.get("nameFamily") or "").strip(),
            "ambitos": ambitos,
            "canales": canales,
            "url": FICHA.format(c["dboid"]),
        }
        t.update(ficha)
        tramites.append(t)
        print(f"  [{n}/{len(catalogo)}] {nombre}", file=sys.stderr)
        time.sleep(args.pausa)

    if len(fallos) > len(catalogo) * 0.2:
        sys.exit(f"Demasiados fallos ({len(fallos)}): no se sobrescribe {SALIDA}")

    salida = {
        "actualizado": date.today().isoformat(),
        "fuente": "Catálogo de servicios de la Sede Electrónica del Ayuntamiento de Salamanca",
        "fuente_url": CATALOGO,
        "total": len(tramites),
        "fallos": fallos,
        "tramites": tramites,
    }
    SALIDA.write_text(json.dumps(salida, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(f"Escrito {SALIDA} ({len(tramites)} trámites, {len(fallos)} fallos)", file=sys.stderr)


if __name__ == "__main__":
    main()
