// Recibe fotos antiguas que envían los vecinos para /imagenes-antiguas-salamanca
// y las guarda en Cloudflare KV hasta que se revisan a mano. Nada se publica
// sin aprobación.
//
// El navegador ya manda la foto reducida (1600 px) y una miniatura (480 px),
// ambas recodificadas en JPEG, lo que borra los metadatos EXIF (GPS incluido).
//
// Rutas públicas:
//   POST /aportar        formulario multipart con la foto y sus datos
//   GET  /foto/:id       foto aprobada (1600 px)
//   GET  /mini/:id       miniatura aprobada (480 px)
//
// Rutas de moderación (cabecera Authorization: Bearer <ADMIN_TOKEN>):
//   GET  /admin/pendientes       lista los envíos sin revisar
//   GET  /admin/foto/:id         la foto de un envío, esté o no aprobado
//   POST /admin/aprobar/:id      la publica y borra el correo del remitente
//   POST /admin/rechazar/:id     borra el envío y sus imágenes
//   POST /admin/retirar/:id      despublica y borra una foto ya aprobada
//
// Claves en KV (binding FOTOS):
//   pend:<id>  datos del envío pendiente (incluye el correo de contacto)
//   ok:<id>    datos de un envío aprobado (sin correo)
//   img:<id>   foto;  mini:<id>  miniatura
//   lim:<...>  contadores para limitar envíos, caducan en 24 h
//
// Variables: ADMIN_TOKEN (secreto, obligatorio), TURNSTILE_SECRET (secreto,
// opcional: si existe, exige el captcha de Cloudflare Turnstile), ORIGENES
// (opcional, orígenes permitidos separados por comas).

const ORIGENES_POR_DEFECTO = 'https://opensalamanca.es';
const MAX_FOTO = 5 * 1024 * 1024;
const MAX_MINI = 400 * 1024;
const MAX_POR_IP_DIA = 5;
const MAX_TOTAL_DIA = 60;
const CAMPOS = { titulo: 150, fecha: 60, lugar: 200, descripcion: 1000, autor: 100, email: 200 };

function origenes(env) {
	return (env.ORIGENES || ORIGENES_POR_DEFECTO).split(',').map(s => s.trim()).filter(Boolean);
}

function cabeceras(request, env, extra = {}) {
	const permitidos = origenes(env);
	const origen = request.headers.get('Origin') || '';
	return {
		'Access-Control-Allow-Origin': permitidos.includes(origen) ? origen : permitidos[0],
		'Access-Control-Allow-Methods': 'GET, POST, OPTIONS',
		'Access-Control-Allow-Headers': 'Content-Type, Authorization',
		'Vary': 'Origin',
		...extra
	};
}

function json(request, env, data, status = 200) {
	return new Response(JSON.stringify(data), {
		status,
		headers: cabeceras(request, env, { 'Content-Type': 'application/json; charset=utf-8' })
	});
}

async function sha256(texto) {
	const buf = await crypto.subtle.digest('SHA-256', new TextEncoder().encode(texto));
	return [...new Uint8Array(buf)].map(b => b.toString(16).padStart(2, '0')).join('');
}

function iguales(a, b) {
	if (typeof a !== 'string' || typeof b !== 'string' || a.length !== b.length) return false;
	let r = 0;
	for (let i = 0; i < a.length; i++) r |= a.charCodeAt(i) ^ b.charCodeAt(i);
	return r === 0;
}

async function esJpeg(archivo) {
	const cab = new Uint8Array(await archivo.slice(0, 3).arrayBuffer());
	return cab[0] === 0xFF && cab[1] === 0xD8 && cab[2] === 0xFF;
}

async function sumarLimite(env, clave, maximo) {
	const n = parseInt((await env.FOTOS.get(clave)) || '0', 10);
	if (n >= maximo) return false;
	await env.FOTOS.put(clave, String(n + 1), { expirationTtl: 86400 });
	return true;
}

async function turnstileValido(env, token, ip) {
	if (!env.TURNSTILE_SECRET) return true;
	if (!token) return false;
	const form = new FormData();
	form.append('secret', env.TURNSTILE_SECRET);
	form.append('response', token);
	if (ip) form.append('remoteip', ip);
	const r = await fetch('https://challenges.cloudflare.com/turnstile/v0/siteverify', { method: 'POST', body: form });
	const d = await r.json();
	return d.success === true;
}

