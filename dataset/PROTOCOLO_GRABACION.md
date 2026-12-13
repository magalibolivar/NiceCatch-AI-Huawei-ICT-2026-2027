# Protocolo de grabación: caídas y trampas con el collar real

Objetivo: que NiceCatch aprenda a distinguir una caída de las cosas que se le parecen. Grabamos
con el collar real actividades **seguras** que lo pueden engañar, etiquetamos lo que pasó de
verdad, reentrenamos la IA ("IA ajustada") y la comparamos con la actual usando personas y
sesiones que no vio al entrenar (`modelo/comparar_versiones.py`). Si no mejora, no se activa.

## Antes de empezar

- Cada participante firma el consentimiento (`CONSENTIMIENTO.md`) y recibe un código: `P01`,
  `P02`... **Nunca** el nombre en la webapp ni en los archivos. La lista código ↔ nombre la
  guarda una sola persona del equipo, fuera del repo.
- Collar y Master con el firmware actual. Webapp conectada al **Master** (no al collar por
  cable: llega a 10 Hz y no sirve). El grabador prende solo el modo debug (100 Hz).
- Collar colgado como se va a usar (colgante en el pecho), detección activa desde antes de la
  primera toma.
- Checklist de seguridad (abajo) revisado.

## Qué grabar

Meta mínima para que la comparación diga algo: **4 personas, 2 sesiones cada una en días
distintos**. Mejor 6 o más personas: suma más gente nueva que más repeticiones de la misma.
Por persona y por sesión:

| Etiqueta en el grabador | Texto en la lista | Cuántas | Cómo |
| --- | --- | --- | --- |
| `caida_adelante` | Caída hacia adelante | 4 | Sobre el colchón, de rodillas o desde parado, apoyando las manos |
| `caida_atras` | Caída hacia atrás | 4 | Sobre el colchón, sentándose primero y rodando hacia atrás |
| `caida_lateral` | Caída lateral | 4 | Sobre el colchón, de costado |
| `sentarse_brusco` | Sentarse brusco | 5 | Dejarse caer sentado en una silla firme |
| `agacharse` | Agacharse | 5 | Agacharse **rápido** como para levantar algo del piso, y volver |
| `tirarse_sillon` | Tirarse de golpe en un sillón o cama | 5 | Dejarse caer sentado o acostado en un sillón o cama |
| `chocar_mueble` | Chocar el collar contra un mueble (puesto) | 5 | Con el collar puesto, rozar o chocar suave el colgante contra el borde de una mesa o un marco al pasar o al inclinarse |
| `collar_apoyado` | Dejar el collar sobre una mesa (sin nadie) | 5 | Sacárselo, apoyarlo de golpe (o dejarlo caer desde 10-20 cm) sobre una mesa y dejarlo quieto |
| `collar_soltado` | Soltar el collar | 3 | Soltarlo desde la altura del pecho sobre una alfombra o almohadón |
| `collar_levantado` | Levantar y dejar caer el collar | 3 | Levantarlo de la mesa y dejarlo caer de nuevo |
| `golpe_mesa` | Golpear el collar contra una mesa | 3 | Con el collar en la mano, golpearlo 2 o 3 veces contra la mesa |
| `quitarse_collar` | Sacarse el collar | 3 | Sacárselo y dejarlo sobre la mesa |

Son unas 49 tomas por sesión (alrededor de una hora). Si falta tiempo, priorizar las trampas
nuevas (`collar_apoyado`, `chocar_mueble`, `tirarse_sillon`), `sentarse_brusco` y `agacharse`,
y las caídas. Las metas generales del plan de datos (20 por caída y por actividad, 10 por
trampa, en total por persona) siguen valiendo; esto es lo mínimo para la comparación.

Cada toma:

1. Elegir la etiqueta **de lo que se va a hacer** y tocar Grabar (cuenta regresiva de 3 s).
2. Quedarse quieto 2-3 s, hacer la actividad **una sola vez**.
3. Quedarse quieto (o dejar el collar quieto) **5 s** después: el collar mira 2,5 s de quietud
   después del golpe y la IA también.
4. Detener. Si algo salió distinto de lo planeado (por ejemplo, el collar se enganchó), tocar
   **Descartar** y repetir: la etiqueta tiene que decir lo que pasó de verdad.

Variar un poco entre repeticiones (velocidad, lado, silla o sillón distinto): son las
variaciones que tiene que aprender.

## Uso real (tarea F7)

Para medir ventanas y falsas alarmas por día, el collar se usa durante la rutina normal y se graba
con la etiqueta `uso_diario` («Uso en la rutina»), en **tomas de 30 minutos** (más largas pesan
demasiado en el navegador). Meta: 3 personas, 4 horas cada una (8 tomas). Anotar aparte, sin datos
personales, qué hizo en cada bloque (por ejemplo «cocinar», «viajar en colectivo»). Ninguna caída en
estas tomas: si pasa algo de verdad, se para la toma y se ayuda a la persona.

## Métricas de actividad (tarea F8)

Para calibrar las métricas tipo «anillo de salud» (pasos, postura, levantadas, collar sin puesto) con
nuestro collar y nuestra forma de caminar. Grupo **«Métricas»** del grabador, 3 tomas de cada una por
persona (meta: 3 personas). Con el collar puesto como se va a usar, salvo `sin_puesto`.

