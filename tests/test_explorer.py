"""Exercise recorded replay routing with controlled frames and no market connection."""
from datetime import timedelta

from sqlalchemy.orm import Session

from monitor import lab
from paper.broker import Book
from paper.fees import charges
from paper.readiness import assess
from research.replay import session_bounds


def replay(monkeypatch, scores, *, gap=None, missing=(), stale=()):
    day = lab.DEMO
    schedule = {day: ["09:15", "09:35"]}
    start, end = session_bounds(day, schedule)

    def frames(session, date, calendar, source, simulated, spread):
        assert source == "groww" and not simulated
        for s in range(0, int((end-start).total_seconds()), 3):
            now = start+timedelta(seconds=s)
            spot = None if s == gap else 25000+s//60
            score = scores.get(s)
            session.info["signal"] = dict(ema20=2, ema50=1, contributions={"ema": .3}, model=None)
            bid = 9900 if s == 9 else 10400 if s >= 12 else 10000
            event = start if s in stale else now
            books = [] if s in missing else [
                Book("NIFTY"+side, side, day, 25000, 50, 5, bid, bid+10, 50, 50, event)
                for side in ("CE", "PE")]
            before = now-timedelta(seconds=3)
            check = assess(now, spot, books, [(before, before), (now, now)], spread)
            yield now, s % 60 == 0, spot, score, books, check

    monkeypatch.setattr(lab, "frames", frames)
    with Session() as session:
        return lab.compare(session, lab.Experiment(dataset=day, hold=1), day, schedule)


def test_crossings_and_exact_horizons(monkeypatch):
    result = replay(monkeypatch, {0: 0, 60: .6, 120: .7, 180: -.6, 300: .7}, gap=363)
    rows = result["research"]["signals"]
    assert [r["crossed"] for r in rows] == [False, True, False, True, False]
    assert rows[0]["moves"]["5"] == 5 and "trial" not in rows[0]
    assert rows[1]["moves"]["5"] == 5 and rows[2]["moves"]["5"] is None
    assert rows[0]["moves"]["15"] is None and rows[0]["moves"]["30"] is None
    assert rows[1]["action"] == "ENTRY_ORDER" and "trial" not in rows[1]
    assert rows[1]["contributions"] == {"ema": .3}
    assert not replay(monkeypatch, {0: .1, 60: .7}, gap=30)["research"]["signals"][1]["crossed"]


def test_independent_neutral_trials_and_delayed_quotes(monkeypatch):
    result = replay(monkeypatch, {0: -.2, 60: .2}, stale={3})
    assert result["results"][0]["trades"] == 0
    first, second = result["research"]["signals"]
    t = first["trial"]
    assert first["reason"] == "neutral or unavailable"
    assert t["symbol"] == "NIFTYPE" and second["trial"]["symbol"] == "NIFTYCE"
    assert t["entry"].endswith("03:45:06+00:00") and t["exit"].endswith("03:46:09+00:00")
    assert t["buy"] == 10015 and t["sell"] == 10395
    cost = sum(charges(10015*50, "BUY").values())
    assert t["fees"] == cost+sum(charges(10395*50, "SELL").values())
    assert t["mfe"] == t["net"] == 380*50-t["fees"]
    assert t["mae"] == -120*50-cost-sum(charges(9895*50, "SELL").values())


def test_no_inferred_fills_or_marks(monkeypatch):
    result = replay(monkeypatch, {0: .2, 60: -.8}, missing=range(6, 1200))
    first, blocked = result["research"]["signals"]
    t = first["trial"]
    assert t["status"] == "unresolved" and t["missing_marks"] > 0
    assert t["net"] is t["mae"] is t["mfe"] is None
    assert blocked["failed"] == ["Near-ATM CE + PE"]
    assert blocked["trial"]["status"] == "unfilled" and blocked["trial"]["net"] is None
    assert blocked["moves"]["5"] == 5
    cancelled = replay(monkeypatch, {0: .1}, missing={3})["research"]["signals"][0]["trial"]
    assert cancelled["status"] == "unfilled" and "entry" not in cancelled
