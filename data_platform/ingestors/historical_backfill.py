"""Bulk historical backfill of 1-minute (or other interval) candles.

Groww serves full history back to 2020, but caps how much a single
`get_historical_candles` request can return depending on the interval (see
GrowwClient.MAX_DAYS_PER_REQUEST). This module pages backwards in time in
appropriately-sized chunks until it hits the desired lookback (or 2020,
whichever is sooner).

On subscription plans that exclude the Backtesting API (see
GrowwClient.get_historical_candles's `allow_feed_fallback` docstring), Groww
raises a "forbidden" error for every chunk. Rather than repeatedly retrying
against Groww (which will keep failing), this module falls back to fetching
real OHLCV history for the symbol from Yahoo Finance instead, via
GlobalMarketsClient.get_index_historical_candles -- subject to Yahoo's own
(shorter, silently-enforced) lookback limits per interval.
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone

from data_platform.global_markets_client import GlobalMarketsClient
from data_platform.groww_client import MAX_DAYS_PER_REQUEST, GrowwAPIException, GrowwClient
from data_platform.ingestors.market_data import SYMBOL_CONFIG
from data_platform.storage.db import get_session
from data_platform.storage.models import Candle

logger = logging.getLogger(__name__)

EARLIEST_AVAILABLE = datetime(2020, 1, 1, tzinfo=timezone.utc)


def backfill_symbol(client: GrowwClient, symbol: str, interval_minutes: int = 1, total_days: int | None = None) -> int:
    cfg = SYMBOL_CONFIG[symbol]
    chunk_days = MAX_DAYS_PER_REQUEST.get(interval_minutes, 30)

    now = datetime.now(timezone.utc)
    earliest = max(now - timedelta(days=total_days), EARLIEST_AVAILABLE) if total_days else EARLIEST_AVAILABLE

    window_end = now
    total_inserted = 0
    use_yfinance_fallback = False
    yfinance_client: GlobalMarketsClient | None = None

    while window_end > earliest:
        window_start = max(window_end - timedelta(days=chunk_days), earliest)

        if not use_yfinance_fallback:
            try:
                candles = client.get_historical_candles(
                    cfg["exchange"], cfg["segment"], cfg["groww_symbol"],
                    start_time=window_start, end_time=window_end, interval_minutes=interval_minutes,
                    allow_feed_fallback=False,
                )
            except GrowwAPIException as exc:
                if "forbidden" not in str(exc).lower():
                    raise
                logger.warning(
                    "%s: Groww Backtesting API forbidden for this account's subscription "
                    "plan -- switching to Yahoo Finance for the remainder of this backfill "
                    "(shorter lookback, subject to Yahoo's own per-interval limits).",
                    symbol,
                )
                use_yfinance_fallback = True
                yfinance_client = GlobalMarketsClient()

        if use_yfinance_fallback:
            assert yfinance_client is not None
            candles = yfinance_client.get_index_historical_candles(
                symbol, start_time=window_start, end_time=window_end, interval_minutes=interval_minutes,
            )

        with get_session() as session:
            for ts, o, h, l, c, v, _oi in candles:
                exists = (
                    session.query(Candle)
                    .filter_by(ts=ts, symbol=symbol, interval_minutes=interval_minutes)
                    .one_or_none()
                )
                if exists is None:
                    session.add(Candle(ts=ts, symbol=symbol, interval_minutes=interval_minutes, open=o, high=h, low=l, close=c, volume=v))
                    total_inserted += 1

        logger.info(
            "%s backfill [%s -> %s]: %d candles inserted so far",
            symbol, window_start.date(), window_end.date(), total_inserted,
        )
        window_end = window_start

    return total_inserted
