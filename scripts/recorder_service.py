"""Home-server entrypoint. Secrets are read from private mounts, not image layers."""
import json
import logging
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path


def configure():
    for key in ("GROWW_API_KEY", "GROWW_TOTP_SECRET"):
        os.environ[key] = Path("/run/secrets", key).read_text().strip()
    password = Path("/run/db-password").read_text().strip()
    os.environ["DATABASE_URL"] = f"postgresql+psycopg2://athena:{password}@db:5432/athena_market"


def run():
    # SDK writes its instrument cache and short-lived feed credentials beside its code.
    from importlib.util import find_spec
    from shutil import copytree
    import tempfile
    runtime = Path(tempfile.mkdtemp())
    copytree(Path(find_spec("growwapi").origin).parent, runtime / "growwapi")
    sys.path.insert(0, str(runtime))
    configure()
    from sqlalchemy import text
    from data_platform.storage.db import engine
    from data_platform.storage.models import IndexAnomaly
    from data_platform.groww_client import GrowwClient, IST, WARMUP
    from research.replay import session_bounds
    from research.quotes import recording_end
    from scripts.nifty_session import main

    if GrowwClient().mock_mode:
        raise RuntimeError("mock disabled")
    # Standalone recorder images do not bundle Alembic. Prepare before market open.
    IndexAnomaly.__table__.create(engine, checkfirst=True)
    with engine.connect() as conn:
        for table in ("index_samples", "index_anomalies", "instrument_versions", "quote_samples"):
            conn.execute(text(f"select id from {table} limit 0"))
        print("Connected to migrated market tables; mock mode disabled")
    calendar = json.loads(Path("config/sessions.json").read_text())
    if "--check" in sys.argv:
        client = GrowwClient()
        client._ensure_session()
        frame = client._api.get_all_instruments()
        rows = frame[(frame.underlying_symbol == "NIFTY") & (frame.exchange == "NSE")]
        if not {"CE", "PE"} <= set(rows.instrument_type):
            raise ValueError("missing options")
        print("Groww login and NIFTY CE/PE instrument discovery passed")
        return

    while True:
        if Path("/heartbeat").is_dir():
            Path("/heartbeat/pulse").touch()
        now = datetime.now(timezone.utc)
        today = now.astimezone(IST).date().isoformat()
        if today in calendar:
            start, end = session_bounds(today, calendar)
            if start - WARMUP <= now < recording_end(today, calendar, end):
                print("Preparing recorder", today, now.isoformat())
                sys.argv = ["nifty_session", "record", today]
                main()
                return
        future = [day for day in sorted(calendar) if session_bounds(day, calendar)[0] > now]
        status = "Standby; next session " + future[0] if future else "Calendar exhausted; recording disabled"
        if not Path("/tmp/status").exists() or Path("/tmp/status").read_text() != status:
            print(status)
        Path("/tmp/status").write_text(status)
        time.sleep(5)


if __name__ == "__main__":
    logging.disable(logging.CRITICAL)
    try:
        run()
    except Exception as exc:
        print("Recorder failed:", type(exc).__name__, flush=True)
        time.sleep(30)
        sys.exit(1)
