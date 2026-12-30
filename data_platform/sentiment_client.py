"""News-sentiment providers with a common auditable snapshot contract.

MarketAux is the preferred provider because it supplies entity-level sentiment
calculated from article text. Google News RSS plus local VADER title scoring is
retained as a no-key fallback for local development and provider outages.
"""

from __future__ import annotations

import json
import logging
import math
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from typing import Protocol
from urllib.parse import quote_plus, urlencode
from urllib.request import Request, urlopen
from xml.etree import ElementTree

from vaderSentiment.vaderSentiment import SentimentIntensityAnalyzer

logger = logging.getLogger(__name__)

_QUERY_BY_SYMBOL = {
    "NIFTY": 'NIFTY 50 OR "NSE Nifty" India stock market',
    "BANKNIFTY": '"Bank Nifty" OR BANKNIFTY OR "Indian banking stocks" OR "HDFC Bank" OR "ICICI Bank"',
}

_MARKETAUX_SEARCH_BY_SYMBOL = {
    "NIFTY": '"NIFTY 50" | "NSE Nifty" | "Indian stock market"',
    "BANKNIFTY": '"Bank Nifty" | BANKNIFTY | "Indian banking stocks"',
}


class SentimentProvider(Protocol):
    """Structural type implemented by every sentiment provider."""

    def get_snapshot(self, symbol: str, now: datetime | None = None) -> dict | None: ...


class MarketAuxSentimentClient:
    """Fetches MarketAux's pre-calculated entity sentiment for recent news."""

    _BASE_URL = "https://api.marketaux.com/v1/news/all"

    def __init__(
        self,
        api_token: str,
        lookback_hours: int = 24,
        max_articles: int = 3,
        domains: str = "",
    ) -> None:
        self.api_token = api_token
        self.lookback_hours = lookback_hours
        self.max_articles = max_articles
        self.domains = domains

    def get_snapshot(self, symbol: str, now: datetime | None = None) -> dict | None:
        """Return a recency/relevance-weighted aggregate of API entity scores."""
        now = now or datetime.now(timezone.utc)
        try:
            payload = self._fetch(symbol, now)
            articles = self._parse_articles(payload, now)
        except Exception:  # noqa: BLE001 - provider failure must not break ingestion
            logger.exception("MarketAux sentiment fetch failed for %s", symbol)
            return None

        if not articles:
            logger.warning("No recent MarketAux sentiment articles found for %s", symbol)
            return None

        weighted_total = 0.0
        weight_total = 0.0
        for article in articles:
            published_at = datetime.fromisoformat(article["published_at"])
            age_hours = max((now - published_at).total_seconds() / 3600, 0.0)
            weight = math.exp(-age_hours / 12.0) * article["relevance_weight"]
            weighted_total += article["score"] * weight
            weight_total += weight

        score = weighted_total / weight_total if weight_total else 0.0
        return {
            "news_sentiment": max(-1.0, min(score, 1.0)),
            "news_volume": len(articles),
            "positive_count": sum(item["score"] >= 0.05 for item in articles),
            "negative_count": sum(item["score"] <= -0.05 for item in articles),
            "neutral_count": sum(-0.05 < item["score"] < 0.05 for item in articles),
            "headlines": articles,
            "source": "marketaux_entity_sentiment",
        }

    def _fetch(self, symbol: str, now: datetime) -> dict:
        search = _MARKETAUX_SEARCH_BY_SYMBOL.get(
            symbol.upper(), f'"{symbol}" | "{symbol} stock"'
        )
        params = {
            "api_token": self.api_token,
            "search": search,
            "language": "en",
            "must_have_entities": "true",
            "group_similar": "true",
            "published_after": (now - timedelta(hours=self.lookback_hours)).strftime(
                "%Y-%m-%dT%H:%M:%S"
            ),
            "published_before": now.strftime("%Y-%m-%dT%H:%M:%S"),
            "limit": self.max_articles,
        }
        if self.domains:
            params["domains"] = self.domains
        request = Request(
            f"{self._BASE_URL}?{urlencode(params)}",
            headers={"User-Agent": "AthenaResearchPlatform/1.0"},
        )
        with urlopen(request, timeout=15) as response:  # noqa: S310 - fixed HTTPS host
            return json.loads(response.read())

    def _parse_articles(self, payload: dict, now: datetime) -> list[dict]:
        cutoff = now - timedelta(hours=self.lookback_hours)
        articles: list[dict] = []
        for item in payload.get("data", []):
            try:
                published_at = datetime.fromisoformat(
                    str(item["published_at"]).replace("Z", "+00:00")
                ).astimezone(timezone.utc)
            except (KeyError, TypeError, ValueError):
                continue
            if published_at < cutoff or published_at > now + timedelta(minutes=5):
                continue

            scored_entities = []
            for entity in item.get("entities") or []:
                score = entity.get("sentiment_score")
                if not isinstance(score, (int, float)):
                    continue
                match_score = entity.get("match_score")
                weight = float(match_score) if isinstance(match_score, (int, float)) else 1.0
                scored_entities.append((max(-1.0, min(float(score), 1.0)), max(weight, 0.01)))
            if not scored_entities:
                continue

            relevance_total = sum(weight for _, weight in scored_entities)
            article_score = sum(score * weight for score, weight in scored_entities) / relevance_total
            articles.append(
                {
                    "title": str(item.get("title") or "Untitled article"),
                    "link": str(item.get("url") or ""),
                    "published_at": published_at.isoformat(),
                    "score": article_score,
                    "publisher": str(item.get("source") or "unknown"),
                    "provider": "MarketAux",
                    "entity_count": len(scored_entities),
                    "relevance_weight": relevance_total,
                }
            )
        return articles


