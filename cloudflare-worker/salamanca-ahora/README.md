# salamanca-ahora

Datos del momento para el bloque **Salamanca ahora** de la home. Cubre solo
las fuentes que el navegador no puede leer directamente (no permiten CORS):

| Bloque | Fuente | Caché de la fuente |
|---|---|---|
| `incidencias` | DGT, DATEX II: situaciones activas en la provincia | 5 min |
| `farmacias` | farmaciasguardia.farmaceuticos.com, zona Salamanca Ciudad | 30 min |
| `embalses` | embalses.net (boletín semanal del MITECO): total provincial y `lista` con cada embalse (volumen, capacidad, %, variación semanal en hm³) | 6 h |
| `gasolina` | API de precios de carburantes del Ministerio, municipio Salamanca | 1 h |

Temperatura (Open-Meteo), calidad del aire (Junta de Castilla y León) y
agenda (`/eventos.json`) los pide la home directamente.

`GET /` devuelve un JSON con esos cuatro bloques. Un bloque vale `null` si su
fuente falla (el motivo va en `errores`) y la home oculta esa tarjeta. La
respuesta completa se guarda 10 minutos en la caché de Cloudflare: no hace
falta KV ni cron.

## Puesta en marcha (una vez)

```bash
cd cloudflare-worker/salamanca-ahora
npx wrangler deploy
```

Queda en `https://salamanca-ahora.emirodgar.workers.dev`, que es la URL que
usa la home (constante `AHORA_WORKER` en `index.html`). Si sale otra, cámbiala
allí.

## Notas

- El XML de la DGT pesa unos 3,5 MB. Se recorre con `indexOf` para gastar poca
  CPU; si el plan gratuito de Workers lo corta por tiempo de CPU, el bloque
  `incidencias` saldrá `null` con el error en `errores`.
- La guardia de noche de farmacias va de 22:00 a 9:30: de madrugada se
  muestra la de noche del día anterior.
- Si alguna web cambia su HTML, el bloque falla en vez de inventar un dato.
