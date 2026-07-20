"""Tests for global-market context signals (India VIX, US VIX, S&P 500
overnight change): mock-mode client behavior and feature-pipeline wiring.
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.append(str(Path(__file__).resolve().parents[1]))

from datetime import datetime, timezone

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from data_platform.features.pipeline import compute_feature_vector
from data_platform.global_markets_client import GlobalMarketsClient
from data_platform.storage.models import Base, Candle, FeatureVector


def test_snapshot_has_expected_keys():
    client = GlobalMarketsClient()
    client.mock_mode = True  # force mock path -- tests must not depend on network access
    snapshot = client.get_snapshot()
    assert set(snapshot.keys()) == {"india_vix", "us_vix", "sp500_change_pct"}


def test_mock_snapshot_values_are_plausible():
    client = GlobalMarketsClient()
    client.mock_mode = True  # force mock path regardless of yfinance availability
    snapshot = client._mock_snapshot()
    assert snapshot["india_vix"] > 0
    assert snapshot["us_vix"] > 0
    assert isinstance(snapshot["sp500_change_pct"], float)


def test_index_historical_candles_mock_mode_returns_empty():
    client = GlobalMarketsClient()
    client.mock_mode = True  # force mock path -- tests must not depend on network access
    now = datetime.now(timezone.utc)
    candles = client.get_index_historical_candles("NIFTY", now, now, interval_minutes=1)
    assert candles == []


def test_index_historical_candles_rejects_unknown_symbol():
    client = GlobalMarketsClient()
    client.mock_mode = False
    now = datetime.now(timezone.utc)
    try:
        client.get_index_historical_candles("UNKNOWN", now, now, interval_minutes=1)
        assert False, "expected ValueError for unmapped symbol"
    except ValueError:
        pass


def test_compute_feature_vector_stores_global_market_fields():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        ts = datetime(2026, 1, 5, 9, 15, tzinfo=timezone.utc)
        session.add(Candle(ts=ts, symbol="NIFTY", interval_minutes=1, open=100, high=101, low=99, close=100, volume=1000))
        session.commit()

        fv = compute_feature_vector(
            session, "NIFTY", india_vix=12.5, us_vix=14.2, sp500_change_pct=-0.3
        )
        assert fv is not None
        assert fv.india_vix == 12.5
        assert fv.us_vix == 14.2
        assert fv.sp500_change_pct == -0.3


def test_compute_feature_vector_reuses_existing_row_for_same_candle_timestamp():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        ts = datetime(2026, 1, 5, 9, 15, tzinfo=timezone.utc)
        session.add(Candle(ts=ts, symbol="NIFTY", interval_minutes=1, open=100, high=101, low=99, close=100, volume=1000))
        session.commit()

        first = compute_feature_vector(session, "NIFTY", india_vix=12.5)
        session.commit()
        second = compute_feature_vector(session, "NIFTY", india_vix=99.0)
        session.commit()

        assert first is not None
        assert second is not None
        assert second.id == first.id
        assert second.india_vix == 12.5
        assert session.query(FeatureVector).count() == 1
