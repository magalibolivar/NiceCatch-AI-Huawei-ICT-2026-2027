"""
Despliega NiceCatch en Huawei Cloud con el SDK oficial de Python, a partir de los
archivos de nube/despliegue/config/. Crea lo que falta y actualiza lo que ya existe.

  --dry-run   muestra cada llamada a la API que haría, sin credenciales y sin tocar nada.

Pasos (en orden; --solo elige algunos):
  obs            bucket y subida de paquetes (functiongraph.zip, dependencia, modelo, código, datos)
  lts            grupo y flujo de logs para las decisiones de la función
  functiongraph  dependencia esdk-obs, función, máx. 1 instancia, temporizador [y APIG]
  iotda          producto, dispositivo, regla de reenvío a FunctionGraph [y archivo en OBS]
  entrenamiento  trabajo de entrenamiento de ModelArts (MindSpore)          (--entrenar)
  servicio       modelo + servicio en tiempo real de ModelArts             (--servicio-modelarts)
  telegram       muestra cómo apuntar el webhook del bot (no llama a Telegram)

Credenciales y datos SOLO por variables de entorno (nada se escribe en archivos):
  HUAWEICLOUD_SDK_AK, HUAWEICLOUD_SDK_SK, HUAWEICLOUD_SDK_PROJECT_ID   (Mis credenciales > Claves de acceso)
  NICECATCH_REGION          región (por defecto sa-brazil-1, LA-Sao Paulo1)
  NICECATCH_OBS_BUCKET      nombre del bucket (único en todo OBS)
  IOTDA_INSTANCE_ID         id de la instancia de IoTDA
  IOTDA_ENDPOINT            acceso de aplicaciones HTTPS de la instancia (sin https://)
  IOTDA_DEVICE_ID           (opcional) id del dispositivo, por defecto nicecatch-master-001
  IOTDA_DEVICE_SECRET       secreto del dispositivo (mín. 8 caracteres)
  FG_AGENCY                 agencia de la función (por defecto nicecatch-functiongraph)
  APIG_INSTANCE_ID, APIG_GROUP_ID, APIG_ENV_ID   (solo con --con-apig)
  NICECATCH_MODELARTS_REGION, NICECATCH_MODELARTS_BUCKET   (si ModelArts va en otra región)
  y las variables de la función (config/functiongraph.json): TELEGRAM_BOT_TOKEN, NICECATCH_CONTACTS,
  MAAS_API_KEY, ... Se copian a la función las que estén definidas; las secretas, cifradas.

Uso:
  python nube/make_packages.py && python nube/despliegue/build_dependencias.py
  python nube/despliegue/desplegar.py --dry-run --todo
  python nube/despliegue/desplegar.py                      # camino principal
  python nube/despliegue/desplegar.py --solo functiongraph # solo actualizar la función
  python nube/despliegue/desplegar.py --entrenar --solo obs,entrenamiento
"""
from __future__ import annotations

import argparse
import copy
import json
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

AQUI = Path(__file__).resolve().parent
NUBE = AQUI.parent
CONFIG = AQUI / "config"

PASOS = ["obs", "lts", "functiongraph", "iotda", "entrenamiento", "servicio", "telegram"]

# Variables de entorno que el script puede leer para completar los ${...} de los archivos.
VARS_ENTORNO = [
    "NICECATCH_REGION", "NICECATCH_OBS_BUCKET", "NICECATCH_MODELARTS_REGION", "NICECATCH_MODELARTS_BUCKET",
    "HUAWEICLOUD_SDK_PROJECT_ID", "IOTDA_INSTANCE_ID", "IOTDA_ENDPOINT", "IOTDA_DEVICE_ID", "IOTDA_DEVICE_SECRET",
    "FG_AGENCY", "APIG_INSTANCE_ID", "APIG_GROUP_ID", "APIG_ENV_ID",
]
SECRETOS_DE_PLAN = {"secret", "encrypted_user_data", "IOTDA_DEVICE_SECRET"}


def cargar(nombre: str) -> dict:
    return json.loads((CONFIG / nombre).read_text(encoding="utf-8"))


# --- ${VAR} / ${VAR:defecto} ------------------------------------------------------------

def _sub(s: str, vs: dict) -> str:
    out, i = [], 0
    while i < len(s):
        j = s.find("${", i)
        if j < 0:
            out.append(s[i:])
            break
        out.append(s[i:j])
        depth, k = 0, j
        while k < len(s):
            if s.startswith("${", k):
                depth, k = depth + 1, k + 2
                continue
            if s[k] == "}":
                depth -= 1
                if depth == 0:
                    break
            k += 1
        name, sep, default = s[j + 2:k].partition(":")
        val = vs.get(name)
        if val in (None, ""):
            val = _sub(default, vs) if sep else f"<{name}>"
        out.append(str(val))
        i = k + 1
    return "".join(out)


