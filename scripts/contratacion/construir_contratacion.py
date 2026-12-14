"""Une los meses extraídos de PLACSP (extraer_placsp.py) y genera
contratacion-salamanca.json con los contratos adjudicados por el Ayuntamiento de
Salamanca y sus entidades dependientes que publican en la Plataforma.

Uso: python construir_contratacion.py <dir_cache> <salida.json> [<dir_empresas>]

- Una licitación aparece en muchos meses (cada cambio de estado la republica):
  se queda la versión con la fecha de actualización más reciente.
- Cada resultado (TenderResult) es una adjudicación, normalmente un lote.
- El año es el de la fecha de adjudicación.
- No se publican NIF: solo sirven para agrupar adjudicatarios con nombres distintos.
"""
import glob, json, os, re, sys, unicodedata, collections, datetime

PROC = {'1': 'Abierto', '2': 'Restringido', '3': 'Negociado sin publicidad', '4': 'Negociado con publicidad',
        '5': 'Diálogo competitivo', '6': 'Contrato menor', '7': 'Derivado de acuerdo marco',
        '8': 'Concurso de proyectos', '9': 'Abierto simplificado', '10': 'Asociación para la innovación',
        '11': 'Derivado de asociación para la innovación', '12': 'Sistema dinámico de adquisición',
        '13': 'Licitación con negociación', '100': 'Normas internas', '999': 'Otros'}
TIPO = {'1': 'Suministros', '2': 'Servicios', '3': 'Obras', '21': 'Gestión de servicios públicos',
        '22': 'Concesión de servicios', '31': 'Concesión de obras públicas', '32': 'Concesión de obras',
        '40': 'Colaboración público-privada', '7': 'Administrativo especial', '8': 'Privado', '50': 'Patrimonial',
        '999': 'Otros'}
ADJUDICADO = {'2', '8', '9'}          # adjudicado definitivamente, adjudicado, formalizado
DESIERTO = {'3', '6', '7'}
# Personas jurídicas: NIF que empieza por letra de sociedad/entidad (no DNI/NIE)
NIF_ENTIDAD = re.compile(r'^[ABCDEFGHJNPQRSUVW]\d{7}[0-9A-J]$')


DESDE = '2023-01-01'   # el Ayuntamiento empezó a publicar en la Plataforma en octubre de 2022
# Entidades dependientes del Ayuntamiento con perfil propio (la Plataforma las cuelga de «Salamanca»)
MUNICIPALES = ('Fundación Salamanca Ciudad de Cultura y Saberes', 'Patronato Municipal de la Vivienda',
               'Organismo Autónomo de Gestión Económica y Recaudación', 'Zona de Actividades Logísticas de Salamanca')
SOCIEDAD = re.compile(r'\b(s\.?\s?[al]\.?\s?u?\.?|sau|slu|sll|slp|ute|u\.t\.e|sociedad|asociaci[oó]n|club|fundaci[oó]n|'
                      r'universidad|cooperativa|coop|federaci[oó]n|ayuntamiento|diputaci[oó]n|instituto|consorcio|'
                      r'compa[nñ][ií]a|grupo|servicios|ingenier[ií]a|construcciones|limited|ltd|gmbh|inc|scl|srl|s\.r\.l|scclp|b\.v)\b|a\.?i\.?e\.?$', re.I)


def es_capital(x):
    """Órganos del municipio de Salamanca (Alcaldía, Junta de Gobierno) y entidades municipales."""
    p = x['padres']
    if p[:2] == ['Salamanca', 'Ayuntamientos']:
        return True
    return len(p) > 1 and p[1] == 'Salamanca' and any(k in (p[0] or '') for k in MUNICIPALES)


