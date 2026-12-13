"""
Pruebas del kit de despliegue en Huawei Cloud (nube/despliegue/), sin cuenta ni red.

  1. Configuración: los JSON cargan, no traen secretos y coinciden con el código:
     mensajes y eventos que imprime el Master (master/main/*.c) y que reenvía el puente,
     comandos que entiende el Master, modelo de producto de IoTDA, regla de reenvío,
     variables de entorno que lee la función (nombres y valores por defecto), disparadores,
     trabajo de entrenamiento (argumentos de train_cnn_mindspore.py) y servicio de ModelArts.
  2. Si está el SDK de Huawei Cloud: los cuerpos usan solo campos que existen en el SDK.
  3. Eventos de prueba (eventos_prueba/*.json) contra index.handler, cargado desde el
     functiongraph.zip que arma make_packages.py (en una carpeta temporal), y mensajes de la
     prueba de humo (smoke/*.jsonl).
  4. desplegar.py --dry-run: corre sin credenciales ni SDK, lista cada recurso y no muestra secretos.
  5. desplegar.py sin --dry-run con clientes falsos: el orden de las llamadas y que el URN de la
     función llegue a la regla de IoTDA (si está el SDK).

Uso: python nube/tests/test_despliegue.py
"""
import importlib.util
import json
import os
import re
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path
from types import SimpleNamespace

sys.dont_write_bytecode = True  # no dejar __pycache__ en nube/ ni en despliegue/
NUBE = Path(__file__).resolve().parent.parent
RAIZ = NUBE.parent
DESP = NUBE / "despliegue"
CONFIG = DESP / "config"
sys.path.insert(0, str(NUBE))
sys.path.insert(0, str(NUBE / "puente"))
sys.path.insert(0, str(DESP))

results = {}


def check(name, ok, detail=""):
    results[name] = bool(ok)
    print(f"[{'OK' if ok else 'FALLA'}] {name} {detail}")


def cfg(nombre):
    return json.loads((CONFIG / nombre).read_text(encoding="utf-8"))


def hay_sdk():
    return all(importlib.util.find_spec(m) for m in ("huaweicloudsdkcore", "huaweicloudsdkiotda",
                                                     "huaweicloudsdkfunctiongraph", "huaweicloudsdkmodelarts",
                                                     "huaweicloudsdklts"))


# --- lo que imprime el Master ------------------------------------------------------------

def claves_master():
    """De las fuentes del Master (master/main/*.c): {type: [campos]} de cada línea JSON que imprime,
    los nombres de eventos y de estados, y los comandos que acepta desde la nube (sin los de solo USB)."""
    fuentes = sorted((RAIZ / "master/main").glob("*.c"))
    src = "".join(p.read_text(encoding="utf-8") for p in fuentes)
    hdr = "".join(p.read_text(encoding="utf-8") for p in (RAIZ / "master/main").glob("*.h"))
    campos = {}
    for call in re.findall(r"\b\w*f\((.*?)\);", src, re.S):  # printf, fprintf, snprintf, emitf...
        fmt = "".join(re.findall(r'"((?:[^"\\]|\\.)*)"', call))
        m = re.search(r'\\"type\\":\\"(\w+)\\"', fmt)
        if m and m.group(1) != "config":  # "config" es la respuesta a set_config por USB
            campos[m.group(1)] = re.findall(r'\\"(\w+)\\":', fmt)

    def casos(func):
        body = re.search(rf"\w*{func}\(uint8_t \w+\)\s*\{{(.*?)\n\}}", src, re.S).group(1)
        return [n for n in re.findall(r'return "(\w+)";', body) if n != "unknown"]

    cmds = re.findall(r'strcmp\(name, "(\w+)"\)', src) or re.findall(r'strstr\(line, "\\"(\w+)\\""\)', src)
    solo_usb = set(re.findall(r'USB only: \{"cmd":"(\w+)"', hdr))
    cmds = list(dict.fromkeys(c for c in cmds if c not in solo_usb))
    return campos, casos("event_name"), casos("fall_state_name"), cmds, solo_usb


# --- 1. Configuración --------------------------------------------------------------------

