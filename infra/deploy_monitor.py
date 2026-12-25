"""Deploy only monitoring code; no local credentials or broker mounts."""
import io
import subprocess
import tarfile
from pathlib import Path
from threading import Thread

root = Path(__file__).resolve().parents[1]
payload = io.BytesIO()
with tarfile.open(fileobj=payload, mode="w:gz") as archive:
    for name in ("app.py", "index.html", "Dockerfile"):
        archive.add(root/"monitor"/name, "src/"+name)
    archive.add(root/"monitor/compose.yaml", "compose.yaml")
    for name in ("recorder_service.py", "nifty_session.py"):
        archive.add(root/"scripts"/name, name)

remote = r"""
set -eu
umask 077
cd "$HOME/athena-postgres"
test -f recorder/src/config/sessions.json
mkdir -p monitor/heartbeat
cd monitor
tar -xzf -
ip=$(tailscale ip -4 | head -1)
test -n "$ip"
printf 'UID_HOST=%s\nGID_HOST=%s\nTAIL_IP=%s\n' "$(id -u)" "$(id -g)" "$ip" > .env
echo '[1/4] Checking tunnel location and building dashboard'
systemctl is-active cloudflared || true
docker ps --format '{{.Names}} {{.Image}}' | grep cloudflared || true
getent hosts athena.s7labs.dev || true
docker compose --progress plain build web
echo '[2/4] Granting SELECT on three recorder tables'
test -s password || openssl rand -hex 32 > password
docker exec -i athena-pg-db-1 psql -X -U postgres -d athena_market -v ON_ERROR_STOP=1 <<SQL
SELECT 'CREATE ROLE athena_monitor LOGIN' WHERE NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname='athena_monitor') \gexec
ALTER ROLE athena_monitor PASSWORD '$(cat password)';
ALTER ROLE athena_monitor SET default_transaction_read_only=on;
GRANT CONNECT ON DATABASE athena_market TO athena_monitor;
GRANT USAGE ON SCHEMA public TO athena_monitor;
GRANT SELECT ON index_samples, quote_samples, instrument_versions TO athena_monitor;
SELECT has_table_privilege('athena_monitor','quote_samples','INSERT') AS can_insert;
SQL
docker compose up -d --wait --wait-timeout 100
echo '[3/4] Enabling heartbeat with an isolated recorder mount'
cd ../recorder
test ! -e compose.override.yaml || grep -q 'Athena heartbeat' compose.override.yaml
cat > compose.override.yaml <<'YAML'
# Athena heartbeat
services:
  recorder:
    volumes:
      - ../monitor/heartbeat:/heartbeat
      - ../monitor/recorder_service.py:/app/scripts/recorder_service.py:ro
      - ../monitor/nifty_session.py:/app/scripts/nifty_session.py:ro
YAML
docker compose up -d --no-build
cd ../monitor
sleep 12
echo '[4/4] Checking page, API, database, worker and private address'
curl -fsS http://127.0.0.1:3100/ | grep -q 'Market monitor'
curl -fsS "http://$ip:3100/api/session"
echo
curl -fsS 'http://127.0.0.1:3100/api/session?day=2026-12-28'
echo
docker compose ps
test -f heartbeat/pulse
echo "Private dashboard: http://$ip:3100"
"""
print("Connecting once. Complete Cloudflare sign-in if prompted.", flush=True)
(root/"data").mkdir(exist_ok=True)
with subprocess.Popen(["ssh", "-T", "-o", "ConnectionAttempts=1", "-o", "ConnectTimeout=150",
                       "home-server", remote], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                      stderr=subprocess.STDOUT) as proc, (root/"data/monitor-deploy.log").open("w") as log:
    def send():
        with proc.stdin:
            proc.stdin.write(payload.getvalue())
    thread = Thread(target=send)
    thread.start()
    for line in proc.stdout:
        message = line.decode(errors="replace").strip()
        print(message, flush=True)
        if "https:" not in message and "token=" not in message:
            print(message, file=log, flush=True)
    thread.join()
    print("SSH exit:", proc.wait(), file=log)
    raise SystemExit(proc.returncode)
