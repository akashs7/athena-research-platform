"""After-hours INDmoney one-minute history. Probe by default, --store to archive."""
import argparse
from datetime import date, datetime, timedelta
from hashlib import sha256
import json
import math
import re
import time

import requests
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert

from data_platform.indmoney import Client, INDEX
from data_platform.storage.models import HistoricalSession, IndexSample
from paper.reconciliation import MAX_BPS, MIN_COVERAGE, minute, nse, reference
from research.replay import IST, UTC, MINUTE, utc

OPTION = re.compile(r"NIFTY(\d{2}[A-Z]{3}\d{2})\d+(?:CE|PE)")


def bounds(day):
    start = datetime.combine(day, datetime.min.time(), IST).replace(hour=9, minute=15)
    return start.astimezone(UTC), (start+375*MINUTE).astimezone(UTC)


def historical(client, symbol, first, last, excluded=None):
    """Inclusive regular-session dates. The provider silently truncates oversized pages."""
    start, end = bounds(first)[0], bounds(last)[1]
    if not 0 <= (last-first).days < 7 or end > datetime.now(UTC):
        raise ValueError("Expected one to seven completed calendar days")
    expired = symbol != INDEX
    if expired:
        match = OPTION.fullmatch(symbol)
        if not match or datetime.strptime(match[1], "%y%b%d").date() >= datetime.now(IST).date():
            raise ValueError("Expected an expired NIFTY option trading symbol")
    params = {"trading-symbols" if expired else "scrip-codes":symbol,
              "start_time":int(start.timestamp()*1000), "end_time":int(end.timestamp()*1000)-1}
    path = "historical/expired/1minute" if expired else "historical/1minute"
    for attempt in range(3):
        try:
            packet = client.get(path, params, 20).json()
            break
        except (requests.Timeout, requests.ConnectionError, requests.HTTPError) as exc:
            status = getattr(exc.response, "status_code", None)
            if attempt == 2 or (status is not None and status < 500 and status != 429):
                raise
            time.sleep(2**attempt)
    return parse_candles(packet, symbol, first, last, excluded)


def parse_candles(packet, symbol, first, last, excluded=None):
    if packet.get("success") is not True:
        raise ValueError("History request failed")
    data = packet.get("data") or {}
    if symbol not in data:
        raise ValueError("Instrument absent from broker response")
    bars = data[symbol]["candles"]
    if bars is None:
        return {}
    if not isinstance(bars, list):
        raise ValueError("Invalid candles")
    grouped = {}
    for b in bars:
        ts = b["ts"]
        if type(ts) is not int or ts % 60 or not 0 <= ts < 253402214400:
            raise ValueError("Invalid candle timestamp")
        stamp = datetime.fromtimestamp(ts, IST)
        day = stamp.date()
        if not first <= day <= last:
            raise ValueError("Candle outside requested dates")
        left, right = bounds(day)
        if not left <= stamp < right:
            if excluded is not None:
                excluded.setdefault(day, []).append(stamp.strftime("%H:%M"))
            continue
        values = [b[k] for k in "ohlcv"]
        if any(type(x) not in (float, int) or not math.isfinite(x) for x in values):
            raise ValueError("Non-numeric candle")
        o,h,l,c,v = values
        if not (0 < l <= min(o,c) <= max(o,c) <= h and v >= 0):
            raise ValueError("Invalid OHLCV")
        by_time = grouped.setdefault(day, {})
        if ts in by_time:
            raise ValueError("Duplicate candle")
        by_time[ts] = dict(ts=ts, o=o, h=h, l=l, c=c, v=v)
    return {day:[bars[t] for t in sorted(bars)] for day,bars in sorted(grouped.items())}


def validate(engine, day, symbol, bars):
    start, end = bounds(day)
    flags = [] if len(bars) == 375 else ["missing_minutes"]
    result = dict(count=len(bars), missing=375-len(bars), flags=flags, eligible=False)
    if symbol != INDEX:
        return dict(result, purpose="expired_option_prices_only")
    official, error = reference(nse, day.isoformat())
    prices = {datetime.fromtimestamp(b["ts"], UTC):b for b in bars}
    ohlc = dict(open=bars[0]["o"], high=max(b["h"] for b in bars),
                low=min(b["l"] for b in bars), closing=bars[-1]["c"])
    deltas = {k:round((ohlc[k]/v-1)*10000, 4) for k,v in official.items()}
    if not official:
        flags.append("nse_unavailable")
    elif any(abs(deltas[k]) > MAX_BPS for k in ("open","high","low")):
        flags.append("nse_range")
    # NSE's official close is calculated separately from the last continuous print.
    result.update(nse_error=error, nse_bps=deltas)
    q = IndexSample
    with engine.connect() as conn:
        rows = conn.execute(select(q.observed_at,q.event_at,q.price).where(
            q.source=="groww", q.simulated.is_(False), q.observed_at >= start,
            q.observed_at < end).order_by(q.observed_at))
        captured = {}
        checked = outside = 0
        for seen, event, price in rows:
            at = minute(utc(event))
            if not start <= at < end or not 0 <= (utc(seen)-utc(event)).total_seconds() <= 10:
                continue
            if price <= 0 or not math.isfinite(price):
                continue
            if at not in captured or event >= captured[at][0]:
                captured[at] = event,price
            if at in prices:
                checked += 1
                outside += not prices[at]["l"] <= round(price,2) <= prices[at]["h"]
    differences = [abs(captured[t][1]/prices[t]["c"]-1)*10000 for t in captured.keys() & prices.keys()]
    large = sum(d > MAX_BPS for d in differences)
    if captured and (len(differences) < 375*MIN_COVERAGE or large > 0 or outside > 0):
        flags.append("groww_review")
    result.update(groww_minutes=len(captured), matched=len(differences), outside_bps=large,
                  ticks_checked=checked, ticks_outside=outside, eligible=not flags)
    return result