def test_config():
    nombres = sorted(p.name for p in CONFIG.glob("*.json"))
    cargados = {}
    for n in nombres:
        try:
            cargados[n] = cfg(n)
        except json.JSONDecodeError as e:
            check(f"{n} es JSON válido", False, str(e))
    check("los JSON de config/ cargan", len(cargados) == len(nombres) >= 8, f"({len(nombres)} archivos)")

    texto = "".join((CONFIG / n).read_text(encoding="utf-8") for n in nombres)
    sospechosos = re.findall(r"\d{8,10}:[A-Za-z0-9_-]{30,}|[A-Z0-9]{20}(?![A-Za-z0-9_])|sk-[A-Za-z0-9]{20,}", texto)
    check("config/ no trae tokens ni claves", not sospechosos, str(sospechosos[:2]))

    from serial_bridge import FORWARDED_TYPES
    from nicecatch.history import RECORDED_TYPES
    msgs = cfg("iotda_mensajes.json")
    sube = set(msgs["mensajes_subida"])
    check("mensajes de subida = los que reenvía el puente", sube == FORWARDED_TYPES, str(sorted(sube)))
    check("lo que registra el historial está en el catálogo", RECORDED_TYPES <= sube)

    campos, eventos, estados, cmds_master, solo_usb = claves_master()
    check("campos de cada mensaje = printf del Master",
          all(msgs["mensajes_subida"][t]["campos"] == campos.get(t) for t in sube),
          "; ".join(f"{t}: {campos.get(t)}" for t in sube if msgs["mensajes_subida"][t]["campos"] != campos.get(t)))
    ev = msgs["mensajes_subida"]["event"]
    check("eventos = event_name() del Master", ev["event"] == eventos, str(eventos))
    check("estados = fall_state_name() del Master", ev["state"] == estados, str(estados))
    index_src = (NUBE / "functiongraph/index.py").read_text(encoding="utf-8")
    alertan = set()
    for grupo in re.findall(r'content\.get\("event"\) (?:==|in) (\("[^)]*\)|"\w+")', index_src):
        alertan |= set(re.findall(r'"(\w+)"', grupo))
    check("eventos que alertan o cierran = los que atiende index.py",
          set(ev["eventos_que_alertan"]) | set(ev.get("eventos_que_cierran", [])) == alertan,
          str(sorted(alertan)))
    check("'sample' no se sube (no está en el puente)", "sample" in msgs["no_se_suben"]
          and "sample" not in FORWARDED_TYPES)

    comandos = msgs["comandos_bajada"]
    check("comandos de bajada = los que entiende el Master", sorted(comandos) == sorted(cmds_master),
          str(cmds_master))
    check("los comandos de solo USB no se declaran para la nube",
          solo_usb == set(msgs.get("solo_usb", {})) and not solo_usb & set(comandos), str(sorted(solo_usb)))
    usados = set(re.findall(r'"cmd": "(\w+)"', (NUBE / "nicecatch/tools.py").read_text(encoding="utf-8")
                            + (NUBE / "puente/serial_bridge.py").read_text(encoding="utf-8")))
    check("comandos que manda el código están declarados", usados and usados <= set(comandos), str(sorted(usados)))

    prod = cfg("iotda_producto.json")
    svc = prod["service_capabilities"][0]
    tipos = {"int", "long", "decimal", "string", "DateTime", "jsonObject", "enum", "boolean", "string list"}
    check("producto: MQTT + JSON", prod["protocol_type"] == "MQTT" and prod["data_format"] == "json")
    check("producto: comandos = comandos de bajada", [c["command_name"] for c in svc["commands"]] == list(comandos))
    params = {c["command_name"]: [(p["para_name"], p["data_type"]) for p in c["paras"]] for c in svc["commands"]}
    esperado = {k: [(n, t) for n, t in v.get("parametros", {}).items()] for k, v in comandos.items()}
    check("producto: parámetros de cada comando", params == esperado, str(params))
    proto = RAIZ / "master/main/iotda_proto.c"
    if proto.exists():  # el Master con WiFi responde {"result_code":..,"response_name":<comando>,"paras":{"result":..}}
        resp_ok = '\\"paras\\":{\\"result\\"' in proto.read_text(encoding="utf-8")
        check("producto: respuestas de comandos = las que manda el Master", resp_ok and all(
            c["responses"][0]["response_name"] == c["command_name"]
            and [p["para_name"] for p in c["responses"][0]["paras"]] == ["result"] for c in svc["commands"]))
    props = {p["property_name"]: p for p in svc["properties"]}
    check("producto: tipos de datos válidos de IoTDA",
          all(p["data_type"] in tipos for p in svc["properties"])
          and all(p["data_type"] in tipos for c in svc["commands"] for p in c["paras"]))
    check("producto: last_event y fall_state con los valores del Master",
          props["last_event"]["enum_list"] == eventos and props["fall_state"]["enum_list"] == estados)

    disp = cfg("iotda_dispositivo.json")
    check("dispositivo: autenticación por secreto, secreto por variable de entorno",
          disp["auth_info"]["auth_type"] == "SECRET" and disp["auth_info"]["secret"] == "${IOTDA_DEVICE_SECRET}"
          and disp["product_id"] == "${PRODUCT_ID}")

    reglas, fg, gen = cfg("iotda_reglas.json"), cfg("functiongraph.json"), cfg("despliegue.json")
    fn = fg["funcion"]["func_name"]
    acc = {a["clave"]: a for a in reglas["acciones"]}
    check("regla: mensajes de dispositivo (device.message / report)",
          reglas["regla"]["subject"] == {"resource": "device.message", "event": "report"})
    check("regla: reenvía a la función (no opcional)", acc["functiongraph"]["channel"] == "FUNCTIONGRAPH_FORWARDING"
          and not acc["functiongraph"]["opcional"]
          and acc["functiongraph"]["channel_detail"]["functiongraph_forwarding"]["func_name"] == fn
          and gen["nombres"]["funcion"] == fn and gen["nombres"]["regla_iotda"] == reglas["regla"]["rule_name"])

    # FunctionGraph
    f = fg["funcion"]
    mod, func = f["handler"].split(".")
    check("handler index.handler existe en index.py",
          mod == "index" and re.search(rf"^def {func}\(event, context\):", index_src, re.M) is not None)
    version = tuple(int(x) for x in f["runtime"].replace("Python", "").split("."))
    check("runtime Python ≥ 3.9 (zoneinfo) y soportado por FunctionGraph",
          f["runtime"] in ("Python3.9", "Python3.10", "Python3.12") and version >= (3, 9), f["runtime"])
    agent_src = (NUBE / "nicecatch/agent.py").read_text(encoding="utf-8")
    llm_timeout = float(re.search(r"timeout: float = ([\d.]+)", agent_src).group(1))
    check("timeout de la función > espera del LLM", f["timeout"] > llm_timeout, f"({f['timeout']} s > {llm_timeout} s)")
    check("máx. 1 instancia (estado en OBS sin bloqueo)", f["max_instancias"] == 1)

    codigo = index_src + "".join(p.read_text(encoding="utf-8") for p in (NUBE / "nicecatch").glob("*.py"))
    leidas = set(re.findall(r'_env\(context, "([A-Z_]+)"', codigo)) | set(re.findall(r'environ\.get\("([A-Z_]+)"', codigo))
    declaradas = {v["nombre"] for v in fg["variables"]}
    todas = declaradas | set(fg["no_configurar"])
    check("variables: todas las que lee el código están documentadas", leidas <= todas,
          "faltan " + str(sorted(leidas - todas)) if leidas - todas else f"({len(leidas)})")
    check("variables: ninguna documentada que el código no lea", todas <= leidas, str(sorted(todas - leidas)))
    defaults = dict(re.findall(r'_env\(context, "([A-Z_]+)", "([^"]+)"\)', codigo))
    defaults.update(re.findall(r'environ\.get\("([A-Z_]+)", "([^"]+)"\)', codigo))
    for const, var in (("DEFAULT_BASE_URL", "MAAS_BASE_URL"), ("DEFAULT_MODEL", "MAAS_MODEL")):
        defaults[var] = re.search(rf'^{const} = "([^"]+)"', agent_src, re.M).group(1)
    defaults["NICECATCH_MODEL"] = re.search(r'DEFAULT_MODEL_KIND = "(\w+)"',
                                            (NUBE / "nicecatch/__init__.py").read_text(encoding="utf-8")).group(1)
    mal = {v["nombre"]: (v["defecto"], defaults.get(v["nombre"])) for v in fg["variables"]
           if "defecto" in v and defaults.get(v["nombre"]) != v["defecto"]}
    check("variables: valores por defecto = los del código", not mal, str(mal))
    secretas = {v["nombre"] for v in fg["variables"] if v["secreto"]}
    check("variables secretas: token, webhook, API key", {"TELEGRAM_BOT_TOKEN", "TELEGRAM_WEBHOOK_SECRET",
                                                          "MAAS_API_KEY"} <= secretas)
    check("variables: ningún valor secreto escrito", all("valor" not in v for v in fg["variables"] if v["secreto"]))

    trig = {t["clave"]: t for t in fg["disparadores"]}
    timer_ev = json.loads((DESP / "eventos_prueba/timer.json").read_text(encoding="utf-8"))
    check("disparador temporizador cada 1 min", trig["temporizador"]["trigger_type_code"] == "TIMER"
          and trig["temporizador"]["event_data"]["schedule"] == "1m" and timer_ev["trigger_type"] == "TIMER"
          and '"TIMER"' in index_src)
    ap = trig["apig"]["event_data"]
    check("disparador APIG: POST, sin auth de APIG, timeout ≥ el de la función",
          ap["req_method"] == "POST" and ap["auth"] == "NONE" and ap["func_info"]["timeout"] >= f["timeout"] * 1000
          and trig["apig"]["opcional"] and '"httpMethod"' in index_src)

    # ModelArts
    tr = cfg("modelarts_entrenamiento.json")["cuerpo"]["algorithm"]
    train_src = (NUBE / "entrenamiento/train_cnn_mindspore.py").read_text(encoding="utf-8")
    opciones = set(re.findall(r'add_argument\("--([\w-]+)"', train_src))
    check("entrenamiento: entrada data_url y salida train_url del script",
          [i["name"] for i in tr["inputs"]] == ["data_url"] and [o["name"] for o in tr["outputs"]] == ["train_url"]
          and {"data_url", "train_url"} <= opciones and "parse_known_args" in train_src)
    check("entrenamiento: hiperparámetros que el script acepta (sin store_true)",
          all(p["name"] in opciones for p in tr["parameters"]) and "no-loso" not in {p["name"] for p in tr["parameters"]})
    check("entrenamiento: archivo de arranque dentro del directorio de código",
          tr["boot_file"].startswith(tr["code_dir"]) and tr["boot_file"].endswith("entrenamiento/train_cnn_mindspore.py")
          and tr["engine"]["engine_name"] == "MindSpore")
    serv = cfg("modelarts_servicio.json")
    apis = json.loads((NUBE / "modelarts/config.json").read_text(encoding="utf-8"))["apis"][0]
    check("servicio ModelArts: pedido y respuesta = config.json",
          list(apis["request"]["data"]["properties"]) == ["window"]
          and serv["respuesta_esperada"] == list(apis["response"]["data"]["properties"])
          and serv["servicio"]["schedule"][0]["type"] == "stop")
    rt = json.loads((NUBE / "modelarts/config.json").read_text(encoding="utf-8"))["runtime"]
    if rt == "python3.6":
        print("[AVISO] nube/modelarts/config.json pide runtime python3.6; nicecatch necesita 3.7+ "
              "(from __future__ import annotations, dataclasses). Ver GUIA_DESPLIEGUE.md.")


