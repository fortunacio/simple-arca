#!/bin/sh
set -eu

project_dir=$(CDPATH= cd -- "$(dirname "$0")/.." && pwd)
production_json=$(mktemp)
local_json=$(mktemp)
winston_json=$(mktemp)
local_env_file="$project_dir/.env"
if [ ! -f "$local_env_file" ]; then
    local_env_file="$project_dir/config.example.env"
fi
cleanup() {
    rm -f "$production_json" "$local_json" "$winston_json"
}
trap cleanup EXIT INT TERM

cd "$project_dir"

docker compose --env-file /dev/null -f compose.yaml config --format json >"$production_json"
docker compose --env-file "$local_env_file" -f compose.yaml -f compose.local.yaml \
    --profile portal config --format json >"$local_json"
docker compose --env-file config.coolify-winston.env.example -f compose.yaml \
    config --format json >"$winston_json"

python3 - "$production_json" "$local_json" "$winston_json" "$project_dir" <<'PY'
import ipaddress
import json
import sys
from pathlib import Path

production = json.loads(Path(sys.argv[1]).read_text())
local = json.loads(Path(sys.argv[2]).read_text())
winston = json.loads(Path(sys.argv[3]).read_text())
project = Path(sys.argv[4]).resolve()
errors = []

services = production.get("services", {})
if set(services) != {"bot", "portal-worker"}:
    errors.append("producción debe renderizar bot y portal-worker")

custom_networks = set(production.get("networks", {})) - {"default"}
if custom_networks:
    errors.append(f"hay redes personalizadas: {sorted(custom_networks)}")

for name, service in services.items():
    if service.get("restart") != "unless-stopped":
        errors.append(f"{name}: restart no es unless-stopped")
    if not service.get("healthcheck"):
        errors.append(f"{name}: falta healthcheck")
    if service.get("container_name"):
        errors.append(f"{name}: no debe usar container_name")
    build_args = (service.get("build") or {}).get("args") or {}
    for key in build_args:
        if any(word in key.upper() for word in ("TOKEN", "SECRET", "PASSWORD", "KEY", "CERT")):
            errors.append(f"{name}: secreto presente en build args: {key}")
    for volume in service.get("volumes", []):
        target = volume.get("target", "")
        if not target.startswith("/"):
            errors.append(f"{name}: destino de volumen no absoluto: {target}")
        if volume.get("type") == "bind":
            source = volume.get("source", "")
            if not source.startswith("/"):
                errors.append(f"{name}: bind de producción no absoluto: {source}")
            if "${" in source or source.startswith("/data/coolify/") or source.startswith(str(project)):
                errors.append(f"{name}: bind de producción no portable: {source}")
    for port in service.get("ports", []):
        host = port.get("host_ip", "")
        safe = host in {"127.0.0.1", "::1"}
        if not safe:
            try:
                safe = ipaddress.ip_address(host) in ipaddress.ip_network("100.64.0.0/10")
            except ValueError:
                safe = False
        if not safe:
            errors.append(f"{name}: puerto publicado fuera de loopback/Tailscale: {host}")

bot_environment = services.get("bot", {}).get("environment") or {}
for label, data in (("producción", production), ("winston", winston)):
    bot = data["services"]["bot"]
    if bot.get("expose") != ["8080"]:
        errors.append(f"{label}: declarar 8080 en expose de bot para que Coolify lo detecte")
    if bot.get("ports") or bot.get("network_mode") == "host":
        errors.append(f"{label}: la Mini App debe usar sólo el proxy de Coolify")
    if "MINIAPP_URL" in data["services"]["portal-worker"].get("environment", {}):
        errors.append(f"{label}: no publicar el portal de clave fiscal")
    worker = data["services"]["portal-worker"]
    env = worker["environment"]
    if env.get("ARCA_ENROLLMENT_TRUST_DOCKER_GATEWAY") != ("true" if label == "winston" else "false"):
        errors.append(f"{label}: revisar la confianza en el gateway del portal")
    published = [(p["host_ip"], str(p["published"])) for p in worker["ports"] if p["target"] == 8090]
    if published != [(env.get("TAILSCALE_BIND_IP"), env.get("ARCA_ENROLLMENT_HOST_PORT"))]:
        errors.append(f"{label}: el mapeo privado del portal no coincide con el entorno del worker")
