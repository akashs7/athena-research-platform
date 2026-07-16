"""Main ingestion entrypoint.

Invoked once per cycle by an external scheduler:
  * Locally: `python -m data_platform.scheduler.run_ingestion --loop` (sleeps
    60s between cycles) or a single `--force` run outside market hours for testing.
  * In GCP: Cloud Scheduler triggers a Cloud Run Job once a minute during
    market hours; each invocation calls run_once() and exits. This
    "invoke -> exit" shape is intentionally stateless -- no long-running
    process to babysit, and it scales to zero for free the rest of the day.
"""

from __future__ import annotations

import logging
import sys
import time
from datetime import date, datetime, time as dtime, timezone
from zoneinfo import ZoneInfo

from config.settings import settings
from data_platform.groww_client import GrowwClient
from data_platform.global_markets_client import GlobalMarketsClient
from data_platform.features.pipeline import compute_feature_vector
from data_platform.ingestors.market_data import ingest_recent_candles
from data_platform.ingestors.option_chain import ingest_option_chain
from data_platform.ingestors.global_markets import ingest_global_markets
from data_platform.storage.db import get_session, init_db
from data_platform.storage.models import IngestionRun

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
logger = logging.getLogger(__name__)

IST = ZoneInfo("Asia/Kolkata")
MARKET_OPEN = dtime(9, 15)
MARKET_CLOSE = dtime(15, 30)


def is_market_hours(now_ist: datetime | None = None) -> bool:
    now_ist = now_ist or datetime.now(IST)
    if now_ist.weekday() >= 5:  # Sat/Sun
        return False
    return MARKET_OPEN <= now_ist.time() <= MARKET_CLOSE


def _resolve_nearest_expiry(client: GrowwClient, symbol: str) -> str | None:
    expiries = client.get_expiries("NSE", symbol)
    today = date.today()
    upcoming = [e for e in expiries if date.fromisoformat(e) >= today]
    return min(upcoming) if upcoming else (expiries[0] if expiries else None)


def _record_run(source: str, fn) -> None:
    with get_session() as session:
        run = IngestionRun(source=source, started_at=datetime.now(timezone.utc), status="RUNNING")
        session.add(run)
        session.flush()
        run_id = run.id

    try:
        fn()
        status, message = "SUCCESS", None
    except Exception as exc:  # noqa: BLE001 - we want to record *any* failure
        logger.exception("Ingestion step failed: %s", source)
        status, message = "FAILED", str(exc)[:500]

    with get_session() as session:
        run = session.get(IngestionRun, run_id)
        run.status = status
        run.message = message
        run.finished_at = datetime.now(timezone.utc)


def run_once(force: bool = False) -> None:
    """One ingestion + feature-computation cycle for all configured symbols."""
    if not force and not is_market_hours():
        logger.info("Outside market hours, skipping run (use --force to override)")
        return

    init_db()
    client = GrowwClient()
    global_client = GlobalMarketsClient()

    # Global-market context (India VIX, US VIX, S&P 500 change) is the same
    # for every underlying symbol at a given timestamp, so it's fetched once
    # per cycle rather than once per symbol.
    global_features: dict = {}
    _record_run("global_markets", lambda: global_features.update(ingest_global_markets(global_client)))

    for symbol in settings.symbols:
        _record_run(f"market_data:{symbol}", lambda s=symbol: ingest_recent_candles(client, s))

        option_features: dict = {}

        def _do_options(s=symbol):
            nonlocal option_features
            expiry = _resolve_nearest_expiry(client, s)
            if expiry:
                option_features = ingest_option_chain(client, s, expiry)

        _record_run(f"option_chain:{symbol}", _do_options)

        def _do_features(s=symbol):
            with get_session() as session:
                compute_feature_vector(session, s, **option_features, **global_features)

        _record_run(f"feature_pipeline:{symbol}", _do_features)


if __name__ == "__main__":
    loop = "--loop" in sys.argv
    force = "--force" in sys.argv

    if loop:
        logger.info("Starting ingestion loop, one cycle per minute (Ctrl+C to stop)")
        while True:
            cycle_start = time.monotonic()
            run_once(force=force)
            elapsed = time.monotonic() - cycle_start
            time.sleep(max(0.0, 60.0 - elapsed))
    else:
        run_once(force=force)
