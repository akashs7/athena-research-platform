"""After-close context backfill for the exact dates of a verified V3 study."""
import argparse
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta
from hashlib import sha256
import json
import sys
import time

import requests
from sqlalchemy import select

from data_platform.indmoney import Client, INDEX
from data_platform.storage.models import BrokerSnapshot, HistoricalSession
from research.replay import IST, UTC
from scripts.indmoney_history import archive, bounds, parse_candles
from scripts.indmoney_metrics import discover_futures
from scripts.indmoney_service import CREDENTIALS, market_engine


def plan(days, expired, active, vix):
    """Match monthly futures by expiry, retaining expiry-day observations."""
    contracts = {}
    for row in expired:
        expiry = date.fromisoformat(row["expiry"])
        symbol = row["trading_symbol"]
        if symbol != expiry.strftime("NIFTY%y%b%dFUT").upper() or expiry in contracts:
            raise ValueError(f"Unexpected expired future for {expiry}")
        contracts[expiry] = symbol
    for name,code in active.items():
        expiry = date.fromisoformat(name.removeprefix("NIFTY-FUT-"))
        if expiry in contracts:
            raise ValueError("Overlapping active and expired contracts")
        contracts[expiry] = code
    jobs = defaultdict(list)
    for day in sorted(days):
        expiries = sorted(e for e in contracts if e >= day)[:2]
        if (len(expiries) != 2 or (expiries[0]-day).days > 36
                or (expiries[1]-expiries[0]).days > 36):
            raise ValueError(f"Missing monthly contract near {day}")
        jobs["INDIA-VIX", vix].append(day)
        for expiry in expiries:
            jobs[f"NIFTY-FUT-{expiry}",contracts[expiry]].append(day)
    return jobs


def discover(client, days, today):
    packet = client.get("instruments/expired/search", dict(underlying="NIFTY",
        segment="DERIVATIVE", instrument_type="FUTIDX", expiry_from=str(min(days)),
        expiry_to=str(today-timedelta(days=1)), page_size=100, page=1), 20).json()
    data = packet["data"]
    expired = data["instruments"]
    if packet["status"] != "success" or len(expired) != data["count"]:
        raise ValueError("Incomplete expired futures catalogue")
    time.sleep(.5)
    active = discover_futures([r for r in client.instruments("fno")
        if r["EXCH"]=="NSE" and r["INSTRUMENT_NAME"]=="FUTIDX"
        and (r.get("UNDERLYING_SCRIP_NAME") or "").strip().upper()=="NIFTY"], today)
    time.sleep(.5)
    codes = {r["SECURITY_ID"].strip() for r in client.instruments("index")
             if r["EXCH"]=="NSE" and r["SEGMENT"].replace(" ","").upper()=="INDIAVIX"}
    if codes != {"40000107"}:
        raise ValueError("India VIX master changed")
    return plan(days,expired,active,"NIDX_40000107")


def fetch(client, code, first, last):
    expired = code.endswith("FUT")
    path = "historical/expired/1minute" if expired else "historical/1minute"
    params = {"trading-symbols" if expired else "scrip-codes":code,
              "start_time":int(bounds(first)[0].timestamp()*1000),
              "end_time":int(bounds(last)[1].timestamp()*1000)}
    for attempt in range(3):
        time.sleep(.4)
        try:
            packet = client.get(path,params,20).json()
            break
        except (requests.Timeout,requests.ConnectionError,requests.HTTPError) as exc:
            status = getattr(exc.response,"status_code",None)
            if attempt == 2 or (status is not None and status < 500):
                raise
            time.sleep(2**attempt)
    outside = {}
    return parse_candles(packet,code,first,last,outside), outside


def collect(engine, client, name, code, days, source):
    pending = list(days)
    while pending:
        page = [d for d in pending if (d-pending[0]).days < 7]
        pending = pending[len(page):]
        try:
            grouped, outside = fetch(client,code,page[0],page[-1])
        except (ValueError,KeyError,TypeError):
            grouped, outside = {}, {}
        for day in page:
            bars = grouped.get(day,[])
            if len(bars) < 375 and len(page)>1:
                try:
                    single, extra = fetch(client,code,day,day)
                    if len(single.get(day,[])) >= len(bars):
                        bars = single.get(day,[])
                        outside[day] = extra.get(day,[])
                except (ValueError,KeyError,TypeError):
                    pass
            if not bars:
                yield "missing"
                continue
            flags = [] if len(bars)==375 else ["missing_minutes"]
            positive = sum(b["v"]>0 for b in bars)
            if not positive and name != "INDIA-VIX":
                flags.append("no_volume")
            audit = dict(eligible=False, purpose="research_context", code=code,
                         count=len(bars), missing=375-len(bars), flags=flags,
                         positive_volume_minutes=positive, index_digest=source[day],
                         outside_session=sorted(outside.get(day,[])))
            archive(engine,day,name,bars,audit)
            yield "complete" if not flags else "review"


