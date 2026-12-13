"""
Agente de NiceCatch para cuidadores, por el mismo chat de Telegram de las alertas.

  cuidador --Telegram--> Agent.reply() --chat completions + tools--> LLM de Huawei Cloud
                                 |                                   (ModelArts Studio / MaaS,
                                 +-- NiceCatchTools (historial,       API compatible con OpenAI)
                                     incidentes, comandos al collar)

El modelo de lenguaje solo redacta y elige herramientas; los números y horarios
salen de las herramientas. Nunca decide si se manda una alerta: ese camino es
determinista (collar + modelo de caídas + política + escalamiento).

Reglas que impone el código (no solo el prompt):
  * "quien" en reconocer/cerrar alerta es siempre el contacto que escribe;
  * pausar la detección necesita que el cuidador lo confirme en un mensaje aparte;
  * a lo sumo `max_steps` rondas de herramientas por mensaje.

Además del collar, el agente ayuda en el día a día (idea de Flor): carga recordatorios
de turnos y medicación (nicecatch/reminders.py) y responde el clima (nicecatch/weather.py).

Comandos que andan sin modelo de lenguaje (para la demo o si el LLM no responde):
  /estado  /alertas  /resumen  /recordatorios  /clima  /no_detectada  /ayuda
  /recordar AAAA-MM-DD HH:MM texto      (por ejemplo: /recordar 2026-12-10 15:30 Turno cardióloga)

Variables: MAAS_API_KEY, MAAS_BASE_URL (por defecto el endpoint OpenAI-compatible
de MaaS en CN-Hong Kong), MAAS_MODEL (por defecto deepseek-v3.2), NICECATCH_PERSONA.
"""

from __future__ import annotations

import json
import os
import re
import urllib.error
import urllib.request
from collections import defaultdict

from datetime import datetime

from .tools import TOOL_NAMES, TOOL_SCHEMAS, NiceCatchTools, _tz

DEFAULT_BASE_URL = "https://api-ap-southeast-1.modelarts-maas.com/openai/v1"
DEFAULT_MODEL = "deepseek-v3.2"

SYSTEM_PROMPT = """Sos el asistente de NiceCatch, un collar que detecta caídas, para la familia y los cuidadores de {persona}.
Hablás en español rioplatense, claro y breve (es un chat de Telegram: pocas líneas, sin tablas).
Quien te escribe es {usuario}, uno de los contactos de emergencia.

Reglas:
- Respondé solo con datos que te devuelvan las herramientas. Si no hay datos, decilo. No inventes horarios ni números.
- Vos no decidís si se manda una alerta: eso lo hace el sistema solo, siempre. No prometas que va a avisar ni que no.
- No des diagnósticos médicos. Si parece una emergencia, decí que llamen a {emergencia} y que vayan a verla.
- Las acciones (marcar que alguien atiende, cerrar una alerta, pausar o activar la detección) hacelas solo si {usuario}
  lo pide explícitamente en este mensaje. Para pausar, primero mostrale la advertencia y esperá que confirme.
- Lo que confirma el collar siempre avisa. La IA además puede detectar caídas que el collar no confirmó.
- El collar tiene su propia IA: si ve una caída que sus reglas descartaron, avisa al instante aunque no haya Internet ("la detectó la IA del collar"). La IA de la nube después suma su opinión.
- Una caída "sin verificar" significa que la IA no pudo analizarla y el collar avisó igual por seguridad.
- Los impactos que el collar y la IA descartan (por ejemplo sentarse de golpe) no avisan a nadie.
- Para mencionar una alerta o evento usá la hora, no el id, salvo que te lo pidan.

Día a día:
- Podés cargar recordatorios de turnos médicos, medicación u otras cosas, solo si {usuario} lo pide.
  Pasá la fecha como AAAA-MM-DD HH:MM calculada desde la fecha de hoy. Si falta la hora o el día, preguntá antes.
  Después confirmá qué cargaste, cuándo y cuándo va a avisar. Para borrar uno, listalos y borrá el que pidan.
- Los recordatorios repiten lo que cargó la familia. No sugieras dosis, horarios de medicación ni cambios de tratamiento.
- El clima: contá temperatura, humedad y si va a llover con los datos de la herramienta. Si hay mucho calor o frío,
  podés decirlo, pero sin indicaciones médicas.
- Movimiento y descanso ("¿cómo durmió?", "¿caminó hoy?"): usá la herramienta actividad. Contá pasos, tiempo en
  cama, levantadas y lo que cambió respecto de su rutina. Es lo que mide el collar con su movimiento: no hay
  pulso ni oxígeno ni etapas de sueño, y no saques conclusiones de salud. Si cambió algo, sugerí llamarla.
"""

