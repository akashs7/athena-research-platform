from dataclasses import replace
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import create_engine, select

from paper.broker import Book, Broker, Rules, events

START = datetime(2026, 12, 28, 3, 45, tzinfo=timezone.utc)
END = START + timedelta(minutes=375)


@pytest.fixture
def engine(tmp_path):
    return create_engine("sqlite:///" + str(tmp_path / "paper.db"))


def account(engine, **kw):
    return Broker(engine, "test", Rules(**kw), simulated=True)


def step(b, seconds, score=None, **kw):
    t = START + timedelta(seconds=seconds)
    q = Book("NIFTY25000CE", "CE", "2026-12-29", 25000, 65, 5, 9950, 10000, 65, 65, t)
    return b.step(t, START, END, [replace(q, **kw)], score=score, spot=25001)


def test_round_trip_restart_and_audit(engine):
    b = account(engine)
    assert step(b, 0, .8) == "ENTRY_ORDER"
    assert step(b, 1, event=START) == "WAIT"
    assert step(b, 2) == "BUY"
    assert b.state["cash"] == 10_000_000 - 652979
    assert b.state["unrealised"] == -10155
    b = account(engine)
    assert step(b, 2) == "DUPLICATE"
    assert step(b, 5402) == "EXIT_ORDER"
    assert step(b, 5403, bid=10500, ask=10550) == "SELL"
    # (104.95 - 100.05) * 65 - 63.24 = 255.26
    assert b.state["realised"] == 25526
    assert b.state["cash"] == 10025526
    with engine.connect() as conn:
        assert len(conn.execute(select(events)).all()) == 5


@pytest.mark.parametrize("kw", [dict(capital=1000), dict(deployed=2000), dict(stop=100)])
def test_budget(engine, kw):
    assert step(account(engine, **kw), 0, .9) == "BLOCK"


def test_neutral_stale_and_liquidity(engine):
    b = account(engine)
    assert step(b, 0, .1) == "WAIT"
    assert step(b, 20, .8, event=START) == "BLOCK"
    assert step(b, 21, .8, bid=9800) == "BLOCK"
    assert step(b, 22, .8, ask_size=64) == "BLOCK"
    assert step(b, 23, -.9, symbol="NIFTY25000PE", side="PE") == "ENTRY_ORDER"
    assert step(b, 54) == "CANCEL"


def test_zero_bid_replaces_previous_quote_and_cannot_fill_exit(engine):
    from types import SimpleNamespace
    from sqlalchemy.orm import Session
    from paper.decision import inputs

    b = account(engine, hold_minutes=1)
    assert step(b, 0, .8) == "ENTRY_ORDER"
    assert step(b, 2) == "BUY"
    assert step(b, 62) == "EXIT_ORDER"
    at = START+timedelta(seconds=65)
    contract = SimpleNamespace(symbol="NIFTY25000CE", side="CE", expiry="2026-12-29",
                               strike=25000, lot=65, tick=.05)
    previous = SimpleNamespace(observed_at=at-timedelta(seconds=1), event_at=at-timedelta(seconds=1),
                               bid=99, ask=100, bid_size=65, ask_size=65)
    latest = SimpleNamespace(observed_at=at, event_at=at, bid=0, ask=.05, bid_size=0, ask_size=65)
    with Session() as s:
        _, _, books = inputs(s, at, False, [], [(previous, contract), (latest, contract)], True)
        assert not books and s.info["quality"][contract.symbol] == "no_bid"
    assert b.step(at, START, END, books) == "WAIT"
    assert b.step(END, START, END, []) == "UNRESOLVED"
    assert b.state["realised"] == 0 and b.state["position"]


def test_daily_loss_persists(engine):
    b = account(engine)
    step(b, 0, .8)
    step(b, 2)
    assert step(b, 3, bid=9000) == "EXIT_ORDER"
    assert step(b, 5, bid=9000) == "SELL"
    assert step(account(engine), 6, .8) == "BLOCK"


def test_missing_exit(engine):
    b = account(engine)
    step(b, 0, .8)
    step(b, 2)
    assert step(b, 22200) == "EXIT_ORDER"
    assert step(b, 22203, bid_size=1) == "WAIT"
    assert b.step(END, START, END, []) == "UNRESOLVED"
    assert b.state["position"] and b.state["unrealised"] is None


def test_recheck_fill_and_cutoff(engine):
    b = account(engine)
    step(b, 0, .8)
    assert step(b, 2, ask=20000, bid=19950) == "BLOCK"
    assert step(b, 21900, .9) == "BLOCK"
    assert b.state["cash"] == Rules().capital


def test_missing_limit():
    with pytest.raises(ValueError):
        Rules(deployed=None)


def test_demo_replay_and_account_protection(tmp_path, monkeypatch, capsys):
    from scripts.paper_replay import main
    monkeypatch.setenv("PAPER_DATABASE_URL", "sqlite:///" + str(tmp_path / "ledger.db"))
    monkeypatch.setattr("sys.argv", ["paper_replay", "--account", "fixture"])
    main()
    result = capsys.readouterr().out
    assert "SYNTHETIC DEMO" in result and '"cash": 9989845' in result
    assert "BUY next ask" in result and "SELL square off" in result
    with pytest.raises(SystemExit):
        main()


def test_no_scripted_live_inputs(engine):
    from paper.replay import run_session
    b = Broker(engine, "recorded", Rules(), simulated=False)
    with pytest.raises(ValueError, match="synthetic"):
        run_session(None, b, "", {}, "groww", fixture_score=.8)


def test_nse_premium_charges():
    from paper.fees import charges
    buy = charges(1_000_000, "BUY")
    assert buy == dict(brokerage=2000, exchange=350, ipft=5, sebi=1, gst=424, stamp=30, stt=0)
    assert charges(1_000_000, "SELL") == dict(buy, stamp=0, stt=1500)
