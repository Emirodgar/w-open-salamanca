/*
 * Gráficos y mapas insertables.
 *
 * - En una página normal añade un botón «Insertar» bajo cada gráfico (canvas
 *   con id) y cada mapa Leaflet con id, que abre un diálogo con el código del
 *   <iframe> listo para copiar.
 * - Con ?embed=<id> en la URL, la página muestra solo ese elemento con su
 *   título y la atribución (Open Salamanca, CC BY 4.0). El <head> ya ha puesto
 *   la clase is-embed en <html> y body está oculto con visibility:hidden, para
 *   que gráficos y mapas se dibujen con su tamaño real antes de moverlos.
 */
(function () {
    'use strict';

    var params = new URLSearchParams(location.search);
    var embedId = params.get('embed');
    var canonical = (document.querySelector('link[rel="canonical"]') || {}).href || location.href.split('?')[0];

    // El bloque que se inserta: el propio elemento o el envoltorio que lo
    // contiene solo a él (p. ej. un div con altura fija alrededor del canvas).
    function bloque(el) {
        var b = el;
        while (b.parentElement && b.parentElement !== document.body &&
               b.parentElement.id !== 'section-content' &&
               !/^(MAIN|ARTICLE|SECTION)$/.test(b.parentElement.tagName) &&
               b.parentElement.children.length === 1) {
            b = b.parentElement;
        }
        return b;
    }

    // Título: el último h1-h3 que aparece antes del elemento en el documento.
    function titulo(el) {
        var hs = document.querySelectorAll('h1, h2, h3');
        var t = '';
        for (var i = 0; i < hs.length; i++) {
            if (hs[i].compareDocumentPosition(el) & Node.DOCUMENT_POSITION_FOLLOWING) {
                t = hs[i].textContent.trim();
            } else {
                break;
            }
        }
        return t || document.title.replace(/\s*\|\s*Open Salamanca\s*$/, '');
    }

    function esc(s) {
        return String(s).replace(/[&<>"]/g, function (c) {
            return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c];
        });
    }

    function urlEmbed(id) {
        return canonical + '?embed=' + encodeURIComponent(id);
    }

    /* ---------- Modo insertado ---------- */
    if (embedId) {
        var montar = function () {
            var el = document.getElementById(embedId);
            var wrap = document.createElement('div');
            wrap.className = 'embed-wrap';
            if (!el) {
                wrap.innerHTML = '<p class="embed-missing">Este gráfico ya no está disponible. ' +
                    '<a href="' + esc(canonical) + '" target="_blank" rel="noopener">Ver la página en Open Salamanca</a></p>';
            } else {
                var t = titulo(el);
                var b = bloque(el);
                var h = document.createElement('p');
                h.className = 'embed-title';
                h.textContent = t;
                wrap.appendChild(h);
                wrap.appendChild(b);
                var pie = document.createElement('p');
                pie.className = 'embed-foot';
                pie.innerHTML = 'Fuente: <a href="' + esc(canonical) + '" target="_blank" rel="noopener">Open Salamanca</a>' +
                    ' · Datos con licencia <a href="https://creativecommons.org/licenses/by/4.0/deed.es" target="_blank" rel="noopener">CC BY 4.0</a>';
                wrap.appendChild(pie);
            }
            document.body.insertBefore(wrap, document.body.firstChild);
            document.documentElement.classList.add('embed-ready');
            // Leaflet y Chart.js recalculan su tamaño al cambiar el contenedor.
            setTimeout(function () { window.dispatchEvent(new Event('resize')); }, 50);
            setTimeout(function () { window.dispatchEvent(new Event('resize')); }, 600);
        };
        if (document.readyState === 'loading') {
            document.addEventListener('DOMContentLoaded', montar);
        } else {
            montar();
        }
        return;
    }

    /* ---------- Botón «Insertar» en las páginas normales ---------- */
    var dialogo = null;

    function abrirDialogo(id, t, alto) {
        var src = urlEmbed(id);
        var codigo = '<iframe src="' + src + '" title="' + esc(t) + ' (Open Salamanca)" width="100%" height="' + alto +
            '" style="border:0;max-width:100%" loading="lazy"></iframe>\n' +
            '<p style="font-size:12px">Fuente: <a href="' + canonical + '">Open Salamanca</a> (CC BY 4.0)</p>';
        if (!dialogo) {
            dialogo = document.createElement('dialog');
            dialogo.className = 'embed-dialog';
            dialogo.innerHTML =
                '<form method="dialog">' +
                '<h2>Insertar en tu web</h2>' +
                '<p class="embed-dialog-t"></p>' +
                '<label for="embedCodigo">Copia este código y pégalo en el editor HTML de tu web o tu CMS:</label>' +
                '<textarea id="embedCodigo" readonly rows="5"></textarea>' +
                '<p class="embed-dialog-nota">El gráfico se actualiza solo cuando cambian los datos. Si lo reproduces de otra forma (captura, PDF, papel), cita «Fuente: Open Salamanca». Más recursos en <a href="/periodistas">Open Salamanca para periodistas</a>.</p>' +
                '<div class="embed-dialog-acciones">' +
                '<button type="button" class="btn btn-primary embed-copiar">Copiar código</button>' +
                '<a class="btn btn-secondary embed-ver" target="_blank" rel="noopener">Vista previa</a>' +
                '<button class="btn btn-secondary" value="cerrar">Cerrar</button>' +
                '</div></form>';
            document.body.appendChild(dialogo);
            dialogo.querySelector('.embed-copiar').addEventListener('click', function () {
                var ta = dialogo.querySelector('textarea');
                var btn = this;
                var hecho = function () {
                    btn.textContent = 'Copiado';
                    setTimeout(function () { btn.textContent = 'Copiar código'; }, 2000);
                };
                if (navigator.clipboard) {
                    navigator.clipboard.writeText(ta.value).then(hecho, function () { ta.select(); });
                } else {
                    ta.select();
                    document.execCommand('copy');
                    hecho();
                }
            });
            dialogo.addEventListener('click', function (e) { if (e.target === dialogo) dialogo.close(); });
        }
        dialogo.querySelector('.embed-dialog-t').textContent = t;
        dialogo.querySelector('textarea').value = codigo;
        dialogo.querySelector('.embed-ver').href = src;
        if (dialogo.showModal) dialogo.showModal(); else dialogo.setAttribute('open', '');
        dialogo.querySelector('textarea').select();
    }

    function anadirBotones() {
        var vistos = [];
        var els = document.querySelectorAll('canvas[id], .leaflet-container[id]');
        Array.prototype.forEach.call(els, function (el) {
            if (el.hasAttribute('data-embed-btn')) return;
            if (el.closest('.no-embed, dialog, .embed-tools')) return;
            if (el.offsetWidth < 200 || el.offsetHeight < 120) return;
            var b = bloque(el);
            if (vistos.indexOf(b) !== -1) return;
            vistos.push(b);
            el.setAttribute('data-embed-btn', '');
            var barra = document.createElement('div');
            barra.className = 'embed-tools';
            var btn = document.createElement('button');
            btn.type = 'button';
            btn.className = 'embed-btn';
            btn.setAttribute('aria-label', 'Insertar este ' + (el.tagName === 'CANVAS' ? 'gráfico' : 'mapa') + ' en otra web');
            btn.innerHTML = '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><polyline points="16 18 22 12 16 6"></polyline><polyline points="8 6 2 12 8 18"></polyline></svg> Insertar';
            btn.addEventListener('click', function () {
                var alto = Math.max(320, Math.round(b.getBoundingClientRect().height) + 110);
                abrirDialogo(el.id, titulo(el), alto);
            });
            barra.appendChild(btn);
            b.parentNode.insertBefore(barra, b.nextSibling);
        });
    }

    // Algunos mapas y gráficos se crean después de cargar sus datos: se
    // espera a load y se repasa una vez más un poco después.
    window.addEventListener('load', function () {
        anadirBotones();
        setTimeout(anadirBotones, 2500);
    });
})();
