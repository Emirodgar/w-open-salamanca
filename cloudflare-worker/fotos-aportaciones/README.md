# fotos-aportaciones

Recibe las fotos antiguas que envían los vecinos desde el formulario de
[/imagenes-antiguas-salamanca](https://opensalamanca.es/imagenes-antiguas-salamanca#comparte)
y las guarda en Cloudflare KV hasta que se revisan. **Nada se publica sin
aprobación.**

- El navegador reduce la foto a 1600 px, genera una miniatura de 480 px y
  recodifica las dos en JPEG, lo que borra los metadatos EXIF (GPS incluido).
- El Worker comprueba campos, casillas y formato, y limita los envíos: 5 por IP
  y 60 en total al día. Hay un campo trampa para robots y, si quieres, el
  captcha Turnstile.
- El correo del remitente solo existe mientras el envío está pendiente; se
  borra al aprobarlo o rechazarlo.
- Las fotos aprobadas se sirven desde `/foto/<id>` y `/mini/<id>`.

Usa KV y no R2 para no tener que activar otro producto. KV gratuito permite
1 GB y 1.000 escrituras al día; cada envío ocupa unos 300 KB y gasta 5
escrituras.

## Puesta en marcha (una vez)

Desde esta carpeta:

```bash
npx wrangler kv namespace create FOTOS
```

Copia el `id` que devuelve en `wrangler.toml`, en lugar de
`REEMPLAZA_CON_TU_ID_DE_KV`. Luego crea la contraseña de moderación (una
cadena larga y aleatoria; guárdala en tu gestor de contraseñas):

```bash
npx wrangler secret put ADMIN_TOKEN
npx wrangler deploy
```

Quedará en `https://fotos-aportaciones.emirodgar.workers.dev` (o la URL que
indique `wrangler`). Pon esa URL en `worker_url` de
`scripts/imagenes/aportaciones.json` y ejecuta:

```bash
python3 scripts/imagenes/construir.py
```

Hasta que `worker_url` deja de contener `TU-SUBDOMINIO`, el formulario se
muestra desactivado con el aviso "El envío de fotos estará disponible en
breve".

### Captcha (opcional)

Si llega spam, crea un widget de Turnstile en el panel de Cloudflare y guarda
su clave secreta con `npx wrangler secret put TURNSTILE_SECRET`. A partir de
ahí el Worker exige el captcha, así que antes hay que añadir el widget al
formulario (falta ese paso en la página).

## Revisar los envíos

Con `FOTOS_ADMIN_TOKEN` igual a `ADMIN_TOKEN`, desde la raíz del repo:

```bash
python3 scripts/imagenes/moderar.py pendientes      # lista y descarga las fotos a la carpeta temporal
python3 scripts/imagenes/moderar.py aprobar <id>    # publica en el Worker y añade a aportaciones.json
python3 scripts/imagenes/moderar.py rechazar <id>   # borra el envío
python3 scripts/imagenes/moderar.py retirar <id>    # despublica una foto ya aprobada
```

Después de aprobar, rellena en `scripts/imagenes/aportaciones.json` los años
(`desde`, `hasta`) y el lugar: un elemento de Wikidata en `lugar` o
`coordenadas` y `lugar_nombre`. Después ejecuta `construir.py` y publica el
JSON. Una aportación sin años no aparece en la página.

Para probar en local, añade el origen a la variable `ORIGENES`
(por ejemplo `https://opensalamanca.es,http://localhost:8092`).
