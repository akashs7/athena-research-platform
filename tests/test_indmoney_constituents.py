import json
from datetime import date, datetime, timedelta
from unittest.mock import MagicMock, Mock

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from data_platform.storage.models import ConstituentSnapshot, HistoricalSession
from scripts import indmoney_constituents as stocks
from scripts import indmoney_metrics as metrics


START, END = stocks.bounds(date(2026, 12, 30))


def roster():
    return dict(session="2026-12-30", source="fixture", available_at="2026-12-29T16:00:00+05:30",
                members=[dict(symbol=f"STOCK{i}", isin=f"INE{i:09}") for i in range(50)])


def test_membership_requires_preopen_evidence_and_consistent_weights():
    data = roster()
    def read():
        return stocks.read_roster(json.dumps(data).encode(), START)

    assert not read()[0]["weighted"]
    for member in data["members"]:
        member["weight_pct"] = 2
    meta, members = read()
    assert meta["weighted"] and members["STOCK0"]["weight_pct"] == 2
    data["members"][0]["weight_pct"] = 4
    with pytest.raises(ValueError, match="weight"):
        read()
    data = roster()
    data["available_at"] = (START + timedelta(seconds=1)).isoformat()
    with pytest.raises(ValueError, match="session open"):
        read()
    data = dict(roster(), session="2026-12-31")
    with pytest.raises(ValueError):
        read()
    data = roster()
    data["members"].pop()
    with pytest.raises(ValueError, match="50"):
        read()


def test_equity_mapping_rejects_missing_ambiguous_or_changed_identifiers():
    members = {"A": {"isin": "one"}, "B": {"isin": "two"}}
    a = dict(EXCH="NSE", SERIES="EQ", SYMBOL_NAME="A", ISIN="one", SECURITY_ID="11")
    b = dict(a, SYMBOL_NAME="B", ISIN="two", SECURITY_ID="12")
    for rows in ([a, dict(b, EXCH="BSE")], [a, dict(b, SERIES="BE")], [a, b, a],
                 [a, dict(b, ISIN="changed")], [a, dict(b, SECURITY_ID="11")]):
        with pytest.raises(ValueError):
            stocks.resolve_equities(members, rows)


def test_session_archives_live_and_history_separately(monkeypatch, tmp_path, capsys):
    db = create_engine("sqlite:///"+str(tmp_path/"stocks.db"))
    path = tmp_path/"roster.json"
    path.write_text(json.dumps(roster()))
    current = [START]
    clock = Mock(wraps=datetime)
    clock.now.side_effect = lambda tz: current[0]
    monkeypatch.setattr(stocks, "datetime", clock)
    monkeypatch.setattr(metrics, "datetime", clock)
    stop = Mock()
    def wait(seconds):
        current[0] += timedelta(seconds=seconds)
        return False
    stop.wait.side_effect = wait
    monkeypatch.setattr(metrics, "Event", lambda: stop)
    http = MagicMock()
    http.__enter__.return_value = http
    monkeypatch.setattr(metrics.requests, "Session", lambda: http)
    batches = []
    quote_calls = []
    def request(url, params, headers, **kwargs):
        assert headers == {"Authorization": "fixture"}
        if url.endswith("/instruments"):
            assert params == {"source": "equity"}
            csv = "EXCH,SERIES,SYMBOL_NAME,ISIN,SECURITY_ID\n" + "".join(
                f"NSE,EQ,STOCK{i},INE{i:09},{i+1}\n" for i in range(50))
            return Mock(status_code=200, content=csv.encode())
        codes = params["scrip-codes"].split(",")
        if url.endswith("/quotes/full"):
            assert len(set(codes)) == 50
            quote_calls.append(current[0])
            current[0] += timedelta(seconds=60 if len(quote_calls) == 375 else 1)
            data = {code: dict(live_price=101, prev_close=99, volume=0) for code in codes}
            if len(quote_calls) == 1:
                del data["NSE_1"]
            return Mock(status_code=200, json=lambda: dict(status="success", data=data))
        assert url.endswith("/historical/1minute") and current[0] >= END+timedelta(minutes=5)
        assert len(codes) == 5 and params["end_time"] == int(END.timestamp()*1000)
        batches.extend(codes)
        bars = [dict(ts=int(START.timestamp())+60*i, o=101, h=102, l=99, c=100, v=i)
                for i in range(375)]
        data = {code: dict(candles=bars[:374] if code == "NSE_2" else bars)
                for code in codes if code != "NSE_1"}
        return Mock(status_code=200, json=lambda: dict(success=True, data=data))
    http.get.side_effect = request
    with stocks.constituent_capture(db, "fixture", START, END, path):
        pass
    http.post.assert_not_called()
    assert len(quote_calls) == 375 and len(batches) == len(set(batches)) == 50
    with Session(db) as session:
        assert session.query(ConstituentSnapshot).count() == 374
        first = session.scalars(select(ConstituentSnapshot).order_by(ConstituentSnapshot.minute)).first()
        assert first.observed_at-first.requested_at == timedelta(seconds=1)
        assert first.snapshot["incomplete"] == ["STOCK0"]
        assert first.snapshot["quotes"]["STOCK0"]["live_price"] is None
        assert first.snapshot["quotes"]["STOCK1"]["volume"] == 0
        assert first.snapshot["quotes"]["STOCK1"]["weight_pct"] is None
        assert session.query(HistoricalSession).count() == 49
        row = session.scalars(select(HistoricalSession).where(
            HistoricalSession.instrument == "NSE-EQ-INE000000001")).one()
        assert row.audit["roster_digest"] == first.roster_digest
        assert not row.audit["eligible"] and row.audit["missing"] == 1
    report = json.loads(capsys.readouterr().out.splitlines()[-1])
    assert not report["weighted"] and report["complete"] == 373
    assert report["history_gaps"] == {"STOCK0": 375, "STOCK1": 1}
    db.dispose()
