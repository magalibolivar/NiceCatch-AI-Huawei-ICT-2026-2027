# Demo de NiceCatch

Reproduce señales reales de un sensor en el cuello y muestra, lado a lado, qué decide cada parte de
NiceCatch: **las reglas del collar** (la máquina de estados), **la IA** (la red 1D de MindSpore, v1: la que
decide en Huawei Cloud y en el collar; los árboles aparecen solo como línea base) y **la alerta final** que
recibe la familia, con el mensaje del bot tal como llega.

## Abrirla

Doble clic en `demo/index.html` (Chrome o Edge). No necesita servidor, Internet ni instalar nada.

- Elegí un ejemplo (o teclas `1`–`5`), **▶ Reproducir** (o barra espaciadora) y mirá cómo corre la
  ventana de 4 s. **Ver resultado** salta al final. Para ir directo a un ejemplo: `index.html#fallalld_e`.
- **🎬 Presentación** (tecla `P`): la historia en 4 pasos para contar en la exposición, con el caso del
  segundo disparador: alguien se cae → las reglas del collar no la ven → el segundo disparador le manda la
  ventana a la IA → llega el aviso a la familia. `→` avanza, `←` vuelve, `Esc` sale.
  Para abrir directo en este modo: `index.html#presentacion`.
- **⏱ Cronómetro** (tecla `C`; `Shift+C` o doble clic lo reinicia): cuenta los 5 minutos de la
  presentación. Se pone ámbar en 4:00, rojo en 4:45 (la meta para terminar) y titila en 5:00.
- **🔌 En vivo (USB)**: con el Master conectado por USB (115200 baudios), cada ventana que manda el collar
  aparece sola, se reproduce y la red v1 la evalúa **en el navegador**, con la misma decisión que la nube
  (incluido el umbral de 90 % para las ventanas del segundo disparador). En paralelo, la nube manda el aviso
  real por Telegram. Necesita Chrome o Edge de escritorio; si el botón no conecta abriéndola con doble clic,
  servila con `python -m http.server` desde `demo/` y entrá a `http://localhost:8000`.

## La red corre en el navegador

`nicecatch_cnn.js` es la misma red que `nube/nicecatch/cnn.py` (mismos canales, mismas capas) y
`data/cnn_v1.js` trae los pesos de `nube/nicecatch/cnn.json`. En cada ejemplo, la tarjeta de la IA muestra
la probabilidad calculada en ese momento por el navegador y marca «✓ igual que en la nube» si coincide.
`verificar_red_js.py` lo comprueba con 200–400 ventanas reales codificadas como las manda el Master:
diferencia máxima ~4·10⁻⁷ y ninguna decisión distinta.

## Los ejemplos de hoy

Señales de **FallAllD** (dataset público, sensor en el cuello): **todavía no es nuestro collar**.
Las probabilidades de la IA son **held-out**: salen de la validación dejando a cada persona afuera
(`data/loso_probs_fallalld.npz`, la misma corrida de `modelo/results_cnn.json`), así que el modelo
nunca había visto a esa persona. La tarjeta también muestra, como referencia, qué da el modelo
desplegado hoy (que sí la vio al entrenar).

| | Qué muestra | Ejemplo elegido | Reglas | IA actual (árboles / red) | Alerta final |
|---|---|---|---|---|---|
| a | Caída que las reglas no reconocen y la IA sí | persona 8, actividad 114 (desmayo, cae contra una mesa) | descartada: quieta solo el 41 % (pide 70 %) | 100 % / 97 % | alerta (la detectó la IA) |
| b | Movimiento cotidiano que engaña a la IA actual | persona 5, actividad 17 (darse vuelta acostado) | descartada: se inclinó 30° (pide 45°) | 100 % / 99 % | **falsa alarma** |
| c | Caída clara: reglas e IA coinciden | persona 9, actividad 111 (desmayo caminando, hacia adelante) | confirmada | 100 % / 100 % | alerta |
| d | Movimiento brusco cotidiano, sin alerta | persona 11, actividad 22 (caminar rápido) | descartada | 0 % / 0 % | sin alerta |
| e | Caída que el collar no ve y el segundo disparador rescata | persona 14, actividad 101 (tropieza caminando, cae hacia adelante) | **sin ventana**: no hubo caída libre (mínimo 0,72 g) | — / 99,7 % (umbral 90 %) | alerta (segundo disparador + IA) |

El caso **e** usa redes entrenadas dejando afuera a cada persona (`data/cnn_pliegues_fallalld.npz`, la
validación con la que se midió el segundo disparador: 82,8 % → 93,7 % de caídas detectadas). De las 90
caídas que la máquina no ve y el disparador sí, elige la más clara con la regla B (impacto con giro, sin
caída libre). La red desplegada también la ve (99,6 %), así que el collar solo, sin Internet, también avisa.

