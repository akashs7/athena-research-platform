"""Research-only publisher feeds. Only operator-configured full-text RSS sources are read."""
import json
import math
import os
import re
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from hashlib import sha256
from html.parser import HTMLParser
from urllib.parse import urlsplit
from xml.etree import ElementTree

import requests
from sqlalchemy import insert, select

from data_platform.storage.models import ArticleVersion
from research.finbert import MODEL, REVISION

UTC = timezone.utc
LIMIT = 4_000_000


class Text(HTMLParser):
    def __init__(self):
        super().__init__()
        self.parts = []
        self.skip = False

    def handle_starttag(self, tag, attrs):
        if tag in ("style", "script"):
            self.skip = True
        if tag in ("p", "br", "div", "li", "h2"):
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag in ("style", "script"):
            self.skip = False
        if tag in ("p", "div", "li", "h2"):
            self.parts.append("\n")

    def handle_data(self, data):
        if not self.skip:
            self.parts.append(data)


def plain(html):
    parser = Text()
    parser.feed(html or "")
    parser.close()
    return "\n".join(" ".join(line.split()) for line in "".join(parser.parts).splitlines() if line.strip())


def digest(value):
    return sha256(value.encode()).hexdigest()


def fetch(url):
    parts = urlsplit(url)
    if parts.scheme != "https" or not parts.hostname or parts.username or parts.password:
        raise ValueError("Expected an approved HTTPS feed")
    with requests.get(url, timeout=(4, 8), stream=True, allow_redirects=False) as response:
        if response.status_code != 200:
            raise ValueError("Feed unavailable")
        data = bytearray()
        for block in response.iter_content(65536):
            data.extend(block)
            if len(data) > LIMIT:
                raise ValueError("Feed too large")
        return bytes(data)


def parse_feed(publisher, raw, now):
    root = ElementTree.fromstring(raw)
    if root.find("channel") is None:
        raise ValueError("Expected RSS 2.0")
    for item in root.findall("./channel/item"):
        title = (item.findtext("title") or "").strip()
        url = (item.findtext("link") or "").strip()
        if not re.search(r"\bnifty\b", title, re.I) or not url.startswith(("https://", "http://")):
            continue
        try:
            published = parsedate_to_datetime(item.findtext("pubDate") or "")
        except (TypeError, ValueError, OverflowError):
            continue
        if not published.tzinfo or not now-timedelta(hours=24) <= published <= now:
            continue
        body = plain(item.findtext("{http://purl.org/rss/1.0/modules/content/}encoded"))
        summary = plain(item.findtext("description"))
        status = "full" if body else "summary_only" if summary else "headline_only"
        yield dict(story_id=digest(publisher+"\n"+url), publisher=publisher, url=url,
                   published=published.astimezone(UTC).isoformat(), title=title,
                   retrieved_at=now.isoformat(), summary=summary or None, body=body or None,
                   content_hash=digest(body) if body else None, status=status,
                   version=digest(json.dumps([title, summary, body, published.isoformat()])),
                   reason=None if body else "missing_content_encoded")


def score_version(article, model):
    row = dict(article, model=MODEL, revision=REVISION)
    try:
        headline, = model.score([article["title"]])
        if not -1 <= headline <= 1:
            raise ValueError("Invalid headline score")
        row.update(headline=headline, headline_at=datetime.now(UTC).isoformat())
        if article["body"]:
            parts = model.passages(article["body"])
            if not parts or any(not -1 <= p["score"] <= 1 or p["tokens"] <= 0 for p in parts):
                raise ValueError("Invalid passage scores")
            score = sum(p["tokens"]*p["score"] for p in parts)/sum(p["tokens"] for p in parts)
            row.update(passages=parts, aggregation="token_weighted_mean", content=score,
                       content_at=datetime.now(UTC).isoformat(), divergence=score-headline,
                       opposite=score*headline < 0)
    except Exception as exc:
        row["score_error"] = type(exc).__name__
    return row


def capture_articles(market, day, model):
    feeds = json.loads(os.getenv("ATHENA_ARTICLE_FEEDS") or "{}")
    if not feeds:
        return
    table = ArticleVersion.__table__
    date = datetime.fromisoformat(day).date()
    table.create(market, checkfirst=True)
    with market.connect() as conn:
        previous = {p["story_id"]: p for p in conn.scalars(select(table.c.payload)
            .where(table.c.trading_day == date).order_by(table.c.observed_at))}
    for publisher, url in feeds.items():
        try:
            raw = fetch(url)
            seen = set()
            for item in parse_feed(publisher, raw, datetime.now(UTC)):
                key = item["story_id"]
                if key in seen:
                    continue
                seen.add(key)
                old = previous.get(key, {})
                if old.get("version") == item["version"] and old.get("revision") == REVISION and not old.get("score_error"):
                    continue
                payload = score_version(item, model)
                with market.begin() as conn:
                    conn.execute(insert(table).values(trading_day=date, story_id=key,
                        observed_at=datetime.now(UTC), payload=payload))
        except Exception as exc:
            print("Article feed unavailable", publisher, type(exc).__name__, flush=True)


def paired_scores(versions, now):
    """Each latest visible story gets one vote. Collapse identical syndicated bodies."""
    latest = {}
    for available, item in versions:
        if available <= now and (item["story_id"] not in latest or available > latest[item["story_id"]][0]):
            latest[item["story_id"]] = (available, item)
    unique = {}
    for _, item in sorted(latest.values(), key=lambda pair: (pair[0], pair[1]["story_id"])):
        published = datetime.fromisoformat(item["published"])
        if (item["status"] != "full" or item.get("revision") != REVISION
                or not now-timedelta(hours=24) <= published <= now
                or any(not item.get(k) or datetime.fromisoformat(item[k]) > now
                       for k in ("retrieved_at", "headline_at", "content_at"))):
            continue
        unique.setdefault(item["content_hash"], (item, math.exp(-(now-published).total_seconds()/43200)))
    if not unique:
        return None
    def mean(field):
        return sum(p[field]*w for p,w in unique.values())/sum(w for _,w in unique.values())
    headline, content = mean("headline"), mean("content")
    return dict(headline=headline, content=content, combined=(headline+content)/2,
                divergence=content-headline)
