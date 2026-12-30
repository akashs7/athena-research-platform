"""Optional external inputs for Lab variants. No synthetic fallback or worker orders."""
import json
import math
import re
from datetime import datetime, timedelta, timezone
from hashlib import sha256
from importlib.metadata import version
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen
from zoneinfo import ZoneInfo

from data_platform.storage.context_store import latest, load_day, save

UTC = timezone.utc
NY = ZoneInfo("America/New_York")
TICKERS = {"us_vix": "VIX", "sp500_change_pct": "GSPC"}
KEYS = (*TICKERS, "news_sentiment")
NEWS_TTL = timedelta(minutes=20)


def previous_close(ticker, start):
    # Only earlier US calendar dates are eligible, including over holidays.
    first = int((start-timedelta(days=14)).timestamp())
    url = (f"https://query1.finance.yahoo.com/v8/finance/chart/%5E{ticker}"
           f"?interval=1d&period1={first}&period2={int(start.timestamp())}")
    with urlopen(Request(url, headers={"User-Agent": "Mozilla/5.0 AthenaResearch/1.0"}), timeout=8) as response:
        data = json.loads(response.read(2_000_000))["chart"]["result"][0]
    if data["meta"]["symbol"] != "^"+ticker or data["meta"]["dataGranularity"] != "1d":
        raise ValueError("Wrong reference series")
    closes = {}
    for ts, value in zip(data["timestamp"], data["indicators"]["quote"][0]["close"], strict=True):
        day = datetime.fromtimestamp(ts, NY).date()
        if day < start.date() and value and math.isfinite(value) and value > 0:
            closes[day] = value
    if len(closes) < 2:
        return None
    prior, last = sorted(closes)[-2:]
    if (start.date()-last).days > 5 or (last-prior).days > 5:
        return None
    return dict(day=str(last), previous_day=str(prior), close=closes[last], previous=closes[prior],
                change_pct=100*(closes[last]/closes[prior]-1))


def headlines(start, until, historical):
    from data_platform.sentiment_client import NewsSentimentClient
    client = NewsSentimentClient(48, 200)
    query = '"NIFTY" India stock market'
    if historical:
        query += f" after:{(start-timedelta(days=2)).date()} before:{(until+timedelta(days=1)).date()}"
    articles = client._parse_and_score(client._fetch_rss(query), until)
    seen = set()
    for item in articles:
        title = " ".join(item["title"].casefold().split())
        published = datetime.fromisoformat(item["published_at"])
        if not re.search(r"\bnifty\b", title) or title in seen or published > until:
            continue
        seen.add(title)
        yield dict(id=sha256(title.encode()).hexdigest(), published=item["published_at"],
                   title=item["title"], publisher=item["publisher"], url=item["link"] or None,
                   summary=item.get("summary"), score=item["score"])


def collect(start, until, historical=False, previous=None):
    snapshot = dict(markets=dict((previous or {}).get("markets", {})), news=[], errors=[])
    for key, ticker in TICKERS.items():
        if key in snapshot["markets"]:
            continue
        try:
            row = previous_close(ticker, start)
            if row:
                snapshot["markets"][key] = row
            else:
                snapshot["errors"].append(key)
        except Exception:
            snapshot["errors"].append(key)
    try:
        snapshot["news"] = list(headlines(start, until, historical))
        snapshot["news_source"] = "google_news_rss"
        snapshot["news_model"] = {"name": "vaderSentiment", "version": version("vaderSentiment"),
                                  "metric": "compound"}
        snapshot["news_status"] = "ok" if snapshot["news"] else "empty"
    except Exception as exc:
        # Keep diagnostics in the report without URLs, response bodies or titles.
        snapshot["errors"].append("news_sentiment")
        cause = exc.reason if isinstance(exc, URLError) and isinstance(exc.reason, Exception) else exc
        snapshot["news_status"] = "error"
        snapshot["news_error"] = type(cause).__name__
        if isinstance(exc, HTTPError):
            snapshot["news_http_status"] = exc.code
        transient = (exc.code in (408, 500, 502, 503, 504) and not (exc.headers or {}).get("Retry-After")
                     if isinstance(exc, HTTPError) else isinstance(exc, (URLError, TimeoutError, ConnectionError)))
        if transient and not historical and not (previous or {}).get("news_retry_due"):
            snapshot["news_retry_due"] = True
    snapshot["observed"] = datetime.now(UTC).isoformat()
    return snapshot


