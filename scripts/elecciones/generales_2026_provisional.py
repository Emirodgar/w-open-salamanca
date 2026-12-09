#!/usr/bin/env python3
"""Genera elecciones/generales-2026-11.json (Congreso, 29N 2026) desde el escrutinio PROVISIONAL.

Fuente: web oficial de resultados del Ministerio del Interior (resultados.29neleccionesgenerales.es),
endpoint backend-difu/scope/data/getScopeData/<scope>/1/2/1/0 de cada uno de los 362 municipios.
Ese servidor rechaza peticiones que no vengan de un navegador, así que los datos se extrajeron
desde el navegador a un texto compacto:  INE(3 cifras)|censo|votantes|blancos|nulos|SIGLASvotos ...
(PRE = PREPAL, POD = PODEMOS).

Uso: python scripts/elecciones/generales_2026_provisional.py <compacto.txt> <poblacion_ine.json>
Cuando infoelectoral publique el fichero definitivo (02202611_MUNI), sustituir este JSON por el oficial.
"""
import json, re, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
ALIAS = {'PRE': 'PREPAL', 'POD': 'PODEMOS'}
src, pobf = sys.argv[1], sys.argv[2]
pob = json.load(open(pobf, encoding='utf-8'))
nombres = {k: v['nombre'] for k, v in json.load(open(ROOT / 'elecciones/generales-2023-07.json', encoding='utf-8'))['municipios'].items()}

munis, tot = {}, {}
for line in open(src, encoding='utf-8'):
    if not line.strip():
        continue
    ine, censo, votantes, blancos, nulos, res = line.rstrip('\n').split('|')
    code = '37' + ine
    resultados = []
    for tok in res.split():
        s, v = re.match(r'(.+?)(\d+)$', tok).groups()
        s = ALIAS.get(s, s)
        resultados.append({'siglas': s, 'votos': int(v)})
        tot[s] = tot.get(s, 0) + int(v)
    munis[code] = {'nombre': nombres[code], 'poblacion': pob['pob'][code], 'censo': int(censo),
                   'votantes': int(votantes), 'blancos': int(blancos), 'nulos': int(nulos), 'resultados': resultados}

out = {
    'id': 'generales-2026-11', 'tipo': 'Generales (Congreso de los Diputados)', 'fecha': '2026-11-29',
    'etiqueta': 'Generales, 29 de noviembre de 2026',
    'fuente': 'Ministerio del Interior, escrutinio provisional (resultados.29neleccionesgenerales.es), 100 % escrutado; '
              f'población: INE, cifras oficiales a 1 de enero de {pob["anio"]}. Pendiente de sustituir por los datos definitivos de infoelectoral.',
    'provisional': True,
    'totales_provincia': dict(sorted(tot.items(), key=lambda x: -x[1])),
    'municipios': dict(sorted(munis.items())),
}
json.dump(out, open(ROOT / 'elecciones/generales-2026-11.json', 'w', encoding='utf-8', newline='\n'), ensure_ascii=False, separators=(',', ':'))
print(len(munis), out['totales_provincia'])
print('censo', sum(m['censo'] for m in munis.values()), 'votantes', sum(m['votantes'] for m in munis.values()),
      'validos', sum(m['votantes'] - m['nulos'] for m in munis.values()))
bad = [k for k, m in munis.items() if sum(r['votos'] for r in m['resultados']) + m['blancos'] + m['nulos'] != m['votantes']]
print('municipios con suma != votantes:', bad)