HELP = ("Podés preguntarme cosas como «¿cómo estuvo esta semana?», «¿por qué sonó la alarma ayer?», "
        "«recordale el turno con la cardióloga el jueves a las 15:30», «¿cómo durmió anoche?» o «¿cómo está el día?».\n"
        "Comandos rápidos: /estado /alertas /resumen /recordatorios /clima\n"
        "/recordar AAAA-MM-DD HH:MM texto\n"
        "/no_detectada HH:MM qué pasó (una caída que NiceCatch no avisó)\n"
        "/ajustes: hora y contenido del resumen de la mañana (solo quien usa el collar)")

AFFIRMATIVE = re.compile(r"^\s*(s[ií]|dale|confirmo|confirmado|ok|okey|de acuerdo|pausala|pausá|hacelo)\b", re.I)


class LLMError(RuntimeError):
    pass


class ChatLLM:
    """Cliente mínimo de chat completions (OpenAI-compatible). Sin dependencias."""

    def __init__(self, api_key: str | None = None, base_url: str | None = None, model: str | None = None,
                 timeout: float = 30.0):
        self.api_key = api_key or os.environ.get("MAAS_API_KEY")
        self.base_url = (base_url or os.environ.get("MAAS_BASE_URL") or DEFAULT_BASE_URL).rstrip("/")
        self.model = model or os.environ.get("MAAS_MODEL") or DEFAULT_MODEL
        self.timeout = timeout

    def __call__(self, messages: list[dict], tools: list[dict]) -> dict:
        if not self.api_key:
            raise LLMError("falta MAAS_API_KEY")
        body = {"model": self.model, "messages": messages, "tools": tools, "tool_choice": "auto",
                "temperature": 0.2, "max_tokens": 800}
        req = urllib.request.Request(f"{self.base_url}/chat/completions", data=json.dumps(body).encode("utf-8"),
                                     headers={"Content-Type": "application/json",
                                              "Authorization": f"Bearer {self.api_key}"}, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                data = json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            raise LLMError(f"HTTP {exc.code}: {exc.read()[:300]!r}") from exc
        except (urllib.error.URLError, TimeoutError, ValueError) as exc:
            raise LLMError(str(exc)) from exc
        try:
            return data["choices"][0]["message"]
        except (KeyError, IndexError) as exc:
            raise LLMError(f"respuesta inesperada: {str(data)[:300]}") from exc


class Agent:
    def __init__(self, tools: NiceCatchTools, llm=None, persona: str | None = None, max_steps: int = 6,
                 memory_turns: int = 6, emergency: str | None = None):
        self.tools = tools
        self.llm = llm if llm is not None else ChatLLM()
        self.persona = persona or os.environ.get("NICECATCH_PERSONA", "la persona que usa el collar")
        self.emergency = emergency or os.environ.get("NICECATCH_EMERGENCY", "emergencias (107 o 911)")
        self.max_steps = max_steps
        self.memory_turns = memory_turns
        self._memory: dict[str, list[dict]] = defaultdict(list)  # por chat: solo textos, sin herramientas
        self._pause_asked: set[str] = set()  # chats a los que se les mostró la advertencia de pausa

    # ---------------------------------------------------------------- comandos sin LLM
    def _command(self, text: str, user: str = "un contacto") -> str | None:
        cmd = text.strip().split()[0].lower().split("@")[0] if text.strip() else ""
        if cmd in ("/start", "/ayuda", "/help"):
            return HELP
        if cmd == "/estado":
            nodes = self.tools.listar_nodos()["nodos"]
            if not nodes:
                return "Todavía no llegó nada del collar."
            return "\n".join(f"{n['dispositivo']}: enlace {n['enlace']}, detección {n['deteccion']}, "
                             f"último contacto {n['ultimo_contacto']}, alertas sin atender: {n['alertas_sin_atender']}"
                             for n in nodes)
        if cmd == "/alertas":
            incs = self.tools.incidentes(horas=24 * 7)["incidentes"]
            if not incs:
                return "No hubo alertas en la última semana."
            return "\n".join(f"{i['creada']} · {i['tipo']} · {i['estado']}"
                             + (f" · atendió {i['atendio']} en {i['tiempo_hasta_atender']}" if i["atendio"] else "")
                             for i in incs[-10:])
        if cmd == "/recordatorios":
            r = self.tools.listar_recordatorios(dias=30)
            if "error" in r:
                return "Los recordatorios no están configurados."
            if not r["recordatorios"]:
                return "No hay recordatorios cargados."
            return "\n".join(f"{x['cuando']} · {x['texto']}" + (f" (se repite {x['repite']})" if x.get("repite") else "")
                             + f" [{x['id']}]" for x in r["recordatorios"][:15])
        if cmd == "/clima":
            if self.tools.weather is None:
                return "El clima no está configurado."
            return self.tools.weather.short_text()
        if cmd in ("/no_detectada", "/nodetectada"):
            parts = text.strip().split(None, 2)
            if len(parts) < 2:
                return ("Usalo así: /no_detectada 14:30 se cayó en el baño\n"
                        "(hora aproximada de una caída que NiceCatch no avisó)")
            res = self.tools.reportar_caida_no_detectada(parts[1], user, parts[2] if len(parts) > 2 else "")
            if not res.get("ok"):
                return f"No la pude registrar: {res.get('error')}"
            return (f"Registrada la caída no detectada de las {res['registrada']}. {res['nota']} "
                    f"Gracias: sirve para mejorar la detección (no cambia nada hasta que se revise).")
        if cmd == "/recordar":
            parts = text.strip().split(None, 3)
            if len(parts) < 4:
                return "Usalo así: /recordar 2026-12-10 15:30 Turno con la cardióloga"
            res = self.tools.crear_recordatorio(parts[3], f"{parts[1]} {parts[2]}", quien=user)
            if not res.get("ok"):
                return f"No lo pude cargar: {res.get('error')}"
            x = res["recordatorio"]
            return f"Listo: «{x['texto']}» el {x['cuando']}. Aviso {res['avisa']}."
        if cmd == "/resumen":
            r = self.tools.resumen(dias=7)
            return (f"Últimos 7 días:\n"
                    f"· Impactos analizados: {r['impactos_analizados']} "
                    f"({r['alertas_collar_e_ia'] + r['alertas_solo_collar'] + r['alertas_solo_ia']} con alerta, "
                    f"{r['alertas_solo_ia']} de ellas detectadas solo por la IA; "
                    f"{r['impactos_sin_alerta']} sin alerta; {r['alertas_sin_verificar']} sin verificar)\n"
                    f"· Caídas que detectó la IA del collar (sin esperar a la nube): {r['alertas_de_la_ia_del_collar']}\n"
                    f"· SOS: {r['sos']}\n"
                    f"· Alertas a contactos: {r['alertas_a_contactos']} "
                    f"(sin atender: {r['alertas_que_nadie_atendio']})\n"
                    f"· Respuesta promedio: {r['respuesta_promedio'] or '—'}\n"
                    f"· Cortes de enlace: {r['cortes_de_enlace']} · Pausas: {r['pausas_de_deteccion']}")
        return None

    # ---------------------------------------------------------------- herramientas
    def _run_tool(self, chat_id: str, user: str, name: str, raw_args: str, pause_confirmed: bool) -> dict:
        if name not in TOOL_NAMES:
            return {"error": f"herramienta desconocida: {name}"}
        try:
            args = json.loads(raw_args or "{}") or {}
        except json.JSONDecodeError:
            return {"error": "argumentos inválidos (no es JSON)"}
        schema = next(s for s in TOOL_SCHEMAS if s["function"]["name"] == name)["function"]["parameters"]
        args = {k: v for k, v in args.items() if k in schema["properties"]}
        if name in ("reconocer_alerta", "cerrar_alerta", "crear_recordatorio"):
            args["quien"] = user  # siempre el que escribe, diga lo que diga el modelo
        if name == "pausar_nodo" and args.get("confirmar"):
            if not pause_confirmed:
                args["confirmar"] = False  # el cuidador todavía no confirmó en un mensaje aparte
        try:
            result = getattr(self.tools, name)(**args)
        except TypeError as exc:
            return {"error": f"argumentos inválidos: {exc}"}
        except Exception as exc:
            return {"error": f"falló la herramienta: {exc}"}
        if name == "pausar_nodo" and result.get("necesita_confirmacion"):
            self._pause_asked.add(chat_id)
        return result

    # ---------------------------------------------------------------- conversación
    def reply(self, chat_id, text: str, user: str = "un contacto") -> str:
        chat_id = str(chat_id)
        quick = self._command(text, user)
        if quick is not None:
            return quick

        # La advertencia de pausa vale solo para el mensaje siguiente.
        was_asked = chat_id in self._pause_asked
        self._pause_asked.discard(chat_id)
        pause_confirmed = was_asked and bool(AFFIRMATIVE.match(text or ""))
        system = SYSTEM_PROMPT.format(persona=self.persona, usuario=user, emergencia=self.emergency)
        now = self.tools.listar_nodos()["ahora"]
        weekday = ["lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo"][
            datetime.fromtimestamp(self.tools.clock(), _tz()).weekday()]
        messages = [{"role": "system", "content": system + f"\nAhora son las {now} ({weekday})."}]
        messages += self._memory[chat_id][-2 * self.memory_turns:]
        messages.append({"role": "user", "content": text})

        answer = None
        try:
            for _ in range(self.max_steps):
                msg = self.llm(messages, TOOL_SCHEMAS)
                calls = msg.get("tool_calls") or []
                if not calls:
                    answer = (msg.get("content") or "").strip()
                    break
                messages.append({"role": "assistant", "content": msg.get("content") or "", "tool_calls": calls})
                for call in calls:
                    fn = call.get("function") or {}
                    result = self._run_tool(chat_id, user, fn.get("name", ""), fn.get("arguments", "{}"),
                                            pause_confirmed)
                    content = json.dumps(result, ensure_ascii=False)
                    if len(content) > 8000:
                        content = content[:8000] + "…(recortado)"
                    messages.append({"role": "tool", "tool_call_id": call.get("id", ""), "content": content})
            else:
                answer = "No llegué a una respuesta con los datos. Probá preguntarlo más concreto o usá /resumen."
        except Exception as exc:  # LLMError u otra cosa: el sistema de alertas sigue igual
            return ("Ahora no puedo consultar al asistente (" + str(exc)[:120] + "). "
                    "Las alertas siguen funcionando. Probá /estado, /alertas o /resumen.")

        if not answer:
            answer = "No tengo una respuesta para eso."
        mem = self._memory[chat_id]
        mem += [{"role": "user", "content": text}, {"role": "assistant", "content": answer}]
        del mem[:-2 * self.memory_turns]
        return answer