def capture(day, start, end, market, scorer=None):
    """Run in the validation service, outside the recorder and order loop."""
    now = datetime.now(UTC)
    if not start-timedelta(minutes=10) <= now < end:
        return
    with market.connect() as conn:
        previous = latest(conn, day)
    if previous:
        # One early retry for a transient failure, then resume normal polling.
        interval = 2 if previous.get("news_retry_due") else 10
        if now-datetime.fromisoformat(previous["observed"]) < timedelta(minutes=interval):
            return
    snapshot = collect(start, now, previous=previous)
    if scorer is not None:
        from research.finbert import enrich
        enrich(snapshot, scorer)
        # A title cannot influence decisions until inference has completed.
        snapshot["observed"] = datetime.now(UTC).isoformat()
    with market.begin() as conn:
        save(conn, day, snapshot)


class Context:
    def __init__(self, rows, historical=False):
        self.rows = rows
        self.historical = historical

    @classmethod
    def load(cls, day, start, end, historical, session):
        if historical:
            return cls([collect(start, end, historical=True)], True)
        return cls(load_day(session, day))

    def finbert_at(self, now, *, cutoff=None):
        """Use only completed same-session inference visible to a decision."""
        for row in reversed(self.rows):
            observed = datetime.fromisoformat(row["observed"])
            if observed > now or (cutoff is not None and observed > cutoff):
                continue
            if now-observed > NEWS_TTL:
                return None
            if {"news_sentiment", "finbert"}.intersection(row.get("errors", ())):
                continue
            metadata = row.get("finbert", {})
            if metadata.get("status") != "ok":
                return None
            total = weight = count = 0
            for item in row["news"]:
                published = datetime.fromisoformat(item["published"])
                if published > observed or now-published > timedelta(hours=24):
                    continue
                score = item.get("finbert_score")
                if not isinstance(score, (int, float)) or not -1 <= score <= 1:
                    return None
                w = math.exp(-(now-published).total_seconds()/43200)
                total += w*score
                weight += w
                count += 1
            if weight:
                return dict(scaled=total/weight, count=count, observed=row["observed"],
                            revision=metadata["revision"])
            return None
        return None

    def at(self, now):
        row = next((r for r in reversed(self.rows) if self.historical or
                    datetime.fromisoformat(r["observed"]) <= now), None)
        if not row:
            return {}
        values = {}
        for key, data in row["markets"].items():
            if data["day"] >= str(now.date()):
                continue
            pct = data["change_pct"]
            scaled = math.tanh(-pct/10 if key == "us_vix" else pct)
            values[key] = dict(**data, scaled=scaled, observed=row["observed"])
        reused = False
        if not self.historical:
            # A failed request says nothing about the previous news. A successful
            # empty response does, so never search past one or reset the clock.
            if "news_sentiment" in row.get("errors", ()):
                reused = True
                row = next((r for r in reversed(self.rows)
                            if datetime.fromisoformat(r["observed"]) <= now
                            and "news_sentiment" not in r.get("errors", ())), None)
            if not row or now-datetime.fromisoformat(row["observed"]) > NEWS_TTL:
                return values
        weight = total = count = 0
        for item in row["news"]:
            age = (now-datetime.fromisoformat(item["published"])).total_seconds()
            if (900 if self.historical else 0) <= age <= 86400:
                w = math.exp(-age/43200)
                total += item["score"]*w
                weight += w
                count += 1
        if weight:
            values["news_sentiment"] = dict(scaled=total/weight, count=count, observed=row["observed"],
                                            reused=reused)
        return values
