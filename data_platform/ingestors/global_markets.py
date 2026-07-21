"""Global-market context ingestion: India VIX, US VIX, S&P 500 overnight
change. These are the same for every underlying symbol at a given timestamp
(unlike per-symbol candles/option chains), so this runs once per cycle, not
once per symbol -- see data_platform/scheduler/run_ingestion.py.
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone

from data_platform.global_markets_client import GlobalMarketsClient
from data_platform.storage.db import get_session
from data_platform.storage.models import GlobalMarketSnapshot

logger = logging.getLogger(__name__)


def ingest_global_markets(client: GlobalMarketsClient) -> dict:
    """Fetches the latest global-market snapshot, persists one row per
    indicator, and returns the aggregate dict for the feature pipeline."""
    snapshot = client.get_snapshot()
    now = datetime.now(timezone.utc).replace(second=0, microsecond=0)

    with get_session() as session:
        for indicator, value in snapshot.items():
            if value is None:
                continue
            existing = session.query(GlobalMarketSnapshot).filter_by(ts=now, indicator=indicator).one_or_none()
            if existing is None:
                session.add(GlobalMarketSnapshot(ts=now, indicator=indicator, value=value))
            else:
                existing.value = value

    logger.info("Global markets: wrote snapshot %s", snapshot)
    return snapshot
