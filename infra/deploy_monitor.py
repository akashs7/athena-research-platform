"""Deploy only monitoring code; no local credentials or broker mounts."""
import io
import hashlib
import os
import re
import secrets
import subprocess
import sys
import tarfile
from pathlib import Path
from threading import Thread
from lab_bundle import add_lab

root = Path(__file__).resolve().parents[1]
key = root / "data" / "athena-operator.key"
key.parent.mkdir(exist_ok=True)
if not key.exists():
    with key.open("x") as file:
        file.write(secrets.token_urlsafe(32))
secret = key.read_text().strip()
if len(secret) < 32:
    raise ValueError("Invalid operator key")
payload = io.BytesIO()
with tarfile.open(fileobj=payload, mode="w:gz") as archive:
    add_lab(archive, "src")
    digest = hashlib.sha256(secret.encode()).hexdigest().encode()
    info = tarfile.TarInfo("operator.sha256")
    info.mode, info.size = 0o600, len(digest)
    archive.addfile(info, io.BytesIO(digest))
    archive.add(root/"monitor/controls.sql", "controls.sql")
    for name in ("app.py", "analytics.py", "index.html", "login.html", "Dockerfile"):
        archive.add(root/"monitor"/name, "src/"+name)
    archive.add(root/"monitor/compose.yaml", "compose.yaml")
    for name in ("bootstrap.py", "broker.py", "fees.py"):
        archive.add(root/"paper"/name, "ledger/paper/"+name)

    for name in ("recorder_service.py", "nifty_session.py"):
        archive.add(root/"scripts"/name, "initial/"+name)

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
touch .env
sed -i '/^UID_HOST=/d; /^GID_HOST=/d; /^TAIL_IP=/d' .env
printf 'UID_HOST=%s\nGID_HOST=%s\nTAIL_IP=%s\n' "$(id -u)" "$(id -g)" "$ip" >> .env
echo '[1/4] Checking tunnel location and building dashboard'
systemctl is-active cloudflared || true
docker ps --format '{{.Names}} {{.Image}}' | grep cloudflared || true
getent hosts athena.s7labs.dev || true
docker compose --progress plain build web
docker exec -i athena-pg-db-1 psql -X -U postgres -d athena_paper -v ON_ERROR_STOP=1 < controls.sql
echo '[2/4] Granting SELECT on three recorder tables'
test -s password || openssl rand -hex 32 > password
docker exec -i athena-pg-db-1 psql -X -U postgres -d athena_market -v ON_ERROR_STOP=1 <<SQL
SELECT 'CREATE ROLE athena_monitor LOGIN' WHERE NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname='athena_monitor') \gexec
ALTER ROLE athena_monitor PASSWORD '$(cat password)';
ALTER ROLE athena_monitor SET default_transaction_read_only=on;
GRANT CONNECT ON DATABASE athena_market TO athena_monitor;
GRANT USAGE ON SCHEMA public TO athena_monitor;
GRANT SELECT ON index_samples, quote_samples, instrument_versions, model_weight_snapshots TO athena_monitor;
SELECT has_table_privilege('athena_monitor','quote_samples','INSERT') AS can_insert;
SQL
echo '[3/4] Initializing paper ledger without broker credentials'
docker run --rm --network athena-pg_default --user "$(id -u):$(id -g)" --read-only \
    -v "$PWD/ledger:/ledger:ro" -v "$HOME/athena-postgres/app.secret:/password:ro" \
    -w /ledger --entrypoint python athena-recorder-recorder:latest -B -m paper.bootstrap
docker exec -i athena-pg-db-1 psql -X -U postgres -d athena_paper -v ON_ERROR_STOP=1 <<'SQL'
GRANT CONNECT ON DATABASE athena_paper TO athena_monitor;
GRANT USAGE ON SCHEMA public TO athena_monitor;
CREATE OR REPLACE VIEW public.forward_ledger AS
    SELECT at,action,reason,details,state FROM public.paper_events WHERE account='nifty-forward';
GRANT SELECT ON public.forward_ledger TO athena_monitor;
SELECT has_table_privilege('athena_monitor','paper_events','INSERT') AS can_insert;
SQL
docker compose up -d --wait --wait-timeout 100
curl -fsS http://127.0.0.1:3100/health
echo
if [ ! -e ../recorder/compose.override.yaml ]; then
cp initial/*.py .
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
fi
echo '[4/4] Checking page, API, database, worker and private address'
test "$(curl -s -o /dev/null -w '%{http_code}' http://127.0.0.1:3100/api/paper)" = 401
curl -fsS "http://$ip:3100/health"
echo
curl -fsS 'http://127.0.0.1:3100/health'
echo
docker compose ps
test -f heartbeat/pulse
echo "Private dashboard: http://$ip:3100"
"""
if "--web-only" in sys.argv:
    remote = r"""
set -eu
umask 077
cd "$HOME/athena-postgres/monitor"
tar -xzf - src compose.yaml operator.sha256 controls.sql
docker compose --progress plain build web
docker exec -i athena-pg-db-1 psql -X -U postgres -d athena_paper -v ON_ERROR_STOP=1 < controls.sql
docker compose up -d --wait --wait-timeout 100 web
curl -fsS http://127.0.0.1:3100/health >/dev/null
test "$(curl -s -o /dev/null -w '%{http_code}' http://127.0.0.1:3100/api/paper)" = 401
echo 'Operator authentication enforced'
"""
team = os.getenv("CF_ACCESS_TEAM")
aud = os.getenv("CF_ACCESS_AUD")
if team or aud:
    if not (re.fullmatch(r"[a-z0-9-]+\.cloudflareaccess\.com", team or "")
            and re.fullmatch(r"[0-9a-f]{64}", aud or "")):
        raise ValueError("Invalid Access settings")
    remote = remote.replace("docker compose up -d --wait", f"""
sed -i '/^CF_ACCESS_TEAM=/d; /^CF_ACCESS_AUD=/d' .env
printf '%s\\n' 'CF_ACCESS_TEAM={team}' 'CF_ACCESS_AUD={aud}' >> .env
docker compose up -d --wait""")
    remote += """
docker compose exec -T web python -c 'import app; assert app.ACCESS and app.keys.get_signing_keys(); print("Access verification keys loaded")'
for path in / /api/session /api/paper /api/commands /login; do
  code=$(curl -s -o /dev/null -w '%{http_code}' -H 'Host: athena.s7labs.dev' "http://127.0.0.1:3100$path")
  echo "$path without signed identity: $code"
  test "$code" = 401
done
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
