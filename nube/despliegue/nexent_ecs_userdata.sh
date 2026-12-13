#!/bin/bash
# Datos de usuario (cloud-init) del ECS de la demo de Nexent (tarea N1). Se pega en "User Data" al crear el ECS.
# Instala Docker, levanta ModelEngine Nexent y el servidor MCP de NiceCatch en solo lectura con datos de PRUEBA.
# No lleva claves: la key de MaaS se carga en la web de Nexent y las de OBS (modo real) se escriben en el ECS.
# Avance: /var/log/nicecatch-setup.log  -  listo cuando aparece /root/NICECATCH_LISTO
exec > /var/log/nicecatch-setup.log 2>&1
set -x
export DEBIAN_FRONTEND=noninteractive

apt-get update
apt-get install -y ca-certificates curl git python3-venv python3-pip
apt-get install -y docker.io docker-compose-v2 || (curl -fsSL https://get.docker.com | sh)
systemctl enable --now docker
docker version && docker compose version

# 1) ModelEngine Nexent (puertos en modo production: solo la web queda expuesta en el ECS)
git clone --depth 1 --branch v2.9.2 https://github.com/ModelEngine-Group/nexent.git /opt/nexent
cd /opt/nexent
yes "" | bash deploy.sh docker --defaults --port-policy production || echo "NEXENT_DEPLOY_FALLO"
# Bug de v2.9.2: el timeout del ejecutor paralelo queda como 120.0 y el agente exige un entero.
docker exec nexent-postgresql psql -U root -d nexent -c "update nexent.sys_configuration_t set configuration_value='120'::jsonb where configuration_key='RUNTIME_PARALLEL_EXECUTOR_TIMEOUT_SECONDS' and delete_flag='N';" || echo "ARREGLO_TIMEOUT_FALLO"
docker restart nexent-config nexent-runtime || true

# 2) Servidor MCP de NiceCatch (solo lectura, datos de prueba) como servicio
git clone --depth 1 https://github.com/magalibolivar/NiceCatch-AI-Huawei-ICT-2026-2027.git /opt/nicecatch/repo
python3 -m venv /opt/nicecatch/venv
/opt/nicecatch/venv/bin/pip install --quiet numpy "mcp>=1.9" "esdk-obs-python>=3.26.6"
/opt/nicecatch/venv/bin/python /opt/nicecatch/repo/nube/mcp_server/datos_de_prueba.py /opt/nicecatch/prueba
chmod -R a+rX /opt/nicecatch
cat > /etc/systemd/system/nicecatch-mcp.service <<'UNIT'
[Unit]
Description=Servidor MCP de NiceCatch (solo lectura) para Nexent
After=network-online.target docker.service

[Service]
User=nobody
Environment=NICECATCH_TZ=America/Argentina/Buenos_Aires
Environment=NICECATCH_HISTORY=/opt/nicecatch/prueba/nicecatch_historial.jsonl
Environment=NICECATCH_STATE=/opt/nicecatch/prueba/nicecatch_incidentes.json
ExecStart=/opt/nicecatch/venv/bin/python /opt/nicecatch/repo/nube/mcp_server/server.py --http --host 0.0.0.0 --port 8765 --solo-lectura
Restart=on-failure

[Install]
WantedBy=multi-user.target
UNIT
systemctl daemon-reload
systemctl enable --now nicecatch-mcp
sleep 5
curl -s -o /dev/null -w "MCP local: %{http_code}\n" -X POST http://127.0.0.1:8765/mcp \
  -H 'Content-Type: application/json' -H 'Accept: application/json, text/event-stream' \
  -d '{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2025-03-26","capabilities":{},"clientInfo":{"name":"chequeo","version":"1"}}}'
docker ps --format '{{.Names}} {{.Status}}'
hostname -I > /root/NICECATCH_LISTO
echo "LISTO"