| Etiqueta | Qué hacer | Para qué |
|---|---|---|
| `pasos_50` | Caminar **50 pasos contados** en voz baja, a su ritmo, por la casa o un pasillo. Parar justo en el 50. | Error de pasos |
| `pasos_50_lento` | Igual, pero **lento**, arrastrando un poco los pies, como una persona mayor. | El umbral de paso (FallAllD es de gente joven) |
| `levantarse_cama` | Acostarse en la cama 1 minuto (boca arriba o de costado) y levantarse; dar 3-4 pasos y parar. | Que cuente 1 levantada |
| `acostada_quieta` | 10 minutos acostada y quieta en la cama (puede ser con el celular, sin moverse mucho). | Postura y quietud de noche |
| `sin_puesto` | Dejar el collar **10 minutos sobre la mesa** sin tocarlo (no pisar la mesa). | Separar «no lo tiene puesto» de «duerme quieta» |

Si el conteo se perdió o la toma salió distinta, **Descartar** y repetir.

Análisis, desde la raíz del repo (después de convertir):

```
python modelo/calibrar_metricas.py dataset/convertido/propio_100hz.npz
```

Escribe `modelo/resultados_metricas/resumen.md` (error de pasos, levantadas, si la mesa y la cama se
separan y qué umbral sugiere) y `tomas.csv`. No cambia el firmware: si sugiere otro umbral, se cambia en
`pulsera/main/activity_summary.h` y se vuelve a correr `tests_host/test_activity_summary.py`.

## Seguridad

- Las caídas **solo sobre colchón** grueso (15 cm o más) en el piso, con espacio libre
  alrededor, sin muebles ni bordes cerca. Nada de caídas sobre el piso ni desde altura.
- Participantes: adultos de 18 a 50 años, sanos, que quieran hacerlo. **No** personas mayores,
  embarazadas, ni con lesiones, dolor de espalda o cuello, mareos, osteoporosis u operaciones
  recientes.
- Caer con control: primero de rodillas o sentándose, proteger la cabeza, nunca de cabeza ni
  con los brazos rígidos. Empezar lento y probar una vez sin grabar.
- Siempre otra persona del equipo presente. Cualquiera puede parar en cualquier momento, sin
  dar explicaciones. Si algo duele, se termina la sesión.
- `tirarse_sillon`: sillón o cama firme, sin respaldo de madera a la altura de la cabeza.
- Trampas con el collar suelto: desde poca altura y sobre superficies que no lo rompan.

## Sesiones y archivos

- Una **sesión** es una persona en un día. No hace falta anotarla: el conversor la arma con la
  hora que el grabador pone en el nombre de cada archivo (`<toma>_<AAAAMMDD-HHMMSS>.csv`, hora
  UTC). Más de 3 horas sin tomas de esa persona abre otra sesión (`--session-gap-h`).
  **No renombrar los CSV.**
- Si se usó "Descargar todas (un CSV)", guardar ese archivo en una carpeta por persona y día,
  por ejemplo `tomas/P01_2026-12-05/`: sin hora en el nombre, la sesión es la carpeta.
- Todo va a `dataset/tomas/` (una subcarpeta por persona o por día). Esa carpeta está en
  `.gitignore`: **las tomas no se suben al repo** (tampoco los `.npz` de `dataset/convertido/`).

## Convertir y comparar

Desde `dataset/`:

```
python propio_to_nicecatch.py tomas/ --out convertido/propio_100hz.npz --report
```

El reporte muestra tomas por persona y etiqueta, cuántas sesiones hay y avisa las tomas con
problemas (pocas muestras, perdidas, frecuencia baja, collar trabado, etiqueta desconocida).

Desde `modelo/`:

```
python comparar_versiones.py ../dataset/convertido/fallalld_neck_full_100hz.npz \
    ../dataset/convertido/propio_100hz.npz --control-fallalld
```

Compara solo reglas, IA actual e IA ajustada, dejando afuera cada persona y cada sesión, y
escribe `results_comparacion.md` y `.json` con el veredicto. Con MindSpore instalado usa el
promedio de árboles y red (lento en CPU: `--epochs 10` para probar); sin MindSpore, árboles.

- **ACTIVAR**: reentrenar con todo y desplegar (`nube/entrenamiento/train_model.py --propio` y
  `train_cnn_mindspore.py` con `propio_100hz.npz` en la carpeta de datos).
- **NO ACTIVAR**: queda la IA actual. Mirar qué trampas siguen dando falsas alarmas y grabar más.

Ojo: lo que confirma el collar avisa siempre. La IA ajustada solo puede sacar las falsas
alarmas que agrega la IA; las que da el collar solo (la tabla las separa) se arreglan
cambiando la regla o el firmware, no reentrenando.

## Caídas sin ventana y falsas alarmas (tareas F6 y F7)

Desde la raíz del repo:

```
python modelo/analizar_tomas.py dataset/convertido/propio_100hz.npz
```

Corre en cada toma lo mismo que el sistema completo (máquina de estados, segundo disparador, red
desplegada, política de la nube) y escribe en `modelo/resultados_tomas/`:

- `resumen.md`: la tabla de F6 (por tipo de caída: cuántas no generan ventana de la máquina, cuántas
  rescata el segundo disparador, cuántas se escapan) y la de F7 (ventanas por hora y alertas por hora y
  por día, separadas por quién avisó: reglas, IA en ventana de la máquina, IA en ventana del disparador).
- `tomas.csv` y `ventanas.csv`: el detalle, para revisar cada caso.

Si en alguna toma la máquina de estados en Python no coincide con lo que hizo el collar, el resumen lo
avisa: revisar esas tomas antes de usar las cifras.

