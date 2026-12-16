// Máquina del tiempo de Salamanca: mapa de edificios en pie hasta un año y comparador antes/ahora.
// Lo usan las páginas /maquina-del-tiempo/<año>, generadas por scripts/maquina/construir.py.

// --- Población: serie 1900-hoy con el año marcado, y pirámide de edades ---
(function () {
	if (typeof Chart === 'undefined') return;
	const fmt = v => Math.abs(v).toLocaleString('es-ES');
	const cPob = document.getElementById('mtPoblacionChart');
	if (cPob) {
		const anio = +cPob.dataset.anio;
		const serie = JSON.parse(cPob.dataset.serie);
		const marca = {
			id: 'mtMarca',
			afterDatasetsDraw(chart) {
				const x = chart.scales.x.getPixelForValue(anio), { top, bottom } = chart.chartArea, ctx = chart.ctx;
				ctx.save(); ctx.strokeStyle = '#E63946'; ctx.lineWidth = 2; ctx.setLineDash([5, 4]);
				ctx.beginPath(); ctx.moveTo(x, top); ctx.lineTo(x, bottom); ctx.stroke();
				ctx.setLineDash([]); ctx.fillStyle = '#E63946'; ctx.font = 'bold 12px sans-serif';
				ctx.textAlign = x > chart.chartArea.right - 40 ? 'right' : 'left';
				ctx.fillText(String(anio), x + (ctx.textAlign === 'right' ? -4 : 4), top + 12); ctx.restore();
			}
		};
		new Chart(cPob.getContext('2d'), {
			type: 'line',
			data: { datasets: [{
				label: 'Habitantes', data: serie.map(p => ({ x: p[0], y: p[1] })),
				borderColor: '#2C5F2D', backgroundColor: 'rgba(44,95,45,0.12)', fill: true,
				pointRadius: serie.map(p => p[0] === anio ? 5 : 2), pointBackgroundColor: serie.map(p => p[0] === anio ? '#E63946' : '#2C5F2D')
			}] },
			options: {
				responsive: true, plugins: { legend: { display: false }, tooltip: { callbacks: { title: i => String(i[0].parsed.x), label: i => fmt(i.parsed.y) + ' habitantes' } } },
				scales: { x: { type: 'linear', min: 1900, max: Math.max(...serie.map(p => p[0])), ticks: { stepSize: 10, callback: v => String(v) } },
					y: { beginAtZero: true, ticks: { callback: v => fmt(v) } } }
			},
			plugins: [marca]
		});
	}
	const cViv = document.getElementById('mtViviendaChart');
	if (cViv) {
		const anio = +cViv.dataset.anio;
		const serie = JSON.parse(cViv.dataset.serie);
		const color = (p, base) => p[0] === anio ? '#E63946' : base;
		new Chart(cViv.getContext('2d'), {
			type: 'line',
			data: { datasets: [
				{ label: 'Euros de cada año', data: serie.map(p => ({ x: p[0], y: p[1] })), borderColor: '#2C5F2D',
					pointRadius: serie.map(p => p[0] === anio ? 5 : 2), pointBackgroundColor: serie.map(p => color(p, '#2C5F2D')) },
				{ label: 'En euros de hoy', data: serie.filter(p => p[2]).map(p => ({ x: p[0], y: p[2] })), borderColor: '#7A9A7B',
					borderDash: [6, 4], pointRadius: 0 }
			] },
			options: {
				responsive: true,
				plugins: { tooltip: { callbacks: { title: i => String(i[0].parsed.x), label: i => `${i.dataset.label}: ${fmt(Math.round(i.parsed.y))} €/m²` } } },
				scales: { x: { type: 'linear', min: serie[0][0], max: serie[serie.length - 1][0], ticks: { stepSize: 2, callback: v => String(v) } },
					y: { beginAtZero: true, ticks: { callback: v => fmt(v) + ' €' } } }
			}
		});
	}
	const cPir = document.getElementById('mtPiramideChart');
	if (cPir) {
		const d = JSON.parse(cPir.dataset.piramide);
		const lim = Math.ceil(Math.max(...d.hombres, ...d.mujeres) * 1.05 / 1000) * 1000;
		new Chart(cPir.getContext('2d'), {
			type: 'bar',
			data: { labels: d.grupos.slice().reverse(), datasets: [
				{ label: 'Hombres', data: d.hombres.slice().reverse().map(v => -v), backgroundColor: '#2B8CBE' },
				{ label: 'Mujeres', data: d.mujeres.slice().reverse(), backgroundColor: '#F4A261' }
			] },
			options: {
				indexAxis: 'y', responsive: true,
				plugins: { tooltip: { callbacks: { label: i => `${i.dataset.label}: ${fmt(i.parsed.x)}` } } },
				scales: { x: { stacked: true, min: -lim, max: lim, ticks: { callback: v => fmt(v) } }, y: { stacked: true } }
			}
		});
	}
})();

