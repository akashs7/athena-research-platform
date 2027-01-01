"""Dated NIFTY 50 equity observations and separate after-close candles."""
from datetime import datetime, timedelta
from hashlib import sha256
import json
import math
import re

import requests
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert

from data_platform.indmoney import LoginRejected
from data_platform.storage.models import ConstituentSnapshot, HistoricalSession
from research.replay import IST, MINUTE, UTC
from scripts.indmoney_history import archive, bounds, parse_candles
from scripts.indmoney_metrics import CAPTURE_ERRORS, background_capture


def read_roster(raw, start):
    roster = json.loads(raw)
    available = datetime.fromisoformat(roster["available_at"])
    day = start.astimezone(IST).date()
    if (roster["session"] != str(day) or not roster["source"].strip()
            or available.utcoffset() is None or available > min(start, datetime.now(UTC))):
        raise ValueError("Expected a sourced NIFTY 50 roster known by session open")
    members = {}
    isins = set()
    weights = []
    for item in roster["members"]:
        symbol, isin = item["symbol"], item["isin"]
        if (not re.fullmatch(r"[A-Z0-9&.-]+", symbol) or not re.fullmatch(r"IN[A-Z0-9]{9}[0-9]", isin)
                or symbol in members or isin in isins):
            raise ValueError("Invalid or repeated constituent")
        isins.add(isin)
        weight = item.get("weight_pct")
        if weight is not None:
            if type(weight) not in (int, float) or not 0 < weight <= 100:
                raise ValueError("Invalid constituent weight")
            weights.append(weight)
        members[symbol] = dict(isin=isin, weight_pct=weight)
    if len(members) != 50:
        raise ValueError("Expected exactly 50 NIFTY members")
    # Published percentages may be rounded to two decimals per member.
    weighted = len(weights) == 50
    if sum(weights) > 100.25 or (weighted and sum(weights) < 99.75):
        raise ValueError("Inconsistent weight percentages")
    meta = dict(session=str(day), source=roster["source"], available_at=available.isoformat(),
                weighted=weighted, roster_digest=sha256(raw).hexdigest())
    return meta, members


def resolve_equities(members, rows):
    resolved = {}
    codes = set()
    for row in rows:
        if row["EXCH"] != "NSE" or row["SERIES"] != "EQ":
            continue
        symbol = row["SYMBOL_NAME"].strip()
        if symbol not in members:
            continue
        token = row["SECURITY_ID"].strip()
        if (row["ISIN"].strip() != members[symbol]["isin"] or symbol in resolved
                or not token.isdigit() or int(token) <= 0 or int(token) in codes):
            raise ValueError("Ambiguous or mismatched NSE equity")
        codes.add(int(token))
        resolved[symbol] = dict(**members[symbol], code="NSE_"+token)
    if resolved.keys() != members.keys():
        raise ValueError("Missing NSE equity mapping")
    return resolved


def snapshot(packet, equities):
    if packet.get("status") != "success" or not isinstance(packet.get("data"), dict):
        raise ValueError("Invalid equity response")
    quotes = {}
    incomplete = []
    for symbol, member in equities.items():
        code = member["code"]
        quote = packet["data"].get(code)
        if not isinstance(quote, dict) or code in (packet.get("errors") or {}):
            quote = {}
        values = {}
        for field in ("live_price", "prev_close", "volume"):
            value = quote.get(field)
            if (type(value) not in (int, float) or not math.isfinite(value)
                    or (value < 0 if field == "volume" else value <= 0)):
                value = None
            values[field] = value
        if None in values.values():
            incomplete.append(symbol)
        quotes[symbol] = dict(**member, **values)
    return dict(quotes=quotes, incomplete=incomplete, partial=bool(incomplete))


