import json
from datetime import date, datetime, timedelta
from unittest.mock import MagicMock, Mock

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from data_platform.storage.models import ConstituentSnapshot, HistoricalSession
from research import breadth, nifty_roster
from scripts import indmoney_constituents as stocks
from scripts import indmoney_metrics as metrics


START, END = stocks.bounds(date(2026, 12, 30))


def roster():
    return dict(session="2026-12-30", source="fixture", available_at="2026-12-29T16:00:00+05:30",
                members=[dict(symbol=f"STOCK{i}", isin=f"INE{i:09}") for i in range(50)])


def test_official_download_only_for_current_session_before_open(monkeypatch, tmp_path):
    csv = "Company Name,Industry,Symbol,Series,ISIN Code\n" + "".join(
        f"Example,Bank,STOCK{i},EQ,INE{i:09}\n" for i in range(50))
    get = Mock(return_value=Mock(status_code=200, content=csv.encode()))
    monkeypatch.setattr(nifty_roster.requests, "get", get)
    clock = Mock(wraps=datetime)
    clock.now.return_value = START-timedelta(minutes=20)
    monkeypatch.setattr(nifty_roster, "datetime", clock)
    with pytest.raises(ValueError, match="pre-open"):
        nifty_roster.prepare(START-timedelta(days=1), tmp_path)
    get.assert_not_called()
    meta = nifty_roster.prepare(START, tmp_path)
    assert not meta["weighted"] and meta["available_at"] == clock.now.return_value.isoformat()
    assert (tmp_path/"nifty50-2026-12-30.csv").read_bytes() == csv.encode()
    raw = (tmp_path/"nifty50-2026-12-30.json").read_bytes()
    assert stocks.read_roster(raw, START)[0] == meta
    with pytest.raises(FileExistsError):
        nifty_roster.prepare(START, tmp_path)
    clock.now.side_effect = [START-timedelta(seconds=1), START]
    with pytest.raises(ValueError, match="arrived"):
        nifty_roster.prepare(START, tmp_path/"late")


@pytest.mark.parametrize("failure", [nifty_roster.requests.Timeout(), Mock(status_code=503)])
def test_current_nse_fallback_records_source(monkeypatch, tmp_path, failure):
    raw = ("Symbol,Series,ISIN Code\n" + "".join(
        f"STOCK{i},EQ,INE{i:09}\n" for i in range(50))).encode()
    get = Mock(side_effect=[failure, Mock(status_code=200, content=raw)])
    monkeypatch.setattr(nifty_roster.requests, "get", get)
    clock = Mock(wraps=datetime)
    clock.now.return_value = START-timedelta(minutes=10)
    monkeypatch.setattr(nifty_roster, "datetime", clock)
    meta = nifty_roster.prepare(START, tmp_path)
    get.assert_called_with(nifty_roster.NSE_CURRENT, timeout=12, allow_redirects=False)
    assert meta["source"] == nifty_roster.NSE_CURRENT + " sha256:" + nifty_roster.sha256(raw).hexdigest()
    assert (tmp_path/"nifty50-2026-12-30.csv").read_bytes() == raw


def test_roster_fallback_respects_cutoff_and_invalid_responses(monkeypatch, tmp_path):
    clock = Mock(wraps=datetime)
    monkeypatch.setattr(nifty_roster, "datetime", clock)
    before = START-timedelta(seconds=1)
    for failure in (nifty_roster.requests.Timeout(), Mock(status_code=403),
                    Mock(status_code=200, content=b"invalid")):
        get = Mock(side_effect=[failure])
        monkeypatch.setattr(nifty_roster.requests, "get", get)
        clock.now.side_effect = [before, START if isinstance(failure, nifty_roster.requests.Timeout) else before]
        with pytest.raises(ValueError):
            nifty_roster.prepare(START, tmp_path)
        assert get.call_count == 1 and not list(tmp_path.iterdir())


def test_dated_roster_rejects_late_or_mismatched_weights(tmp_path):
    archive, weights = tmp_path/"archive.csv", tmp_path/"weights.csv"
    archive.write_text("session,available_at,Symbol,Series,ISIN Code\n" + "".join(
        f"2026-12-30,2026-12-29T10:00:00Z,STOCK{i},EQ,INE{i:09}\n" for i in range(50)))
    csv = "session,available_at,Symbol,ISIN Code,weight_pct\n" + "".join(
        f"2026-12-30,2026-12-30T03:30:00Z,STOCK{i},INE{i:09},2\n" for i in range(50))
    for changed in (csv.replace("03:30", "04:30"), csv.replace("2026-12-30,", "2026-12-29,"),
                    csv.replace("INE000000000", "INE000000001")):
        weights.write_text(changed)
        with pytest.raises(ValueError):
            nifty_roster.prepare(START, tmp_path, archive=archive, weights=weights)
    weights.write_text(csv)
    meta = nifty_roster.prepare(START, tmp_path, archive=archive, weights=weights)
    assert meta["weighted"] and meta["available_at"] == "2026-12-30T03:30:00+00:00"


def test_historical_breadth_is_causal_and_stops_vwap_at_gaps():
    db = create_engine("sqlite://")
    prefix = create_engine("sqlite://")
    HistoricalSession.__table__.create(db)
    HistoricalSession.__table__.create(prefix)
    data = roster()
    for member in data["members"]:
        member["weight_pct"] = 2
    raw = json.dumps(data).encode()
    meta, members = stocks.read_roster(raw, START)
    for i, (symbol, member) in enumerate(members.items()):
        bars = [dict(ts=int(START.timestamp())+j*60, o=100, h=102, l=98,
                     c=101 if i < 30 else 99, v=10) for j in range(3) if not (i == 0 and j == 1)]
        audit = dict(**meta, **member, symbol=symbol, purpose="nifty50_constituent")
        stocks.archive(db, START.date(), "NSE-EQ-"+member["isin"], bars, audit)
        stocks.archive(prefix, START.date(), "NSE-EQ-"+member["isin"], bars[:1], audit)
    with db.connect() as conn:
        rows = breadth.report(conn, raw, START, START+timedelta(minutes=3), "historical")["rows"]
    first, gap, later = rows
    assert first["at"] == (START+timedelta(minutes=1)).isoformat()
    assert first["advance_decline_ratio"] == 1.5 and first["net_breadth"] == .2
    assert first["weighted_net_pct"] == 20 and first["above_vwap_fraction"] == .6
    assert first["top5_abs_contribution_share"] == pytest.approx(.1)
    assert gap["missing"] == ["STOCK0"] and gap["weighted_net_pct"] is None
    assert later["covered"] == 50 and later["vwap_covered"] == 49
    assert later["above_vwap_fraction"] is None
    with prefix.connect() as conn:
        assert breadth.report(conn, raw, START, START+timedelta(minutes=3), "historical")["rows"][0] == first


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
    with db.connect() as conn:
        live = breadth.report(conn, path.read_bytes(), START, END, "live")
        assert live["reference"] == "previous_close" and live["received"] == 374
        assert live["rows"][0]["at"] == (START+timedelta(seconds=1)).isoformat()
        assert live["rows"][0]["net_breadth"] is None
        assert live["rows"][1]["advances"] == 50 and live["rows"][1]["net_breadth"] == 1
        assert live["rows"][1]["weighted_net_pct"] is None
        assert live["rows"][1]["above_vwap_fraction"] is None
        reconstructed = breadth.report(conn, path.read_bytes(), START, END, "historical")
        assert reconstructed["reference"] == "session_open" and reconstructed["complete"] == 0
        assert reconstructed["rows"][0]["declines"] == 49
    db.dispose()
