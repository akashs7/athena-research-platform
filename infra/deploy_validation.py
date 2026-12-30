"""Update only paper services, leaving recorder, credentials and dashboard untouched."""
import io
from pathlib import Path
import subprocess
import tarfile

root = Path(__file__).resolve().parents[1]
payload = io.BytesIO()
with tarfile.open(fileobj=payload, mode="w:gz") as archive:
    for path in [*sorted((root/"paper").glob("*.py")), root/"research/replay.py", root/"research/quotes.py",
                 root/"research/context.py", root/"research/finbert.py", root/"data_platform/storage/context_store.py",
                 root/"data_platform/storage/models.py", root/"data_platform/sentiment_client.py"]:
        archive.add(path, "src/"+path.relative_to(root).as_posix())
    archive.add(root/"infra/worker.yaml", "compose.yaml")
    archive.add(root/"infra/Dockerfile.validation", "src/Dockerfile.validation")

remote = r"""
set -euo pipefail
umask 077
cd "$HOME/athena-postgres/worker"
stage=$(mktemp -d ./release.XXXXXXXX)
tar -xzf - -C "$stage"
echo '[1/4] Checking worker state and deployment configuration'
docker compose -f "$stage/compose.yaml" --project-directory "$PWD" config -q
check_pause() {
docker compose exec -T worker python -B -c 'from paper.worker import database,select,status,events,ACCOUNT; c=database("athena_paper").connect(); i=c.scalar(select(status.c.info)); s=c.scalar(select(events.c.state).where(events.c.account==ACCOUNT).order_by(events.c.at.desc()).limit(1)); print("Mode:",i["mode"],"heartbeat:",i["heartbeat"]); assert i["mode"]=="pause" and not s["position"] and not s["pending"]'
}
check_pause
docker build -f "$stage/src/Dockerfile.validation" -t athena-validation:latest "$stage/src"
check_pause
echo '[2/4] Saving rollback files and paper database backup'
tar -czf "$stage/previous.tgz" src compose.yaml
docker exec athena-pg-db-1 pg_dump -U postgres -Fc athena_paper > "$stage/paper.dump"
docker exec -i athena-pg-db-1 pg_restore -l < "$stage/paper.dump" > /dev/null
echo "Rollback directory: $stage"
mkdir -p reports
rollback() {
    trap - ERR
    echo 'Health check failed; restoring previous paper services'
    docker compose logs --tail 8 || true
    docker compose stop validation || true
    tar -xzf "$stage/previous.tgz"
    docker compose up -d --force-recreate --wait --wait-timeout 90 worker
    exit 1
}
trap rollback ERR
echo '[3/4] Installing shared decision logic and automatic audit'
cp "$stage"/src/paper/*.py src/paper/
cp "$stage"/src/research/*.py src/research/
cp "$stage"/src/data_platform/storage/*.py src/data_platform/storage/
cp "$stage"/src/data_platform/sentiment_client.py src/data_platform/
cp "$stage"/compose.yaml compose.yaml
docker compose up -d --force-recreate --wait --wait-timeout 100
echo '[4/4] Checking pause, observation table and validation process'
check_pause
docker compose exec -T validation python -B -c 'from paper.worker import database,select,observations; c=database("athena_paper").connect(); c.execute(select(observations).limit(0)); from paper.validation import audit; print("Observation table readable; validator loaded")'
docker compose ps
docker compose logs --tail 3 validation
echo 'Paper deployment verified. No start command sent.'
"""
print("Connecting to home-server. Complete Cloudflare sign-in if prompted.", flush=True)
result = subprocess.run(["ssh", "-T", "-o", "ConnectionAttempts=1", "-o", "ConnectTimeout=150",
                         "home-server", remote], input=payload.getvalue())
raise SystemExit(result.returncode)
