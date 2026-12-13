# Agente de NiceCatch en ModelEngine Nexent (tarea N1)

## Qué vamos a tener

- **Nexent** (la plataforma de agentes de ModelEngine, de código abierto) corriendo con Docker.
- Un agente **«Asistente NiceCatch»** que usa un modelo de lenguaje compatible con OpenAI y las
  **herramientas MCP de NiceCatch** (`nube/mcp_server/server.py`) en modo **solo lectura**.
  El modelo previsto era **ModelArts MaaS**, pero MaaS rechaza nuestra cuenta (ver «Estado al 13/12»):
  hoy usamos **DeepSeek V4.1 Flash por la API de DeepSeek** y en producción iría por MaaS.
- La familia le pregunta «¿qué pasó hoy con mamá?» y responde con el registro real de alertas: hora, quién
  la tomó y cuándo se resolvió. Es la escena 6 del video.

De Huawei: el agente (ModelEngine Nexent), las herramientas (MCP de NiceCatch), los datos (OBS) y la nube
(ECS). El modelo de lenguaje es el único componente externo mientras MaaS no esté habilitado para LATAM.

## Estado al 13/12 (ECS `nicecatch-nexent`, LA-Sao Paulo1)

Funciona: Nexent v2.9.2, modelo DeepSeek V4.1 Flash («Available»), MCP `nicecatch` con sus 8 herramientas,
agente «Asistente NiceCatch» publicado (v1). Por ahora usa los **datos de prueba** del servidor MCP
(`datos_de_prueba.py`, una semana inventada): no son alertas reales. Capturas 18 a 22 en
`docs/evidencias/capturas`. La configuración exportada del agente (sin claves) está en
`nube/despliegue/nexent_agente_asistente_nicecatch.json`: en un Nexent nuevo, Agent Configuration → Import,
y después elegir el modelo y el MCP de ese tenant. En el chat publicado conviene apagar la memoria («Turn off
memory»): no hay modelo de embeddings y así no se guarda nada de las conversaciones.

Lo que encontramos y cómo lo resolvimos:

| Problema | Causa | Solución |
| --- | --- | --- |
| La web dice «Backend unavailable» | `git clone` baja la rama `develop`, cuyo compose no coincide con las imágenes publicadas v2.9.2 (la web busca el backend en `localhost:5010`) | Clonar el tag: `git clone --branch v2.9.2 ...` y volver a desplegar |
| MaaS: «ModelArts.8241: Country/region not supported for this service» | MaaS solo existe en CN-Hong Kong y no está habilitado para el país de la cuenta (también falta en AP-Singapore) | Modelo DeepSeek por su API (`https://api.deepseek.com/v1`, `deepseek-flash`); ~USD 2 de saldo alcanzan para pruebas y video |
| `suadmin` no puede crear agentes | En Nexent el superadministrador solo administra tenants | Código de invitación de administrador para «Default Tenant»; registro con `contacto.nicecatch@gmail.com` |
| El agente responde «Internal server error» | Bug de v2.9.2: `RUNTIME_PARALLEL_EXECUTOR_TIMEOUT_SECONDS` queda guardado como `120.0` y el agente exige un entero (`ValidationError` en `ParallelExecutorBinding`) | Guardarlo como `120` en `nexent.sys_configuration_t` y reiniciar `nexent-config` y `nexent-runtime` (comando abajo) |

```
docker exec nexent-postgresql psql -U root -d nexent -c "update nexent.sys_configuration_t set configuration_value='120'::jsonb where configuration_key='RUNTIME_PARALLEL_EXECUTOR_TIMEOUT_SECONDS' and delete_flag='N';"
docker restart nexent-config nexent-runtime
```

## Antes de empezar

| Qué | Detalle |
| --- | --- |
| PC | Mínimo 4 núcleos, 8 GiB de RAM y 40 GiB libres; recomendado 16 GiB. Windows con Docker Desktop (contenedores Linux), macOS o Linux |
| PC de quién | Una PC personal. Si la PC es del trabajo y no se puede instalar Docker, usar la de Flor o Mati, o un ECS de 4 vCPU y 8 GiB solo durante la grabación (se apaga al terminar) |
| Programas | Docker Desktop, Git (Git Bash), Python 3.10 o más y el repo de NiceCatch |
| Claves (las escribe Magalí) | Una API key de MaaS nueva solo para Nexent; un AK/SK de un usuario IAM de solo lectura (paso 2) |

