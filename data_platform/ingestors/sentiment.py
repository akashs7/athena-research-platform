"""Symbol-specific news sentiment ingestion."""

from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone

from data_platform.sentiment_client import SentimentProvider
from data_platform.storage.db import get_session
from data_platform.storage.models import SentimentSnapshot

logger = logging.getLogger(__name__)


def ingest_sentiment(
    client: SentimentProvider,
    symbol: str,
    reuse_within_minutes: int = 0,
) -> dict | None:
    """Fetch, persist, and return sentiment features for one symbol."""
    if reuse_within_minutes > 0:
        with get_session() as session:
            latest = (
                session.query(SentimentSnapshot)
                .filter_by(symbol=symbol)
                .order_by(SentimentSnapshot.ts.desc())
                .first()
            )
            if latest is not None:
                latest_ts = latest.ts
                if latest_ts.tzinfo is None:
                    latest_ts = latest_ts.replace(tzinfo=timezone.utc)
                if latest_ts >= datetime.now(timezone.utc) - timedelta(minutes=reuse_within_minutes):
                    logger.info(
                        "%s sentiment: reusing %s snapshot from %s",
                        symbol,
                        latest.source,
                        latest_ts,
                    )
                    return {
                        "news_sentiment": latest.score,
                        "news_volume": latest.article_count,
                    }

    snapshot = client.get_snapshot(symbol)
    if snapshot is None:
        return None

    now = datetime.now(timezone.utc).replace(second=0, microsecond=0)
    with get_session() as session:
        existing = (
            session.query(SentimentSnapshot)
            .filter_by(ts=now, symbol=symbol, source=snapshot["source"])
            .one_or_none()
        )
        if existing is None:
            session.add(
                SentimentSnapshot(
                    ts=now,
                    symbol=symbol,
                    score=snapshot["news_sentiment"],
                    article_count=snapshot["news_volume"],
                    positive_count=snapshot["positive_count"],
                    negative_count=snapshot["negative_count"],
                    neutral_count=snapshot["neutral_count"],
                    source=snapshot["source"],
                    headlines_json=snapshot["headlines"],
                )
            )

    logger.info(
        "%s sentiment: score=%+.3f from %d recent news item(s)",
        symbol,
        snapshot["news_sentiment"],
        snapshot["news_volume"],
    )
    return {
        "news_sentiment": snapshot["news_sentiment"],
        "news_volume": snapshot["news_volume"],
    }
