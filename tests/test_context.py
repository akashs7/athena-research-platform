import json
from datetime import datetime, timedelta, timezone
from io import BytesIO

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from monitor import lab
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
    assert context.Context([failed], historical=True).at(START) == {}


def test_snapshot_capture_once_per_interval(monkeypatch, tmp_path):
    now = datetime.now(timezone.utc)
    monkeypatch.setattr(context, "collect", lambda *a,**kw:sample(now))
    for _ in range(2):
        context.capture(DAY,now,now+timedelta(hours=1),tmp_path)
    assert len(json.loads((tmp_path/f"{DAY}.context.json").read_text())) == 1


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
