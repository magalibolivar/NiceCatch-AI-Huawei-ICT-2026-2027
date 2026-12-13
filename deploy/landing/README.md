# NiceCatch: despliegue de la landing

La landing se edita en `web/`. Cloudflare Workers Builds publica solo su salida estática. Este repositorio no contiene tokens de Cloudflare para este flujo. El panel privado, Telegram, IoTDA y OBS quedan fuera.

## Trabajo diario

1. Editar `web/index.html`, `web/app.js` o `web/assets/`. Si cambia texto bilingüe, actualizar la traducción en `web/en_textos.py` y regenerar `web/en.js` con `python web/en_textos.py` desde la raíz.
2. Abrir un PR para ver la vista previa si está habilitada. Al integrar a `main` (o subir un cambio directamente a `main` con permiso), Cloudflare publica la landing.
3. Abrir el despliegue en Cloudflare y verificar dominio personalizado y `workers.dev`. El despliegue no debe tocar la asignación de dominios existente.

## Configuración única en Cloudflare

En el Worker **existente** `nicecatch-landing`: **Settings → Builds → Connect → GitHub**. Quien pueda configurar la cuenta de Cloudflare y sea dueño de la cuenta GitHub donde está el repo debe hacer la conexión. En GitHub autorizar la app **Cloudflare Workers & Pages** y otorgar acceso **solo a este repo**. Para un repo personal ajeno, ser colaborador no hace que aparezca en el selector.

| Opción | Valor |
| --- | --- |
| Rama de producción | `main` |
| Root directory | Vacío (raíz) |
| Build command | `node deploy/landing/build.mjs` |
| Deploy command | `npx wrangler@4 deploy --config deploy/landing/wrangler.jsonc` |
| Paths a observar | `web/**`, `deploy/landing/**` |
| Preview command (opcional) | `npx wrangler@4 versions upload --config deploy/landing/wrangler.jsonc` |

Las vistas previas pueden ser públicas si no se protegen por separado. Mantener los dominios personalizados en **Domains & Routes**; este Wrangler conserva `workers.dev` y no redefine rutas.

## Validar sin publicar

```sh
node deploy/landing/build.mjs
npx wrangler@4 deploy --config deploy/landing/wrangler.jsonc --dry-run
```

Se sube solo `deploy/landing/dist/`. Se preservan la demo, ES/EN y los videos; no se publican la herramienta de traducción, el firmware ni el backend. Los enlaces al panel privado se excluyen hasta que tenga su propia URL.