Cómo se eligen (`exportar_demo.py`, siempre el mismo resultado): **a**, una caída con un solo impacto
que las reglas descartan con más margen y que la IA ve como caída (≥ 90 % en los dos modelos
held-out, y también con el desplegado), sin «recuperación»; **b**, una actividad cotidiana que la IA
held-out marca como caída (y la red del collar también); **c**, la caída que las reglas confirman con
más margen; **d**, una actividad cotidiana con impacto que nadie marca (< 5 %).

La tarjeta de la IA ajustada solo aparece si hay resultados validados (hoy no: v4 y v5 no pasaron la
compuerta y sigue v1). Cuando
`modelo/comparar_versiones.py` los genere (ver abajo), se vuelve a exportar y el caso **b** pasa a
ser, si existe, una actividad que la IA actual marca y la ajustada no. Si la ajustada no pasó la
regla de activación, la demo lo dice y no anuncia que «la corrige».

## Regenerarla

Desde la raíz del repo (necesita numpy; con el dataset convertido en `dataset/convertido/`):

```
python demo/exportar_demo.py --fallalld dataset/convertido/fallalld_neck_full_100hz.npz
python demo/exportar_demo.py --propio dataset/convertido/propio_100hz.npz        # tomas propias
python demo/exportar_demo.py --fallalld ... --propio ...                          # las dos juntas
```

Escribe `data/ejemplo_<fuente>_<caso>.json`, `data/indice.json` y `data/ejemplos.js` (lo mismo en una
variable global: con `file://` el navegador no deja leer los `.json` con `fetch`).

- `--loso`: probabilidades held-out de FallAllD (por defecto `data/loso_probs_fallalld.npz`, que deja
  `nube/entrenamiento/train_cnn_mindspore.py` como `loso_probs.npz`). Si se reentrena, copiar el nuevo.
  Si las ventanas no coinciden (otro npz, cambió la máquina de estados), el script frena.
- `--calcular-loso`: sin ese archivo, calcula la validación de los árboles con scikit-learn (unos 4 min);
  la red queda con el modelo desplegado y la página lo marca como **no held-out**.
- `--propio`: tomas de nuestro collar (`dataset/propio_to_nicecatch.py`). Usa los modelos desplegados;
  si se entrenaron solo con FallAllD, no vieron esas tomas y la página lo aclara. Los casos que no
  aparecen en las tomas se saltean.
- `--pliegues`: redes por persona excluida para el caso e (por defecto `data/cnn_pliegues_fallalld.npz`;
  `--pliegues no` lo saltea). También escribe `data/cnn_v1.js` (copia de `nube/nicecatch/cnn.json`).
- `--ajustado <archivo>`: resultados del modelo ajustado. Sin la opción, busca
  `modelo/results_comparacion*.json`; `--sin-ajustado` no busca nada.

### Formato del modelo ajustado (opcional)

Un JSON (lo demás que traiga se ignora):

```json
{
  "verdict": {"activate": true, "summary": "ACTIVAR la IA ajustada"},
  "ajustado": {"nombre": "IA ajustada (+ tomas propias)", "held_out": true},
  "ventanas": [
    {"toma": "P01-golpe_mesa-003", "impacto": 812, "esquema": "persona", "prob_ajustado": 0.12},
    {"ensayo": 690, "impacto": 973, "prob_ajustado": 0.08}
  ]
}
```

- `toma` = `take_id` de las tomas propias; `ensayo` = índice del ensayo en el npz de FallAllD.
- `impacto` = muestra del impacto dentro de la toma o del ensayo (sin el reposo que se agrega al
  principio para el warmup). Si la toma tiene un solo impacto, se puede omitir.
- `esquema`: si hay varias filas para la misma ventana, vale la de `"persona"` (personas no vistas).
- `verdict` es el de `comparar_versiones.py`; `ajustado` es opcional.
- Para FallAllD también sirve un arreglo alineado con las 1.732 ventanas: `"prob_por_ventana": [...]`.

Si el archivo no trae probabilidades por ventana, la demo sigue sin la versión ajustada (avisa).

## Pruebas

```
python demo/test_demo.py dataset/convertido/fallalld_neck_full_100hz.npz
```

Corre el exportador en una carpeta temporal (no toca `data/`), valida el esquema, que cada caso sea
lo que dice, que la alerta sea la de `policy.decide()`, el modelo ajustado (arreglo, lista por toma,
no activado, sin ventanas), `--propio` con tomas armadas desde FallAllD, que `data/ejemplos.js`
cumpla el esquema, `node --check` de `demo.js` y, si hay Playwright con Chrome, abre la página desde
`file://`. Último resultado: 16 de 16 (alrededor de 1 minuto).