# --- 2. Campos del SDK -------------------------------------------------------------------

def test_sdk_campos():
    if not hay_sdk():
        print("[--] sin SDK de Huawei Cloud (pip install -r nube/despliegue/requirements.txt): se saltean los campos")
        return
    from huaweicloudsdkfunctiongraph.v2 import model as fgm
    from huaweicloudsdkiotda.v5 import model as iom

    def claves_ok(obj, cls):
        """Cada clave del dict existe en el modelo del SDK (recorre los submodelos)."""
        malas = []
        for k, v in obj.items():
            if k.startswith("_"):
                continue
            if k not in cls.openapi_types:
                malas.append(f"{cls.__name__}.{k}")
                continue
            t = cls.openapi_types[k]
            sub = t[5:-1] if t.startswith("list[") else t
            if hasattr(iom, sub) or hasattr(fgm, sub):
                subcls = getattr(iom, sub, None) or getattr(fgm, sub)
                for item in (v if isinstance(v, list) else [v]):
                    if isinstance(item, dict):
                        malas += claves_ok(item, subcls)
        return malas

    prod = cfg("iotda_producto.json")
    m = claves_ok(prod, iom.AddProduct)
    check("SDK: producto usa campos de AddProduct", not m, str(m))
    m = claves_ok(cfg("iotda_dispositivo.json"), iom.AddDevice)
    check("SDK: dispositivo usa campos de AddDevice", not m, str(m))
    reglas = cfg("iotda_reglas.json")
    m = claves_ok(reglas["regla"], iom.AddRuleReq)
    for a in reglas["acciones"]:
        m += claves_ok({k: a[k] for k in ("channel", "channel_detail")}, iom.AddActionReq)
    check("SDK: regla y acciones usan campos de AddRuleReq / AddActionReq", not m, str(m))
    fg = cfg("functiongraph.json")
    propias = {k for k in fg["funcion"] if k.startswith("_") or k == "max_instancias"}
    extra = set(fg["funcion"]) - propias - set(fgm.CreateFunctionRequestBody.openapi_types)
    check("SDK: función usa campos de CreateFunctionRequestBody", not extra, str(extra))
    m = []
    for t in fg["disparadores"]:
        if "event_data" in t:
            m += claves_ok(t["event_data"], fgm.TriggerEventDataRequestBody)
    check("SDK: disparadores usan campos de TriggerEventDataRequestBody", not m, str(m))
    from huaweicloudsdkmodelarts.v1 import model as mam
    alg = cfg("modelarts_entrenamiento.json")["cuerpo"]["algorithm"]
    m = [k for k in alg if k not in mam.JobAlgorithm.openapi_types]
    check("SDK: trabajo de entrenamiento usa campos de JobAlgorithm", not m, str(m))


