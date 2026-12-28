# Vinculacion Telegram: piloto collar virtual

Objetivo de esta fase: demostrar identidad real del titular, no acceso a historiales de salud ni avisos. El dispositivo es siempre nicecatch-sim-001, sin otros collares habilitados.

1. El usuario ejecuta Generar-vinculacion.ps1 en la PC del collar virtual. Usa la clave DPAPI de ingreso existente, sin mostrarla. El endpoint devuelve un codigo aleatorio de 128 bits, de un solo uso, valido 10 minutos. Solo se guarda su hash. Un nuevo codigo invalida el anterior.
2. En chat privado con el bot existente, enviar /vincular CODIGO. FunctionGraph toma el ID de Telegram de un update ya autenticado por el flujo de polling/webhook existente. No se acepta un ID escrito por el usuario. El puente HTTPS solo permite dos acciones firmadas con HMAC y ventana de 60 segundos: claim y login. Una operacion SQL condicional garantiza un unico titular; no hay reasignacion publica.
3. /panel genera un enlace de un solo uso de 15 minutos; el panel presenta unicamente la vinculacion y el rol de titular del collar virtual. Las sesiones expiran a los 7 dias, se validan contra el titular actual en cada acceso y se pueden cerrar. No se entregan datos ficticios como reales ni se conceden permisos del agente o alertas. Los usuarios existentes mantienen el flujo anterior.
4. En otra etapa separar invitados, leer el registro de Huawei filtrado por dispositivo y probar los avisos con autorizacion separada. No se modifica el timer, polling, webhook, contactos, OBS ni escalamiento.

## Activacion y rollback (no ejecutado)
- Confirmar primero version y codigo exactos de FunctionGraph, respaldar la configuracion y codigo actuales (sin copiar secretos a repo/logs/chat), y comprobar que no haya cambios de Maga pendientes. Aplicar un parche estrecho sobre el codigo activo; no reemplazarlo por el checkout sin comparar.
- Ejecutar la migracion aditiva private-session/telegram-pilot.sql en D1 existente. No cambiar tablas ni filas antiguas.
- Generar una clave aleatoria exclusiva de 32 bytes en hex y configurarla como secreto NC_TELEGRAM_BRIDGE_KEY en el Worker y variable cifrada de FunctionGraph, sin mostrarla. No reutilizar el token Telegram ni la clave del dispositivo.
- Publicar Worker, verificar rutas privadas, demo y login; publicar luego solo el parche de FunctionGraph. Antes del primer uso verificar que el permiso de dispositivo temporal no haya vencido. No ampliar el acceso ni renovar sin necesidad.
- Para rollback, desactivar la integracion quitando su clave en ambos servicios; volver a la version previa del Worker y del codigo exacto de FunctionGraph, sin modificar los otros secretos o disparadores. La migracion aditiva puede quedar sin usar. Borrar/revocar un titular de prueba requiere autorizacion; no resetear automaticamente.
- No crear un bot secundario, no cambiar getUpdates, no resetear webhook. El usuario manda el comando desde su cuenta y abre su propio enlace; no simular una cuenta real desde el agente.

Pruebas: node deploy/panel/build.mjs; node deploy/panel/telegram-pilot.test.mjs; node deploy/panel/test.mjs; node deploy/panel/device-ingress.test.mjs; node deploy/panel/huawei-probe.test.mjs; python -B nube/tests/test_telegram_pilot.py; python -B nube/tests/test_panel.py.
