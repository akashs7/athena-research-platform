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


def test_variants_share_inputs_but_keep_independent_orders():
    request = lab.Experiment(dataset="demo", threshold=.10, hold=15, variants=[
        dict(name="Replica", threshold=.10, hold=15, factors={"ema_cross": 1}),
        dict(name="No indicators", threshold=.10, hold=15,
             factors=dict(ema_cross=0, macd_hist=0, adx_strength=0, rsi_centered=0)),
        dict(name="Strict", threshold=1, stop=75)])
    result = lab.run(request)
    baseline = result["results"][0]
    replica, empty, strict = result["variants"]
    assert len(result["timeline"]) == len(baseline["decisions"]) == 125
    assert replica["decisions"] == baseline["decisions"]
    assert baseline["fills"] and baseline["fills"] == replica["fills"]
    assert not empty["fills"] and not strict["fills"]
    assert strict["parameters"]["stop"] == 75 and result["rules"]["stop"] == 25000
    assert all(d["score"] is None for d in empty["decisions"][:50])
    assert all(d["score"] == 0 for d in empty["decisions"][50:])
    assert result["timeline"][49]["inputs"] == {}
    minute = result["timeline"][50]
    assert minute["books"]["CE"]["spread"] == 50
    assert minute["inputs"]["raw"]["price_vs_vwap"] is None
    assert minute["inputs"]["weights"]["ema_cross"]["weight"] == pytest.approx(1/12)
    assert minute["inputs"]["raw"]["bb_width"] > 0
    assert minute["inputs"]["raw"]["di_spread"] == minute["signal"]["technical"]["di_spread"]
    assert minute["signal"]["score"] == baseline["decisions"][50]["score"]


def test_regime_thresholds_and_bias():
    import math
    assert lab.regime({"adx": 25}, {"atr": 1, "close": 1000}) == "Trending"
    assert lab.regime({"adx": 24}, {"atr": 1, "close": 1000}) == "Sideways"
    assert lab.regime({"adx": 25}, {"atr": 1.5, "close": 1000}) == "Volatile"
    assert lab.regime({}, {}) == "Unavailable"
    assert lab.rescore({"contributions":{"ema_cross": .1, "adx_strength": .2}},
                       .25, {"ema_cross": -1, "adx_strength": 0}) == pytest.approx(math.tanh(.15))


@pytest.mark.parametrize("variants", [
    [{"name": "Weighted v1"}], [{"name":"X"}, {"name":" x "}],
    [{"name":"A", "factors":{"unknown": 1}}], [{"name":"A","factors":{"ema_cross": 6}}],
    [{"name":"A","factors":{"ema_cross":float("nan")}}], [{"name":str(i)} for i in range(7)]])
def test_variant_validation(variants):
    with pytest.raises(ValueError):
        lab.Experiment(dataset="demo", variants=variants)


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
