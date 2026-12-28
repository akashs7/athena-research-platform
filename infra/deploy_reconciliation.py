"""Install just the market audit modules; never restart the worker or recorder."""
import io
from pathlib import Path
import subprocess
import tarfile

root = Path(__file__).resolve().parents[1]
archive = io.BytesIO()
with tarfile.open(fileobj=archive, mode="w:gz") as tar:
    tar.add(root/"research/quotes.py", "quotes.py")
    for name in ("validation.py", "reconciliation.py", "operations.py"):
        tar.add(root/"paper"/name, name)

remote = r"""
set -euo pipefail
umask 077
cd "$HOME/athena-postgres/worker"
stage=$(mktemp -d ./reconcile.XXXXXXXX)
tar -xzf - -C "$stage"
mkdir "$stage/old"
cp src/research/quotes.py "$stage/previous-quotes.py"
cp src/paper/validation.py "$stage/old/"
if test -f src/paper/reconciliation.py; then cp src/paper/reconciliation.py "$stage/old/"; fi
if test -f src/paper/operations.py; then cp src/paper/operations.py "$stage/old/"; fi
echo "Rollback source: $stage/old"
before=$(docker inspect -f '{{.State.StartedAt}}' athena-paper-worker-1 athena-recorder-recorder-1)
rollback() {
    trap - ERR
    echo 'Restoring prior validator'
    cp "$stage"/old/*.py src/paper/
    cp "$stage/previous-quotes.py" src/research/quotes.py
    docker compose restart -t 3 validation
    exit 1
}
trap rollback ERR
cp "$stage/quotes.py" src/research/quotes.py
cp "$stage"/reconciliation.py "$stage"/validation.py "$stage"/operations.py src/paper/
echo 'Restarting validation only'
docker compose restart -t 3 validation
docker compose exec -T validation python -B -u - <<'PY'
from pathlib import Path
from datetime import datetime, timedelta
import json, time
from paper.worker import database, status, select
from paper.reconciliation import IST, UTC, session_bounds
from paper.validation import update_report

now = datetime.now(UTC)
day = now.astimezone(IST).date().isoformat()
cal = json.loads(Path("/sessions.json").read_text())
if day in cal:
    start,end = session_bounds(day,cal)
    if start+timedelta(minutes=1) <= now < end:
        target=Path("/reports")/(day+".intraday.json")
        for _ in range(60):
            if target.exists():
                break
            time.sleep(2)
        report=json.loads(target.read_text())["reconciliation"]
        print(day,report["through_exclusive_ist"],report["status"],report["flags"])
        print("Local",report["local"])
        print("Independent minute comparison",{k:v for k,v in report["minute_reference"].items()
              if k not in ("comparisons","outliers","missing_reference_ist")})
with database("athena_paper").connect() as c:
    info=c.scalar(select(status.c.info))
    print("Worker", info["mode"], "heartbeat",info["heartbeat"],"alert",info["alert"])
PY
test "$before" = "$(docker inspect -f '{{.State.StartedAt}}' athena-paper-worker-1 athena-recorder-recorder-1)"
docker compose ps
echo 'Validator updated. Worker and recorder start times unchanged.'
"""
print("Connecting to home-server. Complete Cloudflare sign-in if prompted.", flush=True)
raise SystemExit(subprocess.run(["ssh","-T","-o","ConnectTimeout=150","home-server",remote],
                                input=archive.getvalue()).returncode)
