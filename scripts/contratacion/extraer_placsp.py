"""Extrae de los datos abiertos de la Plataforma de Contratación del Sector Público
(PLACSP) las licitaciones de los órganos de contratación de la provincia de Salamanca.

Uso:
  python extraer_placsp.py <dir_trabajo> <AAAAMM> [<AAAAMM> ...] [--menores] [--hilos N]

Por cada mes descarga el ZIP mensual de PLACSP (unos 200 MB), lo recorre, guarda
<dir_trabajo>/<feed>_<AAAAMM>.json con las entradas de Salamanca y borra el ZIP.
Si el JSON del mes ya existe, el mes se salta (la descarga se puede reanudar).

Feeds:
  licitaciones (por defecto): sindicacion_643, licitacionesPerfilesContratanteCompleto3
  --menores:                  sindicacion_1143, contratosMenoresPerfilesContratantes
Documentación: https://www.hacienda.gob.es/es-ES/GobiernoAbierto/Datos%20Abiertos/Paginas/LicitacionesContratante.aspx
"""
import json, os, subprocess, sys, zipfile, re
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor

FEEDS = {
    'licitaciones': 'https://contrataciondelsectorpublico.gob.es/sindicacion/sindicacion_643/licitacionesPerfilesContratanteCompleto3_{m}.zip',
    'menores': 'https://contrataciondelsectorpublico.gob.es/sindicacion/sindicacion_1143/contratosMenoresPerfilesContratantes_{m}.zip',
}


def ln(el):
    return el.tag.rsplit('}', 1)[-1]


def hijos(el, nombre):
    return [c for c in el if ln(c) == nombre]


def hijo(el, *ruta):
    for nombre in ruta:
        if el is None:
            return None
        el = next((c for c in el if ln(c) == nombre), None)
    return el


def txt(el, *ruta):
    e = hijo(el, *ruta) if ruta else el
    return e.text.strip() if e is not None and e.text else None


def num(el, *ruta):
    v = txt(el, *ruta)
    try:
        return float(v) if v is not None else None
    except ValueError:
        return None


def cadena_padres(party):
    """Nombres de la jerarquía ParentLocatedParty, del más cercano al más lejano."""
    out, p = [], hijo(party, 'ParentLocatedParty')
    while p is not None:
        out.append(txt(p, 'PartyName', 'Name'))
        p = hijo(p, 'ParentLocatedParty')
    return out


def ids(party_el):
    d = {}
    for pid in hijos(party_el, 'PartyIdentification'):
        i = hijo(pid, 'ID')
        if i is not None and i.text:
            d[i.get('schemeName') or 'ID'] = i.text.strip()
    return d


