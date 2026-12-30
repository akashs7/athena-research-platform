from datetime import timedelta
from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from config.settings import settings
from data_platform.storage.models import Base, InstrumentVersion, ModelWeightSnapshot, QuoteSample
from research.replay import MINUTE, quality, replay, session_bounds, store, store_index
from research.signal_model import SignalModel

DAY = "2026-12-28"
CAL = {DAY: ["09:15", "15:30"]}
START, END = session_bounds(DAY, CAL)


@pytest.fixture
def db():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        yield session


def sample(db, minute, side="CE", simulated=True, tick=.05):
    at = START + minute * MINUTE + timedelta(seconds=57)
    ts = int(at.timestamp()*1000)
    terms = dict(symbol="NIFTY"+side, token=side, source="fixture", side=side,
                 expiry="2026-12-29", strike=25000, lot=65, tick=tick)
    book = dict(tsInMillis=str(ts), buyBook={"1": dict(price=90, qty=65)},
                sellBook={"1": dict(price=91, qty=130)})
    store(db, terms, at, book, simulated=simulated)
    store_index(db, "fixture", at-timedelta(seconds=3), dict(tsInMillis=ts-3000, value=25000+minute%80), simulated=simulated)
    store_index(db, "fixture", at, dict(tsInMillis=ts, value=25000+minute%80), simulated=simulated)


def test_replay_full_session_and_gap(db):
    for minute in range(375):
        sample(db, minute)
        if minute != 110:
            sample(db, minute, "PE")
    db.commit()
    def run():
        return list(replay(db, DAY, CAL, "fixture", simulated=True))
    first = run()
    assert len(first) == 375
    assert first[110]["score"] is not None
    assert not first[111]["pairs"] and first[111]["score"] is None
    assert not any(r["eligible"] for r in first)
    sample(db, 376)
    assert first == run()
    assert not any(r["pairs"] for r in replay(db, DAY, CAL, "fixture"))


def test_idempotence_and_versions(db):
    sample(db, 1)
    sample(db, 1)
    sample(db, 2, tick=.1)
    assert db.query(QuoteSample).count() == db.query(InstrumentVersion).count() == 2
    with pytest.raises(KeyError):
        session_bounds("2026-12-25", CAL)


@pytest.mark.parametrize("delay,bid,expected", [(15, 1, "stale"), (-1, 1, "future"),
                                                (0, 3, "crossed"), (0, 0, "invalid")])
def test_quality(delay, bid, expected):
    q = SimpleNamespace(event_at=START-timedelta(seconds=delay), observed_at=START,
                        bid=bid, ask=2, bid_size=65, ask_size=65)
    assert quality(q, START) == expected


def test_model_cutoff(db):
    db.add(ModelWeightSnapshot(symbol="NIFTY", created_at=END, bias=1, weights_json={},
                               feature_version=settings.feature_version, horizon_minutes=90,
                               train_score=0, n_samples=50))
    db.commit()
    assert SignalModel.load(db, "NIFTY", as_of=START).snapshot_id is None
    assert SignalModel.load(db, "NIFTY", as_of=END).snapshot_id is not None


def test_recorder_keeps_prior_strikes_and_cleans_up(monkeypatch):
    from unittest.mock import Mock
    from datetime import datetime, timezone
    import pandas as pd
    from data_platform import groww_client as broker

    client = Mock(mock_mode=False)
    feed = client._ensure_feed.return_value
    now = datetime.now(timezone.utc)
    client._api.get_all_instruments.return_value = pd.DataFrame([
        dict(underlying_symbol="NIFTY", exchange="NSE", instrument_type=side,
             trading_symbol=f"NIFTY{k}{side}", expiry_date="2099-12-31",
             exchange_token=2*k+i, strike_price=k, lot_size=65, tick_size=.05)
        for k in range(25000, 25300, 50) for i, side in enumerate(("CE", "PE"))
    ])
    feed.get_index_value.side_effect = [
        {"NSE": {"CASH": {"NIFTY": {"value": v, "tsInMillis": now.timestamp()*1000}}}}
        for v in (25000, 25250)
    ]
    feed.get_market_depth.return_value = {}
    monkeypatch.setattr(broker.time, "sleep", lambda _: None)
    stream = broker.nifty_depth_stream(client, now-MINUTE, now+MINUTE)
    assert len(next(stream)[2]) == 6
    assert len(next(stream)[2]) == 12
    stream.close()
    feed.unsubscribe_market_depth.assert_called_once()
    feed.unsubscribe_index_value.assert_called_once()


def test_live_path_rejects_gap_and_future_change(db):
    # Synthetic records in an isolated database exercise the real-mode branch.
    for minute in range(51):
        sample(db, minute, simulated=False)
        if minute != 50:
            sample(db, minute, "PE", simulated=False)
    before = list(replay(db, DAY, CAL, "fixture"))
    assert before[50]["eligible"] and not before[51]["eligible"]
    sample(db, 51, simulated=False)
    assert before[:52] == list(replay(db, DAY, CAL, "fixture"))[:52]