def archive(engine, day, symbol, bars, audit):
    table = HistoricalSession.__table__
    digest = sha256(json.dumps([bars,audit],sort_keys=True,allow_nan=False).encode()).hexdigest()
    insert = pg_insert if engine.dialect.name == "postgresql" else sqlite_insert
    with engine.begin() as conn:
        return conn.execute(insert(table).values(trading_day=day,instrument=symbol,digest=digest,
            fetched_at=datetime.now(UTC),candles=bars,audit=audit).on_conflict_do_nothing()).rowcount


def backfill(client, engine, first, last, symbol=INDEX):
    if first > last or bounds(last)[1] > datetime.now(UTC):
        raise ValueError("Expected completed regular sessions")
    HistoricalSession.__table__.create(engine, checkfirst=True)
    while first <= last:
        through = min(first+timedelta(days=6), last)
        excluded = {}
        grouped = historical(client, symbol, first, through, excluded)
        for day,bars in grouped.items():
            audit = validate(engine, day, symbol, bars)
            audit["outside_session"] = sorted(excluded.get(day, []))
            saved = archive(engine, day, symbol, bars, audit)
            yield dict(day=day.isoformat(), instrument=symbol, inserted=saved, **audit)
            time.sleep(.4)
        for day in excluded.keys()-grouped.keys():
            yield dict(day=str(day), state="outside_regular_hours", count=0)
        if not grouped and not excluded:
            yield dict(first=str(first), last=str(through), state="empty")
        first = through+timedelta(days=1)
        time.sleep(.5)


def expand(client, engine, first, last, target):
    """Work backwards, counting only the latest eligible index version per date."""
    if first > last or bounds(last)[1] > datetime.now(UTC) or target < 1:
        raise ValueError("Expected completed dates and a positive target")
    a = HistoricalSession
    a.__table__.create(engine, checkfirst=True)
    with engine.connect() as conn:
        audits = dict(conn.execute(select(a.trading_day,a.audit).where(
            a.instrument == INDEX, a.trading_day.between(first,last)
        ).order_by(a.fetched_at,a.digest)).all())
    count = sum(audit["eligible"] for audit in audits.values())
    while last >= first and count < target:
        start = max(first, last-timedelta(days=6))
        outside = {}
        grouped = historical(client,INDEX,start,last,outside)
        for day,bars in reversed(grouped.items()):
            if day in audits and "nse_unavailable" not in audits[day]["flags"]:
                continue
            audit = validate(engine,day,INDEX,bars)
            audit["outside_session"] = sorted(outside.get(day, []))
            saved = archive(engine,day,INDEX,bars,audit)
            count += int(audit["eligible"])
            yield dict(day=str(day),inserted=saved,total_eligible=count,**audit)
            if count == target:
                break
            time.sleep(.55)
        last = start-timedelta(days=1)
        time.sleep(.6)
    if count < target:
        raise ValueError(f"Only {count} eligible index dates in requested range")


def main():
    from scripts.indmoney_service import CREDENTIALS, market_engine

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("first", type=date.fromisoformat)
    parser.add_argument("--through", type=date.fromisoformat)
    parser.add_argument("--option", default=INDEX)
    parser.add_argument("--store", action="store_true")
    parser.add_argument("--target", type=int, help="Expand backwards to this many eligible index dates")
    args = parser.parse_args()
    now = datetime.now(IST)
    if "08:45" <= now.strftime("%H:%M") < "16:00":
        parser.error("Run outside recording hours to avoid replacing the live token")
    last = args.through or args.first
    if args.target is not None and (args.target < 1 or not args.store or args.option != INDEX):
        parser.error("--target requires a positive count, --store and the index")
    if args.first > last or bounds(last)[1] > now:
        parser.error("Expected ordered, completed session dates")
    if not args.store and (last-args.first).days >= 7:
        parser.error("Use at most seven calendar days per probe")
    client = Client()
    client.login(json.loads(CREDENTIALS.read_bytes()), now)
    if args.store:
        engine = market_engine()
        results = (expand(client,engine,args.first,last,args.target) if args.target is not None
                   else backfill(client,engine,args.first,last,args.option))
        for result in results:
            print(json.dumps(result), flush=True)
    else:
        pages = historical(client,args.option,args.first,last)
        print(json.dumps({str(day):len(bars) for day,bars in pages.items()}))


if __name__ == "__main__":
    main()