class FallbackSentimentClient:
    """Uses a preferred provider and falls back when it has no usable result."""

    def __init__(self, primary: SentimentProvider, fallback: SentimentProvider) -> None:
        self.primary = primary
        self.fallback = fallback

    def get_snapshot(self, symbol: str, now: datetime | None = None) -> dict | None:
        return self.primary.get_snapshot(symbol, now) or self.fallback.get_snapshot(symbol, now)


class NewsSentimentClient:
    """Fetches recent headlines and computes a recency-weighted score."""

    def __init__(self, lookback_hours: int = 24, max_headlines: int = 50) -> None:
        self.lookback_hours = lookback_hours
        self.max_headlines = max_headlines
        self._analyzer = SentimentIntensityAnalyzer()

    def get_snapshot(self, symbol: str, now: datetime | None = None) -> dict | None:
        """Return aggregate sentiment plus scored headlines, or None if no
        recent headlines are available. Score is bounded to [-1, 1]."""
        now = now or datetime.now(timezone.utc)
        query = _QUERY_BY_SYMBOL.get(symbol.upper(), f"{symbol} India stock market")
        try:
            xml_payload = self._fetch_rss(query)
            headlines = self._parse_and_score(xml_payload, now)
        except Exception:  # noqa: BLE001 - external feed must not break the cycle
            logger.exception("News sentiment fetch failed for %s", symbol)
            return None

        if not headlines:
            logger.warning("No recent news headlines found for %s", symbol)
            return None

        weighted_total = 0.0
        weight_total = 0.0
        for item in headlines:
            age_hours = max((now - datetime.fromisoformat(item["published_at"])).total_seconds() / 3600, 0.0)
            weight = math.exp(-age_hours / 12.0)
            weighted_total += item["score"] * weight
            weight_total += weight

        score = weighted_total / weight_total if weight_total else 0.0
        return {
            "news_sentiment": max(-1.0, min(score, 1.0)),
            "news_volume": len(headlines),
            "positive_count": sum(item["score"] >= 0.05 for item in headlines),
            "negative_count": sum(item["score"] <= -0.05 for item in headlines),
            "neutral_count": sum(-0.05 < item["score"] < 0.05 for item in headlines),
            "headlines": headlines,
            "source": "google_news_rss",
        }

    def _fetch_rss(self, query: str) -> bytes:
        url = (
            "https://news.google.com/rss/search?"
            f"q={quote_plus(query)}&hl=en-IN&gl=IN&ceid=IN:en"
        )
        request = Request(url, headers={"User-Agent": "AthenaResearchPlatform/1.0"})
        with urlopen(request, timeout=15) as response:  # noqa: S310 - fixed HTTPS host
            return response.read()

    def _parse_and_score(self, xml_payload: bytes, now: datetime) -> list[dict]:
        cutoff = now - timedelta(hours=self.lookback_hours)
        root = ElementTree.fromstring(xml_payload)
        headlines: list[dict] = []

        for item in root.findall("./channel/item"):
            title = (item.findtext("title") or "").strip()
            link = (item.findtext("link") or "").strip()
            published_raw = (item.findtext("pubDate") or "").strip()
            if not title or not published_raw:
                continue
            try:
                published_at = parsedate_to_datetime(published_raw)
            except (TypeError, ValueError, OverflowError):
                # One malformed item must not discard the other headlines.
                continue
            if published_at.tzinfo is None:
                published_at = published_at.replace(tzinfo=timezone.utc)
            published_at = published_at.astimezone(timezone.utc)
            if published_at < cutoff or published_at > now + timedelta(minutes=5):
                continue

            headlines.append(
                {
                    "title": title,
                    "link": link,
                    "summary": (item.findtext("description") or "").strip() or None,
                    "publisher": (item.findtext("source") or "").strip() or None,
                    "published_at": published_at.isoformat(),
                    "score": self._analyzer.polarity_scores(title)["compound"],
                }
            )
            if len(headlines) >= self.max_headlines:
                break

        return headlines