def run(source):
    now = datetime.now(IST)
    if not (source and now.hour >= 16 and max(source)<now.date()):
        raise ValueError("Requires after-close execution and prior sessions")
    engine = market_engine()
    a = HistoricalSession
    with engine.connect() as conn:
        if conn.scalar(select(BrokerSnapshot.observed_at).where(
                BrokerSnapshot.source=="indmoney",BrokerSnapshot.observed_at>=now-timedelta(minutes=10)).limit(1)):
            raise ValueError("Recorder active")
        eligible = {(day,digest) for day,digest,audit in conn.execute(
            select(a.trading_day,a.digest,a.audit).where(a.instrument==INDEX)) if audit["eligible"]}
        if not set(source.items()) <= eligible:
            raise ValueError("Original eligible index versions missing")
        done = {(day,name) for day,name,audit in conn.execute(
            select(a.trading_day,a.instrument,a.audit).where(a.instrument!=INDEX))
            if day in source and audit.get("index_digest")==source[day] and not audit["flags"]}
    client = Client()
    client.login(json.loads(CREDENTIALS.read_bytes()),now)
    jobs = discover(client,source,now.date())
    print("Matched",len(source),"dates across",len(jobs)-1,"contracts and India VIX",flush=True)
    missing = 0
    for (name,code),days in jobs.items():
        pending = [day for day in days if (day,name) not in done]
        counts = Counter(collect(engine,client,name,code,pending,source))
        missing += counts["missing"]
        print(name,len(days),"skipped",len(days)-len(pending),dict(counts),flush=True)
    if missing:
        raise ValueError(f"{missing} instrument dates unavailable")


def derived_rows(index, front, following, vix):
    """Use only completed bars with exact minute matches. Leave gaps null."""
    first, second, volatility = ({b["ts"]:b for b in series} for series in (front,following,vix))
    for bar in index:
        ts = bar["ts"]
        row = {"at":datetime.fromtimestamp(ts+60,UTC).isoformat()}
        for prefix,series in (("front",first),("next",second)):
            future = series.get(ts)
            row[prefix+"_basis_bps"] = (future["c"]/bar["c"]-1)*10000 if future else None
            prior = [series.get(ts-i*60) for i in range(1,31)]
            volume = sum(b["v"] for b in prior) if all(prior) else 0
            row[prefix+"_relative_volume_30"] = future["v"]*30/volume if future and volume else None
        current, past = volatility.get(ts), volatility.get(ts-600)
        row["vix_fraction"] = current["c"]/100 if current else None
        row["vix_return_10"] = (current["c"]/past["c"]-1 if current and past
                                and all(ts-i*60 in volatility for i in range(1,10)) else None)
        yield row


def export_context(engine, source):
    """Stream derived context and provenance for the requested source digests."""
    a = HistoricalSession
    with engine.connect() as conn:
        for day, digest in sorted(source.items()):
            records = {}
            for name,key,bars,audit in conn.execute(select(a.instrument,a.digest,a.candles,a.audit)
                    .where(a.trading_day==day).order_by(a.fetched_at,a.digest)):
                if not ((name==INDEX and key==digest) or audit.get("index_digest")==digest):
                    continue
                if sha256(json.dumps([bars,audit],sort_keys=True,allow_nan=False).encode()).hexdigest()!=key:
                    raise ValueError(f"Digest mismatch on {day}")
                records[name] = (bars,key,audit)
            futures = sorted(n for n in records if n.startswith("NIFTY-FUT-"))
            if len(futures)!=2 or INDEX not in records or "INDIA-VIX" not in records:
                raise ValueError(f"Incomplete instrument set on {day}")
            if date.fromisoformat(futures[0].removeprefix("NIFTY-FUT-")) < day:
                raise ValueError("Expired front contract")
            clock = {b["ts"] for b in records[INDEX][0]}
            meta = {}
            for name in [*futures,"INDIA-VIX"]:
                bars,key,audit = records[name]
                stamps = {b["ts"] for b in bars}
                if len(clock)!=375 or len(stamps)!=len(bars) or not stamps <= clock:
                    raise ValueError(f"Unexpected clock on {day}")
                meta[name] = dict(digest=key,code=audit["code"],count=len(bars),
                    positive_volume_minutes=audit["positive_volume_minutes"],flags=audit["flags"],
                    missing_ist=[datetime.fromtimestamp(t,IST).strftime("%H:%M") for t in sorted(clock-stamps)])
            rows = list(derived_rows(*(records[k][0] for k in [INDEX,*futures,"INDIA-VIX"])))
            yield dict(day=str(day),index_digest=digest,front=futures[0],next=futures[1],
                       instruments=meta,rows=rows)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action",choices=("store","export"))
    args = parser.parse_args()
    source = {date.fromisoformat(day):digest for day,digest in json.load(sys.stdin).items()}
    if args.action=="store":
        run(source)
    else:
        for packet in export_context(market_engine(),source):
            print(json.dumps(packet,allow_nan=False))
