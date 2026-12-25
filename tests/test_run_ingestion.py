"""Tests for manually triggering one ingestion source from the dashboard."""

from __future__ import annotations

import pytest

from data_platform.scheduler import run_ingestion as runner


def _record_immediately(source, fn):
    fn()
    return "SUCCESS", None


def test_run_source_rejects_unknown_source(monkeypatch):
    monkeypatch.setattr(runner, "init_db", lambda: None)

    with pytest.raises(ValueError, match="Unknown ingestion source"):
        runner.run_source("unknown")


def test_run_source_rejects_unconfigured_symbol(monkeypatch):
    monkeypatch.setattr(runner, "init_db", lambda: None)

    with pytest.raises(ValueError, match="Symbol must be one of"):
        runner.run_source("market_data", "UNKNOWN")


def test_run_source_routes_global_markets(monkeypatch):
    calls = []
    client = object()
    monkeypatch.setattr(runner, "init_db", lambda: None)
    monkeypatch.setattr(runner, "GlobalMarketsClient", lambda: client)
    monkeypatch.setattr(runner, "_record_run", _record_immediately)
    monkeypatch.setattr(
        runner,
        "ingest_global_markets",
        lambda received: calls.append(received),
    )

    assert runner.run_source("global_markets") == ("SUCCESS", None)
    assert calls == [client]


@pytest.mark.parametrize("token,minutes", [(None, 0), ("test-token", 10)])
def test_run_source_routes_symbol_sentiment(monkeypatch, token, minutes):
    monkeypatch.setattr(runner.settings, "marketaux_api_token", token)
    monkeypatch.setattr(runner.settings, "sentiment_refresh_minutes", 10)
    calls = []
    client = object()
    monkeypatch.setattr(runner, "init_db", lambda: None)
    monkeypatch.setattr(runner, "_build_sentiment_client", lambda: client)
    monkeypatch.setattr(runner, "_record_run", _record_immediately)

    def fake_ingest(received, symbol, reuse_within_minutes):
        calls.append((received, symbol, reuse_within_minutes))
        return {"news_sentiment": 0.2, "news_volume": 3}

    monkeypatch.setattr(runner, "ingest_sentiment", fake_ingest)

    assert runner.run_source("sentiment", "NIFTY") == ("SUCCESS", None)
    assert calls == [(client, "NIFTY", minutes)]


def test_offline_nifty_cycle(monkeypatch):
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from data_platform.storage import db
    from data_platform.storage.models import Candle, FeatureVector, IngestionRun, OptionChainSnapshot

    engine = create_engine("sqlite://")
    monkeypatch.setattr(db, "engine", engine)
    monkeypatch.setattr(db, "SessionLocal", sessionmaker(bind=engine, expire_on_commit=False))
    monkeypatch.setattr(runner.settings, "ingestion_symbols", "NIFTY")
    monkeypatch.setattr(runner.settings, "groww_api_key", None)
    monkeypatch.setattr(runner, "is_market_hours", lambda: True)
    monkeypatch.setattr(runner, "_build_sentiment_client", lambda: None)
    monkeypatch.setattr(runner, "ingest_sentiment", lambda *a, **kw: {})
    monkeypatch.setattr(runner.GlobalMarketsClient, "get_snapshot",
                        runner.GlobalMarketsClient._mock_snapshot)
    runner.run_once()
    with db.get_session() as session:
        runs = session.query(IngestionRun).all()
        assert len(runs) == 5
        assert all(r.status == "SUCCESS" for r in runs), [(r.source, r.status) for r in runs]
        assert session.query(Candle).count() > 0
        assert session.query(OptionChainSnapshot).count() > 0
        assert session.query(FeatureVector).one().symbol == "NIFTY"


def test_run_source_routes_market_data(monkeypatch):
    calls = []
    client = object()
    monkeypatch.setattr(runner, "init_db", lambda: None)
    monkeypatch.setattr(runner, "GrowwClient", lambda: client)
    monkeypatch.setattr(runner, "is_market_hours", lambda: True)
    monkeypatch.setattr(runner, "_record_run", _record_immediately)
    monkeypatch.setattr(
        runner,
        "ingest_recent_candles",
        lambda received, symbol: calls.append((received, symbol)) or 1,
    )

    assert runner.run_source("market_data", "NIFTY") == ("SUCCESS", None)
    assert calls == [(client, "NIFTY")]


def test_run_source_routes_option_chain(monkeypatch):
    calls = []
    client = object()
    monkeypatch.setattr(runner, "init_db", lambda: None)
    monkeypatch.setattr(runner, "GrowwClient", lambda: client)
    monkeypatch.setattr(runner, "_record_run", _record_immediately)
    monkeypatch.setattr(runner, "_resolve_nearest_expiry", lambda received, symbol: "2026-07-23")
    monkeypatch.setattr(
        runner,
        "ingest_option_chain",
        lambda received, symbol, expiry: calls.append((received, symbol, expiry)),
    )

    assert runner.run_source("option_chain", "NIFTY") == ("SUCCESS", None)
    assert calls == [(client, "NIFTY", "2026-07-23")]
