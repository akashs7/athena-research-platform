import json
from datetime import datetime, timedelta, timezone
from io import BytesIO

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from monitor import lab
from data_platform.storage import context_store
from research import context
from research.replay import session_bounds

DAY = "2026-12-29"
SCHEDULE = {DAY: ["09:15", "09:17"]}
START, END = session_bounds(DAY, SCHEDULE)


def sample(at):
    return dict(observed=at.isoformat(), markets={
        "us_vix": dict(day="2026-12-28", change_pct=5, close=15),
        "sp500_change_pct": dict(day="2026-12-28", change_pct=1, close=7400)},
        news=[dict(published=(START+timedelta(minutes=minutes)).isoformat(), score=score)
              for minutes,score in [(-1441,1),(-30,.6),(-2,-.2),(3,-1)]])


def test_asof_and_reconstruction_are_distinct():
    rows = [sample(START),sample(END)]
    captured = context.Context(rows)
    assert captured.at(START-timedelta(seconds=1)) == {}
    now = captured.at(START)
    assert now["us_vix"]["scaled"] < 0 < now["sp500_change_pct"]["scaled"]
    assert now["news_sentiment"]["count"] == 2
    assert now["news_sentiment"]["observed"] == START.isoformat()
    assert "news_sentiment" not in captured.at(END+timedelta(minutes=21))
    restored = context.Context([sample(END)], historical=True).at(START)
    assert restored["news_sentiment"]["count"] == 1
    assert restored["news_sentiment"]["scaled"] == pytest.approx(.6)


def test_only_prior_us_closes_and_no_mock(monkeypatch):
    dates = [datetime(2026,12,i,15,tzinfo=timezone.utc).timestamp() for i in [24,25,28,29]]
    data = dict(meta=dict(symbol="^GSPC",dataGranularity="1d"), timestamp=dates,
                indicators={"quote":[{"close":[100,None,101,110]}]})
    monkeypatch.setattr(context, "urlopen", lambda *args, **kwargs:
                        BytesIO(json.dumps({"chart":{"result":[data]}}).encode()))
    row = context.previous_close("GSPC", START)
    assert row["day"] == "2026-12-28" and row["change_pct"] == pytest.approx(1)
    assert context.previous_close("GSPC", START+timedelta(days=10)) is None
    monkeypatch.setattr(context, "previous_close", lambda *a:None)
    monkeypatch.setattr(context, "headlines", lambda *a:(_ for _ in ()).throw(TimeoutError()))
    failed = context.collect(START, END)
    assert set(failed["errors"]) == set(context.KEYS)
    assert failed["news_error"] == "TimeoutError" and failed["news_retry_due"]
    assert context.Context([failed], historical=True).at(START) == {}


def test_news_failure_never_resets_age_or_uses_later_news():
    minute = timedelta(minutes=1)
    failed = dict(sample(START+10*minute), news=[], errors=["news_sentiment"])
    second = dict(failed, observed=(START+18*minute).isoformat())
    rows = [sample(START), failed, second, sample(START+25*minute)]
    ctx = context.Context(rows)
    news = ctx.at(START+20*minute)["news_sentiment"]
    assert news["reused"] and news["observed"] == START.isoformat()
    assert "news_sentiment" not in ctx.at(START+21*minute)
    assert not ctx.at(START+25*minute)["news_sentiment"]["reused"]
    assert "news_sentiment" not in context.Context([failed]).at(START+11*minute)
    empty = dict(failed, errors=[], news_status="empty")
    assert "news_sentiment" not in context.Context([rows[0], empty, second]).at(START+19*minute)


@pytest.fixture
def market(tmp_path):
    engine = create_engine("sqlite://")
    context_store.prepare(engine, tmp_path)
    return engine


def test_news_retry_once_and_no_sensitive_error_text(monkeypatch, market):
    from unittest.mock import Mock
    clock = Mock(wraps=datetime)
    monkeypatch.setattr(context, "datetime", clock)
    monkeypatch.setattr(context, "previous_close", lambda *a: None)
    fetch = Mock(side_effect=context.URLError(TimeoutError("private URL")))
    monkeypatch.setattr(context, "headlines", fetch)
    for minutes in (0, 1, 2, 4, 11):
        clock.now.return_value = START+timedelta(minutes=minutes)
        context.capture(DAY, START, START+timedelta(hours=1), market)
    with market.connect() as conn:
        rows = context_store.load_day(conn, DAY)
    assert len(rows) == fetch.call_count == 2
    assert rows[0]["news_retry_due"] and not rows[1].get("news_retry_due")
    assert rows[1]["news_error"] == "TimeoutError" and "private" not in str(rows)
    fetch.side_effect = context.HTTPError("private", 429, "private", {}, None)
    result = context.collect(START, END)
    assert result["news_http_status"] == 429 and "news_retry_due" not in result
    assert "private" not in str(result)


def test_bad_rss_date_does_not_discard_valid_articles(monkeypatch):
    from data_platform.sentiment_client import NewsSentimentClient
    payload = b"""<rss><channel>
    <item><title>NIFTY bad date</title><pubDate>unknown</pubDate></item>
    <item><title>NIFTY rallies</title><pubDate>Tue, 29 Dec 2026 03:00:00 GMT</pubDate></item>
    </channel></rss>"""
    monkeypatch.setattr(NewsSentimentClient, "_fetch_rss", lambda *a: payload)
    assert len(list(context.headlines(START, END, False))) == 1


