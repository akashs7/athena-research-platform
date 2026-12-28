from datetime import timedelta

import pytest
from sqlalchemy import create_engine, inspect
from sqlalchemy.orm import Session

from data_platform.storage.models import Base
from monitor import lab
from paper.broker import Rules
from research.replay import session_bounds, store_index


def test_demo_repeatable_and_isolated(monkeypatch):
    monkeypatch.setattr(lab, "market", lambda: pytest.fail("demo touched production"))
    request = lab.Experiment(dataset="demo", hold=15, threshold=.25)
    result = lab.run(request)
    assert result == lab.run(request)
    assert result["research"] is None
    assert result["demo"] and result["coverage"]["eligible"] == 75
    assert result["rules"]["hold_minutes"] == 15 and Rules().hold_minutes == 90
    assert result["results"][1]["trades"]
    for row in result["results"]:
        assert row["fees"] == sum(f["fee"] for f in row["fills"])
        if row["trades"]:
            assert row["net"] == sum(f["pnl"] or 0 for f in row["fills"])


def test_index_only_is_not_option_performance():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    day = lab.DEMO
    schedule = {day: ["09:15","09:17"]}
    at = session_bounds(day, schedule)[0]
    with Session(engine) as session:
        for i in range(40):
            t = at+timedelta(seconds=i*3)
            store_index(session,"groww",t,dict(tsInMillis=t.timestamp()*1000,value=25000),simulated=False)
        session.commit()
        result = lab.compare(session, lab.Experiment(dataset=day), day, schedule)
    assert result["coverage"]["index"] == 2 and not result["coverage"]["eligible"]
    assert all(r["net"] is None and not r["fills"] for r in result["results"])
    assert "paper_events" not in inspect(engine).get_table_names()


def test_reject_unfinished_and_concurrent(monkeypatch):
    monkeypatch.setattr(lab, "calendar", lambda: {"2099-01-02":["09:15","15:30"]})
    with pytest.raises(lab.HTTPException) as exc:
        lab.run(lab.Experiment(dataset="2099-01-02"))
    assert exc.value.status_code == 422
    with lab.busy, pytest.raises(lab.HTTPException) as exc:
        lab.run(lab.Experiment(dataset="demo"))
    assert exc.value.status_code == 409
