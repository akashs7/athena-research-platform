#!/usr/bin/env bash
# Invoked under flock from ~/athena-postgres by deploy.py
set -Eeuo pipefail
stage=$1
revision=$2
echo "Release directory: $stage"
projects=(recorder worker monitor)
compose() {
    local project=$1
    shift
    docker compose --project-directory "$PWD/$project" -f "$PWD/$project/compose.yaml" "$@"
}

guard() {
    # The live tree and its counterpart swap locations during installation.
    python3 - "$1/recorder/src/config/sessions.json" <<'PY'
import json, sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
now = datetime.now(timezone(timedelta(hours=5, minutes=30)))
for name in ["recorder/src/config/sessions.json", sys.argv[1]]:
    cal = json.loads(Path(name).read_text())
    day = now.date().isoformat()
    if not cal or max(cal) < day:
        sys.exit("Expired trading calendar")
    if day in cal:
        start, end = [datetime.fromisoformat(day+"T"+t).replace(tzinfo=now.tzinfo) for t in cal[day]]
        if start-timedelta(minutes=30) <= now < end+timedelta(minutes=30):
            sys.exit("Deployment blocked during recording or close audit window")
PY
    compose worker exec -T worker python -B - <<'PY'
from paper.worker import database, select, status, events, ACCOUNT, commands
with database("athena_paper").connect() as c:
    info = c.scalar(select(status.c.info))
    state = c.scalar(select(events.c.state).where(events.c.account==ACCOUNT).order_by(events.c.at.desc()).limit(1))
    queued = c.scalar(select(commands.c.seq).where(commands.c.result.is_(None)).limit(1))
    if (info["mode"] != "pause" or state["position"] or state["pending"]
            or state["unresolved"] or queued is not None):
        raise SystemExit("Require paused, flat worker and no queued commands")
PY
}

guard "$stage"
mkdir "$stage/old"
for p in "${projects[@]}"; do
    test -d "$p/src" && test -f "$p/compose.yaml" || exit 1
    mkdir "$stage/old/$p"
    chmod -R a+rX "$stage/$p/src"
    docker compose --project-directory "$PWD/$p" -f "$stage/$p/compose.yaml" config -q
done
# Build candidates separately so the running image tags survive a failed build.
rec=athena-recorder-recorder
web=athena-monitor-web
val=athena-validation
old_val=$(docker inspect -f '{{.Image}}' "$(compose worker ps -q validation)")
old_rec=$(docker inspect -f '{{.Image}}' athena-recorder-recorder-1)
old_web=$(docker inspect -f '{{.Image}}' athena-monitor-web-1)
docker build --label "org.opencontainers.image.revision=$revision" -t "$rec:$revision" "$stage/recorder/src"
docker build --label "org.opencontainers.image.revision=$revision" --build-arg "RECORDER=$rec:$revision" \
    -f "$stage/worker/src/Dockerfile.validation" -t "$val:$revision" "$stage/worker/src"
docker run --rm --network none --read-only --tmpfs /tmp --user 1000:1000 --entrypoint python \
    "$val:$revision" -B -c 'from research.finbert import FinBERT; import paper.validation; assert FinBERT().score(["Profits rose sharply"])[0] > 0'
docker build --label "org.opencontainers.image.revision=$revision" -t "$web:$revision" "$stage/monitor/src"
docker run --rm --network none --entrypoint python "$rec:$revision" -B -c 'import scripts.nifty_session, scripts.indmoney_service, paper.worker, paper.validation'
docker run --rm --network none "$web:$revision" python -B -c 'import lab'
guard "$stage"

recreate() {
    for p in "${projects[@]}"; do
        compose "$p" up -d --no-build --force-recreate --wait --wait-timeout 120 || return 1
    done
}

rollback() {
    trap - ERR HUP INT TERM
    compose recorder rm -sf indmoney || true
    echo "Deployment failed. Restoring previous source and images."
    for p in "${projects[@]}"; do
        for item in src compose.yaml; do
            if [[ -e "$stage/old/$p/$item" ]]; then
                if [[ -e "$p/$item" ]]; then mv "$p/$item" "$stage/$p/$item"; fi
                mv "$stage/old/$p/$item" "$p/$item"
            fi
        done
    done
    docker tag "$old_rec" "$rec:latest"
    docker tag "$old_val" "$val:latest"
    docker tag "$old_web" "$web:latest"
    recreate || echo "Rollback incomplete. Inspect Compose status immediately."
    exit 1
}
trap rollback ERR HUP INT TERM
for p in "${projects[@]}"; do
    for item in src compose.yaml; do
        mv "$p/$item" "$stage/old/$p/$item"
        mv "$stage/$p/$item" "$p/$item"
    done
done
docker tag "$rec:$revision" "$rec:latest"
docker tag "$val:$revision" "$val:latest"
docker tag "$web:$revision" "$web:latest"
recreate
compose recorder exec -T recorder grep -q '^Standby' /tmp/status
compose monitor exec -T web python -B -c 'import app; assert app.ACCESS and app.REPORTS.is_dir() and app.portfolio()["worker"]["mode"]=="pause"'
for path in / /api/paper /api/reconciliation /api/operations; do
    code=$(curl --max-time 10 -sS -o /dev/null -w '%{http_code}' -H 'Host: athena.s7labs.dev' "http://127.0.0.1:3100$path")
    test "$code" = 401
done
guard "$stage/old"
compose worker exec -T validation python -B - "$revision" <<'PY'
import json, sys
from datetime import datetime, timezone
from pathlib import Path
target = Path("/reports/deployment.json")
temp = target.with_suffix(".tmp")
temp.write_text(json.dumps(dict(revision=sys.argv[1], verified_at=datetime.now(timezone.utc).isoformat())))
temp.replace(target)
PY
trap - ERR HUP INT TERM
echo "Verified release $revision. Paper worker paused."