def es_entidad(nif, nombre):
    """Persona jurídica salvo que el NIF sea un DNI/NIE o venga enmascarado (la Plataforma enmascara
    con «*» los de personas físicas) y el nombre no sea claramente el de una sociedad."""
    nif = (nif or '').upper()
    if NIF_ENTIDAD.match(nif):
        return True
    persona = bool(re.match(r'^(\d{8}[A-Z]|[XYZKLM]\d{7}[A-Z])$', nif)) or '*' in nif or 'autonomo' in (nombre or '').lower()
    return not persona or bool(SOCIEDAD.search(nombre or ''))


def norm(s):
    s = unicodedata.normalize('NFKD', (s or '').lower()).encode('ascii', 'ignore').decode()
    s = re.sub(r'[^a-z0-9 ]', ' ', s)
    s = re.sub(r'\b(s ?l ?u?|s ?a ?u?|sociedad limitada|sociedad anonima|slp|sll|sau|slu|coop|s coop)\b', ' ', s)
    return re.sub(r'\s+', ' ', s).strip()


def corto(s, n=180):
    s = re.sub(r'\s+', ' ', s or '').strip()
    return s if len(s) <= n else s[:n - 1].rsplit(' ', 1)[0] + '…'


def main():
    cache, salida = sys.argv[1], sys.argv[2]
    dir_emp = sys.argv[3] if len(sys.argv) > 3 else None
    ultimo, meses = {}, []
    for f in sorted(glob.glob(os.path.join(cache, 'licitaciones_*.json'))):
        meses.append(re.search(r'_(\d{6})\.json$', f).group(1))
        for x in json.load(open(f, encoding='utf-8')):
            if not es_capital(x):
                continue
            k = x['id']
            if k not in ultimo or (x['actualizado'] or '') > (ultimo[k]['actualizado'] or ''):
                ultimo[k] = x
    meses.sort()
    # Fichas de empresas del portal, para enlazar adjudicatarios por razón social
    fichas = {}
    if dir_emp:
        for f in glob.glob(os.path.join(dir_emp, '*.json')):
            d = json.load(open(f, encoding='utf-8'))
            for n in (d.get('razon_social'), d.get('nombre_habitual')):
                if n and len(norm(n)) > 4:
                    fichas[norm(n)] = '/empresas/' + d['slug']

    contratos, desiertos, organos = [], collections.Counter(), collections.Counter()
    for x in ultimo.values():
        organos[x['organo']] += 1
        lotes = {l['id']: l for l in x['lotes']}
        for r in x['resultados']:
            fecha = r['fecha_adjudicacion'] or r['fecha_formalizacion']
            if not fecha:
                continue
            anio = fecha[:4]
            if fecha < DESDE:
                continue
            if r['resultado'] in DESIERTO:
                desiertos[anio] += 1
                continue
            if r['resultado'] not in ADJUDICADO or not r['ganadores']:
                continue
            g = r['ganadores'][0]
            nif = g['ids'].get('NIF', '').upper().replace('-', '').replace(' ', '')
            entidad = es_entidad(nif, g['nombre'])
            lote = lotes.get(r['lote']) if r['lote'] else None
            licitacion = lote['importe_sin_iva'] if lote else (x['importe_sin_iva'] if len(x['lotes']) <= 1 else None)
            importe, tipo_imp = r['adjudicado_sin_iva'], 'adjudicado'
            if not importe or importe <= 0:
                # Sin importe adjudicado publicado: si hay un solo adjudicatario para ese contrato o lote,
                # el presupuesto de licitación es el máximo posible; con varios, el reparto no se conoce.
                mismos = [q for q in x['resultados'] if q['lote'] == r['lote'] and q['resultado'] in ADJUDICADO]
                if len(mismos) == 1 and len(r['ganadores']) == 1 and licitacion and licitacion > 0:
                    importe, tipo_imp = licitacion, 'licitacion'
                else:
                    importe, tipo_imp = None, None
            contratos.append({
                'fecha': fecha,
                'expediente': x['expediente'],
                'objeto': corto(x['objeto']),
                'lote': corto(lote['objeto'], 120) if lote and len(x['lotes']) > 1 else None,
                'tipo': TIPO.get(x['tipo'], 'Otros'),
                'procedimiento': PROC.get(x['procedimiento'], 'Sin indicar'),
                'organo': x['organo'],
                'adjudicatario': re.sub(r'\s+', ' ', g['nombre'] or '').strip(),
                'ute': len(r['ganadores']) > 1 or 'u.t.e' in (g['nombre'] or '').lower() or ' ute' in (g['nombre'] or '').lower(),
                '_clave': nif or norm(g['nombre']),
                '_entidad': entidad,
                'importe_sin_iva': round(importe, 2) if importe else None,
                'importe_tipo': tipo_imp,
                'licitacion_sin_iva': round(licitacion, 2) if licitacion and licitacion > 0 else None,
                'ofertas': int(r['ofertas']) if r['ofertas'] else None,
                'pyme': {'true': True, 'false': False}.get(r['pyme']),
                'url': x['url'],
            })
    contratos.sort(key=lambda c: (c['fecha'], c['expediente'] or ''), reverse=True)

    # Agregados por año
    anios = {}
    for c in contratos:
        a = anios.setdefault(c['fecha'][:4], {'adjudicaciones': 0, 'importe': 0.0, 'con_importe': 0,
                                               'procedimiento': collections.defaultdict(lambda: [0, 0.0]),
                                               'tipo': collections.defaultdict(lambda: [0, 0.0]),
                                               'ofertas': collections.Counter(), 'pyme': [0, 0, 0.0, 0.0],
                                               'expedientes': set(), 'adj_pub': 0.0, 'n_lic': 0, 'n_sin': 0})
        a['adjudicaciones'] += 1
        a['expedientes'].add(c['expediente'])
        imp = c['importe_sin_iva'] or 0
        a['importe'] += imp
        a['con_importe'] += 1 if c['importe_sin_iva'] else 0
        if c['importe_tipo'] == 'adjudicado':
            a['adj_pub'] += imp
        elif c['importe_tipo'] == 'licitacion':
            a['n_lic'] += 1
        else:
            a['n_sin'] += 1
        a['procedimiento'][c['procedimiento']][0] += 1
        a['procedimiento'][c['procedimiento']][1] += imp
        a['tipo'][c['tipo']][0] += 1
        a['tipo'][c['tipo']][1] += imp
        if c['ofertas']:
            a['ofertas']['1' if c['ofertas'] == 1 else '2-3' if c['ofertas'] <= 3 else '4+'] += 1
        if c['pyme'] is not None:
            a['pyme'][1] += 1
            a['pyme'][3] += imp
            if c['pyme']:
                a['pyme'][0] += 1
                a['pyme'][2] += imp
    for y, a in anios.items():
        ofs = [c['ofertas'] for c in contratos if c['fecha'][:4] == y and c['ofertas']]
        anios[y] = {
            'adjudicaciones': a['adjudicaciones'],
            'expedientes': len(a['expedientes']),
            'importe_sin_iva': round(a['importe'], 2),
            'importe_adjudicado_publicado': round(a['adj_pub'], 2),
            'con_importe_licitacion': a['n_lic'],
            'sin_importe': a['n_sin'],
            'desiertos': desiertos.get(y, 0),
            'procedimiento': {k: {'n': v[0], 'importe': round(v[1], 2)} for k, v in
                              sorted(a['procedimiento'].items(), key=lambda kv: -kv[1][1])},
            'tipo': {k: {'n': v[0], 'importe': round(v[1], 2)} for k, v in
                     sorted(a['tipo'].items(), key=lambda kv: -kv[1][1])},
            'ofertas': {'con_dato': len(ofs), 'media': round(sum(ofs) / len(ofs), 1) if ofs else None,
                        'una': a['ofertas']['1'], 'dos_tres': a['ofertas']['2-3'], 'cuatro_mas': a['ofertas']['4+']},
            'pyme': {'con_dato': a['pyme'][1], 'n': a['pyme'][0], 'importe': round(a['pyme'][2], 2),
                     'importe_con_dato': round(a['pyme'][3], 2)},
        }

    # Adjudicatarios (solo personas jurídicas: no se destacan personas físicas)
    por = {}
    for c in contratos:
        if not c['_entidad']:
            continue
        p = por.setdefault(c['_clave'], {'nombres': collections.Counter(), 'n': 0, 'importe': 0.0, 'anios': set(),
                                         'una_oferta': 0, 'lic': 0})
        p['nombres'][c['adjudicatario']] += 1
        p['n'] += 1
        p['importe'] += c['importe_sin_iva'] or 0
        p['anios'].add(c['fecha'][:4])
        p['una_oferta'] += 1 if c['ofertas'] == 1 else 0
        p['lic'] += 1 if c['importe_tipo'] == 'licitacion' else 0
    adj = []
    for p in por.values():
        nombre = p['nombres'].most_common(1)[0][0].rstrip(' -,')
        adj.append({'nombre': nombre, 'contratos': p['n'], 'importe_sin_iva': round(p['importe'], 2),
                    'anios': sorted(p['anios']), 'con_una_oferta': p['una_oferta'],
                    'con_importe_licitacion': p['lic'],
                    'ficha': fichas.get(norm(nombre))})
    adj.sort(key=lambda a: -a['importe_sin_iva'])

    for c in contratos:
        if not c['_entidad']:
            c['adjudicatario'] = 'Persona física'
        c.pop('_clave'); c.pop('_entidad')
        c['ficha'] = fichas.get(norm(c['adjudicatario']))

    total = sum(a['importe_sin_iva'] for a in adj)
    out = {
        'fuente': 'Plataforma de Contratación del Sector Público (Ministerio de Hacienda), datos abiertos de '
                  'licitaciones publicadas en los perfiles del contratante (sindicación 643).',
        'fuente_url': 'https://www.hacienda.gob.es/es-ES/GobiernoAbierto/Datos%20Abiertos/Paginas/LicitacionesContratante.aspx',
        'generado': datetime.date.today().isoformat(),
        'cobertura': {'desde': meses[0][:4] + '-' + meses[0][4:], 'hasta': meses[-1][:4] + '-' + meses[-1][4:],
                      'meses': len(meses)},
        'organos': dict(organos.most_common()),
        'notas': [
            'Importes sin IVA. Cada fila es una adjudicación (un lote, si el contrato se divide en lotes).',
            'importe_tipo «adjudicado»: importe de adjudicación publicado. «licitacion»: el Ayuntamiento publicó 0 o nada como '
            'importe adjudicado y se usa el presupuesto de licitación, que es el máximo posible. Vacío: varios adjudicatarios '
            'sin importe publicado, reparto desconocido.',
            'Desde 2023: el Ayuntamiento empezó a publicar en la Plataforma en octubre de 2022.',
            'El año es el de la fecha de adjudicación.',
            'No incluye contratos menores: el Ayuntamiento de Salamanca no los publica en la Plataforma.',
            'Los adjudicatarios personas físicas aparecen como «Persona física» y no se incluyen en el ranking.',
        ],
        'anios': dict(sorted(anios.items())),
        'adjudicatarios': adj[:50],
        'adjudicatarios_total': len(adj),
        'concentracion_top10_pct': round(100 * sum(a['importe_sin_iva'] for a in adj[:10]) / total, 1) if total else None,
        'contratos': contratos,
    }
    json.dump(out, open(salida, 'w', encoding='utf-8'), ensure_ascii=False, separators=(',', ':'))
    print(len(ultimo), 'licitaciones,', len(contratos), 'adjudicaciones,', len(adj), 'adjudicatarios')
    for y, a in sorted(anios.items()):
        print(y, a['adjudicaciones'], round(a['importe_sin_iva'] / 1e6, 2), 'M€', a['ofertas'], a['pyme']['n'], '/', a['pyme']['con_dato'])


if __name__ == '__main__':
    main()
