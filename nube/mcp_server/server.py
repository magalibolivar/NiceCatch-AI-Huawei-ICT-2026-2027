"""
Servidor MCP de NiceCatch: las herramientas del agente (nicecatch/tools.py)
para cualquier cliente MCP (Nexent / ModelEngine, la plataforma de agentes de
Huawei Cloud, Claude Desktop, etc.).

  python nube/mcp_server/server.py                       # stdio (lo lanza el cliente)
  python nube/mcp_server/server.py --http --port 8765    # streamable HTTP en /mcp
  python nube/mcp_server/server.py --http --host 0.0.0.0 --solo-lectura   # Nexent en Docker (guía N1)

Lee lo mismo que escribe el puente:
  NICECATCH_HISTORY    historial JSONL          (por defecto nicecatch_historial.jsonl)
  NICECATCH_STATE      incidentes               (por defecto nicecatch_incidentes.json)
  NICECATCH_COMMANDS   cola de comandos al collar, que vacía el puente (nicecatch_comandos.json)
  NICECATCH_REMINDERS  recordatorios de turnos y medicación (nicecatch_recordatorios.json)
  NICECATCH_UBICACION  para el clima: "lat,lon" o ciudad (por defecto Buenos Aires)
  NICECATCH_CONTACTS / TELEGRAM_CHAT_ID, TELEGRAM_BOT_TOKEN   para avisar cuando alguien atiende
  OBS_BUCKET, OBS_SERVER, OBS_AK, OBS_SK                       en la nube, historial e incidentes en OBS

Necesita el SDK de MCP: pip install "mcp>=1.9" (anda con 1.x y 2.x).
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from nicecatch.escalation import Escalator, JsonFileStore, ObsStore, parse_contacts  # noqa: E402
from nicecatch.history import JsonlHistory, ObsHistory  # noqa: E402
from nicecatch.notify import telegram_sender  # noqa: E402
from nicecatch.reminders import Reminders  # noqa: E402
from nicecatch.metricas import MinutosPorDia  # noqa: E402
from nicecatch.tools import CommandQueue, NiceCatchTools, _tz  # noqa: E402
from nicecatch.weather import Weather  # noqa: E402

INSTRUCTIONS = (
    "Herramientas de NiceCatch, un collar que detecta caídas. Sirven para responder preguntas de los "
    "cuidadores con datos reales (eventos, alertas, tiempos de respuesta) y para ejecutar lo que el "
    "cuidador pida explícitamente. Ninguna decide si se manda una alerta: eso es automático. "
    "pausar_nodo deja al collar sin detección de caídas: pedí confirmación antes de llamarla con confirmar=true."
)


def build_tools_from_env(solo_lectura: bool = False) -> NiceCatchTools:
    env = os.environ.get
    bucket = env("OBS_BUCKET")
    if bucket:
        creds = (env("OBS_SERVER"), env("OBS_AK"), env("OBS_SK"), env("OBS_TOKEN"))
        history = ObsHistory(bucket, env("OBS_HISTORY_PREFIX", "nicecatch/history"), *creds)
        state = ObsStore(bucket, env("OBS_KEY", "nicecatch/incidents.json"), *creds)
        rem_store = ObsStore(bucket, env("OBS_REMINDERS_KEY", "nicecatch/reminders.json"), *creds)
        commands = None  # desde la nube todavía no hay camino hacia el Master
        prefix = env("OBS_METRICAS_PREFIX", "nicecatch/metricas")
        metricas_store = lambda key: ObsStore(bucket, f"{prefix}/{key}", *creds)  # noqa: E731
    else:
        history = JsonlHistory(env("NICECATCH_HISTORY", "nicecatch_historial.jsonl"))
        state = JsonFileStore(env("NICECATCH_STATE", "nicecatch_incidentes.json"))
        commands = CommandQueue(JsonFileStore(env("NICECATCH_COMMANDS", "nicecatch_comandos.json")))
        rem_store = JsonFileStore(env("NICECATCH_REMINDERS", "nicecatch_recordatorios.json"))
        carpeta = Path(env("NICECATCH_METRICAS", "nicecatch_metricas"))

        def metricas_store(key):
            (carpeta / key).parent.mkdir(parents=True, exist_ok=True)
            return JsonFileStore(str(carpeta / key))
    contacts = parse_contacts(env("NICECATCH_CONTACTS") or env("TELEGRAM_CHAT_ID"))
    if solo_lectura:  # solo para leer las alertas: sin contactos ni Telegram, no puede mandar nada
        escalator = Escalator([], lambda *a, **k: {"sent": False, "reason": "solo lectura"}, state)
    else:
        escalator = Escalator(contacts, telegram_sender(env("TELEGRAM_BOT_TOKEN")), state,
                              float(env("ESCALATE_AFTER_S", "120"))) if contacts else None
    metricas = MinutosPorDia(metricas_store, _tz(), env("NICECATCH_COLLAR", ""))
    return NiceCatchTools(history, escalator, commands.push if commands else None,
                          reminders=Reminders(rem_store, _tz()), weather=Weather(), metricas=metricas)


ESCRITURA = {"reconocer_alerta", "cerrar_alerta", "reportar_caida_no_detectada", "pausar_nodo", "activar_nodo",
             "crear_recordatorio", "borrar_recordatorio"}
RUTINA = {"actividad"}


def build_server(tools: NiceCatchTools, solo_lectura: bool = False):
    """solo_lectura=True (demo en Nexent): solo consultas de alertas, eventos, recordatorios y clima. Sin
    herramientas que cambien algo ni las de rutina, que la titular no compartió por defecto."""
    try:
        from mcp.server.mcpserver import MCPServer as Server  # mcp 2.x
    except ImportError:
        from mcp.server.fastmcp import FastMCP as Server  # mcp 1.x

    srv = Server("nicecatch", instructions=INSTRUCTIONS)
    _tool = srv.tool

    class _Filtro:  # @srv.tool() que se saltea las herramientas que no van en modo solo lectura
        def tool(self):
            def deco(f):
                if solo_lectura and (f.__name__ in ESCRITURA or f.__name__ in RUTINA):
                    return f
                return _tool()(f)
            return deco
    reg = _Filtro()

    @reg.tool()
    def listar_nodos() -> dict:
        """Dispositivos conocidos: último contacto, si el enlace está bien, si la detección está activa
        y cuántas alertas sin atender tiene."""
        return tools.listar_nodos()

    @reg.tool()
    def eventos_recientes(horas: float = 24, incluir_todo: bool = False) -> dict:
        """Lo que pasó en las últimas `horas`: impactos analizados por la IA, SOS, cortes de enlace y pausas.
        incluir_todo=true suma los pasos intermedios de la máquina de estados del collar."""
        return tools.eventos_recientes(horas, incluir_todo)

    @reg.tool()
    def detalle_evento(id: str) -> dict:
        """Un evento con sus valores (pico de impacto, giro, inclinación), la probabilidad del modelo y la alerta
        que generó, si generó una."""
        return tools.detalle_evento(id)

    @reg.tool()
    def incidentes(horas: float = 168, solo_abiertos: bool = False) -> dict:
        """Alertas enviadas a los contactos (caídas y SOS), su estado y quién las atendió."""
        return tools.incidentes(horas, solo_abiertos)

    @reg.tool()
    def reporte_incidente(id: str) -> dict:
        """Reporte de una alerta: qué la disparó, confianza del modelo, a quién se avisó y en qué orden,
        cuánto tardaron en responder y si hubo cortes de enlace cerca."""
        return tools.reporte_incidente(id)

    @reg.tool()
    def resumen(dias: float = 7) -> dict:
        """Números de un período: impactos, caídas, descartes de la IA, SOS, cortes de enlace, pausas y
        tiempos de respuesta de los contactos."""
        return tools.resumen(dias)

    @reg.tool()
    def reconocer_alerta(id: str, quien: str) -> dict:
        """Marca una alerta como atendida por `quien` y frena el escalamiento. Solo si el cuidador lo pide."""
        return tools.reconocer_alerta(id, quien)

    @reg.tool()
    def cerrar_alerta(id: str, quien: str) -> dict:
        """Marca una alerta como resuelta y apaga la alerta del collar. Solo si el cuidador lo pide."""
        return tools.cerrar_alerta(id, quien)

    @reg.tool()
    def reportar_caida_no_detectada(hora: str, quien: str, detalle: str = "") -> dict:
        """Registra una caída que NiceCatch NO avisó (falso negativo), contada por un contacto.
        hora: HH:MM de hoy o AAAA-MM-DD HH:MM, aproximada. No abre una alerta ni cambia el modelo."""
        return tools.reportar_caida_no_detectada(hora, quien, detalle)

    @reg.tool()
    def pausar_nodo(confirmar: bool = False) -> dict:
        """Pausa la detección de caídas (el SOS sigue andando). Sin confirmar=true solo devuelve la advertencia:
        mostrásela al cuidador y llamala con confirmar=true únicamente si confirma."""
        return tools.pausar_nodo(confirmar)

    @reg.tool()
    def activar_nodo() -> dict:
        """Activa la detección de caídas del collar."""
        return tools.activar_nodo()

    @reg.tool()
    def crear_recordatorio(texto: str, fecha_hora: str, tipo: str = "", repetir: str = "no",
                           quien: str = "") -> dict:
        """Carga un recordatorio (turno médico, medicación u otro) que el bot manda a los contactos.
        fecha_hora: 'AAAA-MM-DD HH:MM' hora local. tipo: turno | medicacion | otro. repetir: no | diario | semanal.
        Solo si el cuidador lo pide."""
        return tools.crear_recordatorio(texto, fecha_hora, tipo, repetir, quien or None)

    @reg.tool()
    def listar_recordatorios(dias: float = 30) -> dict:
        """Recordatorios cargados para los próximos días."""
        return tools.listar_recordatorios(dias)

    @reg.tool()
    def borrar_recordatorio(id: str) -> dict:
        """Borra un recordatorio por id. Solo si el cuidador lo pide."""
        return tools.borrar_recordatorio(id)

    @reg.tool()
    def clima(dias: int = 1) -> dict:
        """Clima donde vive la persona: ahora y pronóstico de 1 a 7 días (Open-Meteo)."""
        return tools.clima(dias)

    @reg.tool()
    def actividad(fecha: str = "hoy") -> dict:
        """Movimiento y descanso medidos por el collar en un día (hoy, ayer o AAAA-MM-DD): pasos, noche,
        levantadas y qué cambió respecto de sus últimos 14 días. No es una medición médica."""
        return tools.actividad(fecha)

    return srv


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--http", action="store_true", help="streamable HTTP en vez de stdio")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--solo-lectura", action="store_true",
                    help="solo consultas (alertas, eventos, recordatorios, clima): para la demo en Nexent")
    args = ap.parse_args(argv)
    srv = build_server(build_tools_from_env(args.solo_lectura), solo_lectura=args.solo_lectura)
    if not args.http:
        srv.run(transport="stdio")
        return
    try:
        srv.run(transport="streamable-http", host=args.host, port=args.port)  # mcp 2.x
    except TypeError:
        srv.settings.host, srv.settings.port = args.host, args.port  # mcp 1.x
        srv.run(transport="streamable-http")


if __name__ == "__main__":
    main()
