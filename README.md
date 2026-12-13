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
