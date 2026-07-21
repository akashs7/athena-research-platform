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


def test_run_source_routes_symbol_sentiment(monkeypatch):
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
    assert calls == [(client, "NIFTY", runner.settings.sentiment_refresh_minutes)]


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