def test_snapshot_capture_once_per_interval(monkeypatch, market):
    now = datetime.now(timezone.utc)
    monkeypatch.setattr(context, "collect", lambda *a,**kw:sample(now))
    for _ in range(2):
        context.capture(DAY,now,now+timedelta(hours=1),market)
    with market.connect() as conn:
        assert context_store.load_day(conn, DAY) == [sample(now)]


def test_context_import_preserves_legacy_data_and_rejects_conflicts(market, tmp_path):
    path = tmp_path/f"{DAY}.context.json"
    rows = [sample(END), sample(START)]
    path.write_text(json.dumps(rows))
    assert context_store.prepare(market, tmp_path) == 2
    assert context_store.prepare(market, tmp_path) == 0
    with Session(market) as session:
        stored = context.Context.load(DAY, START, END, False, session)
        assert stored.rows == rows[::-1]
        assert stored.at(START) == context.Context([sample(START)]).at(START)
        assert context_store.load_day(session, "2026-12-28") == []
    path.write_text(json.dumps([sample(END+timedelta(seconds=1)), dict(rows[0], news=[])]))
    with pytest.raises(ValueError, match="Conflicting"):
        context_store.prepare(market, tmp_path)
    with market.connect() as conn:
        assert context_store.load_day(conn, DAY) == rows[::-1]


def test_full_news_object_and_point_in_time_capture(monkeypatch, market, tmp_path):
    from data_platform.sentiment_client import NewsSentimentClient
    from vaderSentiment.vaderSentiment import SentimentIntensityAnalyzer
    from unittest.mock import Mock
    clock = Mock(wraps=datetime)
    clock.now.return_value = START
    monkeypatch.setattr(context, "datetime", clock)
    monkeypatch.setattr(context, "previous_close", lambda *a: None)
    payload = b"""<rss><channel><item><title>NIFTY Gains &amp; Rallies - Example</title>
    <source>Example</source><link>https://news.google.com/articles/abc</link>
    <description>Original RSS summary</description>
    <pubDate>Tue, 29 Dec 2026 03:00:00 GMT</pubDate></item>
    <item><title>NIFTY later</title><pubDate>Tue, 29 Dec 2026 03:46:00 GMT</pubDate></item>
    </channel></rss>"""
    monkeypatch.setattr(NewsSentimentClient, "_fetch_rss", lambda *a: payload)
    model = Mock()
    model.score.return_value = [-.25]
    completed = START + timedelta(seconds=3)
    clock.now.side_effect = [START, START, completed]
    context.capture(DAY, START, END, market, model)
    with Session(market) as session:
        stored = context.Context.load(DAY, START, END, False, session)
        row, = stored.rows
        item, = row["news"]
        assert row["news_model"]["version"] and row["news_model"]["name"] == "vaderSentiment"
        assert row["observed"] == completed.isoformat()
        model.score.assert_called_once_with([item["title"]])
        assert item["finbert_score"] == -.25
        assert stored.finbert_at(START) is None
        assert stored.finbert_at(completed)["scaled"] == pytest.approx(-.25)
        assert item["title"] == "NIFTY Gains & Rallies - Example"
        assert item["summary"] == "Original RSS summary"
        assert item["publisher"] == "Example" and item["url"] == "https://news.google.com/articles/abc"
        assert item["published"] == "2026-12-29T03:00:00+00:00"
        assert item["score"] == SentimentIntensityAnalyzer().polarity_scores(item["title"])["compound"]
        assert stored.at(START-timedelta(seconds=1)) == {}
        assert stored.at(completed)["news_sentiment"]["count"] == 1
        assert not list(tmp_path.glob("*.context.json"))


def test_lab_comparison_missing_input_never_reuses_base_score(monkeypatch):
    def frames(session,*args):
        for i in range(2):
            session.info["signal"] = dict(ema20=2, ema50=1, model=None, contributions={"ema_cross":.2})
            yield START+timedelta(minutes=i), True, 25000, .197, [], dict(ok=False, checks={
                "Fresh index":True,"Index cadence":True,"Unique observations":True,"Near-ATM CE + PE":False})
    monkeypatch.setattr(lab,"frames",frames)
    monkeypatch.setattr(context.Context,"load",lambda *args:context.Context([sample(START+timedelta(seconds=1))]))
    request = lab.Experiment(dataset=DAY,variants=[dict(name="context",factors={"us_vix":1})])
    with Session(create_engine("sqlite://")) as s:
        r=lab.compare(s,request,DAY,SCHEDULE)
    variant=r["variants"][0]
    assert r["context_coverage"] == {"us_vix":1} and variant["missing_context"] == 1
    assert variant["decisions"][0]["score"] is None
    assert 0 < variant["decisions"][1]["score"] < .197
    assert r["results"][0]["decisions"][0]["score"] == .197
    with Session() as s, pytest.raises(lab.HTTPException):
        lab.compare(s,request.model_copy(update={"dataset":"demo"}),DAY,SCHEDULE)
