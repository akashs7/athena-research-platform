"""Install the paper worker and read-only telemetry without broker credentials."""
import io
import subprocess
import tarfile
from pathlib import Path
from threading import Thread

root = Path(__file__).resolve().parents[1]
payload = io.BytesIO()
with tarfile.open(fileobj=payload, mode="w:gz") as archive:
    for pattern in ("paper/broker.py", "paper/fees.py", "paper/worker.py",
                    "research/*.py", "data_platform/storage/*.py", "data_platform/features/*.py",
                    "config/settings.py"):
        for p in root.glob(pattern):
            archive.add(p, "src/"+p.relative_to(root).as_posix())
    for name in ("app.py", "index.html"):
        archive.add(root/"monitor"/name, "web/"+name)
    archive.add(root/"infra/worker.yaml", "compose.yaml")

remote = r"""
set -eu
umask 077
cd "$HOME/athena-postgres"
mkdir -p worker
cd worker
tar -xzf -
touch src/paper/__init__.py src/config/__init__.py src/data_platform/__init__.py
printf 'UID_HOST=%s\nGID_HOST=%s\n' "$(id -u)" "$(id -g)" > .env
echo '[1/3] Starting paper-only worker'
docker compose up -d --wait --wait-timeout 75 || { docker compose logs --tail 12; exit 1; }
docker compose ps
docker exec -i athena-pg-db-1 psql -X -U postgres -d athena_paper -v ON_ERROR_STOP=1 <<'SQL'
GRANT SELECT ON paper_worker, paper_reports TO athena_monitor;
SELECT info FROM paper_worker;
SELECT has_table_privilege('athena_monitor','paper_commands','INSERT') AS dashboard_can_command;
SQL
echo '[2/3] Updating read-only dashboard'
cp web/* ../monitor/src/
cd ../monitor
docker compose --progress plain build web
docker compose up -d --wait --wait-timeout 90 web
echo '[3/3] Verifying paper status and recorder'
curl -fsS http://127.0.0.1:3100/health
test -f ../monitor/heartbeat/pulse
"""
print("Connecting once. Complete Cloudflare sign-in if prompted.", flush=True)
(root/"data").mkdir(exist_ok=True)
with subprocess.Popen(["ssh", "-T", "-o", "ConnectionAttempts=1", "-o", "ConnectTimeout=150",
                       "home-server", remote], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                      stderr=subprocess.STDOUT) as proc, (root/"data/worker-deploy.log").open("w") as log:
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