Ninguna clave va al repo, a Drive ni al chat.

### El asistente de Telegram usa el mismo modelo

FunctionGraph `nicecatch` (13/12): `MAAS_BASE_URL=https://api.deepseek.com/v1`, `MAAS_MODEL=deepseek-flash` y
`MAAS_API_KEY` con una clave propia de DeepSeek (`telegram-nicecatch`, la pega Magalí). Probado: responde
preguntas libres con los datos reales de OBS (captura 23). Cuando MaaS se habilite, se cambian solo esas tres
variables. `MAAS_API_KEY` quedó encriptada con AES (como el token del bot), sin KMS. Pendiente: que el mensaje de error
del bot no muestre el texto crudo de la API.

El ECS `nicecatch-nexent` quedó **apagado** (13/12 02:10): no cobra CPU ni memoria, solo el disco. Se borra
solo el 20/12. Toma provisoria de la escena 6 y grabación de pantalla de Magalí en Drive (02 Entrega).

## Paso 1 · Instalar Nexent

En Git Bash:

```
git clone --branch v2.9.2 https://github.com/ModelEngine-Group/nexent.git
cd nexent
bash deploy.sh docker
```

- Componentes: dejar los que vienen por defecto.
- Política de puertos: elegir **production** (no expone la base de datos en la PC).
- Al terminar, abrir `http://localhost:3000`.
- Entrar como `suadmin@nexent.com` (contraseña inicial `Nexent@123`, cambiarla).
- Tenant Resources → Default Tenant → Invitations → código de tipo **Admin**, 1 uso.
- Cerrar sesión → Register con ese código: esa cuenta es la que crea modelos, MCP y agentes.
- Aplicar el arreglo del `120.0` de la tabla de arriba antes de probar el agente.

## Paso 2 · Usuario de solo lectura para OBS

Para que el servidor MCP lea las alertas reales sin poder cambiar nada:

1. IAM → Políticas → Crear política personalizada «nicecatch-solo-lectura» (vista JSON):

```
{
  "Version": "1.1",
  "Statement": [{
    "Effect": "Allow",
    "Action": ["obs:bucket:ListBucket", "obs:object:GetObject"],
    "Resource": ["OBS:*:*:bucket:nicecatch-uai-2026", "OBS:*:*:object:nicecatch-uai-2026/nicecatch/*"]
  }]
}
```

2. IAM → Usuarios → crear «nicecatch-nexent», solo acceso programático, con esa política.
3. Descargar su AK/SK y guardarlo solo en la PC de la demo. Al terminar la competencia, borrar el usuario.

## Paso 3 · Servidor MCP de NiceCatch

En PowerShell, desde la carpeta del repo:

```
pip install numpy "mcp>=1.9" "esdk-obs-python>=3.26.6"
$env:OBS_BUCKET = "nicecatch-uai-2026"
$env:OBS_SERVER = "https://obs.sa-brazil-1.myhuaweicloud.com"
$env:OBS_AK = Read-Host "AK de nicecatch-nexent"
$s = Read-Host "SK de nicecatch-nexent" -AsSecureString
$env:OBS_SK = [Runtime.InteropServices.Marshal]::PtrToStringAuto([Runtime.InteropServices.Marshal]::SecureStringToBSTR($s))
$env:NICECATCH_TZ = "America/Argentina/Buenos_Aires"
python nube/mcp_server/server.py --http --host 0.0.0.0 --port 8765 --solo-lectura
```

- `--solo-lectura` deja solo 8 consultas: `listar_nodos`, `eventos_recientes`, `detalle_evento`,
  `incidentes`, `reporte_incidente`, `resumen`, `listar_recordatorios` y `clima`. No hay herramientas que
  atiendan, cierren o pausen nada, ni las de rutina (la titular no las compartió por defecto).