def entrada(e):
    cfs = hijo(e, 'ContractFolderStatus')
    if cfs is None:
        return None
    lcp = hijo(cfs, 'LocatedContractingParty')
    if lcp is None:
        return None
    padres = cadena_padres(lcp)
    if 'Salamanca' not in padres or 'Castilla y León' not in padres:
        return None
    party = hijo(lcp, 'Party')
    pp = hijo(cfs, 'ProcurementProject')
    tp = hijo(cfs, 'TenderingProcess')
    link = hijo(e, 'link')
    d = {
        'id': txt(e, 'id'),
        'url': link.get('href') if link is not None else None,
        'actualizado': txt(e, 'updated'),
        'expediente': txt(cfs, 'ContractFolderID'),
        'estado': txt(cfs, 'ContractFolderStatusCode'),
        'organo': txt(party, 'PartyName', 'Name'),
        'organo_ids': ids(party) if party is not None else {},
        'tipo_organo': txt(lcp, 'ContractingPartyTypeCode'),
        'padres': padres,
        'objeto': txt(pp, 'Name'),
        'tipo': txt(pp, 'TypeCode'),
        'subtipo': txt(pp, 'SubTypeCode'),
        'importe_sin_iva': num(pp, 'BudgetAmount', 'TaxExclusiveAmount'),
        'importe_con_iva': num(pp, 'BudgetAmount', 'TotalAmount'),
        'valor_estimado': num(pp, 'BudgetAmount', 'EstimatedOverallContractAmount'),
        'cpv': [c.text.strip() for r in hijos(pp, 'RequiredCommodityClassification') if pp is not None
                for c in r if ln(c) == 'ItemClassificationCode' and c.text] if pp is not None else [],
        'procedimiento': txt(tp, 'ProcedureCode'),
        'urgencia': txt(tp, 'UrgencyCode'),
        'lotes': [],
        'resultados': [],
    }
    for lot in hijos(cfs, 'ProcurementProjectLot'):
        lpp = hijo(lot, 'ProcurementProject')
        d['lotes'].append({'id': txt(lot, 'ID'), 'objeto': txt(lpp, 'Name'),
                           'importe_sin_iva': num(lpp, 'BudgetAmount', 'TaxExclusiveAmount')})
    for tr in hijos(cfs, 'TenderResult'):
        atp = hijo(tr, 'AwardedTenderedProject')
        ganadores = []
        for wp in hijos(tr, 'WinningParty'):
            ganadores.append({'nombre': txt(wp, 'PartyName', 'Name'), 'ids': ids(wp)})
        d['resultados'].append({
            'resultado': txt(tr, 'ResultCode'),
            'fecha_adjudicacion': txt(tr, 'AwardDate'),
            'ofertas': num(tr, 'ReceivedTenderQuantity'),
            'oferta_min': num(tr, 'LowerTenderAmount'),
            'oferta_max': num(tr, 'HigherTenderAmount'),
            'pyme': txt(tr, 'SMEAwardedIndicator'),
            'ganadores': ganadores,
            'lote': txt(atp, 'ProcurementProjectLotID'),
            'adjudicado_sin_iva': num(atp, 'LegalMonetaryTotal', 'TaxExclusiveAmount'),
            'adjudicado_con_iva': num(atp, 'LegalMonetaryTotal', 'PayableAmount'),
            'fecha_formalizacion': txt(tr, 'Contract', 'IssueDate'),
        })
    return d


def procesa_atom(datos, out):
    texto = datos.decode('utf-8', errors='replace')
    i = texto.find('<entry>')
    if i < 0:
        return
    cabecera = texto[:i]
    raiz = cabecera[cabecera.find('<feed'):]
    raiz = raiz[:raiz.find('>') + 1]
    for trozo in texto[i:].split('<entry>')[1:]:
        if 'Salamanca' not in trozo:
            continue
        trozo = trozo.split('</entry>')[0]
        try:
            el = ET.fromstring(raiz + '<entry>' + trozo + '</entry></feed>')
        except ET.ParseError:
            continue
        d = entrada(hijo(el, 'entry'))
        if d:
            out.append(d)


def procesa_mes(work, feed, m):
    destino = os.path.join(work, f'{feed}_{m}.json')
    if os.path.exists(destino):
        return m, 'ya estaba'
    z = os.path.join(work, f'{feed}_{m}.zip')
    for intento in range(4):
        r = subprocess.run(['curl', '-sfL', '--retry', '3', '-m', '3600', '-o', z, FEEDS[feed].format(m=m)])
        if r.returncode == 0 and zipfile.is_zipfile(z):
            break
    else:
        return m, 'ERROR de descarga'
    out = []
    with zipfile.ZipFile(z) as zf:
        for n in zf.namelist():
            if n.endswith('.atom'):
                procesa_atom(zf.read(n), out)
    with open(destino, 'w', encoding='utf-8') as f:
        json.dump(out, f, ensure_ascii=False)
    os.remove(z)
    return m, f'{len(out)} entradas'


def main():
    args = sys.argv[1:]
    feed = 'menores' if '--menores' in args else 'licitaciones'
    hilos = 3
    if '--hilos' in args:
        hilos = int(args[args.index('--hilos') + 1])
        del args[args.index('--hilos'):args.index('--hilos') + 2]
    args = [a for a in args if a != '--menores']
    work, meses = args[0], args[1:]
    os.makedirs(work, exist_ok=True)
    with ThreadPoolExecutor(hilos) as ex:
        for m, msg in ex.map(lambda m: procesa_mes(work, feed, m), meses):
            print(feed, m, msg, flush=True)


if __name__ == '__main__':
    main()
