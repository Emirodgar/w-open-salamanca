// "Salamanca ahora": datos del momento para el bloque de la home de
// opensalamanca.es que el navegador no puede pedir directamente porque las
// fuentes no permiten CORS. Temperatura, calidad del aire y agenda se piden
// desde la propia home; este Worker solo cubre:
//
//   incidencias  DGT, DATEX II (situaciones activas en la provincia)
//   farmacias    Consejo General de Farmacéuticos, guardias de Salamanca ciudad
//   embalses     embalses.net (boletín hidrológico semanal del MITECO)
//   gasolina     Ministerio, API de precios de carburantes (Salamanca ciudad)
//
// GET /  ->  { generado, incidencias, farmacias, embalses, gasolina }
// Cada bloque es null si su fuente falla; la home oculta esa tarjeta.
// Sin KV ni cron: la respuesta completa se guarda 10 min en la caché de
// Cloudflare y cada fuente con su propio cacheTtl.

const ORIGEN_PERMITIDO = 'https://opensalamanca.es';
const TTL_RESPUESTA = 600; // s
const UA = 'Mozilla/5.0 (compatible; opensalamanca.es; +https://opensalamanca.es)';

const FUENTES = {
	dgt: 'https://nap.dgt.es/datex2/v3/dgt/SituationPublication/datex2_v37.xml',
	farmacias: 'https://farmaciasguardia.farmaceuticos.com/web_guardias/Guardias.asp',
	farmaciasWeb: 'https://farmaciasguardia.farmaceuticos.com/web_guardias/publico/Provincia_pNew.asp?id=37',
	embalses: 'https://www.embalses.net/provincia-2-salamanca.html',
	gasolina: 'https://sedeaplicaciones.minetur.gob.es/ServiciosRESTCarburantes/PreciosCarburantes/EstacionesTerrestres/FiltroProvincia/37'
};

function cabeceras(origin) {
	const permitido = origin === ORIGEN_PERMITIDO || /^http:\/\/(localhost|127\.0\.0\.1)(:\d+)?$/.test(origin);
	return {
		'Access-Control-Allow-Origin': permitido ? origin : ORIGEN_PERMITIDO,
		'Access-Control-Allow-Methods': 'GET, OPTIONS',
		'Vary': 'Origin',
		'Content-Type': 'application/json; charset=utf-8',
		'Cache-Control': `public, max-age=${TTL_RESPUESTA}`
	};
}

async function texto(url, ttl, codificacion = 'utf-8') {
	const r = await fetch(url, { headers: { 'User-Agent': UA }, cf: { cacheTtl: ttl, cacheEverything: true } });
	if (!r.ok) throw new Error(`${url} -> ${r.status}`);
	return new TextDecoder(codificacion).decode(await r.arrayBuffer());
}

// ---------- Hora de Madrid ----------

function partesMadrid(fecha = new Date()) {
	const p = Object.fromEntries(new Intl.DateTimeFormat('es-ES', {
		timeZone: 'Europe/Madrid', year: 'numeric', month: '2-digit', day: '2-digit',
		hour: '2-digit', minute: '2-digit', hourCycle: 'h23'
	}).formatToParts(fecha).map(x => [x.type, x.value]));
	return { dia: p.day, mes: p.month, anio: p.year, hora: +p.hour, minuto: +p.minute };
}

// ---------- DGT ----------

const TIPOS_INCIDENCIA = {
	roadMaintenance: 'obras',
	accident: 'accidentes',
	poorEnvironment: 'meteorología',
	environmentalObstruction: 'obstáculos',
	obstruction: 'obstáculos',
	vehicleObstruction: 'obstáculos',
	roadOrCarriagewayOrLaneManagement: 'cortes y restricciones'
};

async function incidencias() {
	const xml = await texto(FUENTES.dgt, 300, 'windows-1252');
	const marca = '<lse:province>Salamanca</lse:province>';
	const vistas = new Set();
	const lista = [];
	const ahora = Date.now();
	let i = xml.indexOf(marca);
	while (i !== -1) {
		const ini = xml.lastIndexOf('<sit:situation id="', i);
		const fin = xml.indexOf('</sit:situation>', i);
		if (ini === -1 || fin === -1) break;
		const id = xml.slice(ini + 19, xml.indexOf('"', ini + 19));
		if (!vistas.has(id)) {
			vistas.add(id);
			const b = xml.slice(ini, fin);
			const estado = (b.match(/<com:validityStatus>(\w+)</) || [])[1];
			const inicio = Date.parse((b.match(/<com:overallStartTime>([^<]+)</) || [])[1] || '');
			const final = Date.parse((b.match(/<com:overallEndTime>([^<]+)</) || [])[1] || '');
			const vigente = estado === 'active' ||
				(estado === 'definedByValidityTimeSpec' && !(inicio > ahora) && !(final < ahora));
			if (vigente) {
				const causa = (b.match(/<sit:causeType>(\w+)</) || [])[1] || '';
				lista.push({
					carretera: (b.match(/<loc:roadName>([^<]+)</) || [])[1] || '',
					tipo: TIPOS_INCIDENCIA[causa] || 'otras'
				});
			}
		}
		i = xml.indexOf(marca, fin);
	}
	const porTipo = {};
	for (const x of lista) porTipo[x.tipo] = (porTipo[x.tipo] || 0) + 1;
	return {
		total: lista.length,
		por_tipo: porTipo,
		carreteras: [...new Set(lista.map(x => x.carretera).filter(Boolean))],
		fuente: 'DGT (DATEX II)',
		url: 'https://infocar.dgt.es/etraffic/'
	};
}

