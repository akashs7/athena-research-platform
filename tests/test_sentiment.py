"""Tests for news RSS sentiment scoring and feature-vector wiring."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from email.utils import format_datetime

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from data_platform.features.pipeline import compute_feature_vector
from data_platform.sentiment_client import (
    FallbackSentimentClient,
    MarketAuxSentimentClient,
    NewsSentimentClient,
)
from data_platform.storage.models import Base, Candle
from research.indicators import extract_raw


def _rss(items: list[tuple[str, datetime]]) -> bytes:
    body = "".join(
        f"<item><title>{title}</title><link>https://example.com/{index}</link>"
        f"<pubDate>{format_datetime(published)}</pubDate></item>"
        for index, (title, published) in enumerate(items)
    )
    return f"<rss><channel>{body}</channel></rss>".encode()


def test_sentiment_snapshot_scores_recent_headlines(monkeypatch):
    now = datetime(2026, 7, 20, 10, 0, tzinfo=timezone.utc)
    payload = _rss(
        [
            ("Nifty stocks surge on strong growth and record gains", now - timedelta(hours=1)),
            ("Bank shares crash after weak earnings warning", now - timedelta(hours=2)),
            ("Old headline should be ignored", now - timedelta(hours=30)),
        ]
    )
    client = NewsSentimentClient(lookback_hours=24)
    monkeypatch.setattr(client, "_fetch_rss", lambda _query: payload)

    snapshot = client.get_snapshot("NIFTY", now=now)

    assert snapshot is not None
    assert snapshot["news_volume"] == 2
    assert -1.0 <= snapshot["news_sentiment"] <= 1.0
    assert snapshot["positive_count"] == 1
    assert snapshot["negative_count"] == 1
    assert len(snapshot["headlines"]) == 2


def test_sentiment_returns_none_when_no_recent_headlines(monkeypatch):
    now = datetime(2026, 7, 20, 10, 0, tzinfo=timezone.utc)
    client = NewsSentimentClient(lookback_hours=24)
    monkeypatch.setattr(
        client,
        "_fetch_rss",
        lambda _query: _rss([("Old market headline", now - timedelta(hours=30))]),
    )

    assert client.get_snapshot("BANKNIFTY", now=now) is None


def test_marketaux_uses_precalculated_entity_scores(monkeypatch):
    now = datetime(2026, 7, 20, 10, 0, tzinfo=timezone.utc)
    payload = {
        "data": [
            {
                "title": "Banks gain after strong earnings",
                "url": "https://example.com/banks-gain",
                "source": "example.com",
                "published_at": (now - timedelta(hours=1)).isoformat(),
                "entities": [
                    {"symbol": "HDFCBANK", "sentiment_score": 0.8, "match_score": 3.0},
                    {"symbol": "ICICIBANK", "sentiment_score": 0.2, "match_score": 1.0},
                ],
            },
            {
                "title": "Older negative banking story",
                "url": "https://example.com/older-story",
                "source": "example.com",
                "published_at": (now - timedelta(hours=30)).isoformat(),
                "entities": [
                    {"symbol": "HDFCBANK", "sentiment_score": -0.9, "match_score": 5.0}
                ],
            },
        ]
    }
    client = MarketAuxSentimentClient(api_token="test-token")
    monkeypatch.setattr(client, "_fetch", lambda _symbol, _now: payload)

    snapshot = client.get_snapshot("BANKNIFTY", now=now)

    assert snapshot is not None
    assert snapshot["source"] == "marketaux_entity_sentiment"
    assert snapshot["news_volume"] == 1
    assert snapshot["news_sentiment"] == pytest.approx(0.65)
    assert snapshot["positive_count"] == 1
    assert snapshot["negative_count"] == 0
    assert snapshot["headlines"][0]["provider"] == "MarketAux"
    assert snapshot["headlines"][0]["entity_count"] == 2


def test_marketaux_ignores_articles_without_entity_scores(monkeypatch):
    now = datetime(2026, 7, 20, 10, 0, tzinfo=timezone.utc)
    client = MarketAuxSentimentClient(api_token="test-token")
    monkeypatch.setattr(
        client,
        "_fetch",
        lambda _symbol, _now: {
            "data": [
                {
                    "title": "No scored entities",
                    "published_at": now.isoformat(),
                    "entities": [{"symbol": "NIFTY", "sentiment_score": None}],
                }
            ]
        },
    )

    assert client.get_snapshot("NIFTY", now=now) is None


def test_marketaux_falls_back_to_rss_when_unavailable():
    expected = {
        "news_sentiment": 0.25,
        "news_volume": 2,
        "positive_count": 1,
        "negative_count": 0,
        "neutral_count": 1,
        "headlines": [],
        "source": "google_news_rss",
    }

    class EmptyProvider:
        def get_snapshot(self, _symbol, _now=None):
            return None

    class WorkingProvider:
        def get_snapshot(self, _symbol, _now=None):
            return expected

    client = FallbackSentimentClient(EmptyProvider(), WorkingProvider())

    assert client.get_snapshot("NIFTY") == expected


def test_feature_vector_stores_and_exposes_news_sentiment():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        ts = datetime(2026, 7, 20, 9, 15, tzinfo=timezone.utc)
        session.add(
            Candle(
                ts=ts,
                symbol="NIFTY",
                interval_minutes=1,
                open=100,
                high=101,
                low=99,
                close=100,
                volume=1000,
            )
        )
        session.commit()

        feature = compute_feature_vector(
            session,
            "NIFTY",
            news_sentiment=0.42,
            news_volume=12,
        )

        assert feature is not None
        assert feature.news_sentiment == 0.42
        assert feature.news_volume == 12
        assert extract_raw(feature)["news_sentiment"] == 0.42
