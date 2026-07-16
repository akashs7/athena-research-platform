"""Live market-data ingestion: keeps the Candle table current.

Rather than aggregating LTP ticks into candles ourselves (which drifts and
duplicates exchange logic), we re-pull a short recent window of authoritative
1-minute candles from Groww every cycle and upsert. Re-fetching an
overlapping window (instead of just "the latest candle") is deliberate: it
self-heals any candle missed because of a transient failure or scheduler gap.
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone

from data_platform.groww_client import GrowwClient
from data_platform.storage.db import get_session
from data_platform.storage.models import Candle

logger = logging.getLogger(__name__)

# groww_symbol format for cash/index instruments is simply "{EXCHANGE}-{TRADING_SYMBOL}".
SYMBOL_CONFIG = {
    "NIFTY": {"exchange": "NSE", "segment": "CASH", "groww_symbol": "NSE-NIFTY"},
    "BANKNIFTY": {"exchange": "NSE", "segment": "CASH", "groww_symbol": "NSE-BANKNIFTY"},
}


def ingest_recent_candles(client: GrowwClient, symbol: str, lookback_minutes: int = 15) -> int:
    cfg = SYMBOL_CONFIG[symbol]
    now = datetime.now(timezone.utc)
    start = now - timedelta(minutes=lookback_minutes)

    candles = client.get_historical_candles(
        cfg["exchange"], cfg["segment"], cfg["groww_symbol"],
        start_time=start, end_time=now, interval_minutes=1,
    )

    inserted = 0
    with get_session() as session:
        for ts, o, h, l, c, v, _oi in candles:
            existing = (
                session.query(Candle)
                .filter_by(ts=ts, symbol=symbol, interval_minutes=1)
                .one_or_none()
            )
            if existing is None:
                session.add(Candle(ts=ts, symbol=symbol, interval_minutes=1, open=o, high=h, low=l, close=c, volume=v))
                inserted += 1
    logger.info("%s: upserted %d new 1-min candle(s)", symbol, inserted)
    return inserted