def resolver(obj, vs: dict):
    """Reemplaza ${VAR} y ${VAR:defecto} en todo el objeto (strings dentro de dicts y listas)."""
    if isinstance(obj, str):
        return _sub(obj, vs)
    if isinstance(obj, list):
        return [resolver(x, vs) for x in obj]
    if isinstance(obj, dict):
        return {k: resolver(v, vs) for k, v in obj.items() if not k.startswith("_")}
    return obj


def ocultar(obj):
    """Para mostrar un cuerpo en el plan sin secretos."""
    if isinstance(obj, dict):
        return {k: ("***" if k in SECRETOS_DE_PLAN and v else ocultar(v)) for k, v in obj.items()}
    if isinstance(obj, list):
        return [ocultar(x) for x in obj]
    return obj


def faltantes(obj) -> list[str]:
    """Marcadores <VAR> que quedaron sin valor."""
    s = json.dumps(obj, ensure_ascii=False)
    out, i = [], 0
    while True:
        j = s.find("<", i)
        if j < 0:
            return sorted(set(out))
        k = s.find(">", j)
        name = s[j + 1:k]
        if name.isupper() and name.replace("_", "").isalnum():
            out.append(name)
        i = k + 1


# --- Despliegue ---------------------------------------------------------------------------

class Despliegue:
    def __init__(self, args):
        self.args = args
        self.dry = args.dry_run
        self.plan: list[dict] = []
        self.general = cargar("despliegue.json")
        self.fg_cfg = cargar("functiongraph.json")
        self.producto = cargar("iotda_producto.json")
        self.dispositivo = cargar("iotda_dispositivo.json")
        self.reglas = cargar("iotda_reglas.json")
        self.entrenamiento = cargar("modelarts_entrenamiento.json")
        self.servicio = cargar("modelarts_servicio.json")
        env = {k: os.environ[k] for k in VARS_ENTORNO if os.environ.get(k)}
        self.v = dict(env)
        self.v["REGION"] = resolver(self.general["region"], env)
        self.v["PROJECT_ID"] = env.get("HUAWEICLOUD_SDK_PROJECT_ID", "<HUAWEICLOUD_SDK_PROJECT_ID>")
        self.v["OBS_BUCKET"] = resolver(self.general["obs"]["bucket"], env)
        self.v["MODELARTS_REGION"] = resolver(self.general["region_modelarts"], env)
        self.v["MODELARTS_BUCKET"] = resolver(self.general["obs"]["bucket_modelarts"], env)
        self.v["TS"] = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
        self.v["MODEL_VERSION"] = datetime.now(timezone.utc).strftime("1.%m%d.%H%M")
        self.v.setdefault("FUNC_URN", f"urn:fss:{self.v['REGION']}:{self.v['PROJECT_ID']}:function:"
                                      f"{self.fg_cfg['funcion']['package']}:{self.fg_cfg['funcion']['func_name']}:latest")
        self._clientes: dict = {}

    # ---- plan / ejecución ----
    def paso(self, servicio: str, recurso: str, accion: str, metodo: str, ruta: str, cuerpo=None, hacer=None):
        n = len(self.plan) + 1
        item = {"n": n, "servicio": servicio, "recurso": recurso, "accion": accion, "metodo": metodo, "ruta": ruta}
        if cuerpo is not None:
            item["cuerpo"] = ocultar(cuerpo)
        self.plan.append(item)
        if self.args.formato == "texto":
            print(f"[{n:02d}] {servicio:<13} {accion:<34} {metodo:<6} {ruta}")
            if cuerpo is not None and self.args.verbose:
                print("     " + json.dumps(ocultar(cuerpo), ensure_ascii=False)[:600])
        if self.dry or hacer is None:
            return None
        res = hacer()
        if self.args.formato == "texto" and res is not None:
            print(f"     -> {res}")
        return res

    def aviso(self, texto: str):
        if self.args.formato == "texto":
            print(f"     ! {texto}")

    # ---- clientes del SDK (solo fuera de --dry-run) ----
    def cred(self, region_id: str | None = None):
        from huaweicloudsdkcore.auth.credentials import BasicCredentials

        ak, sk = os.environ.get("HUAWEICLOUD_SDK_AK"), os.environ.get("HUAWEICLOUD_SDK_SK")
        if not (ak and sk):
            sys.exit("Faltan HUAWEICLOUD_SDK_AK / HUAWEICLOUD_SDK_SK en el entorno (o usar --dry-run)")
        project = os.environ.get("HUAWEICLOUD_SDK_PROJECT_ID") if (region_id or self.v["REGION"]) == self.v["REGION"] \
            else os.environ.get("HUAWEICLOUD_SDK_MODELARTS_PROJECT_ID")
        return BasicCredentials(ak, sk, project)

    def cliente(self, nombre: str):
        if nombre in self._clientes:
            return self._clientes[nombre]
        region = self.v["REGION"]
        if nombre == "obs" or nombre == "obs_modelarts":
            from obs import ObsClient  # esdk-obs-python

            reg = region if nombre == "obs" else self.v["MODELARTS_REGION"]
            c = ObsClient(access_key_id=os.environ["HUAWEICLOUD_SDK_AK"],
                          secret_access_key=os.environ["HUAWEICLOUD_SDK_SK"],
                          server=f"https://obs.{reg}.myhuaweicloud.com")
        elif nombre == "functiongraph":
            from huaweicloudsdkfunctiongraph.v2 import FunctionGraphClient
            from huaweicloudsdkfunctiongraph.v2.region.functiongraph_region import FunctionGraphRegion

            c = FunctionGraphClient.new_builder().with_credentials(self.cred()) \
                .with_region(FunctionGraphRegion.value_of(region)).build()
        elif nombre == "lts":
            from huaweicloudsdklts.v2 import LtsClient
            from huaweicloudsdklts.v2.region.lts_region import LtsRegion

            c = LtsClient.new_builder().with_credentials(self.cred()).with_region(LtsRegion.value_of(region)).build()
        elif nombre == "iotda":
            from huaweicloudsdkcore.auth.credentials import BasicCredentials
            from huaweicloudsdkcore.region.region import Region
            from huaweicloudsdkiotda.v5 import IoTDAClient
            from huaweicloudsdkiotda.v5.region.iotda_region import IoTDARegion

            cred = self.cred().with_derived_predicate(BasicCredentials.get_default_derived_predicate())
            endpoint = os.environ.get("IOTDA_ENDPOINT")
            reg = Region(region, f"https://{endpoint}") if endpoint else IoTDARegion.value_of(region)
            c = IoTDAClient.new_builder().with_credentials(cred).with_region(reg).build()
        elif nombre == "modelarts":
            from huaweicloudsdkmodelarts.v1 import ModelArtsClient
            from huaweicloudsdkmodelarts.v1.region.modelarts_region import ModelArtsRegion

            reg = self.v["MODELARTS_REGION"]
            c = ModelArtsClient.new_builder().with_credentials(self.cred(reg)) \
                .with_region(ModelArtsRegion.value_of(reg)).build()
        else:
            raise ValueError(nombre)
        self._clientes[nombre] = c
        return c

    def exigir(self, cuerpo, que: str):
        falta = faltantes(cuerpo)
        if falta and not self.dry:
            sys.exit(f"{que}: faltan {', '.join(falta)} (definirlas como variables de entorno)")

    # ---- OBS ----
    def paso_obs(self):
        g = self.general
        k = g["obs"]["claves"]
        b = self.v["OBS_BUCKET"]
        self._bucket("obs", b, self.v["REGION"])
        subir = [("paquete_functiongraph", "functiongraph_zip", b, "obs"),
                 ("dependencia_obs", "dependencia_obs_zip", b, "obs")]
        if self.args.servicio_modelarts:
            subir.append(("modelo_modelarts", "modelo_modelarts", self.v["MODELARTS_BUCKET"], "obs_modelarts"))
        if self.args.entrenar:
            subir += [("codigo_entrenamiento", "codigo_entrenamiento", self.v["MODELARTS_BUCKET"], "obs_modelarts"),
                      ("datos_entrenamiento", "dataset", self.v["MODELARTS_BUCKET"], "obs_modelarts")]
        mb = self.v["MODELARTS_BUCKET"]
        if (self.args.servicio_modelarts or self.args.entrenar) and \
                (mb != b or self.v["MODELARTS_REGION"] != self.v["REGION"]):
            self._bucket("obs_modelarts", mb, self.v["MODELARTS_REGION"])
        for clave, local, bucket, cli in subir:
            path = (NUBE / g["paquetes_locales"][local]).resolve()
            es_archivo = path.suffix in (".zip", ".npz")
            destino = k[clave] + (path.name if k[clave].endswith("/") and es_archivo else "")
            if not path.exists():
                self.aviso(f"falta {path} (correr make_packages.py / build_dependencias.py)")
                if not self.dry:
                    sys.exit(f"No existe {path}")
            self.paso("OBS", f"obs://{bucket}/{destino}", "subir " + clave.replace("_", " "), "PUT",
                      f"https://{bucket}.obs.../{destino}", hacer=lambda p=path, bk=bucket, d=destino, c=cli:
                      self._subir(c, bk, p, d))

    def _bucket(self, cli: str, bucket: str, region: str):
        def hacer():
            c = self.cliente(cli)
            if c.headBucket(bucket).status < 300:
                return "ya existe"
            r = c.createBucket(bucket, location=region)
            if r.status >= 300:
                sys.exit(f"OBS createBucket {r.status}: {r.errorCode} {r.errorMessage}")
            return "creado"
        self.paso("OBS", f"bucket {bucket}", "crear bucket (si no existe)", "PUT", f"https://{bucket}.obs.{region}"
                  ".myhuaweicloud.com/", {"location": region, "acl": "private"}, hacer)

    def _subir(self, cli: str, bucket: str, path: Path, destino: str):
        c = self.cliente(cli)
        archivos = [path] if path.is_file() else sorted(p for p in path.rglob("*")
                                                        if p.is_file() and "__pycache__" not in p.parts)
        for p in archivos:
            key = destino if path.is_file() else destino.rstrip("/") + "/" + str(p.relative_to(path)).replace("\\", "/")
            r = c.putFile(bucket, key, str(p))
            if r.status >= 300:
                sys.exit(f"OBS putFile {key}: {r.status} {r.errorMessage}")
        return f"{len(archivos)} archivo(s)"

    # ---- LTS ----
    def paso_lts(self):
        cfg = self.general["lts"]

        def grupo():
            from huaweicloudsdklts.v2.model import CreateLogGroupRequest, ListLogGroupsRequest

            c = self.cliente("lts")
            for g in c.list_log_groups(ListLogGroupsRequest()).log_groups or []:
                if g.log_group_name == cfg["grupo"]:
                    self.v["LTS_GROUP_ID"] = g.log_group_id
                    return f"ya existe ({g.log_group_id})"
            r = c.create_log_group(CreateLogGroupRequest(body={"log_group_name": cfg["grupo"],
                                                               "ttl_in_days": cfg["dias_retencion"]}))
            self.v["LTS_GROUP_ID"] = r.log_group_id
            return f"creado ({r.log_group_id})"

        def flujo():
            from huaweicloudsdklts.v2.model import CreateLogStreamRequest, ListLogStreamRequest

            c = self.cliente("lts")
            gid = self.v["LTS_GROUP_ID"]
            for s in c.list_log_stream(ListLogStreamRequest(log_group_id=gid)).log_streams or []:
                if s.log_stream_name == cfg["flujo"]:
                    self.v["LTS_STREAM_ID"] = s.log_stream_id
                    return f"ya existe ({s.log_stream_id})"
            r = c.create_log_stream(CreateLogStreamRequest(log_group_id=gid, body={"log_stream_name": cfg["flujo"]}))
            self.v["LTS_STREAM_ID"] = r.log_stream_id
            return f"creado ({r.log_stream_id})"

        self.paso("LTS", f"grupo de logs {cfg['grupo']}", "crear grupo de logs", "POST",
                  "/v2/{project_id}/groups", {"log_group_name": cfg["grupo"], "ttl_in_days": cfg["dias_retencion"]},
                  grupo)
        self.paso("LTS", f"flujo de logs {cfg['flujo']}", "crear flujo de logs", "POST",
                  "/v2/{project_id}/groups/{log_group_id}/streams", {"log_stream_name": cfg["flujo"]}, flujo)

    # ---- FunctionGraph ----
    def variables_funcion(self) -> tuple[dict, dict]:
        """(user_data, encrypted_user_data) con las variables definidas en el entorno de quien despliega."""
        plano, cifrado = {}, {}
        for var in self.fg_cfg["variables"]:
            valor = resolver(var["valor"], self.v) if "valor" in var else os.environ.get(var["nombre"])
            if not valor:
                continue
            (cifrado if var["secreto"] else plano)[var["nombre"]] = valor
        return plano, cifrado

    def cuerpo_funcion(self) -> dict:
        f = resolver(self.fg_cfg["funcion"], self.v)
        plano, cifrado = self.variables_funcion()
        body = {k: f[k] for k in ("func_name", "package", "runtime", "handler", "memory_size", "timeout",
                                  "code_type", "code_url", "xrole", "description")}
        body["user_data"] = json.dumps(plano, ensure_ascii=False)
        if cifrado:
            body["encrypted_user_data"] = json.dumps(cifrado, ensure_ascii=False)
        body["depend_version_list"] = [self.v.get("DEPEND_VERSION_ID", "<DEPEND_VERSION_ID>")]
        if self.v.get("LTS_GROUP_ID") or self.dry:
            body["log_config"] = {"group_name": self.general["lts"]["grupo"],
                                  "group_id": self.v.get("LTS_GROUP_ID", "<LTS_GROUP_ID>"),
                                  "stream_name": self.general["lts"]["flujo"],
                                  "stream_id": self.v.get("LTS_STREAM_ID", "<LTS_STREAM_ID>")}
        return body

    def paso_functiongraph(self):
        cfg = self.fg_cfg
        f = cfg["funcion"]
        dep = cfg["dependencias"]["privadas"][0]
        k = self.general["obs"]["claves"]["dependencia_obs"]
        dep_body = {"depend_type": "obs", "runtime": f["runtime"], "name": dep["nombre"],
                    "description": dep["contenido"],
                    "depend_link": f"https://{self.v['OBS_BUCKET']}.obs.{self.v['REGION']}.myhuaweicloud.com/{k}"}

        def dependencia():
            from huaweicloudsdkfunctiongraph.v2.model import CreateDependencyVersionRequest

            r = self.cliente("functiongraph").create_dependency_version(CreateDependencyVersionRequest(body=dep_body))
            self.v["DEPEND_VERSION_ID"] = r.id
            return f"versión {r.version} ({r.id})"

        self.paso("FunctionGraph", f"dependencia {dep['nombre']}", "crear versión de dependencia", "POST",
                  "/v2/{project_id}/fgs/dependencies/version", dep_body, dependencia)

        def funcion():
            from huaweicloudsdkfunctiongraph.v2.model import (CreateFunctionRequest, ListFunctionsRequest,
                                                              UpdateFunctionCodeRequest, UpdateFunctionConfigRequest)

            c = self.cliente("functiongraph")
            body = self.cuerpo_funcion()
            self.exigir(body, "función")
            existentes = [x for x in (c.list_functions(ListFunctionsRequest(func_name=f["func_name"])).functions or [])
                          if x.func_name == f["func_name"]]
            if existentes:
                urn = existentes[0].func_urn
                c.update_function_code(UpdateFunctionCodeRequest(function_urn=urn, body={
                    "code_type": "obs", "code_url": body["code_url"],
                    "depend_version_list": body["depend_version_list"]}))
                conf = {k2: v for k2, v in body.items() if k2 not in ("package", "code_type", "code_url",
                                                                      "depend_version_list")}
                c.update_function_config(UpdateFunctionConfigRequest(function_urn=urn, body=conf))
                estado = "actualizada"
            else:
                urn = c.create_function(CreateFunctionRequest(body=body)).func_urn
                estado = "creada"
            self.v["FUNC_URN"] = urn if urn.count(":") >= 7 else urn + ":latest"
            return f"{estado} ({self.v['FUNC_URN']})"

        self.paso("FunctionGraph", f"función {f['func_name']}", "crear o actualizar la función", "POST",
                  "/v2/{project_id}/fgs/functions", self.cuerpo_funcion(), funcion)
        if self.dry:
            plano, cifrado = self.variables_funcion()
            faltan = [v["nombre"] for v in cfg["variables"] if v["obligatoria"] and v["nombre"] not in plano
                      and v["nombre"] not in cifrado]
            self.aviso("variables: " + ", ".join(sorted(plano)) + (" | cifradas: " + ", ".join(sorted(cifrado))
                                                                     if cifrado else ""))
            if faltan:
                self.aviso("faltan (obligatorias): " + ", ".join(faltan))

        def max_inst():
            from huaweicloudsdkfunctiongraph.v2.model import UpdateFunctionMaxInstanceConfigRequest

            self.cliente("functiongraph").update_function_max_instance_config(UpdateFunctionMaxInstanceConfigRequest(
                function_urn=self.v["FUNC_URN"], body={"max_instance_num": f["max_instancias"]}))
            return f"máx. {f['max_instancias']}"

        self.paso("FunctionGraph", "máx. instancias", "limitar instancias (serializa)", "PUT",
                  "/v2/{project_id}/fgs/functions/{function_urn}/config-max-instance",
                  {"max_instance_num": f["max_instancias"]}, max_inst)

        for trig in cfg["disparadores"]:
            if trig.get("lo_crea") == "iotda":
                continue
            if trig["clave"] == "apig" and not self.args.con_apig:
                continue
            body = resolver({k2: v for k2, v in trig.items() if k2 in ("trigger_type_code", "trigger_status",
                                                                        "event_type_code", "event_data")}, self.v)
            if trig["clave"] == "apig":
                body["event_data"]["func_info"]["function_urn"] = self.v["FUNC_URN"]
            self.paso("FunctionGraph", f"disparador {trig['trigger_type_code']}",
                      f"crear disparador {trig['clave']}", "POST", "/v2/{project_id}/fgs/triggers/{function_urn}",
                      body, lambda b=body: self._disparador(b))

    def _disparador(self, body: dict):
        from huaweicloudsdkfunctiongraph.v2.model import CreateFunctionTriggerRequest, ListFunctionTriggersRequest

        self.exigir(body, "disparador")
        c = self.cliente("functiongraph")
        urn = self.v["FUNC_URN"]
        for t in c.list_function_triggers(ListFunctionTriggersRequest(function_urn=urn)).body or []:
            if t.trigger_type_code == body["trigger_type_code"]:
                return f"ya existe ({t.trigger_id})"
        r = c.create_function_trigger(CreateFunctionTriggerRequest(function_urn=urn, body=body))
        return f"creado ({r.trigger_id})"

    # ---- IoTDA ----
    def paso_iotda(self):
        inst = self.v.get("IOTDA_INSTANCE_ID", "<IOTDA_INSTANCE_ID>")
        producto = resolver(self.producto, self.v)

        def crear_producto():
            from huaweicloudsdkiotda.v5.model import CreateProductRequest, ListProductsRequest

            c = self.cliente("iotda")
            for p in c.list_products(ListProductsRequest(instance_id=inst, limit=50)).products or []:
                if p.name == producto["name"]:
                    self.v["PRODUCT_ID"] = p.product_id
                    return f"ya existe ({p.product_id})"
            r = c.create_product(CreateProductRequest(instance_id=inst, body=producto))
            self.v["PRODUCT_ID"] = r.product_id
            return f"creado ({r.product_id})"

        self.paso("IoTDA", f"producto {producto['name']}", "crear producto (modelo)", "POST",
                  "/v5/iot/{project_id}/products", producto, crear_producto)

        def crear_dispositivo():
            from huaweicloudsdkcore.exceptions import exceptions
            from huaweicloudsdkiotda.v5.model import AddDeviceRequest, ShowDeviceRequest

            body = resolver(self.dispositivo, self.v)
            c = self.cliente("iotda")
            try:
                d = c.show_device(ShowDeviceRequest(instance_id=inst, device_id=body["device_id"]))
                return f"ya existe ({d.device_id}, {d.status})"
            except exceptions.ClientRequestException as e:
                if e.status_code != 404:
                    raise
            self.exigir(body, "dispositivo")
            if len(body["auth_info"]["secret"]) < 8:
                sys.exit("IOTDA_DEVICE_SECRET tiene que tener al menos 8 caracteres")
            r = c.add_device(AddDeviceRequest(instance_id=inst, body=body))
            return f"creado ({r.device_id})"

        self.paso("IoTDA", f"dispositivo {resolver(self.dispositivo['device_id'], self.v)}", "registrar dispositivo",
                  "POST", "/v5/iot/{project_id}/devices", resolver(self.dispositivo, self.v), crear_dispositivo)

        regla = resolver(self.reglas["regla"], self.v)

        def crear_regla():
            from huaweicloudsdkiotda.v5.model import CreateRoutingRuleRequest, ListRoutingRulesRequest

            c = self.cliente("iotda")
            for r in c.list_routing_rules(ListRoutingRulesRequest(instance_id=inst, rule_name=regla["rule_name"])
                                          ).rules or []:
                if r.rule_name == regla["rule_name"]:
                    self.v["RULE_ID"] = r.rule_id
                    return f"ya existe ({r.rule_id})"
            r = c.create_routing_rule(CreateRoutingRuleRequest(
                instance_id=inst, body={k: v for k, v in regla.items() if v is not None}))
            self.v["RULE_ID"] = r.rule_id
            return f"creada ({r.rule_id})"

        self.paso("IoTDA", f"regla {regla['rule_name']}", "crear regla de reenvío", "POST",
                  "/v5/iot/{project_id}/routing-rule/rules", regla, crear_regla)

        for acc in self.reglas["acciones"]:
            if acc["opcional"] and not (acc["clave"] == "obs" and self.args.archivar_obs):
                continue

            def crear_accion(a=acc):
                from huaweicloudsdkiotda.v5.model import CreateRuleActionRequest, ListRuleActionsRequest

                c = self.cliente("iotda")
                body = resolver({"rule_id": self.v["RULE_ID"], "channel": a["channel"],
                                 "channel_detail": a["channel_detail"]}, self.v)
                self.exigir(body, "acción de la regla")
                for x in c.list_rule_actions(ListRuleActionsRequest(instance_id=inst, rule_id=self.v["RULE_ID"])
                                             ).actions or []:
                    if x.channel == a["channel"]:
                        return f"ya existe ({x.action_id})"
                return f"creada ({c.create_rule_action(CreateRuleActionRequest(instance_id=inst, body=body)).action_id})"

            self.paso("IoTDA", f"acción {acc['channel']}", f"reenviar a {acc['clave']}", "POST",
                      "/v5/iot/{project_id}/routing-rule/actions",
                      resolver({"rule_id": "${RULE_ID}", "channel": acc["channel"],
                                "channel_detail": acc["channel_detail"]}, self.v), crear_accion)

        def activar():
            from huaweicloudsdkiotda.v5.model import UpdateRoutingRuleRequest

            self.cliente("iotda").update_routing_rule(UpdateRoutingRuleRequest(
                instance_id=inst, rule_id=self.v["RULE_ID"], body={"active": True}))
            return "activa"

        self.paso("IoTDA", f"regla {regla['rule_name']}", "activar regla", "PUT",
                  "/v5/iot/{project_id}/routing-rule/rules/{rule_id}", {"active": True}, activar)

    # ---- ModelArts: entrenamiento ----
    def paso_entrenamiento(self):
        body = resolver(self.entrenamiento["cuerpo"], self.v)

        def motor():
            from huaweicloudsdkmodelarts.v1.model import ShowTrainingJobEnginesRequest

            items = self.cliente("modelarts").show_training_job_engines(ShowTrainingJobEnginesRequest()).items or []
            cands = [e for e in items if "mindspore" in (e.engine_name or "").lower()
                     and getattr(e.image_info, "cpu_image_url", None)]
            if not cands:
                sys.exit("La región no ofrece imágenes MindSpore de CPU: usar NICECATCH_MODELARTS_REGION=ap-southeast-1")
            e = sorted(cands, key=lambda e: e.engine_version)[-1]
            body["algorithm"]["engine"] = {"engine_name": e.engine_name, "engine_version": e.engine_version}
            return f"{e.engine_name} {e.engine_version}"

        def flavor():
            from huaweicloudsdkmodelarts.v1.model import ShowTrainingJobFlavorsRequest

            fl = self.cliente("modelarts").show_training_job_flavors(
                ShowTrainingJobFlavorsRequest(flavor_type="CPU")).flavors or []
            if not fl:
                sys.exit("No hay flavors de CPU en el pool público de esta región")
            cpu = lambda x: getattr(getattr(x, "flavor_info", None), "cpu", None)  # noqa: E731
            fsel = sorted(fl, key=lambda x: (getattr(cpu(x), "core_num", 99) or 99))[0]
            body["spec"]["resource"]["flavor_id"] = fsel.flavor_id
            return fsel.flavor_id

        if body["algorithm"]["engine"].get("engine_version") == "auto":
            self.paso("ModelArts", "imagen MindSpore (CPU)", "elegir imagen predefinida", "GET",
                      "/v2/{project_id}/training-job-engines", hacer=motor)
        if body["spec"]["resource"].get("flavor_id") == "auto":
            self.paso("ModelArts", "flavor de CPU", "elegir flavor del pool público", "GET",
                      "/v2/{project_id}/training-job-flavors?flavor_type=CPU", hacer=flavor)

        def crear():
            from huaweicloudsdkmodelarts.v1.model import CreateTrainingJobRequest

            self.exigir(body, "trabajo de entrenamiento")
            r = self.cliente("modelarts").create_training_job(CreateTrainingJobRequest(body=body))
            return f"creado ({r.metadata.id}); seguirlo en la consola de ModelArts > Entrenamiento"

        self.paso("ModelArts", f"trabajo {body['metadata']['name']}", "crear trabajo de entrenamiento", "POST",
                  "/v2/{project_id}/training-jobs", body, crear)

    # ---- ModelArts: servicio en tiempo real (API v1, no está en el SDK: llamada firmada genérica) ----
    def _rest(self, metodo: str, ruta: str, body=None) -> dict:
        """Llamada firmada (AK/SK) con el cliente del SDK, sin modelo de respuesta: devuelve el JSON."""
        c = self.cliente("modelarts")
        req = c.build_future_request(metodo, ruta, None, None, {"Content-Type": "application/json"}, body,
                                     None, None, None, None, None).result()
        resp = c._do_http_request_sync(req)  # los 4xx/5xx los levanta el SDK como excepción
        return json.loads(resp.text or "{}")

    def paso_servicio(self):
        cfg_modelo = json.loads((NUBE / "modelarts" / "config.json").read_text(encoding="utf-8"))
        if cfg_modelo.get("runtime") == "python3.6":
            self.aviso("nube/modelarts/config.json usa runtime python3.6: nicecatch necesita Python 3.7+ "
                       "(ver GUIA, ModelArts). El servicio puede fallar al arrancar.")
        modelo = resolver(self.servicio["modelo"], self.v)
        modelo["model_type"], modelo["runtime"] = cfg_modelo.get("model_type"), cfg_modelo.get("runtime")

        def importar():
            self.exigir(modelo, "modelo")
            r = self._rest("POST", "/v1/{project_id}/models", modelo)
            self.v["MODEL_ID"] = r.get("model_id")
            for _ in range(60):
                est = self._rest("GET", f"/v1/{{project_id}}/models/{self.v['MODEL_ID']}").get("model_status")
                if est in ("published", "failed"):
                    break
                time.sleep(10)
            if est != "published":
                sys.exit(f"El modelo quedó en estado {est}: ver la consola de ModelArts > Modelos")
            return f"publicado ({self.v['MODEL_ID']})"

        self.paso("ModelArts", f"modelo {modelo['model_name']}", "importar modelo desde OBS", "POST",
                  "/v1/{project_id}/models", modelo, importar)

        def desplegar():
            body = resolver(self.servicio["servicio"], self.v)
            r = self._rest("POST", "/v1/{project_id}/services", body)
            sid = r.get("service_id")
            return f"creado ({sid}); copiar la URL de la API en la consola y ponerla en MODELARTS_URL"

        self.paso("ModelArts", f"servicio {self.servicio['servicio']['service_name']}",
                  "desplegar servicio en tiempo real", "POST", "/v1/{project_id}/services",
                  resolver(self.servicio["servicio"], self.v), desplegar)

    # ---- Telegram ----
    def paso_telegram(self):
        if self.args.con_apig:
            ruta = "https://api.telegram.org/bot<TOKEN>/setWebhook?url=<URL del API de APIG>&secret_token=<TELEGRAM_WEBHOOK_SECRET>"
            self.paso("Telegram", "webhook del bot", "apuntar el bot a APIG (a mano)", "GET", ruta)
        else:
            self.paso("Telegram", "webhook del bot", "sin APIG: botones solo con el puente --local", "-",
                      "ver GUIA_DESPLIEGUE.md, 'Telegram sin APIG'")

    # ---- todo ----
    def correr(self):
        pasos = self.args.solo.split(",") if self.args.solo else [p for p in PASOS if self._por_defecto(p)]
        desconocidos = set(pasos) - set(PASOS)
        if desconocidos:
            sys.exit(f"Pasos desconocidos: {', '.join(sorted(desconocidos))} (válidos: {', '.join(PASOS)})")
        if self.args.formato == "texto":
            modo = "PLAN (--dry-run: no se llama a ninguna API)" if self.dry else "DESPLIEGUE"
            print(f"NiceCatch - {modo}\nRegión: {self.v['REGION']}  ModelArts: {self.v['MODELARTS_REGION']}  "
                  f"Bucket: {self.v['OBS_BUCKET']}\n")
        for p in PASOS:
            if p in pasos:
                getattr(self, f"paso_{p}")()
        if self.args.formato == "json":
            print(json.dumps({"region": self.v["REGION"], "modelarts_region": self.v["MODELARTS_REGION"],
                              "dry_run": self.dry, "pasos": pasos, "plan": self.plan}, ensure_ascii=False, indent=1))
        elif self.dry:
            print(f"\n{len(self.plan)} llamadas planificadas. Para ejecutarlas, sacar --dry-run.")
        return self.plan

    def _por_defecto(self, paso: str) -> bool:
        if paso == "entrenamiento":
            return self.args.entrenar
        if paso == "servicio":
            return self.args.servicio_modelarts
        return True


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--dry-run", action="store_true", help="mostrar el plan sin llamar a ninguna API")
    ap.add_argument("--solo", help=f"pasos separados por coma: {','.join(PASOS)}")
    ap.add_argument("--entrenar", action="store_true", help="incluir el trabajo de entrenamiento de ModelArts")
    ap.add_argument("--servicio-modelarts", action="store_true", help="incluir el servicio en tiempo real")
    ap.add_argument("--con-apig", action="store_true", help="crear el disparador APIG (gateway dedicado, pago)")
    ap.add_argument("--archivar-obs", action="store_true", help="IoTDA también guarda cada mensaje en OBS")
    ap.add_argument("--todo", action="store_true", help="= --entrenar --servicio-modelarts --con-apig --archivar-obs")
    ap.add_argument("--formato", choices=["texto", "json"], default="texto")
    ap.add_argument("-v", "--verbose", action="store_true", help="mostrar los cuerpos de cada llamada")
    args = ap.parse_args(argv)
    if args.todo:
        args.entrenar = args.servicio_modelarts = args.con_apig = args.archivar_obs = True
    if args.solo:  # pedir un paso opcional por nombre lo activa
        pedidos = args.solo.split(",")
        args.entrenar = args.entrenar or "entrenamiento" in pedidos
        args.servicio_modelarts = args.servicio_modelarts or "servicio" in pedidos
    Despliegue(args).correr()
    return 0


if __name__ == "__main__":
    sys.exit(main())