if winston["services"]["bot"]["environment"].get("MINIAPP_URL") != "https://arca.fortu.beer":
    errors.append("winston: revisar el origen HTTPS de la Mini App")
for name in ("bot", "portal-worker"):
    env = winston["services"][name]["environment"]
    if env.get("ARCA_ENROLLMENT_BASE_URL") != "http://winston.mandrill-piano.ts.net:8091":
        errors.append(f"winston/{name}: revisar el origen privado de alta de passkeys")
if winston["services"]["portal-worker"]["environment"].get("ARCA_ENROLLMENT_ENABLED") != "true":
    errors.append("winston: se necesita el portal privado para registrar y recuperar passkeys")
portal_environment = services.get("portal-worker", {}).get("environment") or {}
try:
    monitor_check = int(bot_environment["AUTOMATIC_MONITOR_CHECK_SECONDS"])
    official_refresh = int(bot_environment["AUTOMATIC_SYNC_INTERVAL_SECONDS"])
    official_ttl = int(bot_environment["ARCA_OFFICIAL_SNAPSHOT_TTL_SECONDS"])
    limits_refresh = int(bot_environment["ARCA_CATEGORY_LIMITS_REFRESH_SECONDS"])
    portal_refresh = int(portal_environment["CCMA_SYNC_INTERVAL_SECONDS"])
    portal_ttls = (
        int(portal_environment["CCMA_SNAPSHOT_TTL_SECONDS"]),
        int(portal_environment["ARCA_SETI_SNAPSHOT_TTL_SECONDS"]),
        int(portal_environment["SANTA_FE_IIBB_SNAPSHOT_TTL_SECONDS"]),
    )
except (KeyError, TypeError, ValueError) as exc:
    errors.append(f"intervalos de actualización inválidos o incompletos: {exc}")
else:
    if monitor_check <= 0 or official_refresh <= 0 or portal_refresh <= 0:
        errors.append("los intervalos de actualización deben ser positivos")
    if monitor_check >= official_refresh:
        errors.append("la evaluación de alertas debe ser más frecuente que las consultas")
    if official_ttl < official_refresh:
        errors.append("el TTL de APIs oficiales no puede vencer antes de su próxima consulta")
    if official_ttl < 108000:
        errors.append("el TTL de APIs oficiales debe cubrir el aviso de atraso de 30 horas")
    if limits_refresh < official_refresh:
        errors.append("los topes no pueden revisarse menos de una vez por ciclo oficial")
    if any(ttl < portal_refresh for ttl in portal_ttls):
        errors.append("un snapshot de portales vence antes de la próxima sincronización")

for name, service in local.get("services", {}).items():
    for volume in service.get("volumes", []):
        if volume.get("type") != "bind":
            continue
        source = Path(volume.get("source", "")).resolve()
        if source != project / "secrets" or not volume.get("read_only"):
            errors.append(f"{name}: el bind local debe ser secrets/ en sólo lectura")

winston_ports = {
    (str(port.get("host_ip", "")), int(port.get("published", 0)), int(port.get("target", 0)))
    for port in winston.get("services", {}).get("portal-worker", {}).get("ports", [])
}
expected_winston_ports = {
    ("100.75.19.73", 8091, 8090),
    ("100.75.19.73", 6080, 6080),
}
if winston_ports != expected_winston_ports:
    errors.append(f"winston: puertos renderizados inesperados: {sorted(winston_ports)}")

for rendered_name, rendered in (("producción", production), ("winston", winston)):
    for service_name, service in rendered.get("services", {}).items():
        environment = service.get("environment") or {}
        if "SESSION_ENCRYPTION_KEY_FILE" in environment:
            errors.append(
                f"{rendered_name}/{service_name}: producción no debe recibir "
                "SESSION_ENCRYPTION_KEY_FILE"
            )
        if environment.get("SESSION_ENCRYPTION_KEY") and environment.get(
            "SESSION_ENCRYPTION_KEY_FILE"
        ):
            errors.append(
                f"{rendered_name}/{service_name}: SESSION_ENCRYPTION_KEY y "
                "SESSION_ENCRYPTION_KEY_FILE no pueden estar configuradas juntas"
            )