async function aportar(request, env) {
	let form;
	try {
		form = await request.formData();
	} catch (e) {
		return json(request, env, { error: 'El envío no es un formulario válido.' }, 400);
	}
	// Campo trampa: las personas no lo ven; los robots suelen rellenarlo.
	if (form.get('web')) return json(request, env, { ok: true }, 201);

	const datos = {};
	for (const [campo, max] of Object.entries(CAMPOS)) {
		const v = (form.get(campo) || '').toString().trim();
		if (v.length > max) return json(request, env, { error: `El campo "${campo}" es demasiado largo.` }, 400);
		datos[campo] = v;
	}
	for (const campo of ['titulo', 'fecha', 'lugar', 'autor', 'email']) {
		if (!datos[campo]) return json(request, env, { error: `Falta el campo "${campo}".` }, 400);
	}
	if (!/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(datos.email)) {
		return json(request, env, { error: 'El correo no parece válido.' }, 400);
	}
	for (const casilla of ['derechos', 'licencia', 'privacidad']) {
		if (form.get(casilla) !== 'si') return json(request, env, { error: 'Faltan casillas por aceptar.' }, 400);
	}
	const foto = form.get('foto');
	const mini = form.get('mini');
	if (!(foto instanceof File) || !(mini instanceof File)) {
		return json(request, env, { error: 'Falta la foto.' }, 400);
	}
	if (foto.size > MAX_FOTO || mini.size > MAX_MINI) {
		return json(request, env, { error: 'La foto es demasiado grande.' }, 413);
	}
	if (!(await esJpeg(foto)) || !(await esJpeg(mini))) {
		return json(request, env, { error: 'La foto debe llegar en JPEG.' }, 415);
	}

	const ip = request.headers.get('CF-Connecting-IP') || '';
	if (!(await turnstileValido(env, form.get('cf-turnstile-response'), ip))) {
		return json(request, env, { error: 'No se ha podido comprobar que no eres un robot.' }, 403);
	}
	const dia = new Date().toISOString().slice(0, 10);
	if (!(await sumarLimite(env, `lim:total:${dia}`, MAX_TOTAL_DIA))) {
		return json(request, env, { error: 'Hoy ya hemos recibido muchas fotos. Inténtalo mañana.' }, 429);
	}
	if (!(await sumarLimite(env, `lim:ip:${await sha256(env.ADMIN_TOKEN + ip + dia)}`, MAX_POR_IP_DIA))) {
		return json(request, env, { error: 'Has enviado el máximo de fotos por hoy. Inténtalo mañana.' }, 429);
	}

	const id = crypto.randomUUID();
	await env.FOTOS.put(`img:${id}`, await foto.arrayBuffer());
	await env.FOTOS.put(`mini:${id}`, await mini.arrayBuffer());
	await env.FOTOS.put(`pend:${id}`, JSON.stringify({ id, recibido: new Date().toISOString(), ...datos }));
	return json(request, env, { ok: true }, 201);
}

async function servirImagen(request, env, tipo, id, exigirAprobada) {
	if (exigirAprobada && !(await env.FOTOS.get(`ok:${id}`))) {
		return new Response('No encontrada', { status: 404 });
	}
	const datos = await env.FOTOS.get(`${tipo}:${id}`, { type: 'arrayBuffer' });
	if (!datos) return new Response('No encontrada', { status: 404 });
	return new Response(datos, {
		headers: {
			'Content-Type': 'image/jpeg',
			'Cache-Control': exigirAprobada ? 'public, max-age=86400' : 'no-store',
			'Access-Control-Allow-Origin': '*'
		}
	});
}

async function admin(request, env, accion, id) {
	const token = (request.headers.get('Authorization') || '').replace(/^Bearer\s+/i, '');
	if (!env.ADMIN_TOKEN || !iguales(token, env.ADMIN_TOKEN)) {
		return json(request, env, { error: 'No autorizado' }, 401);
	}
	if (accion === 'pendientes' && request.method === 'GET') {
		const lista = [];
		let cursor;
		do {
			const r = await env.FOTOS.list({ prefix: 'pend:', cursor });
			for (const k of r.keys) {
				const v = await env.FOTOS.get(k.name, { type: 'json' });
				if (v) lista.push(v);
			}
			cursor = r.list_complete ? null : r.cursor;
		} while (cursor);
		lista.sort((a, b) => a.recibido.localeCompare(b.recibido));
		return json(request, env, lista);
	}
	if (!id) return json(request, env, { error: 'Falta el identificador' }, 400);
	if (accion === 'foto' && request.method === 'GET') return servirImagen(request, env, 'img', id, false);
	if (request.method !== 'POST') return json(request, env, { error: 'Método no soportado' }, 405);

	if (accion === 'aprobar') {
		const pend = await env.FOTOS.get(`pend:${id}`, { type: 'json' });
		if (!pend) return json(request, env, { error: 'No hay ningún envío pendiente con ese identificador' }, 404);
		delete pend.email;
		pend.aprobado = new Date().toISOString();
		await env.FOTOS.put(`ok:${id}`, JSON.stringify(pend));
		await env.FOTOS.delete(`pend:${id}`);
		return json(request, env, pend);
	}
	if (accion === 'rechazar' || accion === 'retirar') {
		for (const clave of [`pend:${id}`, `ok:${id}`, `img:${id}`, `mini:${id}`]) await env.FOTOS.delete(clave);
		return json(request, env, { ok: true });
	}
	return json(request, env, { error: 'Acción no válida' }, 404);
}

export default {
	async fetch(request, env) {
		const url = new URL(request.url);
		if (request.method === 'OPTIONS') return new Response(null, { headers: cabeceras(request, env) });

		if (url.pathname === '/aportar') {
			if (request.method !== 'POST') return json(request, env, { error: 'Método no soportado' }, 405);
			return aportar(request, env);
		}
		let m = url.pathname.match(/^\/(foto|mini)\/([0-9a-f-]{36})$/);
		if (m && request.method === 'GET') return servirImagen(request, env, m[1] === 'foto' ? 'img' : 'mini', m[2], true);
		m = url.pathname.match(/^\/admin\/([a-z]+)(?:\/([0-9a-f-]{36}))?$/);
		if (m) return admin(request, env, m[1], m[2]);
		return json(request, env, { error: 'Ruta no válida' }, 404);
	}
};
