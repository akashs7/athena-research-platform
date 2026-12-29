"""Optional external inputs for Lab variants. No synthetic fallback or worker orders."""
import json
import math
import re
from datetime import datetime, timedelta, timezone
from hashlib import sha256
from pathlib import Path
from urllib.request import Request, urlopen
from zoneinfo import ZoneInfo

UTC = timezone.utc
NY = ZoneInfo("America/New_York")
TICKERS = {"us_vix": "VIX", "sp500_change_pct": "GSPC"}
KEYS = (*TICKERS, "news_sentiment")
REPORTS = Path("/reports")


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
        yield dict(id=sha256(title.encode()).hexdigest(), published=item["published_at"], score=item["score"])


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
    except Exception:
        snapshot["errors"].append("news_sentiment")
    snapshot["observed"] = datetime.now(UTC).isoformat()
    return snapshot


def capture(day, start, end, folder):
    """Run in the validation service, outside the recorder and order loop."""
    now = datetime.now(UTC)
    if not start-timedelta(minutes=10) <= now < end:
        return
    path = folder/f"{day}.context.json"
    rows = json.loads(path.read_text()) if path.exists() else []
    if rows and now-datetime.fromisoformat(rows[-1]["observed"]) < timedelta(minutes=10):
        return
    rows.append(collect(start, now, previous=rows[-1] if rows else None))
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(rows, allow_nan=False))
    tmp.replace(path)


class Context:
    def __init__(self, rows, historical=False):
        self.rows = rows
        self.historical = historical

    @classmethod
    def load(cls, day, start, end, historical):
        if historical:
            return cls([collect(start, end, historical=True)], True)
        path = REPORTS/f"{day}.context.json"
        return cls(json.loads(path.read_text()) if path.exists() else [])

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
        if not self.historical and now-datetime.fromisoformat(row["observed"]) > timedelta(minutes=20):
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
            values["news_sentiment"] = dict(scaled=total/weight, count=count, observed=row["observed"])
        return values