# --- 3. Eventos de prueba y prueba de humo -------------------------------------------------

HANDLER_SCRIPT = r"""
import json, os, sys
sys.path.insert(0, os.getcwd())
import index
salida = {}
for nombre in sys.argv[1:]:
    ev = json.load(open(nombre, encoding="utf-8"))
    r = index.handler(ev, None)
    salida[os.path.basename(nombre)] = {"status": r["statusCode"], "body": json.loads(r["body"])}
sos = json.load(open([n for n in sys.argv[1:] if n.endswith("iotda_sos.json")][0], encoding="utf-8"))
salida["sos_repetido"] = json.loads(index.handler(sos, None)["body"])
print("@@" + json.dumps(salida))
"""


def armar_paquetes(tmp: Path) -> Path:
    import make_packages
    make_packages.DIST = tmp / "dist"
    make_packages.main()
    return make_packages.DIST


def test_eventos():
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        import contextlib
        import io
        with contextlib.redirect_stdout(io.StringIO()):
            dist = armar_paquetes(tmp)
        check("make_packages arma los tres paquetes", (dist / "functiongraph.zip").exists()
              and (dist / "modelarts/model/customize_service.py").exists()
              and (dist / "modelarts_entrenamiento/entrenamiento/train_cnn_mindspore.py").exists())
        tr = cfg("modelarts_entrenamiento.json")["cuerpo"]["algorithm"]
        rel = tr["boot_file"][len(tr["code_dir"]):]
        check("el archivo de arranque está en el código que se sube", (dist / "modelarts_entrenamiento" / rel).exists(),
              rel)
        fg_dir = tmp / "fg"
        with zipfile.ZipFile(dist / "functiongraph.zip") as z:
            z.extractall(fg_dir)
        eventos = sorted(str(p) for p in (DESP / "eventos_prueba").glob("iotda_*.json")) + \
            [str(DESP / "eventos_prueba/timer.json"), str(DESP / "eventos_prueba/apig_telegram_callback.json")]
        env = {k: v for k, v in os.environ.items() if not k.startswith(("NICECATCH_", "TELEGRAM_", "OBS_", "MAAS_",
                                                                         "MODELARTS_"))}
        env.update(NICECATCH_STATE_FILE=str(tmp / "inc.json"), NICECATCH_HISTORY_FILE=str(tmp / "hist.jsonl"),
                   TELEGRAM_WEBHOOK_SECRET="otro-secreto")
        p = subprocess.run([sys.executable, "-B", "-c", HANDLER_SCRIPT, *eventos], cwd=fg_dir, env=env,
                           capture_output=True, text=True, timeout=120)
        out = json.loads(p.stdout.split("@@")[-1]) if "@@" in p.stdout else {}
        check("index.handler desde el zip procesa todos los eventos de prueba",
              p.returncode == 0 and len(out) == len(eventos) + 1,
              p.stderr[-300:] if p.returncode else "")
        if not out:
            return
        b = {k: v["body"] for k, v in out.items() if k != "sos_repetido"}
        check("IoTDA fall_confirmed -> alerta inmediata del collar",
              b["iotda_fall_confirmed.json"]["action"] == "alert_collar_live")
        w = b["iotda_window.json"]
        check("IoTDA ventana -> modelo y decisión", w.get("error") is None and w["decision"]["probability"] > 0.5
              and w["model_source"] == "modelo local", f"(p={w['decision']['probability']:.2f})")
        check("IoTDA ventana que el collar descartó -> alerta de la IA",
              b["iotda_window_solo_ia.json"]["decision"]["action"] == "alert_ai")
        check("IoTDA SOS -> alerta; repetido -> duplicado", b["iotda_sos.json"]["action"] == "alert"
              and out["sos_repetido"].get("duplicate") is True)
        check("IoTDA status -> se registra", b["iotda_status.json"]["stored"] is True)
        check("temporizador -> escalamiento", b["timer.json"]["trigger"] == "timer")
        check("APIG con secreto equivocado -> 403", out["apig_telegram_callback.json"]["status"] == 403)

    from nicecatch.window import decode_window
    from serial_bridge import FORWARDED_TYPES, iotda_payload
    ok, n, tam = True, 0, 0
    for f in sorted((DESP / "smoke").glob("*.jsonl")):
        for line in f.read_text(encoding="utf-8").splitlines():
            msg = json.loads(line)
            n += 1
            ok &= msg["type"] in FORWARDED_TYPES
            tam = max(tam, len(iotda_payload(msg)))
            if msg["type"] == "window":
                ok &= decode_window(msg)["signal"].shape == (400, 6)
    check("mensajes de la prueba de humo: tipos del puente y ventanas válidas", ok and n >= 10,
          f"({n} mensajes, el más grande {tam} bytes)")
    check("cada mensaje entra en el límite de IoTDA (1 MB por MQTT)", tam < 1024 * 1024)
    p = subprocess.run([sys.executable, "-B", str(DESP / "smoke/publicar_iotda.py"), str(DESP / "smoke/caida_simulada.jsonl"),
                        "--dry-run"], capture_output=True, text=True, timeout=60)
    check("publicar_iotda.py --dry-run lista los mensajes", p.returncode == 0 and p.stdout.count("[plan] PUBLISH") == 6
          and "sys/messages/up" in p.stdout, p.stderr[-200:])