// --- Compartir el año (o «nací en este año») con el menú del sistema o copiando el enlace ---
(function () {
	const caja = document.getElementById('mtCompartir');
	if (!caja) return;
	const anio = caja.dataset.anio, url = caja.dataset.url, resumen = caja.dataset.resumen;
	const aviso = caja.querySelector('.mt-compartir-aviso');
	caja.querySelectorAll('.mt-compartir-btn').forEach(b => b.addEventListener('click', async () => {
		const titulo = b.dataset.modo === 'naci' ? `Así era Salamanca en ${anio}, el año en que nací` : `Así era Salamanca en ${anio}`;
		const texto = resumen ? `${titulo}. ${resumen.charAt(0).toUpperCase()}${resumen.slice(1)}.` : `${titulo}.`;
		if (navigator.share) {
			try { await navigator.share({ title: titulo, text: texto, url }); return; } catch (e) { if (e.name === 'AbortError') return; }
		}
		try {
			await navigator.clipboard.writeText(`${texto} ${url}`);
			aviso.textContent = 'Texto y enlace copiados: pégalos donde quieras.';
		} catch (e) {
			aviso.textContent = url;
		}
	}));
})();

// --- Calculadora: dinero de un año en euros de hoy (factor del IPC calculado en construir.py) ---
(function () {
	const f = document.getElementById('mtCalc');
	if (!f) return;
	const factor = +f.dataset.factor, pesetas = f.dataset.moneda === 'pesetas';
	const ent = document.getElementById('mtCalcCant'), sal = document.getElementById('mtCalcRes');
	const calc = () => {
		const v = parseFloat(String(ent.value).replace(',', '.'));
		if (!(v >= 0)) { sal.textContent = ''; return; }
		const e = (pesetas ? v / 166.386 : v) * factor;
		sal.textContent = '= ' + e.toLocaleString('es-ES', { maximumFractionDigits: e < 100 ? 2 : 0 }) + ' euros de hoy';
	};
	ent.addEventListener('input', calc);
	calc();
})();

