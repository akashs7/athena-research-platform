import json
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from sqlalchemy import create_engine, select
from monitor.analytics import performance
from paper.broker import Broker, Book, Rules, events
from paper.readiness import assess
from paper import worker as w
from data_platform.storage.models import Base

NOW = datetime(2026,12,28,4,tzinfo=timezone.utc)


def test_regular_sessions():
    cal = json.loads(Path("config/sessions.json").read_text())
    days = [date.fromisoformat(d) for d in cal if d.startswith("2027")]
    assert len(days) == 251 and all(d.weekday() < 5 for d in days)
    assert "2027-10-29" not in cal and "2027-01-26" not in cal
    assert "2027-12-31" in cal


def test_readiness():
    ticks = [(NOW-timedelta(seconds=n), NOW-timedelta(seconds=n+1)) for n in (7,4,1)]
    books = [Book("NIFTY25000"+side,side,"2026-12-29",25000,65,5,9900,9950,65,65,NOW)
             for side in ("CE","PE")]
    assert assess(NOW,25000,books,ticks,100)["ok"]
    for b,t in [(books[:1],ticks),(books,ticks[:1]),(books,ticks+ticks)]:
        assert not assess(NOW,25000,b,t,100)["ok"]
    assert not assess(NOW+timedelta(seconds=15),25000,books,ticks,100)["ok"]


def test_paused_day_reports_outage_without_trading():
    db = create_engine("sqlite://")
    market = create_engine("sqlite://")
    Base.metadata.create_all(market)
    w.initialize(db)
    broker = Broker(db,w.ACCOUNT,Rules(),simulated=False)
    cal = {"2026-12-28":["09:15","15:30"]}
    with db.begin() as conn:
        conn.execute(events.insert().values(account=w.ACCOUNT,at=(NOW-timedelta(days=1)).isoformat(),
                      action="OPEN",reason="test",details={},state=broker.state))
        for offset in (0,3,6):
            info = w.cycle(conn,market,NOW+timedelta(seconds=offset),cal)
            assert info["mode"]=="pause" and not info["feed"]["ok"]
        w.cycle(conn,market,NOW+timedelta(hours=7),cal)
        report=conn.scalar(select(w.reports.c.summary))
        assert report["coverage"]["incidents"]==1 and report["coverage"]["samples"]==3
        assert not report["actions"]
        assert len(conn.execute(select(events)).all()) == 1


def test_performance():
    assert performance([])["win_rate"] is None
    rows=[]
    for i,pnl in enumerate([600,-200,-100]):
        start=NOW+timedelta(minutes=30*i)
        details=dict(symbol="NIFTY25000CE",pnl=pnl)
        rows.extend([(start.isoformat(),"BUY",details),((start+timedelta(minutes=12)).isoformat(),"SELL",details)])
    stats=performance(rows)
    assert stats["profit_factor"]==2 and stats["loss_streak"]==2
    assert stats["expectancy"]==100 and stats["minutes"]==12
    assert stats["groups"]["CE"]["net"]==300
