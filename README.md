# NiceCatch — Huawei ICT Competition 2026-2027

Collar detector de caídas (ESP32-C3 + MPU-6050) con Master ESP-NOW y verificación por IA en Huawei Cloud.
Innovation Competition, track de IA, región Latinoamérica. Equipo NiceCatch (UAI, Argentina).

El collar y su detección en el dispositivo empezaron como un prototipo de investigación que presentamos
en CoNaIISI 2026 con el nombre GuardLife. Todo lo de IA y Huawei Cloud es nuevo para esta competencia.

## Estructura

| Carpeta | Qué hay |
|---|---|
| `pulsera/` | Firmware del collar: máquina de estados de caída, **IA en el collar** (la red de MindSpore en C, `edge_ai.c`), ventana de impacto por ESP-NOW, botón SOS (3 s) |
| `master/` | Firmware del Master: ESP-NOW ↔ USB y/o directo a Huawei Cloud IoTDA por WiFi (MQTT/TLS, cola sin Internet); ver `master/README.md` |
| `web/` | Landing pública (se publica con el panel; ver `docs/PANEL_WEB.md`) |
| `webapp/` | Visualizador por Web Serial y grabador de sesiones etiquetadas |
| `dataset/` | Conversores de FallAllD y de tomas propias (los datos no se suben) |
| `modelo/` | Entrenamiento y evaluación LOSO (árboles), resultados |
| `nube/` | Política de decisión, alertas, escalamiento, agente con MCP, FunctionGraph, ModelArts (MindSpore) |
| `tests_host/` | Tests del firmware en la PC |
| `demo/` | Demo sin hardware: reproduce señales reales (FallAllD) y compara reglas, IA actual, IA ajustada y alerta final. Abrir `demo/index.html` |
| `docs/` | Guía de uso (cuidadores, collar, demo y pruebas sin hardware) |

Detalle de la nube y la política de alertas en `nube/README.md`; del modelo, en `modelo/README.md`.

## Resultados (FallAllD, sensor de cuello, LOSO por persona)

| Variante | Recall | Precisión | Falsas alarmas | F1 |
|---|---|---|---|---|
| Collar solo | 59,2 % | 98,0 % | 9 | 0,74 |
| Collar o red de MindSpore (lo que decide el collar solo, sin Internet) | 82,3 % | 95,9 % | 26 | 0,89 |
| Collar o promedio árboles + red (nube) | 83,5 % | 95,3 % | 30 | 0,89 |

## Tests

```
python tests_host/test_edge_ai.py
python tests_host/test_master_iotda_auth.py      # y los test_master_*.c, ver tests_host/README.md
cd nube && python tests/test_nube.py && python tests/test_politica.py && python tests/test_escalation.py && python tests/test_agente.py && python tests/test_recordatorios.py && python tests/test_red.py && python tests/test_despliegue.py
cd ../modelo && python test_propio.py && python test_comparar.py
cd .. && python demo/test_demo.py dataset/convertido/fallalld_neck_full_100hz.npz
```

## Demo sin hardware y guía de uso

Abrí `demo/index.html` con doble clic: reproduce 4 s de señal real alrededor de un impacto y muestra qué
decide cada versión (solo reglas, IA actual, IA ajustada, alerta final). Son señales de FallAllD (todavía
no es nuestro collar), con probabilidades de validación por persona. Cómo usar NiceCatch como cuidador y
cómo correr las pruebas: `docs/GUIA_DE_USO.md`.

## Cómo actualizar la landing (GitHub → Cloudflare)

**Flujo diario:** editar en una rama → probar → abrir un pull request → fusionar a `main` → verificar el despliegue. Una vez vinculada la cuenta, cualquier colaborador con permiso de escritura puede proponer cambios y, si las reglas de `main` lo permiten, fusionarlos. Maga no necesita volver a autorizar cada cambio.

### 1. Editar y probar

- **Contenido, secciones y enlaces:** `web/index.html`.
- **Interacciones y textos que cambian con la interfaz:** `web/app.js`. Revisar ambos idiomas en sus traducciones.
- **Traducciones de textos del HTML:** cambiar la clave en español y su traducción en `web/en_textos.py`, ejecutar `python web/en_textos.py` desde la raíz y subir también el `web/en.js` generado.
- **Imágenes y videos públicos:** `web/assets/`. No copiar ahí datos de pruebas, credenciales ni material privado.

Desde la raíz del repo:

```sh
node deploy/landing/build.mjs
python -m http.server 8767 --bind 127.0.0.1 --directory deploy/landing/dist
```

En [localhost:8767](http://127.0.0.1:8767/) revisar ES/EN, los videos, la demo y los enlaces. El build prepara lo mismo que se subirá a Cloudflare. No se sube `dist/` a GitHub.

### 2. Abrir el PR y publicar

1. Subir la rama y abrir un PR hacia `main`. Si las vistas previas están habilitadas, Cloudflare agrega al PR un enlace para revisar; esa vista previa no reemplaza producción.
2. Fusionar a `main`. Cloudflare detecta los cambios de `web/**` o `deploy/landing/**`, arma la landing y la publica en el Worker existente `nicecatch-landing`. Los cambios solo de firmware, nube o de este README no deben disparar el build.
3. En **Cloudflare → Workers & Pages → nicecatch-landing → Deployments**, comprobar que el build terminó bien y corresponde al commit fusionado. Abrir [nicecatch.mmcloud.dev](https://nicecatch.mmcloud.dev/) y el [enlace workers.dev](https://nicecatch-landing.montiel-matias.workers.dev/) y confirmar que se ve el cambio.

Si no aparece un build, revisar que el Worker siga conectado al repo de NiceCatch, que la rama de producción sea `main`, que los builds estén habilitados y que la ruta editada coincida con **Watch paths**. Si el build falla, abrir su log y corregirlo en GitHub. Para deshacer un cambio publicado, revertirlo con un PR a `main` y verificar el nuevo despliegue.

**Configuración inicial, una sola vez:** ver [los campos de Cloudflare y los comandos de build/deploy](deploy/landing/README.md). La landing pública y el panel privado tienen despliegues separados; esta guía no cambia el bot, Huawei ni los dominios.

## Despliegue en Huawei Cloud

`nube/despliegue/GUIA_DESPLIEGUE.md`: región (LA-Sao Paulo1 para IoT, CN-Hong Kong solo para MaaS),
script con `--dry-run`, prueba de humo, control de costos y evidencias para el jurado.

**Estado (08/12/2026):** la función `nicecatch` corre en FunctionGraph (LA-Sao Paulo1) con OBS y el bot
de Telegram, probada de punta a punta con un SOS simulado. Falta IoTDA, que se contrata cuando probemos
con el collar. Paso a paso de lo que se hizo: `nube/despliegue/DESPLIEGUE_2026-12-08.md`.

## Comparar versiones con tomas propias

`dataset/PROTOCOLO_GRABACION.md` (qué grabar) y `modelo/comparar_versiones.py`: reglas solas contra IA
actual contra IA ajustada, sobre personas y sesiones que no se usaron para entrenar.

## Equipo

Matías Montiel, María Florencia Rossi, Magali Bolivar — UAI.

## Licencia

El código y la documentación de este repositorio están bajo la licencia MIT (ver `LICENSE`).
Los datasets de terceros (por ejemplo FallAllD) y los datos derivados de ellos que se incluyen para
la demo y las pruebas conservan su propia licencia. Los videos y fotos de `web/assets/` son del equipo
y se usan para la página del proyecto.