(function () {
	const div = document.getElementById('mtMapa');
	if (!div) return;
	const ANIO = +div.dataset.anio, DESDE = +div.dataset.desde;
	const VUELO = div.dataset.vuelo, SERVICIO = div.dataset.servicio;
	const CENTRO = [40.9640, -5.6645];
	const ATRIB_IGN = 'Ortofotos: <a href="https://www.ign.es" target="_blank" rel="noopener">IGN</a>, PNOA, CC BY 4.0 scne.es';
	const wms = (url, capa, pane) => L.tileLayer.wms(url, {
		layers: capa, format: 'image/jpeg', transparent: false, maxZoom: 19, pane: pane || 'tilePane', attribution: ATRIB_IGN
	});

	// Selector de año: lleva a la página de ese año.
	const sel = document.getElementById('mtSelAnio');
	if (sel) sel.addEventListener('change', () => { location.href = '/maquina-del-tiempo/' + sel.value; });

	// --- Mapa de edificios ---
	const mapa = L.map('mtMapa', { preferCanvas: true, maxZoom: 19 }).setView(CENTRO, 14);
	const fondos = {
		vuelo: wms(SERVICIO, VUELO),
		mapa: L.tileLayer('https://{s}.basemaps.cartocdn.com/rastertiles/light_all/{z}/{x}/{y}{r}.png?key=cb1_2izw_1_55d93b51ded1dcecfa044181', {
			attribution: '&copy; OpenStreetMap &copy; CARTO', maxZoom: 19
		})
	};
	fondos.vuelo.addTo(mapa);
	mapa.attributionControl.addAttribution('Edificios: Catastro');
	document.querySelectorAll('input[name="mtFondo"]').forEach(r => r.addEventListener('change', () => {
		Object.values(fondos).forEach(f => mapa.removeLayer(f));
		fondos[r.value].addTo(mapa); fondos[r.value].bringToBack();
	}));

	const renderer = L.canvas({ padding: 0.3 });
	const capa = L.layerGroup().addTo(mapa);
	let edificios = [];
	const color = a => a >= DESDE ? '#E63946' : '#2C5F2D';
	function pintar(hasta) {
		edificios.forEach(o => {
			const visible = o.anio <= hasta;
			if (visible && !o.enMapa) { o.poly.addTo(capa); o.enMapa = true; }
			if (!visible && o.enMapa) { capa.removeLayer(o.poly); o.enMapa = false; }
		});
	}
	fetch('/edificios-salamanca-mapa.json').then(r => r.json()).then(d => {
		edificios = d.edificios.filter(e => e[0] && e[0] <= ANIO).map(e => {
			const latlngs = [];
			for (let i = 0; i < e[3].length; i += 2) latlngs.push([e[3][i], e[3][i + 1]]);
			const poly = L.polygon(latlngs, { renderer, weight: 0.3, color: '#333', fillColor: color(e[0]), fillOpacity: 0.75 });
			poly.bindPopup(`<b>Año ${e[0]}</b> según el Catastro`);
			return { anio: e[0], poly, enMapa: false };
		});
		pintar(ANIO);
	}).catch(err => console.error('No se pudieron cargar los edificios', err));

	const boton = document.getElementById('mtPlay');
	const textoBoton = boton.innerHTML;
	let timer = null;
	boton.addEventListener('click', () => {
		if (timer) { clearInterval(timer); timer = null; boton.innerHTML = textoBoton; pintar(ANIO); return; }
		let a = 1900;
		boton.innerHTML = '&#10073;&#10073; Pausa';
		timer = setInterval(() => {
			a = Math.min(ANIO, a + 2);
			pintar(a);
			boton.innerHTML = `&#10073;&#10073; ${a}`;
			if (a >= ANIO) { clearInterval(timer); timer = null; boton.innerHTML = textoBoton; }
		}, 150);
	});

	// --- Comparador antes / ahora ---
	const aereo = L.map('mtAereo', { minZoom: 11, maxZoom: 19 }).setView(CENTRO, 16);
	aereo.createPane('izquierda');
	const paneIzq = aereo.getPane('izquierda');
	paneIzq.style.zIndex = 250;
	wms(SERVICIO, VUELO, 'izquierda').addTo(aereo);
	wms('https://www.ign.es/wms-inspire/pnoa-ma', 'OI.OrthoimageCoverage').addTo(aereo);

	const marco = document.getElementById('mtMarco');
	const divisor = document.getElementById('mtDivisor');
	let pos = 0.5;
	function recortar() {
		const nw = aereo.containerPointToLayerPoint([0, 0]);
		const se = aereo.containerPointToLayerPoint(aereo.getSize());
		const x = nw.x + (se.x - nw.x) * pos;
		paneIzq.style.clip = `rect(${nw.y}px, ${x}px, ${se.y}px, ${nw.x}px)`;
		divisor.style.left = (pos * 100) + '%';
		divisor.setAttribute('aria-valuenow', Math.round(pos * 100));
	}
	function moverA(x) {
		const r = marco.getBoundingClientRect();
		pos = Math.min(1, Math.max(0, (x - r.left) / r.width));
		recortar();
	}
	divisor.addEventListener('pointerdown', e => { divisor.setPointerCapture(e.pointerId); moverA(e.clientX); e.preventDefault(); });
	divisor.addEventListener('pointermove', e => { if (divisor.hasPointerCapture(e.pointerId)) moverA(e.clientX); });
	divisor.addEventListener('keydown', e => {
		const paso = e.shiftKey ? 0.1 : 0.02;
		if (e.key === 'ArrowLeft') pos = Math.max(0, pos - paso);
		else if (e.key === 'ArrowRight') pos = Math.min(1, pos + paso);
		else if (e.key === 'Home') pos = 0;
		else if (e.key === 'End') pos = 1;
		else return;
		e.preventDefault();
		recortar();
	});
	aereo.on('move zoom resize', recortar);
	recortar();
})();