@pytest.mark.parametrize("offset,value,reason", [
    (-11, 1, "stale"), (1, 1, "future"), (0, 0, "nonpositive"),
    (0, "NaN", "nonfinite"), (0, "bad", "invalid_price"),
    (-13, 1, "before_open"),
])
def test_index_rejection(db, offset, value, reason):
    from unittest.mock import Mock
    from data_platform.storage.models import IndexAnomaly, IndexSample
    now = START + timedelta(seconds=12)
    event = now + timedelta(seconds=offset)
    log = Mock()
    store_index(db, "groww", now, dict(tsInMillis=event.timestamp()*1000, value=value),
                start=START, simulated=False, diagnostic=log)
    log.assert_called_once_with("index_rejected", reason=reason, observed_at=now.isoformat(),
                                event_at=event.isoformat(), age_seconds=-offset)
    assert db.query(IndexSample).count() == 0
    row = db.query(IndexAnomaly).one()
    assert row.reason == reason and row.response["NSE"]["CASH"]["NIFTY"]["value"] == value
    assert row.raw_payload is None and not row.retried


@pytest.mark.parametrize("seconds,remaining,retries", [(0, 60, 10), (15, 60, 3), (15, .1, 0)])
def test_retries_are_bounded(monkeypatch, seconds, remaining, retries):
    from unittest.mock import Mock
    from data_platform import groww_client as broker
    clock, feed, sleep = Mock(), Mock(), Mock()
    clock.now.return_value = now = START+timedelta(seconds=seconds)
    monkeypatch.setattr(broker, "datetime", clock)
    monkeypatch.setattr(broker.time, "sleep", sleep)
    feed.get_index_value.return_value = {}
    assert broker._read_index(feed, START, now+timedelta(seconds=remaining), None).spot is None
    assert feed.get_index_value.call_count == retries+1 and sleep.call_count == retries


@pytest.mark.parametrize("probe_mode", ["off", "on", "failure"])
def test_warmup_waits_and_rejects_cached_ticks(monkeypatch, probe_mode):
    from unittest.mock import Mock
    import pandas as pd
    from data_platform import groww_client as broker

    clock = Mock()
    now = START - broker.WARMUP
    clock.now.side_effect = lambda tz: now

    def advance(seconds):
        nonlocal now
        now += timedelta(seconds=seconds)

    monkeypatch.setattr(broker, "datetime", clock)
    monkeypatch.setattr(broker.time, "sleep", advance)
    client = Mock(mock_mode=False)
    client._api.get_all_instruments.return_value = pd.DataFrame([
        dict(underlying_symbol="NIFTY", exchange="NSE", instrument_type="CE",
             trading_symbol="NIFTYCE", expiry_date=DAY, exchange_token=1,
             strike_price=25000, lot_size=65, tick_size=.05)])
    feed = client._ensure_feed.return_value
    def snapshot():
        elapsed = (now-START).total_seconds()
        ts = {0: START.timestamp()*1000-1, .2: "bad"}.get(elapsed, now.timestamp()*1000)
        value = 0 if elapsed == 3 else 25000
        return {"NSE":{"CASH":{"NIFTY":dict(value=value,tsInMillis=ts)}}}

    feed.get_index_value.side_effect = snapshot
    feed.get_market_depth.return_value = None
    stages, probes = [], []

    def probe(at, spot):
        probes.append((at-START).total_seconds())
        if probe_mode == "failure":
            raise OSError("probe write failed")

    stream = broker.nifty_depth_stream(client, START, START+timedelta(seconds=9),
        index_probe=probe if probe_mode != "off" else None,
        observe_until=START+timedelta(seconds=15),
        diagnostic=lambda kind, **info: stages.append((info.get("stage", info.get("reason", kind)), now)))
    samples = list(stream)
    if probe_mode == "failure":
        stages.remove(("index_probe_disabled", START+timedelta(seconds=1)))
    assert stages[-5:] == [("index_subscribed", START-broker.WARMUP), ("sampling", START),
                           ("before_open", START), ("invalid_timestamp", START+timedelta(milliseconds=200)),
                           ("nonpositive", START+timedelta(seconds=3))]
    assert [(s[0]-START).total_seconds() for s in samples] == [.4, 3.2, 6, 9, 12]
    assert probes == {"off": [], "on": [1, 2, 4, 5, 7, 8], "failure": [1]}[probe_mode]
    assert [len(s[2]) for s in samples] == [1, 1, 1, 0, 0]
    assert feed.get_market_depth.call_count == 3
    feed.unsubscribe_market_depth.assert_called_once()
    feed.subscribe_market_depth.assert_called_once()
    feed.unsubscribe_index_value.assert_called_once()
