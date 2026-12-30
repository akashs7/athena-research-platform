from datetime import timedelta
from email.utils import format_datetime
import json
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from sqlalchemy import create_engine, insert, select, update
from sqlalchemy.orm import Session

from data_platform.storage.models import ArticleVersion, BrokerSnapshot, IndexSample, InstrumentVersion, QuoteSample
from monitor import lab
from research import articles
from research.article_study import fit, outcomes, predict, study, Verified
from research.finbert import REVISION
from research.replay import MINUTE, session_bounds, utc

DAY = lab.DEMO
CALENDAR = {DAY: ["09:15", "11:11"]}
START, END = session_bounds(DAY, CALENDAR)


def feed(body):
    return f"""<rss xmlns:content="http://purl.org/rss/1.0/modules/content/"><channel>
    <item><title>Nifty rallies</title><link>https://example.org/archive/1</link>
    <description>Summary only</description><pubDate>{format_datetime(START)}</pubDate>
    <content:encoded><![CDATA[{body}]]></content:encoded></item></channel></rss>""".encode()


def item():
    row, = articles.parse_feed("Example", feed("<p>Profit</p><p>Falls</p>"), START)
    return dict(row, headline=.8, content=-.4, headline_at=START.isoformat(), opposite=True,
                content_at=START.isoformat(), revision=REVISION)


def test_article_version_isolation_and_summary_fallback(monkeypatch):
    engine = create_engine("sqlite://")
    model = Mock()
    model.score.return_value = [.8]
    model.passages.return_value = [dict(tokens=3,score=-.8), dict(tokens=1,score=.4)]
    download = Mock(side_effect=[feed(""), feed("<p>X</p>"), feed("<p>X</p>"), feed("<p>Y</p>")])
    monkeypatch.setattr(articles, "fetch", download)
    monkeypatch.delenv("ATHENA_ARTICLE_FEEDS", raising=False)
    articles.capture_articles(engine, DAY, model)
    download.assert_not_called()
    monkeypatch.setenv("ATHENA_ARTICLE_FEEDS", '{"Example":"https://example.org/feed"}')
    clock = Mock(wraps=articles.datetime)
    clock.now.side_effect = [START + timedelta(seconds=n) for n in range(30)]
    monkeypatch.setattr(articles, "datetime", clock)
    for _ in range(3):
        articles.capture_articles(engine, DAY, model)
    model.passages.side_effect = RuntimeError("private")
    articles.capture_articles(engine, DAY, model)
    with Session(engine) as session:
        rows = list(session.scalars(select(ArticleVersion.payload).order_by(ArticleVersion.observed_at)))
    summary, complete, failed = rows
    assert summary["status"] == "summary_only" and "content" not in summary
    assert complete["content"] == pytest.approx(-.5) and complete["opposite"]
    assert complete["divergence"] == pytest.approx(-1.3)
    assert failed["headline"] == .8 and failed["score_error"] == "RuntimeError"
    assert "private" not in str(failed) and failed["content_hash"] != complete["content_hash"]


def test_version_visibility_and_syndication():
    first = item()
    assert first["body"] == "Profit\nFalls"
    versions = [(START, first), (START, dict(first, story_id="other")),
                (START, dict(first, story_id="third", content_hash="unique", content=.8))]
    assert articles.paired_scores(versions, START)["content"] == pytest.approx(.2)
    revised = dict(first, content=.7, content_at=(START+2*MINUTE).isoformat())
    rows = [(START, first), (START+MINUTE, revised)]
    assert articles.paired_scores(rows, START-MINUTE) is None
    assert articles.paired_scores(rows, START)["content"] == -.4
    assert articles.paired_scores(rows, START+MINUTE) is None
    assert articles.paired_scores(rows, START+2*MINUTE)["content"] == pytest.approx(.7)


def training():
    return [dict(day=f"2026-12-{i//6+1:02d}", features={"content":(-1)**i, "constant":1},
                 direction=(-1)**i) for i in range(30)]


def test_fit_and_missing_labels():
    assert fit(training()[:-1]) is None
    model = fit(training())
    assert set(model["indicators"]) == {"content"}
    score, terms = predict(model, {"content":1})
    assert score > .6 and terms["content"] > 0
    minutes = [dict(at=START+i*MINUTE, price=100+i, features={}, scores={"content":.5,"headline":-.2})
               for i in range(121)]
    labels, result = outcomes(DAY, minutes)
    assert len(labels) == 31 and result[120]["content"]["accuracy"] == 1
    assert result[120]["paired_sentiment"]["gain_pp"] == 100
    minutes[50]["price"] = None
    assert not outcomes(DAY, minutes)[0]


def test_validated_replay_only():
    engine = lab.demo_market(START, END)
    with engine.begin() as conn:
        conn.execute(update(IndexSample).values(source="groww", simulated=False))
        conn.execute(update(InstrumentVersion).values(source="groww"))
        conn.execute(update(QuoteSample).values(simulated=False))
        conn.execute(insert(ArticleVersion).values(trading_day=START.date(), story_id="test",
                                                 observed_at=START, payload=item()))
    with Session(engine) as session:
        assert study(session, DAY, CALENDAR, [])[0]["status"] == "no independent observations"
    with engine.begin() as conn:
        books = {}
        for q in conn.execute(select(QuoteSample)):
            books.setdefault(q.observed_at,{})[f"{DAY}/25000/{'CE' if q.instrument_id==1 else 'PE'}/65"] = [q.bid,q.ask]
        conn.execute(insert(BrokerSnapshot), [dict(source="indmoney", observed_at=t.observed_at,
            requested_at=t.observed_at, snapshot=dict(spot=t.price, books=books[t.observed_at]), response={})
            for t in conn.execute(select(IndexSample))])
    with Session(engine) as session:
        gate = Verified(session, START, END)
        tick = SimpleNamespace(price=25000, observed_at=START-timedelta(milliseconds=200))
        assert not gate.tick(tick, tick.observed_at)
        assert gate.tick(tick, START)
        q = session.scalars(select(QuoteSample)).first()
        terms = session.get(InstrumentVersion, q.instrument_id)
        assert gate.book(q, terms, utc(q.observed_at))
        assert not gate.book(SimpleNamespace(observed_at=q.observed_at, bid=q.bid-3, ask=q.ask+3),
                             terms, utc(q.observed_at))
        with pytest.raises(ValueError, match="precede"):
            study(session, DAY, CALENDAR, [dict(day=DAY)])
        result, _ = study(session, DAY, CALENDAR, training())
        assert result["paired"] == 66
        assert result["accuracy"][60]["paired_sentiment"]["calls"] == 6
        assert "without_content" in result["accuracy"][60]
        assert result["baseline_mean_absolute_contribution"]["news_sentiment"] > 0
        assert result["candidate"]["through"] < DAY
        assert len(result["strategy"]) == 5
        assert result["mean_absolute_contribution"]["content"] > 0
        json.dumps(result, allow_nan=False)
