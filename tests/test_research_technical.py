"""Technical candidate units, gaps, persistence and baseline isolation."""
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import numpy as np
import pandas as pd
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from data_platform.features import technical
from data_platform.features.pipeline import compute_feature_vector, technical_vector
from data_platform.storage.models import Base, Candle, FeatureVector
from paper.decision import inputs
from research.indicators import RESEARCH_TECHNICAL, extract_raw
from research.signal_model import SignalModel

OPEN = datetime(2026, 1, 6, 3, 45, tzinfo=timezone.utc)
MINUTE = timedelta(minutes=1)


def candles(n):
    close = np.arange(100., 100.+n)
    return pd.DataFrame(dict(ts=pd.date_range(OPEN, periods=n, freq="min"),
        open=close, high=close+1, low=close-1, close=close, volume=0))


def test_eight_readings_have_expected_units():
    df = candles(31)
    values = technical.research_readings(df, (99, 115))
    assert set(values) == set(RESEARCH_TECHNICAL)
    width = 4*np.std(np.arange(111., 131.))
    assert values == pytest.approx(dict(
        atr_pct=200/130, bb_width=100*width/120.5, bb_percent_b=.5+9.5/width,
        roc_10=100*(130/120-1), di_spread=50*(1-(13/14)**30),
        efficiency_ratio=1, orb_15=100*(130/115-1),
        realized_vol_30=100*np.sqrt(np.sum(np.log(np.arange(101.,131.)/np.arange(100.,130.))**2))))
    df[["high","low","close"]] = df[["high","low","close"]].iloc[::-1].to_numpy()
    falling = technical.research_readings(df, (115,131))
    assert falling["di_spread"] == pytest.approx(-values["di_spread"])
    assert falling["efficiency_ratio"] == 1
    assert falling["orb_15"] < 0 and falling["roc_10"] < 0


def test_flat_missing_and_gapped_readings():
    flat = candles(35)
    flat[["high","low","close"]] = 125.
    v = technical.research_readings(flat, (125,125))
    assert v["bb_percent_b"] is v["di_spread"] is v["efficiency_ratio"] is None
    assert v["bb_width"] == v["atr_pct"] == v["realized_vol_30"] == v["orb_15"] == 0
    assert not any(technical.research_readings(candles(40).drop(34)).values())
    assert technical.research_readings(candles(30))["realized_vol_30"] is None
    df = candles(41)
    df.loc[40, "close"] = np.inf
    assert all(x is None for x in technical.research_readings(df).values())


def test_session_reset_and_persistence():
    df = candles(61)
    vector = technical_vector(df, "NIFTY", OPEN+61*MINUTE)
    raw = extract_raw(vector)
    assert raw["orb_15"] == pytest.approx(100*(160/115-1))
    assert raw["atr_pct"] == pytest.approx(100*vector.atr/vector.price)
    prior = df.copy()
    prior["ts"] -= timedelta(days=1)
    joined = pd.concat([prior, df.drop(3)], ignore_index=True)
    assert technical_vector(joined, "NIFTY", OPEN+61*MINUTE).research_technical["orb_15"] is None
    assert technical_vector(df[:15], "NIFTY", OPEN+15*MINUTE).research_technical["orb_15"] is None
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        session.add_all([Candle(symbol="NIFTY", interval_minutes=1, **bar)
                         for bar in df.to_dict("records")])
        session.commit()
        fv = compute_feature_vector(session, "NIFTY")
        session.commit()
        assert session.get(FeatureVector, fv.id).research_technical == vector.research_technical
    engine.dispose()


def test_late_session_opening_survives_truncation_and_later_gap():
    def calc(skip):
        ticks = []
        for i in range(350):
            if i == skip:
                continue
            at = OPEN+i*MINUTE+timedelta(seconds=58)
            ticks.append(SimpleNamespace(observed_at=at, event_at=at, price=25000+i))
        session = SimpleNamespace(info={})
        inputs(session, OPEN+350*MINUTE, True, ticks, [], True, session_start=OPEN)
        return session.info["signal"]["technical"]
    assert calc(181)["orb_15"] == pytest.approx(100*(25349/25014-1))
    assert calc(None)["orb_15"] == pytest.approx(100*(25349/25014-1))
    assert calc(4)["orb_15"] is None


def test_equal_weight_score_is_unchanged():
    fv = technical_vector(candles(61), "NIFTY", OPEN+61*MINUTE)
    model = SignalModel._default("NIFTY")
    assert len(model.weights) == 12
    before = model.score(fv)
    fv.research_technical = None
    assert model.score(fv) == before


def test_future_ticks_do_not_change_research_readings():
    def read(next_price):
        session = SimpleNamespace(info={})
        at = OPEN+60*MINUTE+timedelta(seconds=5)
        ticks = [SimpleNamespace(observed_at=t, event_at=t, price=25000+i)
                 for i in range(60) for t in [OPEN+i*MINUTE+timedelta(seconds=57)]]
        ticks.append(SimpleNamespace(observed_at=at, event_at=at, price=next_price))
        inputs(session, at, True, ticks, [], True, session_start=OPEN)
        return session.info["signal"]["technical"]
    assert read(24000) == read(26000)