# --- 4. --dry-run ----------------------------------------------------------------------------

SECRETOS_FALSOS = {"TELEGRAM_BOT_TOKEN": "123456789:SECRETO-FALSO-DE-PRUEBA",
                   "MAAS_API_KEY": "maas-clave-falsa-de-prueba",
                   "TELEGRAM_WEBHOOK_SECRET": "webhook-falso-de-prueba",
                   "IOTDA_DEVICE_SECRET": "dispositivo-falso-de-prueba"}


def correr_plan(*flags, extra_env=None):
    env = {k: v for k, v in os.environ.items() if not k.startswith(("HUAWEICLOUD_", "IOTDA_", "NICECATCH_", "APIG_"))}
    env.update(SECRETOS_FALSOS, NICECATCH_CONTACTS='[{"name":"Hija","chat_id":"111"}]', **(extra_env or {}))
    p = subprocess.run([sys.executable, "-B", str(DESP / "desplegar.py"), "--dry-run", "--formato", "json", *flags],
                       capture_output=True, text=True, env=env, timeout=60)
    return p, (json.loads(p.stdout) if p.returncode == 0 else None)


ESPERADO_TODO = [
    ("OBS", "crear bucket"), ("OBS", "subir paquete functiongraph"), ("OBS", "subir dependencia obs"),
    ("OBS", "subir modelo modelarts"), ("OBS", "subir codigo entrenamiento"), ("OBS", "subir datos entrenamiento"),
    ("LTS", "crear grupo de logs"), ("LTS", "crear flujo de logs"),
    ("FunctionGraph", "crear versión de dependencia"), ("FunctionGraph", "crear o actualizar la función"),
    ("FunctionGraph", "limitar instancias"), ("FunctionGraph", "crear disparador temporizador"),
    ("FunctionGraph", "crear disparador apig"),
    ("IoTDA", "crear producto"), ("IoTDA", "registrar dispositivo"), ("IoTDA", "crear regla de reenvío"),
    ("IoTDA", "reenviar a functiongraph"), ("IoTDA", "reenviar a obs"), ("IoTDA", "activar regla"),
    ("ModelArts", "elegir imagen predefinida"), ("ModelArts", "elegir flavor"),
    ("ModelArts", "crear trabajo de entrenamiento"), ("ModelArts", "importar modelo"),
    ("ModelArts", "desplegar servicio en tiempo real"), ("Telegram", "apuntar el bot a APIG"),
]


