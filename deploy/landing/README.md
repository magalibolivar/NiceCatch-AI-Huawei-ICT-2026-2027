# NiceCatch: publicación automática de la landing

La landing se edita en `web/`. **GitHub Actions** publica solo los archivos de `deploy/landing/dist/` en el Worker existente **nicecatch-landing**. El panel privado, Telegram, IoTDA y OBS quedan fuera. No hace falta conectar Git repository en Cloudflare; no dejar habilitados dos sistemas de despliegue.

## Configuración única

1. En Cloudflare: **Workers & Pages → nicecatch-landing → Settings → Builds → API token for external CI/CD**. Generar un token limitado a este Worker. El deploy no administra rutas ni dominios: se dejan en **Domains & Routes**.
2. En GitHub: **Settings → Secrets and variables → Actions**. Crear el **repository secret** `CLOUDFLARE_API_TOKEN` con el token, y la **repository variable** `CLOUDFLARE_ACCOUNT_ID` con el ID de la cuenta de Cloudflare. No guardar el token en archivos ni compartirlo por chat.
3. Fusionar el workflow `.github/workflows/landing-cloudflare.yml` a `main`. Ese cambio dispara el primer despliegue. Comprobar el resultado en **GitHub → Actions → NiceCatch landing**.

## Trabajo diario

- Editar `web/` en una rama y abrir un PR. El PR valida el build y **no recibe el token de despliegue ni publica una vista previa**.
- Al fusionar a `main`, se publica si cambiaron `web/**`, `deploy/landing/**` o el workflow. No se publica por cambios solo de firmware.
- El flujo permite un disparo manual desde **Actions → NiceCatch landing → Run workflow**. Solo `main` puede publicar.
- Revisar los resultados y, ante una regresión, revertir el cambio en `main`. El flujo comprueba que respondan [nicecatch.mmcloud.dev](https://nicecatch.mmcloud.dev/) y el [enlace workers.dev](https://nicecatch-landing.montiel-matias.workers.dev/).

## Validar sin publicar

```sh
node deploy/landing/build.mjs
npm exec --yes --package=wrangler@4.173.1 -- wrangler deploy --config deploy/landing/wrangler.jsonc --dry-run
```

El build conserva ES/EN, los videos y la demo pública. No incluye el panel privado, el repositorio entero ni la herramienta de traducción. Para corregir traducciones del HTML, actualizar `web/en_textos.py` y regenerar `web/en.js` con `python web/en_textos.py`.