// ---------- Farmacias de guardia ----------

function entidades(s) {
	const mapa = { amp: '&', nbsp: ' ', Ntilde: 'Ñ', ntilde: 'ñ', Aacute: 'Á', Eacute: 'É', Iacute: 'Í', Oacute: 'Ó', Uacute: 'Ú', aacute: 'á', eacute: 'é', iacute: 'í', oacute: 'ó', uacute: 'ú', Uuml: 'Ü', uuml: 'ü', ordf: 'ª', ordm: 'º' };
	return s.replace(/&(#\d+|\w+);/g, (m, e) => e[0] === '#' ? String.fromCharCode(+e.slice(1)) : (mapa[e] ?? m));
}

function capitaliza(s) {
	return s.toLowerCase().replace(/(^|[\s(,./-])(\p{L})/gu, (m, a, b) => a + b.toUpperCase());
}

function direcciones(trozo) {
	const re = /abbre\(\d+,\d+,\d+\)><font[^>]*>\s*([^<]+?)\s*<\/font>/g;
	const out = [];
	let m;
	while ((m = re.exec(trozo))) {
		const d = capitaliza(entidades(m[1]).replace(/\s*-\s*Salamanca\s*$/i, '').trim());
		if (d && !out.includes(d)) out.push(d);
	}
	return out;
}

async function farmacias() {
	const ahora = partesMadrid();
	const minutos = ahora.hora * 60 + ahora.minuto;
	// La guardia de noche va de las 22:00 a las 9:30 del día siguiente: de
	// madrugada la vigente es la de noche del día anterior.
	let dia = ahora, turno;
	if (minutos < 9 * 60 + 30) {
		dia = partesMadrid(new Date(Date.now() - 12 * 3600 * 1000));
		turno = 'noche';
	} else {
		turno = minutos >= 22 * 60 ? 'noche' : 'dia';
	}
	// Sin ceros a la izquierda: con «09/12/2026» la web devuelve una página sin guardias.
	const fecha = `${+dia.dia}/${+dia.mes}/${dia.anio}`;
	const html = await texto(`${FUENTES.farmacias}?date=${fecha}&provincia=37&vzona=37000001`, 1800, 'windows-1252');
	const corte = html.indexOf('GUARDIAS DE NOCHE');
	if (corte === -1) throw new Error(`Farmacias: formato inesperado (fecha ${fecha}, ${html.length} caracteres, título «${((html.match(/<title>([^<]*)/i) || [])[1] || '').trim()}»)`);
	const lista = direcciones(turno === 'noche' ? html.slice(corte) : html.slice(0, corte));
	if (!lista.length) throw new Error('Farmacias: sin direcciones');
	return {
		turno,
		horario: turno === 'noche' ? 'de 22:00 a 9:30' : 'de 9:30 a 22:00',
		direcciones: lista,
		fuente: 'Consejo General de Colegios Farmacéuticos',
		url: FUENTES.farmaciasWeb
	};
}

// ---------- Embalses ----------

const num = s => parseFloat(String(s).replace(/\./g, '').replace(',', '.'));

async function embalses() {
	const html = await texto(FUENTES.embalses, 6 * 3600);
	const i = html.indexOf('Agua embalsada (');
	if (i === -1) throw new Error('Embalses: formato inesperado');
	const fecha = html.slice(i + 16, html.indexOf(')', i));
	const bloque = html.slice(i, i + 3000);
	const res = [...bloque.matchAll(/class="Resultado">([-\d.,]+)</g)].map(m => num(m[1]));
	// Orden en la página: volumen, %, variación volumen, variación %, capacidad...
	if (res.length < 5 || !(res[1] >= 0 && res[1] <= 100)) throw new Error('Embalses: valores no válidos');
	let lista = null;
	try { lista = embalsesLista(html); } catch { /* el total provincial sigue valiendo aunque falle el detalle */ }
	return {
		fecha,
		porcentaje: res[1],
		volumen_hm3: res[0],
		capacidad_hm3: res[4],
		variacion_semana_pp: res[3],
		lista,
		fuente: 'embalses.net (boletín hidrológico MITECO)',
		url: FUENTES.embalses
	};
}

// Detalle por embalse. El mapa de la página trae un JSON «extras» con
// id → [slug, nombre, volumen hm³, capacidad hm³, %]; la tabla añade la
// variación semanal en hm³. La página llega en Latin-1 aunque declare UTF-8,
// así que los nombres con tilde se toman de esta tabla por id.
const NOMBRES_EMBALSE = { 70: 'Aldeadávila', 132: 'Irueña', 2: 'Águeda', 919: 'Navamuño' };

function embalsesLista(html) {
	const m = html.match(/"extras":(\{[^<]*?\]\})\s*\}\s*<\/script>/);
	if (!m) throw new Error('Embalses: sin detalle');
	const extras = JSON.parse(m[1]);
	const lista = Object.entries(extras).map(([id, e]) => {
		const [slug, nombre, volumen, capacidad, porcentaje] = e;
		const fila = html.match(new RegExp(`pantano-${slug}\\.html"[^>]*>[^<]*</a>\\s*</td>\\s*<td[^>]*>[^<]*</td>\\s*<td[^>]*>[^<]*</td>\\s*<td[^>]*>([-\\d.,]+)</td>`));
		return {
			id: +id,
			nombre: NOMBRES_EMBALSE[id] || nombre,
			volumen_hm3: +volumen,
			capacidad_hm3: +capacidad,
			porcentaje: +porcentaje,
			variacion_semana_hm3: fila ? num(fila[1]) : null,
			url: `https://www.embalses.net/pantano-${slug}.html`
		};
	}).filter(e => e.capacidad_hm3 > 0 && e.porcentaje >= 0 && e.porcentaje <= 100);
	if (!lista.length) throw new Error('Embalses: detalle vacío');
	return lista.sort((a, b) => b.capacidad_hm3 - a.capacidad_hm3);
}

// ---------- Gasolina ----------

async function gasolina() {
	// La API del Ministerio devuelve 503 a ratos: un reintento antes de dar el bloque por perdido.
	let crudo;
	try { crudo = await texto(FUENTES.gasolina, 3600); }
	catch { await new Promise(r => setTimeout(r, 1500)); crudo = await texto(FUENTES.gasolina, 3600); }
	const d = JSON.parse(crudo);
	const estaciones = (d.ListaEESSPrecio || []).filter(e => (e.Municipio || '').trim().toLowerCase() === 'salamanca');
	const masBarata = campo => {
		let mejor = null;
		for (const e of estaciones) {
			const p = num(e[campo] || '');
			if (p > 0 && (!mejor || p < mejor.precio)) {
				mejor = { precio: p, rotulo: capitaliza((e['Rótulo'] || '').trim()), direccion: capitaliza((e['Dirección'] || '').trim()) };
			}
		}
		return mejor;
	};
	const g95 = masBarata('Precio Gasolina 95 E5');
	const diesel = masBarata('Precio Gasoleo A');
	if (!g95 && !diesel) throw new Error('Gasolina: sin precios');
	return {
		fecha: d.Fecha || null,
		gasolina95: g95,
		diesel,
		estaciones: estaciones.length,
		fuente: 'Ministerio para la Transición Ecológica (precios de carburantes)',
		url: 'https://geoportalgasolineras.es/'
	};
}

// ---------- Worker ----------

async function construir() {
	const nombres = ['incidencias', 'farmacias', 'embalses', 'gasolina'];
	const resultados = await Promise.allSettled([incidencias(), farmacias(), embalses(), gasolina()]);
	const salida = { generado: new Date().toISOString() };
	const errores = {};
	resultados.forEach((r, k) => {
		salida[nombres[k]] = r.status === 'fulfilled' ? r.value : null;
		if (r.status === 'rejected') errores[nombres[k]] = String(r.reason && r.reason.message || r.reason);
	});
	if (Object.keys(errores).length) salida.errores = errores;
	return salida;
}

export default {
	async fetch(request, env, ctx) {
		const cab = cabeceras(request.headers.get('Origin') || '');
		if (request.method === 'OPTIONS') return new Response(null, { headers: cab });
		if (request.method !== 'GET') return new Response('{"error":"Solo GET"}', { status: 405, headers: cab });

		const url = new URL(request.url);
		const claveCache = new Request(`${url.origin}/__ahora`);
		const cache = caches.default;
		let cuerpo;
		const guardada = await cache.match(claveCache);
		if (guardada) {
			cuerpo = await guardada.text();
		} else {
			cuerpo = JSON.stringify(await construir());
			ctx.waitUntil(cache.put(claveCache, new Response(cuerpo, {
				headers: { 'Content-Type': 'application/json', 'Cache-Control': `public, max-age=${TTL_RESPUESTA}` }
			})));
		}
		return new Response(cuerpo, { headers: cab });
	}
};

// Exportadas para pruebas locales.
export { incidencias, farmacias, embalses, embalsesLista, gasolina, direcciones, partesMadrid };
