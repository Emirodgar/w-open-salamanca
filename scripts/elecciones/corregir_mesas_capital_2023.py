#!/usr/bin/env python3
"""Corrige la participación de las mesas de la capital (generales 2023) y regenera las cifras de su página.

El campo `votantes` del JSON venía del avance de participación de las 18:00, no del escrutinio.
Se recalcula como candidaturas + blancos + nulos (votantes reales en una elección de voto único).
El % del partido más votado pasa a calcularse sobre votos válidos (candidaturas + blancos),
que es la definición oficial. Idempotente.
"""
import json, re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
JP = ROOT / 'elecciones/mesas-salamanca-capital-2023-07.json'
HP = ROOT / 'voto-mesas-salamanca-capital.html'
coma = lambda x: f'{x:.1f}'.replace('.', ',')

d = json.loads(JP.read_text(encoding='utf-8'))
M = d['mesas']
for m in M.values():
    cand = sum(r['votos'] for r in m['resultados'])
    m['votantes'] = cand + m['blancos'] + m['nulos']
for k, D in d['distritos'].items():
    D['votantes'] = sum(m['votantes'] for m in M.values() if m['distrito'] == k)
open(JP, 'w', encoding='utf-8', newline='\n').write(json.dumps(d, ensure_ascii=False, separators=(',', ':')))

val = lambda m: m['votantes'] - m['nulos']
pct = lambda m, s: 100 * next((r['votos'] for r in m['resultados'] if r['siglas'] == s), 0) / val(m)
part = lambda m: 100 * m['votantes'] / m['censo']
lab = lambda k: k.rsplit('-', 1)[0] if k.endswith('-U') else k

h = HP.read_text(encoding='utf-8')

# Tabla
filas = []
for k in sorted(M):
    m = M[k]; w = max(m['resultados'], key=lambda r: r['votos'])
    filas.append(f"\t\t\t\t<tr><td>{m['distrito']}</td><td>{m['seccion']}</td><td>{m['mesa']}</td><td>{m['censo']}</td>"
                 f"<td>{m['votantes']}</td><td>{part(m):.1f}%</td><td>{w['siglas']}</td><td>{w['votos']}</td><td>{100*w['votos']/val(m):.1f}%</td></tr>")
h = re.sub(r'(<tbody>\n)(.*?)(\t*\s*</tbody>)', lambda x: x.group(1) + '\n'.join(filas) + '\n\t\t\t  </tbody>', h, count=1, flags=re.S)

# Datos de los gráficos
for k, D in d['distritos'].items():
    h = re.sub(rf"('{k}': \{{ censo: {D['censo']}, votantes: )\d+", rf"\g<1>{D['votantes']}", h)
h = h.replace("y: { min: 40, max: 60, title: { display: true, text: '% de participación' } }",
              "y: { min: 60, max: 85, title: { display: true, text: '% de participación' } }")

# Textos destacados
dp = {k: 100 * D['votantes'] / D['censo'] for k, D in d['distritos'].items()}
lo, hi = min(dp, key=dp.get), max(dp, key=dp.get)
total = sum(D['votantes'] for D in d['distritos'].values()) / sum(D['censo'] for D in d['distritos'].values()) * 100
h = re.sub(r'<li><b>La participación</b>.*?</li>',
           f'<li><b>La participación</b> fue del {coma(total)}% en el conjunto de la capital y osciló entre el {coma(dp[lo])}% (Distrito {int(lo)}) y el {coma(dp[hi])}% (Distrito {int(hi)}).</li>', h, flags=re.S)
kpp = max(M, key=lambda k: pct(M[k], 'PP')); kps = max(M, key=lambda k: pct(M[k], 'PSOE'))
h = re.sub(r'(<li><b>La mesa más favorable al PP</b> de toda la capital fue la )[^<]*?(, con un )[\d,]+(% de los votos válidos\. En el extremo opuesto, la mesa )([\d-]+)( \(distrito \d\) fue la más favorable al PSOE, con un )[\d,]+(% de apoyo y solo un )[\d,]+',
           lambda x: f"{x.group(1)}{lab(kpp)} (sección {int(M[kpp]['seccion'])}, distrito {int(M[kpp]['distrito'])}){x.group(2)}{coma(pct(M[kpp],'PP'))}{x.group(3)}{lab(kps)} (distrito {int(M[kps]['distrito'])}) fue la más favorable al PSOE, con un {coma(pct(M[kps],'PSOE'))}{x.group(6)}{coma(pct(M[kps],'PP'))}", h, flags=re.S)
kmx = max(M, key=lambda k: part(M[k])); kmn = min(M, key=lambda k: part(M[k]))
h = re.sub(r'<li><b>La mesa con mayor participación</b>.*?</li>',
           f"<li><b>La mesa con mayor participación</b> fue la {lab(kmx)}, con un {coma(part(M[kmx]))}% de votantes sobre el censo; la de menor participación, la {lab(kmn)}, con un {coma(part(M[kmn]))}%.</li>", h, flags=re.S)
kvx = max(M, key=lambda k: pct(M[k], 'VOX'))
h = re.sub(r'<li><b>La mejor mesa de VOX</b>.*?</li>',
           f"<li><b>La mejor mesa de VOX</b> fue la {lab(kvx)}, con un {coma(pct(M[kvx],'VOX'))}% de los votos válidos.</li>", h, flags=re.S)
h = h.replace('Solo se muestra el partido más votado de cada mesa;',
              'Participación = votantes sobre censo; el porcentaje del partido más votado se calcula sobre votos válidos (candidaturas más votos en blanco). Solo se muestra el partido más votado de cada mesa;')
open(HP, 'w', encoding='utf-8', newline='\n').write(h)
print('ok', len(filas), 'filas; total', coma(total))
