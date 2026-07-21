"""Tests for the yfinance fallback in historical backfill: when Groww's
Backtesting API is forbidden (subscription plan excludes it), backfill_symbol
should switch to GlobalMarketsClient for real OHLCV history, and should only
attempt Groww once per symbol rather than retrying every chunk.
"""

from __future__ import annotations

import sys
from contextlib import contextmanager
from pathlib import Path

sys.path.append(str(Path(__file__).resolve().parents[1]))

from datetime import datetime, timezone

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from data_platform.groww_client import GrowwAPIException
from data_platform.ingestors import historical_backfill as hb
from data_platform.storage.models import Base

FIXED_TS = datetime(2020, 6, 1, 9, 15, tzinfo=timezone.utc)


def test_backfill_symbol_falls_back_to_yfinance_when_groww_forbidden(monkeypatch):
    call_log = {"groww_calls": 0, "yf_calls": 0}

    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)

    @contextmanager
    def isolated_session():
        with Session(engine) as session:
            try:
                yield session
                session.commit()
            except Exception:
                session.rollback()
                raise

    monkeypatch.setattr(hb, "get_session", isolated_session)

    class FakeGrowwClient:
        def get_historical_candles(self, *args, **kwargs):
            call_log["groww_calls"] += 1
            raise GrowwAPIException(code=403, msg="Access forbidden for this request.")

    class FakeGlobalMarketsClient:
        def get_index_historical_candles(self, symbol, start_time, end_time, interval_minutes=1):
            call_log["yf_calls"] += 1
            return [(FIXED_TS, 100.0, 101.0, 99.0, 100.5, 500.0, None)]

    monkeypatch.setattr(hb, "GlobalMarketsClient", FakeGlobalMarketsClient)

    # interval_minutes=1 -> chunk_days=30 (MAX_DAYS_PER_REQUEST); total_days=65
    # forces 3 chunk iterations, so we can confirm Groww is only tried once.
    inserted = hb.backfill_symbol(FakeGrowwClient(), "NIFTY", interval_minutes=1, total_days=65)

    assert call_log["groww_calls"] == 1
    assert call_log["yf_calls"] == 3
    assert isinstance(inserted, int)


def test_backfill_symbol_reraises_non_forbidden_groww_errors(monkeypatch):
    class FakeGrowwClient:
        def get_historical_candles(self, *args, **kwargs):
            raise GrowwAPIException(code=500, msg="Some other unrelated error.")

    monkeypatch.setattr(hb, "GlobalMarketsClient", lambda: None)  # should never be constructed

    try:
        hb.backfill_symbol(FakeGrowwClient(), "NIFTY", interval_minutes=1440, total_days=2)
        assert False, "expected GrowwAPIException to propagate"
    except GrowwAPIException:
        pass
