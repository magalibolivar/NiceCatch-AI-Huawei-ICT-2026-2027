# NiceCatch: publicación independiente del panel (M11, etapa 1)

El Worker existente **nicecatch-panel** es una vista de prueba aislada, con datos ficticios,
sin login real ni conexión al collar, OBS, FunctionGraph o Telegram. Reutiliza el HTML original
de `nube/nicecatch/panel_web/index.html`, sin modificarlo. El build añade una banda de demo y
deshabilita las acciones de escritura. Las consultas devuelven únicamente fixtures sintéticos.

No hay credenciales, bindings, reglas DNS, rutas del dominio principal ni escrituras en esta etapa.
**No es el panel privado listo para producción.** Las pruebas de un enlace de un solo uso, cookies,
revocación y sesiones con el backend real pertenecen a la etapa 2.

## Configuración única (igual que la landing, pero independiente)

1. Cloudflare → Workers & Pages → **nicecatch-panel** → Settings → Builds → API token for external CI/CD.
   Crear un token del alcance mínimo permitido para desplegar ese Worker; revisar los permisos antes
   de aprobarlo. No reutilizar el token de `nicecatch-landing`. Si Cloudflare requiere permisos de
   scripts para toda la cuenta, evaluar la ampliación antes de continuar.
2. GitHub → Settings → Secrets and variables → Actions: agregar el secreto del repositorio
   `CLOUDFLARE_PANEL_API_TOKEN` y reutilizar la variable existente `CLOUDFLARE_ACCOUNT_ID`.
   No registrar el token en el código, ni enviarlo por chat.
3. Validar el PR; fusionar a main **solo tras configurar el secreto y aprobar el alcance**.
   `NiceCatch panel` publica solo en el Worker nuevo al hacer merge y comprueba la URL de pruebas:
   https://nicecatch-panel.montiel-matias.workers.dev/panel/.
4. En PRs únicamente se ejecutan pruebas y un dry-run. No se despliega ni se requiere un token.
   El flujo de la landing se mantiene intacto.

## Probar en local (Node y Wrangler)

```sh
node deploy/panel/build.mjs
node deploy/panel/test.mjs
npm exec --yes --package=wrangler@4.173.1 -- wrangler deploy --config deploy/panel/wrangler.jsonc --dry-run
npm exec --yes --package=wrangler@4.173.1 -- wrangler dev --config deploy/panel/wrangler.jsonc --local
```

Abrir http://localhost:8787/panel/ . Para revertir, revertir el PR por el flujo normal.
No agregar rutas de producción hasta probar autorización y sesión HTTPS con el equipo.