def test_dry_run():
    p, plan = correr_plan("--todo", "-v")
    check("--dry-run --todo corre sin credenciales", p.returncode == 0 and plan is not None, p.stderr[-300:])
    if not plan:
        return
    pasos = [(x["servicio"], x["accion"]) for x in plan["plan"]]
    faltan = [e for e in ESPERADO_TODO if not any(s == e[0] and a.startswith(e[1]) for s, a in pasos)]
    check("el plan lista cada recurso", not faltan and len(pasos) == len(ESPERADO_TODO),
          f"({len(pasos)} llamadas)" + (f" faltan {faltan}" if faltan else ""))
    orden = [s for s, _ in pasos]
    check("orden: OBS, LTS, FunctionGraph, IoTDA, ModelArts",
          orden.index("OBS") < orden.index("LTS") < orden.index("FunctionGraph") < orden.index("IoTDA")
          < orden.index("ModelArts"))
    check("el plan no muestra secretos", not any(s in p.stdout for s in SECRETOS_FALSOS.values()))
    fn = next(x for x in plan["plan"] if x["accion"].startswith("crear o actualizar la función"))["cuerpo"]
    check("la función lleva los secretos cifrados (encrypted_user_data) y el resto en user_data",
          fn["encrypted_user_data"] == "***" and "TELEGRAM_BOT_TOKEN" not in fn["user_data"]
          and "NICECATCH_CONTACTS" in fn["user_data"] and "OBS_BUCKET" in fn["user_data"])
    act = next(x for x in plan["plan"] if x["accion"] == "reenviar a functiongraph")["cuerpo"]
    check("la regla apunta al URN de la función",
          act["channel_detail"]["functiongraph_forwarding"]["func_urn"].endswith(":function:default:nicecatch:latest"))
    check("región por defecto LA-Sao Paulo1 (sa-brazil-1)", plan["region"] == "sa-brazil-1")

    p2, base = correr_plan()
    servicios = {x["servicio"] for x in base["plan"]} if base else set()
    acciones = [x["accion"] for x in base["plan"]] if base else []
    check("sin flags: camino principal, sin ModelArts, APIG ni archivo en OBS",
          p2.returncode == 0 and "ModelArts" not in servicios and "crear disparador apig" not in acciones
          and "reenviar a obs" not in acciones and "crear disparador temporizador" in acciones)
    p3, otra = correr_plan("--solo", "functiongraph,iotda", extra_env={"NICECATCH_REGION": "ap-southeast-1",
                                                                      "NICECATCH_OBS_BUCKET": "nicecatch-prueba"})
    check("--solo y región/bucket por variables de entorno",
          p3.returncode == 0 and otra["region"] == "ap-southeast-1"
          and {x["servicio"] for x in otra["plan"]} == {"FunctionGraph", "IoTDA"}
          and "nicecatch-prueba.obs.ap-southeast-1" in json.dumps(otra["plan"]))

    code = ("import sys; sys.path.insert(0, sys.argv[1]); import desplegar, contextlib, io\n"
            "with contextlib.redirect_stdout(io.StringIO()): desplegar.main(['--dry-run', '--todo'])\n"
            "print(sorted(m for m in sys.modules if m.startswith('huaweicloudsdk') or m == 'obs'))")
    p4 = subprocess.run([sys.executable, "-B", "-c", code, str(DESP)], capture_output=True, text=True, timeout=60)
    check("--dry-run no importa el SDK", p4.returncode == 0 and p4.stdout.strip() == "[]", p4.stdout.strip()[:200])

    import desplegar
    vs = {"A": "x", "B": ""}
    check("resolver: ${VAR}, ${VAR:defecto} anidados y faltantes",
          desplegar.resolver({"a": "${A}/${B:${A}-d}/${C:z}", "b": ["${NADA}"], "_c": 1}, vs)
          == {"a": "x/x-d/z", "b": ["<NADA>"]})


