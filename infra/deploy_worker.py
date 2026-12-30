"""Install the paper worker and read-only telemetry without broker credentials."""
import io
import subprocess
import tarfile
from pathlib import Path
from threading import Thread
from lab_bundle import add_lab

root = Path(__file__).resolve().parents[1]
payload = io.BytesIO()
with tarfile.open(fileobj=payload, mode="w:gz") as archive:
    add_lab(archive, "web")
    for pattern in ("paper/*.py", "data_platform/sentiment_client.py",
                    "research/*.py", "data_platform/storage/*.py", "data_platform/features/*.py",
                    "config/settings.py", "config/sessions.json"):
        for p in root.glob(pattern):
            archive.add(p, "src/"+p.relative_to(root).as_posix())
    for name in ("app.py", "analytics.py", "index.html", "Dockerfile"):
        archive.add(root/"monitor"/name, "web/"+name)
    archive.add(root/"infra/deploy-maintenance.sh", "restore.sh")
    archive.add(root/"infra/worker.yaml", "compose.yaml")
    archive.add(root/"infra/Dockerfile.validation", "src/Dockerfile.validation")

remote = r"""
set -euo pipefail
umask 077
cd "$HOME/athena-postgres"
mkdir -p worker/reports
cd worker
tar -xzf -
echo 'Checking scheduled backup evidence'
docker logs --tail 12 athena-maintenance-backup-1 2>&1 || true
ls -lt ../backups/*.dump | head -9
echo 'Creating current backups before rollout'
(cd ../maintenance && docker compose --project-directory "$PWD" -f infra/maintenance.yaml exec -T backup sh /backup.sh)
sed -i 's/\r$//' restore.sh
RESTORE_ONLY=1 bash restore.sh
echo 'Installing regular session calendar'
cat src/config/sessions.json > ../recorder/src/config/sessions.json
docker restart athena-recorder-recorder-1
touch src/paper/__init__.py src/config/__init__.py src/data_platform/__init__.py
printf 'UID_HOST=%s\nGID_HOST=%s\n' "$(id -u)" "$(id -g)" > .env
echo '[1/3] Starting paper-only worker'
docker build -f src/Dockerfile.validation -t athena-validation:latest src
docker compose up -d --force-recreate --wait --wait-timeout 75 || { docker compose logs --tail 12; exit 1; }
docker compose ps
docker exec -i athena-pg-db-1 psql -X -U postgres -d athena_paper -v ON_ERROR_STOP=1 <<'SQL'
GRANT SELECT ON paper_worker, paper_reports TO athena_monitor;
SELECT info FROM paper_worker;
SELECT has_table_privilege('athena_monitor','paper_commands','INSERT') AS dashboard_can_command;
SQL
echo '[2/3] Updating dashboard'
cp -R web/. ../monitor/src/
cd ../monitor
docker compose --progress plain build web
docker compose up -d --wait --wait-timeout 90 web
echo '[3/3] Verifying paper status and recorder'
curl -fsS http://127.0.0.1:3100/health
test "$(( $(date +%s) - $(stat -c %Y heartbeat/pulse) ))" -lt 30
docker compose exec -T web python -c 'import app; assert app.ACCESS; d=app.portfolio(); print("Paper mode",d["worker"]["mode"],"heartbeat age",d["worker"]["age"],"closed trades",d["stats"]["trades"]); assert d["worker"]["mode"]=="pause" and d["worker"]["age"]<30; print("Calendar entries",len(app.session()["days"]))'
docker logs --tail 3 athena-recorder-recorder-1
echo 'Deployment verified'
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
