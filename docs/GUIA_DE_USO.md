# NiceCatch — guía de uso

## Qué es

Un collar (ESP32-C3 + acelerómetro y giroscopio MPU-6050) que detecta caídas y avisa por
Telegram a los cuidadores. Tiene dos capas que se complementan:

- **Reglas en el collar**: caída libre + impacto, y después 2,5 s para ver si la persona quedó
  quieta y cambió de inclinación. Son rápidas y no fallan por falta de Internet.
- **IA**: en cada impacto el collar manda los 4 s de señal (1,5 s antes y 2,5 s después) y una IA
  decide si fue una caída. La misma red (entrenada con MindSpore) corre **dentro del collar**, así
  que también funciona sin Internet; en la nube se suma un segundo modelo (árboles).

Lo que el collar confirma **siempre avisa**; la IA suma las caídas que las reglas dejan pasar.

Hoy la IA está entrenada y validada con **FallAllD** (dataset público, caídas simuladas por
voluntarios con otro sensor). Falta validarla con nuestro collar y en uso real.

## Para la persona que usa el collar

| Qué | Cómo |
|---|---|
| Activar la detección («me puse el collar») | Una pulsación corta del botón. La siguiente la pausa. |
| Pedir ayuda (SOS) | Mantener apretado el botón **3 segundos**. Avisa siempre, aunque la detección esté en pausa. |
| Saber en qué está | LED: parpadeo lento = detectando; muy lento (cada ~3 s) = en pausa; parpadeo rápido continuo = alerta enviada (queda así hasta que un cuidador la resuelve). |

## Para los cuidadores (Telegram)

**1. Llega una alerta** al primer contacto de la lista. El título dice quién la detectó:

- 🚨 *Posible caída: el collar la confirmó* — aviso inmediato de las reglas.
- 🚨 *Posible caída: la detectó la IA del collar* — las reglas la descartaron, pero la red del
  collar vio una caída. Sale del collar sin esperar a la nube.
- 🚨 *Posible caída (la detectó la IA; el collar no la confirmó)* — lo decidió la IA de la nube.
- 🆘 *SOS: pidió ayuda con el botón del collar*.

Después la misma alerta puede recibir la nota de la IA de la nube («la IA coincide» o «la ve
dudosa»). Una alerta nunca se apaga sola por lo que diga la IA.

**2. Dos botones** en el mensaje:

- **✅ Lo atiendo**: frena el escalamiento y les avisa a los demás quién va.
- **🏁 Resuelto**: cierra la alerta. Con el puente en la PC de la casa (modo `--local`) también
  apaga la alerta del collar; desde la nube todavía no (pendiente en `nube/README.md`): ahí hay que
  resetear el collar.

**3. Escalamiento**: si nadie toca «Lo atiendo» en 2 minutos (configurable), avisa al siguiente
contacto, y así. Si el último tampoco responde, les manda a todos «nadie confirmó». Solo cuentan
los botones de los contactos de la lista.

**4. Sin Internet en la casa**: el collar detecta igual y el LED queda en alerta. El aviso queda
pendiente y sale cuando vuelve la conexión, aclarando a qué hora pasó.

**5. Preguntarle al agente**, en el mismo chat del bot:

- Comandos rápidos (andan siempre, sin modelo de lenguaje):
  - `/estado`: si el collar está conectado, si la detección está activa, último contacto y alertas
    sin atender.
  - `/alertas`: las alertas de la última semana, quién atendió y en cuánto tiempo.
  - `/resumen`: los últimos 7 días (impactos analizados, alertas, cuántas detectó solo la IA, SOS,
    tiempo de respuesta, cortes de enlace, pausas).
  - `/ayuda`: qué se le puede preguntar.
- Preguntas libres: «¿cómo estuvo esta semana?», «¿por qué sonó ayer a la tarde?», «pausá la
  detección que se va a bañar». Para pausar, el agente muestra una advertencia y espera que
  confirmes en otro mensaje. El agente **nunca decide si se manda una alerta** y solo contesta a los
  contactos de la lista.

Cómo configurar el bot, los contactos y el puente: `nube/README.md`.

## Demo sin hardware

Abrí `demo/index.html` con doble clic. Muestra señales reales (hoy de FallAllD, no de nuestro
collar), las reproduce en 4 s y compara qué decide cada versión: solo reglas, IA actual, IA
ajustada (cuando haya resultados validados) y la alerta final. Las probabilidades son
**held-out**: el modelo no había visto a esa persona al entrenar.

Para regenerarla o sumar tomas propias: `demo/README.md`.

```
python demo/exportar_demo.py --fallalld dataset/convertido/fallalld_neck_full_100hz.npz
```

## Pruebas sin hardware

Desde la raíz del repo, con Python 3 y numpy (`pip install -r nube/requirements-dev.txt`). Ninguna
necesita el collar ni una cuenta de Huawei Cloud.

```
# IA del collar (la red en C de edge_ai.c contra la de la nube; necesita gcc)
python tests_host/test_edge_ai.py
python tests_host/test_edge_ai.py dataset/convertido/fallalld_neck_full_100hz.npz   # las 1.732 ventanas

# Botón SOS en C (y el resto de los tests en C: tests_host/README.md)
gcc -std=c11 -Wall -Wextra -Werror -Itests_host/stubs -Ipulsera/main \
    tests_host/test_sos.c pulsera/main/button_logic.c pulsera/main/sos.c -o test_sos && ./test_sos

# Nube: punta a punta, política de alertas, escalamiento y SOS, agente y MCP, red de MindSpore
python nube/tests/test_nube.py
python nube/tests/test_politica.py
python nube/tests/test_escalation.py
python nube/tests/test_agente.py
python nube/tests/test_red.py

# Tomas propias: conversor, evaluación y reentrenamiento, con tomas armadas desde FallAllD
python modelo/test_propio.py dataset/convertido/fallalld_neck_full_100hz.npz

# Demo sin hardware
python demo/test_demo.py dataset/convertido/fallalld_neck_full_100hz.npz
```

Las que usan `dataset/convertido/fallalld_neck_full_100hz.npz` necesitan el dataset convertido
(`dataset/README.md`); FallAllD no se sube al repo.
