"""Deploy the research view to the existing authenticated monitor only."""
import io
from pathlib import Path
import subprocess
import tarfile
from lab_bundle import add_lab

root = Path(__file__).resolve().parents[1]
payload = io.BytesIO()
with tarfile.open(fileobj=payload, mode="w:gz") as archive:
    add_lab(archive, "src")
    archive.add(root/"monitor"/"compose.yaml", "compose.yaml")
    for name in ("app.py", "analytics.py", "index.html", "login.html", "Dockerfile"):
        archive.add(root/"monitor"/name, "src/"+name)

remote = r"""
set -euo pipefail
umask 077
cd "$HOME/athena-postgres/monitor"
stage=$(mktemp -d ./lab.XXXXXXXX)
tar -xzf - -C "$stage"
echo "[1/4] Saving current dashboard in $stage"
test -d ../worker/reports
tar -czf "$stage/previous.tgz" src compose.yaml
image=$(docker compose images -q web | head -1)
test -n "$image"
oldtag=$(docker inspect --format '{{.Config.Image}}' "$(docker compose ps -q web)")
grant=$(docker exec athena-pg-db-1 psql -XAt -U postgres -d athena_market -c "SELECT has_table_privilege('athena_monitor','model_weight_snapshots','SELECT')")
rollback() {
    trap - ERR
    echo 'Restoring dashboard image and source'
    tar -xzf "$stage/previous.tgz"
    docker tag "$image" "$oldtag"
    docker compose up -d --no-build --wait --wait-timeout 100 web
    if [ "$grant" = f ]; then
        docker exec athena-pg-db-1 psql -X -U postgres -d athena_market -c 'REVOKE SELECT ON model_weight_snapshots FROM athena_monitor'
    fi
    exit 1
}
trap rollback ERR
echo '[2/4] Building dashboard with isolated research runtime'
cp -R "$stage"/src/. src/
cp "$stage/compose.yaml" compose.yaml
docker compose config -q
docker compose --progress plain build web
if [ "$grant" = f ]; then
    docker exec athena-pg-db-1 psql -X -U postgres -d athena_market -v ON_ERROR_STOP=1 -c 'GRANT SELECT ON model_weight_snapshots TO athena_monitor'
fi
echo '[3/4] Running demo and read-only query checks before switching'
docker compose run --rm --no-deps -T web python -B - <<'PY'
import app,lab
from sqlalchemy.orm import Session
from research.signal_model import SignalModel
from datetime import datetime,timezone
assert app.ACCESS and app.keys.get_signing_keys()
assert app.REPORTS.is_dir() and list(app.REPORTS.glob("pulse"))
assert any(line.split()[4]=="/reports" and "ro" in line.split()[5].split(",")
           for line in open("/proc/self/mountinfo"))
print("Report mount is read-only")
print("Daily reports:",app.reconciliation()["state"])
print("Completed recordings:",len(lab.available()))
with Session(lab.market()) as session:
    SignalModel.load(session,"NIFTY",as_of=datetime.now(timezone.utc))
result=lab.run(lab.Experiment(dataset="demo"))
assert result["demo"] and result["coverage"]["eligible"]==75 and result["results"][1]["trades"]
print("Synthetic comparison and model read passed")
PY
docker compose up -d --no-build --wait --wait-timeout 100 web
echo '[4/4] Checking access protection and paper status'
for path in / /api/lab/sessions /api/lab/run /api/paper /api/reconciliation; do
    code=$(curl -s -o /dev/null -w '%{http_code}' -H 'Host: athena.s7labs.dev' "http://127.0.0.1:3100$path")
    echo "$path unsigned: $code"
    test "$code" = 401
done
docker compose exec -T web python -B -c 'import app; assert app.ACCESS and "Research Lab" in open("index.html").read(); w=app.portfolio()["worker"]; print("Worker:",w["mode"],"heartbeat age:",w["age"]); assert w["mode"]=="pause" and w["age"]<30'
docker compose exec -T web python -B -c 'from pathlib import Path; assert all("id=\"engraving\"" in Path(f).read_text() for f in ("index.html","login.html")); assert "athena-theme" in Path("index.html").read_text(); print("Athena shield and theme switch verified")'
docker compose exec -T web python -B -c 'import app; assert "Daily reconciliation" in open("index.html").read(); print("Published sessions:",app.reconciliation()["days"])'
echo 'Dashboard and daily reports verified'
"""
print("Connecting to home-server. Complete Cloudflare sign-in if prompted.", flush=True)
raise SystemExit(subprocess.run(["ssh", "-T", "-o", "ConnectionAttempts=1", "-o",
    "ConnectTimeout=150", "home-server", remote], input=payload.getvalue()).returncode)