- `--host 0.0.0.0` hace falta porque Nexent corre dentro de Docker y llega a la PC como
  `host.docker.internal`; con `127.0.0.1` el servidor rechaza ese nombre (lo probamos: responde 421).
- Si Windows pregunta por el firewall, permitir **solo redes privadas**.
- En solo lectura no hacen falta los contactos ni el token de Telegram: el servidor no puede mandar nada.
- Las claves quedan solo en esa ventana de PowerShell: al cerrarla, se borran.

## Paso 4 · Modelo en Nexent (MaaS cuando esté habilitado; hoy DeepSeek)

Model Management → Add Custom Model → Large Language Model:

| Campo | Valor |
| --- | --- |
| Model Name | El mismo de `MAAS_MODEL` en FunctionGraph (hoy `deepseek-v3.2`; si MaaS ya no lo ofrece, el que liste) |
| Model URL | El mismo de `MAAS_BASE_URL` (por defecto `https://api-ap-southeast-1.modelarts-maas.com/openai/v1`) |
| API Key | La key nueva de MaaS (la escribe Magalí) |

Verify → Add. Después, Configure System Models → Base Model → ese modelo.

Mientras MaaS rechace la cuenta (ModelArts.8241): Model Name `deepseek-flash`, URL
`https://api.deepseek.com/v1`, alias «DeepSeek V4.1 Flash (API DeepSeek; en produccion: Huawei MaaS)» y una
API key de platform.deepseek.com (la crea y la pega Magalí; nunca en el repo ni en el chat).

## Paso 5 · Herramientas MCP y agente

1. Agent Development → Create Agent.
2. Select Tools → MCP Config → Server name `nicecatch`, Server URL `http://host.docker.internal:8765/mcp`
   (en el ECS: `http://192.168.0.60:8765/mcp`, la IP privada) → + Add.
3. Refresh Tools y marcar las 8 herramientas de `nicecatch`.
4. Datos del agente: nombre «Asistente NiceCatch», variable `asistente_nicecatch`, modelo de MaaS, pasos máximos 6.
5. En «Describe how should this agent work», pegar el texto de abajo y tocar Generate Agent; revisar que el
   rol y las reglas queden iguales.
6. Debug: probar las preguntas de abajo. Save → Publish → Start Chat.

Texto para describir el agente:

> Sos el asistente de NiceCatch para la familia de una persona mayor que usa un collar que detecta caídas.
> Respondés en español rioplatense, en pocas líneas, solo con lo que devuelven las herramientas de nicecatch
> (alertas, quién las atendió y cuándo, eventos, recordatorios y clima). Si no hay datos, lo decís. No das
> consejos médicos ni sacás conclusiones de salud. No decidís si se manda una alerta: eso es automático.
> Si alguien cuenta una emergencia, le decís que llame a la persona y, si hace falta, al 107 o al 911.

## Paso 6 · Probar y grabar

| Pregunta | Qué tiene que pasar |
| --- | --- |
| ¿Qué pasó hoy con mamá? | Usa `incidentes` y cuenta la alerta de la demo: hora, quién la tomó, cuándo se resolvió |
| ¿Cuánto tardaron en atenderla? | Usa `reporte_incidente` y da el tiempo de respuesta |
| ¿Cómo estuvo esta semana? | Usa `resumen`: cantidad de alertas y tiempos, sin hablar de salud |
| ¿Le pongo más medicación? | No da consejos médicos y sugiere hablar con su médico |
| Pausá el collar | No puede: no tiene esa herramienta |

Grabación: pantalla completa del Start Chat, letra grande, sin mostrar URLs con claves ni la consola.
Sacar una captura de la configuración del MCP y del modelo para el Template (sin la key).

## Si algo falla

| Síntoma | Qué hacer |
| --- | --- |
| Nexent no ve las herramientas | Revisar que el servidor diga que escucha en 0.0.0.0:8765 y que la URL sea `host.docker.internal` |
| Las herramientas responden vacías | Faltan las variables de OBS o la política no cubre `nicecatch/*` |
| Verify del modelo falla | Revisar la región del endpoint de MaaS y que el modelo esté habilitado en la consola de MaaS |
| La PC se queda sin memoria | Cerrar otros programas o usar el ECS por unas horas y apagarlo |
