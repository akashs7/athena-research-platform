"""Deploy recorder source using the existing private files on home-server."""
import io
from pathlib import Path
import subprocess
from threading import Thread
import tarfile

root = Path(__file__).resolve().parents[1]
payload = io.BytesIO()
with tarfile.open(fileobj=payload, mode="w:gz") as archive:
    for pattern in ("config/settings.py", "config/sessions.json", "data_platform/groww_client.py",
                    "data_platform/indmoney.py", "scripts/indmoney_service.py", "scripts/indmoney_history.py",
                    "scripts/indmoney_metrics.py", "scripts/indmoney_backfill.py", "scripts/indmoney_constituents.py",
                    "data_platform/features/*.py", "data_platform/storage/*.py",
                    "research/*.py", "paper/*.py", "scripts/nifty_session.py", "scripts/recorder_service.py"):
        for p in root.glob(pattern):
            archive.add(p, "src/" + p.relative_to(root).as_posix())
    archive.add(root / "infra/Dockerfile.recorder", "src/Dockerfile")
    archive.add(root / "infra/recorder.yaml", "compose.yaml")

remote = r"""
set -eu
umask 077
cd "$HOME/athena-postgres"
test -s app.secret
test -s recorder/private/GROWW_API_KEY && test -s recorder/private/GROWW_TOTP_SECRET || {
    echo 'Provision Groww credentials with infra/setup-broker.ps1 first.'
    exit 1
}
cd recorder
tar -xzf -
chmod -R a+rX src
printf 'REC_UID=%s\nREC_GID=%s\n' "$(id -u)" "$(id -g)" > .env
echo '[1/4] Using server credentials. Building the recorder.'
docker compose --progress plain build recorder
echo '[2/4] Verifying PostgreSQL, Groww login and instrument metadata'
timeout 180 docker compose run -T --rm recorder --check
echo '[3/4] Starting session-aware worker'
docker compose up -d
sleep 9
docker compose ps
docker compose logs --tail 10 recorder
docker compose exec -T recorder cat /tmp/status || docker compose logs --tail 10 recorder
echo '[4/4] Checking worker state'
docker compose ps --status running --services | grep -x recorder
"""
print("Connecting once. Complete Cloudflare sign-in if prompted.", flush=True)
(root/"data").mkdir(exist_ok=True)
with subprocess.Popen(["ssh", "-T", "-o", "ConnectionAttempts=1", "-o", "ConnectTimeout=150",
                       "home-server", remote], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                      stderr=subprocess.STDOUT) as proc, (root/"data/recorder-deploy.log").open("w") as log:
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