# --- 5. Ejecución con clientes falsos ------------------------------------------------------

class Falso:
    def __init__(self, nombre, llamadas):
        self.nombre, self.llamadas = nombre, llamadas

    def __getattr__(self, metodo):
        def llamar(req=None, *a, **k):
            self.llamadas.append((self.nombre, metodo, req))
            return RESPUESTAS.get(metodo, lambda r: SimpleNamespace())(req)
        return llamar


def _404(req):
    from huaweicloudsdkcore.exceptions.exceptions import ClientRequestException, SdkError
    raise ClientRequestException(404, SdkError(error_msg="no existe"))


RESPUESTAS = {
    "list_log_groups": lambda r: SimpleNamespace(log_groups=[]),
    "create_log_group": lambda r: SimpleNamespace(log_group_id="g-1"),
    "list_log_stream": lambda r: SimpleNamespace(log_streams=[]),
    "create_log_stream": lambda r: SimpleNamespace(log_stream_id="s-1"),
    "create_dependency_version": lambda r: SimpleNamespace(id="dep-1", version=1),
    "list_functions": lambda r: SimpleNamespace(functions=[]),
    "create_function": lambda r: SimpleNamespace(func_urn="urn:fss:sa-brazil-1:p123:function:default:nicecatch"),
    "list_function_triggers": lambda r: SimpleNamespace(body=[]),
    "create_function_trigger": lambda r: SimpleNamespace(trigger_id="t-1"),
    "list_products": lambda r: SimpleNamespace(products=[]),
    "create_product": lambda r: SimpleNamespace(product_id="prod-1"),
    "show_device": _404,
    "add_device": lambda r: SimpleNamespace(device_id=r.body["device_id"]),
    "list_routing_rules": lambda r: SimpleNamespace(rules=[]),
    "create_routing_rule": lambda r: SimpleNamespace(rule_id="rule-1"),
    "list_rule_actions": lambda r: SimpleNamespace(actions=[]),
    "create_rule_action": lambda r: SimpleNamespace(action_id="act-1"),
    "show_training_job_engines": lambda r: SimpleNamespace(items=[
        SimpleNamespace(engine_name="MindSpore", engine_version="mindspore_2.2.0-cpu",
                        image_info=SimpleNamespace(cpu_image_url="x"))]),
    "show_training_job_flavors": lambda r: SimpleNamespace(flavors=[SimpleNamespace(
        flavor_id="modelarts.vm.cpu.8u", flavor_info=SimpleNamespace(cpu=SimpleNamespace(core_num=8)))]),
    "create_training_job": lambda r: SimpleNamespace(metadata=SimpleNamespace(id="job-1")),
}