for dockerfile in (project / "Dockerfile", project / "Dockerfile.portal"):
    users = [
        line.split(maxsplit=1)[1].strip()
        for line in dockerfile.read_text().splitlines()
        if line.strip().upper().startswith("USER ")
    ]
    if not users or users[-1] != "appuser":
        errors.append(f"{dockerfile.name}: la imagen final no usa appuser")

dockerignore = {
    line.strip()
    for line in (project / ".dockerignore").read_text().splitlines()
    if line.strip() and not line.lstrip().startswith("#")
}
for required in {".env", "secrets", "*.key", "*.crt", "*.csr"}:
    if required not in dockerignore:
        errors.append(f".dockerignore no excluye {required}")

if errors:
    print("Preflight fallido:")
    for error in errors:
        print(f"- {error}")
    raise SystemExit(1)

print("Compose de producción y local: OK")
print("Render de winston sobre Tailscale: OK")
print("Persistencia, secretos, healthchecks, red y usuario final: OK")
PY

docker compose --env-file /dev/null -f compose.yaml build bot portal-worker
docker compose --env-file /dev/null -f compose.yaml run --rm --no-deps bot \
    python -c "from pathlib import Path; p=Path('/data/.write-test'); p.write_text('ok'); p.unlink()"
docker compose --env-file /dev/null -f compose.yaml run -T --rm --no-deps \
    -e MINIAPP_URL=https://arca.fortu.beer -e TAX_MONITOR_DB=/tmp/miniapp-check.db bot python - <<'PY'
import os
import socket
import subprocess
import sys
from http.client import HTTPConnection

from contador_ai.main import build_database
from contador_ai.miniapp import webauthn
from contador_ai.miniapp.server import FILES, PORT, start_server, stop_server
from contador_ai.service import TaxMonitorService
from contador_ai.telegram import TelegramClient

db = build_database()
origin = os.environ["MINIAPP_URL"]
client = TelegramClient("fixture", db, TaxMonitorService(db), frozenset({1}), miniapp_url=origin)
server = start_server(client, "fixture")
try:
    subprocess.run([sys.executable, "-m", "contador_ai", "--healthcheck"], check=True)
    # El proxy entra por la interfaz de Docker. El healthcheck local usa loopback.
    conn = HTTPConnection(socket.gethostname(), 8080, timeout=3)
    conn.request("GET", "/health")
    response = conn.getresponse()
    assert response.status == 200 and response.read(), "bot no responde en la red interna por 8080"
    conn.close()
    for path in FILES:
        conn = HTTPConnection("127.0.0.1", PORT, timeout=3)
        conn.request("GET", path)
        response = conn.getresponse()
        assert response.status == 200 and response.read(), path
        conn.close()
    conn = HTTPConnection("127.0.0.1", PORT, timeout=3)
    conn.request("POST", "/api", '{"action":"state"}', {"Origin": origin, "Content-Type": "application/json"})
    assert conn.getresponse().status == 401
    conn.close()
    conn = HTTPConnection("127.0.0.1", PORT, timeout=3)
    conn.request("POST", "/passkey", '{"action":"options"}', {"Origin": origin, "Content-Type": "application/json"})
    assert conn.getresponse().status == 403
    conn.close()
    print("Mini App, servidor y control de acceso a passkeys: OK")
finally:
    stop_server(server)
PY
docker compose --env-file /dev/null -f compose.yaml run --rm --no-deps portal-worker \
    python -c "from pathlib import Path; p=Path('/portal-state/.write-test'); p.write_text('ok'); p.unlink()"

docker compose --env-file config.coolify-winston.env.example -f compose.yaml run -T --rm --no-deps \
    -e SESSION_ENCRYPTION_KEY= portal-worker python - <<'PY'
import os
from contador_ai.enrollment import ArcaEnrollmentServer

with ArcaEnrollmentServer(("127.0.0.1", 0), None, None,
                          enrollment_url=os.environ["ARCA_ENROLLMENT_BASE_URL"]) as server:
    assert server.portal_gateway is not None, "el worker no detectó el gateway del bridge"
    print("Detección del gateway privado con el UID final en Docker: OK")
PY

echo "Escritura con el UID final en tax_data y portal_state: OK"