def live(engine, client, start, end, meta, equities, stop):
    params = {"scrip-codes": ",".join(m["code"] for m in equities.values())}
    insert = pg_insert if engine.dialect.name == "postgresql" else sqlite_insert
    due = start
    while due < end and not stop.wait(max(0, (due-datetime.now(UTC)).total_seconds())):
        requested = datetime.now(UTC)
        if not start <= requested < end:
            return
        try:
            response = client.get("quotes/full", params, 4)
            observed = datetime.now(UTC)
            if not requested <= observed < end:
                print("INDmoney constituents outside session")
                return
            data = snapshot(response.json(), equities)
            with engine.begin() as conn:
                conn.execute(insert(ConstituentSnapshot).values(
                    minute=requested.replace(second=0, microsecond=0),
                    requested_at=requested, observed_at=observed, roster_digest=meta["roster_digest"],
                    snapshot=dict(**meta, **data)).on_conflict_do_nothing())
        except requests.HTTPError as exc:
            status = getattr(exc.response, "status_code", None)
            print("INDmoney constituent quote HTTP failure", status)
            if status is not None and 400 <= status < 500:
                return
        except CAPTURE_ERRORS as exc:
            print("INDmoney constituent quote failed", type(exc).__name__)
        due = datetime.now(UTC).replace(second=0, microsecond=0) + MINUTE


def history(engine, client, start, end, meta, equities, stop):
    day = start.astimezone(IST).date()
    if (start, end) != bounds(day) or datetime.now(UTC) < end:
        raise ValueError("Expected a completed regular session")
    HistoricalSession.__table__.create(engine, checkfirst=True)
    counts = {}
    symbols = sorted(equities)
    for i in range(0, len(symbols), 5):
        if stop.wait(.4):
            break
        batch = symbols[i:i+5]
        params = {"scrip-codes": ",".join(equities[s]["code"] for s in batch),
                  "start_time": int(start.timestamp()*1000), "end_time": int(end.timestamp()*1000)}
        try:
            packet = client.get("historical/1minute", params, 8).json()
        except requests.HTTPError as exc:
            status = getattr(exc.response, "status_code", None)
            print("INDmoney constituent history HTTP failure", status)
            if status is not None and 400 <= status < 500:
                break
            continue
        except (requests.RequestException, ValueError) as exc:
            print("INDmoney constituent history batch failed", type(exc).__name__)
            continue
        for symbol in batch:
            member = equities[symbol]
            try:
                outside = {}
                if member["code"] in (packet.get("errors") or {}):
                    raise ValueError("Broker reported an instrument error")
                bars = parse_candles(packet, member["code"], day, day, outside).get(day, [])
                if not bars:
                    raise ValueError("No bars")
                audit = dict(**meta, **member, symbol=symbol, eligible=False, purpose="nifty50_constituent",
                             count=len(bars), missing=375-len(bars), outside_session=sorted(outside.get(day, [])),
                             flags=[] if len(bars) == 375 else ["missing_minutes"])
                archive(engine, day, "NSE-EQ-"+member["isin"], bars, audit)
                counts[symbol] = len(bars)
            except CAPTURE_ERRORS as exc:
                print("INDmoney constituent history invalid", symbol, type(exc).__name__)
    return counts


def constituent_capture(engine, token, start, end, path):
    def collect(client, stop):
        meta, members = read_roster(path.read_bytes(), start)
        equities = resolve_equities(members, client.instruments("equity"))
        table = ConstituentSnapshot
        table.__table__.create(engine, checkfirst=True)
        query = select(table.snapshot).where(table.minute >= start, table.minute < end)
        with engine.connect() as conn:
            if conn.scalar(query.where(table.roster_digest != meta["roster_digest"]).limit(1)) is not None:
                raise ValueError("Roster changed during the session")
        print("INDmoney constituents ready", meta["session"], "weighted", meta["weighted"], flush=True)
        try:
            live(engine, client, start, end, meta, equities, stop)
        except LoginRejected:
            print("INDmoney constituent quotes denied")
        if stop.wait(max(0, (end+timedelta(minutes=5)-datetime.now(UTC)).total_seconds())):
            return
        counts = {}
        try:
            counts = history(engine, client, start, end, meta, equities, stop)
        except (LoginRejected, *CAPTURE_ERRORS) as exc:
            print("INDmoney constituent history stopped", type(exc).__name__)
        with engine.connect() as conn:
            incomplete = [len(row["incomplete"]) for row in conn.scalars(query)]
        print(json.dumps(dict(kind="indmoney_constituent_quality", session=meta["session"],
            weighted=meta["weighted"], expected=(end-start)//MINUTE, received=len(incomplete),
            complete=incomplete.count(0), incomplete_quotes=sum(incomplete),
            history_bars=sum(counts.values()), history_gaps={symbol: 375-counts.get(symbol, 0)
                for symbol in members if counts.get(symbol) != 375})), flush=True)

    return background_capture(token, end, "constituents", collect)