def test_ejecucion_falsa():
    if not hay_sdk():
        print("[--] sin SDK de Huawei Cloud: se saltea la ejecución con clientes falsos")
        return
    import contextlib
    import io

    import desplegar
    env = {"HUAWEICLOUD_SDK_AK": "AK-FALSA", "HUAWEICLOUD_SDK_SK": "SK-FALSA", "HUAWEICLOUD_SDK_PROJECT_ID": "p123",
           "NICECATCH_OBS_BUCKET": "nicecatch-prueba", "IOTDA_INSTANCE_ID": "inst-1", **SECRETOS_FALSOS,
           "NICECATCH_CONTACTS": '[{"name":"Hija","chat_id":"111"}]'}
    viejo = {k: os.environ.get(k) for k in env}
    os.environ.update(env)
    llamadas = []
    try:
        args = desplegar.main.__globals__["argparse"].Namespace(
            dry_run=False, solo="lts,functiongraph,iotda,entrenamiento", entrenar=True, servicio_modelarts=False,
            con_apig=False, archivar_obs=False, formato="texto", verbose=False)
        d = desplegar.Despliegue(args)
        d.cliente = lambda nombre: Falso(nombre, llamadas)
        with contextlib.redirect_stdout(io.StringIO()):
            d.correr()
        error = ""
    except SystemExit as e:
        error = str(e)
    finally:
        for k, v in viejo.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
    metodos = [m for _, m, _ in llamadas]
    check("ejecución con clientes falsos termina", not error, error)
    esperados = ["create_log_group", "create_log_stream", "create_dependency_version", "create_function",
                 "update_function_max_instance_config", "create_function_trigger", "create_product", "add_device",
                 "create_routing_rule", "create_rule_action", "update_routing_rule", "create_training_job"]
    pos = [metodos.index(m) if m in metodos else -1 for m in esperados]
    check("llamadas al SDK en orden", -1 not in pos and pos == sorted(pos), str([m for m, p in zip(esperados, pos)
                                                                                 if p == -1]))
    req = {m: r for _, m, r in llamadas}
    if "create_function" in req and "create_rule_action" in req:
        fbody = req["create_function"].body
        cif = json.loads(fbody["encrypted_user_data"])
        check("función: secretos en encrypted_user_data, dependencia y logs enlazados",
              cif.get("TELEGRAM_BOT_TOKEN") == SECRETOS_FALSOS["TELEGRAM_BOT_TOKEN"]
              and "TELEGRAM_BOT_TOKEN" not in fbody["user_data"] and fbody["depend_version_list"] == ["dep-1"]
              and fbody["log_config"]["group_id"] == "g-1" and fbody["xrole"] == "nicecatch-functiongraph")
        urn = req["create_rule_action"].body["channel_detail"]["functiongraph_forwarding"]["func_urn"]
        check("IoTDA reenvía al URN que devolvió FunctionGraph",
              urn == "urn:fss:sa-brazil-1:p123:function:default:nicecatch:latest", urn)
        check("dispositivo registrado con el producto creado",
              req["add_device"].body["product_id"] == "prod-1"
              and req["add_device"].body["auth_info"]["secret"] == SECRETOS_FALSOS["IOTDA_DEVICE_SECRET"])
        tj = req["create_training_job"].body
        check("entrenamiento: imagen y flavor elegidos, rutas de OBS completas",
              tj["algorithm"]["engine"]["engine_version"] == "mindspore_2.2.0-cpu"
              and tj["spec"]["resource"]["flavor_id"] == "modelarts.vm.cpu.8u"
              and tj["algorithm"]["inputs"][0]["remote"]["obs"]["obs_url"] == "/nicecatch-prueba/entrenamiento/datos/")
        check("el disparador del temporizador va a la función creada",
              req["create_function_trigger"].function_urn.endswith(":nicecatch:latest"))
    test_servicio_rest(env)


def test_servicio_rest(env):
    """El servicio en tiempo real va por la API v1 (no está en el SDK): llamada firmada con el cliente del SDK."""
    import contextlib
    import io

    import requests
    from huaweicloudsdkcore.auth.credentials import BasicCredentials
    from huaweicloudsdkmodelarts.v1 import ModelArtsClient
    from huaweicloudsdkmodelarts.v1.region.modelarts_region import ModelArtsRegion

    import desplegar
    enviados = []

    def transporte(req):
        enviados.append(req)
        r = requests.models.Response()
        r.status_code, r._content = 200, b'{"model_id":"m-1","model_status":"published","service_id":"svc-1"}'
        return r

    cli = ModelArtsClient.new_builder().with_credentials(BasicCredentials("AK-FALSA", "SK-FALSA", "p123")) \
        .with_region(ModelArtsRegion.value_of("sa-brazil-1")).build()
    cli._do_http_request_sync = transporte
    viejo = {k: os.environ.get(k) for k in env}
    os.environ.update(env)
    try:
        args = desplegar.main.__globals__["argparse"].Namespace(
            dry_run=False, solo="servicio", entrenar=False, servicio_modelarts=True, con_apig=False,
            archivar_obs=False, formato="texto", verbose=False)
        d = desplegar.Despliegue(args)
        d._clientes["modelarts"] = cli
        with contextlib.redirect_stdout(io.StringIO()):
            d.correr()
    finally:
        for k, v in viejo.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
    rutas = [(r.method, r.resource_path) for r in enviados]
    firmado = all(r.header_params.get("Authorization", "").startswith("SDK-HMAC-SHA256 Access=AK-FALSA")
                  for r in enviados)
    cuerpo = json.loads(enviados[-1].body) if enviados else {}
    check("ModelArts v1: importar modelo y crear servicio con llamadas firmadas",
          rutas == [("POST", "/v1/p123/models"), ("GET", "/v1/p123/models/m-1"), ("POST", "/v1/p123/services")]
          and firmado and cuerpo.get("config", [{}])[0].get("model_id") == "m-1"
          and cuerpo.get("schedule", [{}])[0].get("duration") == 1, str(rutas))


def main():
    test_config()
    test_sdk_campos()
    test_eventos()
    test_dry_run()
    test_ejecucion_falsa()
    ok = all(results.values())
    print(f"\nRESULTADO: {'OK' if ok else 'HAY FALLAS'} ({sum(results.values())}/{len(results)})")
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
