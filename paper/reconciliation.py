"""Read-only checks on completed NIFTY minutes. No broker or control API."""
import csv
import json
import math
from collections import Counter
from datetime import datetime, timedelta
from itertools import groupby
from http.client import HTTPException
from urllib.request import Request, urlopen

from sqlalchemy import select
from sqlalchemy.orm import Session

from data_platform.storage.models import IndexSample, InstrumentVersion, QuoteSample
from paper.broker import Book, Rules, paise
from paper.readiness import paired_books
from research.replay import IST, MINUTE, UTC, quality, session_bounds, utc

# Diagnostics, never a trading gate. Sampled ticks are not exchange closes.
MAX_BPS = 5
MIN_COVERAGE = .95


def fetch(url):
    request = Request(url, headers={"User-Agent": "Mozilla/5.0 (compatible; AthenaResearch/1.0)"})
    with urlopen(request, timeout=8) as response:
        return response.read(2_000_000).decode("utf-8-sig")


def yahoo(start, end):
    url = ("https://query1.finance.yahoo.com/v8/finance/chart/%5ENSEI?interval=1m"
           f"&period1={int(start.timestamp())}&period2={int(end.timestamp())}")
    data = json.loads(fetch(url))["chart"]["result"][0]
    if data["meta"]["symbol"] != "^NSEI" or data["meta"]["dataGranularity"] != "1m":
        raise ValueError("Unexpected instrument or interval")
    prices = {}
    for epoch, close in zip(data["timestamp"], data["indicators"]["quote"][0]["close"], strict=True):
        at = datetime.fromtimestamp(epoch, UTC)
        if start <= at < end and close is not None:
            if at.second or at.microsecond or at in prices or not math.isfinite(close) or close <= 0:
                raise ValueError("Invalid reference candle")
            prices[at] = close
    return prices


def nse(day):
    date = datetime.fromisoformat(day)
    url = f"https://nsearchives.nseindia.com/content/indices/ind_close_all_{date:%d%m%Y}.csv"
    for row in csv.DictReader(fetch(url).splitlines()):
        fields = {k.strip().lower(): v.strip() for k, v in row.items()}
        if fields["index name"].upper() == "NIFTY 50" and fields["index date"] == date.strftime("%d-%m-%Y"):
            values = {k: float(fields[k+" index value"]) for k in ("open","high","low","closing")}
            if all(math.isfinite(v) and v > 0 for v in values.values()) and (
                    values["low"] <= min(values.values()) and values["high"] >= max(values.values())):
                return values
    raise ValueError("No matching daily NIFTY 50 row")


def stats(values):
    if not values:
        return None
    values = sorted(values)
    return dict(count=len(values), mean=round(sum(values)/len(values), 4),
                p95=round(values[math.ceil(.95*len(values))-1], 4), maximum=round(values[-1], 4))


def minute(at):
    return at.replace(second=0, microsecond=0)


def label(at):
    return at.astimezone(IST).strftime("%H:%M")


def scan(session, start, end):
    expected = {start+i*MINUTE for i in range((end-start)//MINUTE)}
    ticks = session.scalars(select(IndexSample).where(IndexSample.source=="groww",
        IndexSample.simulated.is_(False), IndexSample.observed_at >= start,
        IndexSample.observed_at < end).order_by(IndexSample.observed_at))
    prices, lag, gaps, depth_lag = {}, [], [], []
    interruptions = []
    batches, liquid, errors = set(), set(), Counter()
    previous = start
    opening_delay = None
    for tick in ticks:
        seen, event = utc(tick.observed_at), utc(tick.event_at)
        delay = (seen-event).total_seconds()
        if event < start or not 0 <= delay <= 10 or not math.isfinite(tick.price) or tick.price <= 0:
            errors["invalid_index"] += 1
            continue
        gaps.append((seen-previous).total_seconds())
        if opening_delay is None:
            opening_delay = round(gaps[-1], 3)
        if gaps[-1] > 6:
            interruptions.append(dict(after=previous.isoformat(), seconds=round(gaps[-1], 3)))
        previous = seen
        lag.append(delay)
        prices[seen] = (event, tick.price)
    gaps.append((end-previous).total_seconds())
    if gaps[-1] > 6:
        interruptions.append(dict(after=previous.isoformat(), seconds=round(gaps[-1], 3)))
    closes = {}
    for event, price in sorted(prices.values(), key=lambda pair: pair[0]):
        closes[minute(event)] = price
    values = [p for _, p in prices.values()]
    sampled = dict(open=values[0], high=max(values), low=min(values), closing=values[-1]) if values else {}
    rows = session.execute(select(QuoteSample, InstrumentVersion).join(InstrumentVersion).where(
        InstrumentVersion.source=="groww", QuoteSample.simulated.is_(False),
        QuoteSample.observed_at >= start, QuoteSample.observed_at < end
    ).order_by(QuoteSample.observed_at, QuoteSample.id).execution_options(yield_per=512))
    total = paired = batch_count = 0
    pending, received, waits = {}, set(), []
    initial_missing = runtime_missing = 0
    spread = Rules().spread
    for seen, group in groupby(rows, lambda row: utc(row[0].observed_at)):
        batches.add(minute(seen))
        batch_count += 1
        books = []
        for q, c in group:
            total += 1
            if q.event_at and utc(q.event_at) <= seen:
                depth_lag.append((seen-utc(q.event_at)).total_seconds())
            if None in (q.event_at, q.bid, q.ask, q.bid_size, q.ask_size):
                if c.id in received:
                    runtime_missing += 1
                else:
                    initial_missing += 1
                    pending.setdefault(c.id, seen)
                errors["missing"] += 1
                continue
            if c.id not in received:
                received.add(c.id)
                waits.append((seen-pending.pop(c.id, seen)).total_seconds())
            state = quality(q, seen)
            if state != "ok":
                errors[state] += 1
                continue
            try:
                book = Book(c.symbol, c.side, c.expiry, c.strike, c.lot, paise(c.tick),
                            paise(q.bid), paise(q.ask), q.bid_size, q.ask_size, utc(q.event_at))
                if not book.valid(seen) or q.bid_size % c.lot or q.ask_size % c.lot:
                    raise ValueError
            except ValueError:
                errors["terms_or_units"] += 1
                continue
            books.append(book)
        if seen in prices and paired_books(seen, prices[seen][1], books, spread):
            liquid.add(minute(seen))
            paired += 1
    return dict(expected_minutes=len(expected), index_samples=len(prices), depth_samples=total,
                missing_index_ist=sorted(map(label, expected-closes.keys())),
                missing_depth_ist=sorted(map(label, expected-batches)),
                no_liquid_pair_ist=sorted(map(label, expected-liquid)),
                paired_batches=paired, depth_batches=batch_count, issues=dict(errors),
                index_lag_seconds=stats(lag), depth_lag_seconds=stats(depth_lag),
                max_index_gap_seconds=round(max(gaps), 3), gaps_over_6s=len(interruptions),
                opening_delay_seconds=opening_delay,
                runtime_gaps_over_6s=sum(g > 6 for g in gaps[1:]),
                max_runtime_gap_seconds=round(max(gaps[1:]), 3) if prices else None,
                depth_startup_missing=initial_missing, depth_runtime_missing=runtime_missing,
                depth_pending_contracts=len(pending), first_depth_wait_seconds=stats(waits),
                interruptions=interruptions,
                sampled_ohlc=sampled), closes


def reference(loader, *args):
    try:
        data = loader(*args)
        return data, None if data else "empty"
    except (HTTPException, OSError, ValueError, TypeError, LookupError, OverflowError, AttributeError) as exc:
        return {}, str(getattr(exc, "code", type(exc).__name__))


def reconcile(market, day, calendar, now, replay=None):
    start, close = session_bounds(day, calendar)
    end = min(close, minute(now))
    if end <= start:
        raise ValueError("No completed minutes")
    with Session(market) as session:
        if market.dialect.name == "postgresql":
            session.connection(execution_options={"isolation_level":"REPEATABLE READ"})
        local, prices = scan(session, start, end)
    refs, error = reference(yahoo, start, end)
    deviations = []
    for at in sorted(prices.keys() & refs.keys()):
        delta = prices[at]-refs[at]
        deviations.append(dict(ist=label(at), sampled=prices[at], reference=refs[at],
                               points=round(delta, 4), bps=round(10000*delta/refs[at], 4)))
    outliers = [x for x in deviations if abs(x["bps"]) > MAX_BPS]
    expected = local["expected_minutes"]
    comparison = dict(source="Yahoo Finance ^NSEI 1m", error=error, matched=len(deviations),
                      coverage=len(deviations)/expected, tolerance_bps=MAX_BPS,
                      absolute_bps=stats([abs(x["bps"]) for x in deviations]),
                      outside_tolerance=len(outliers), outliers=outliers, comparisons=deviations,
                      missing_reference_ist=[label(start+i*MINUTE) for i in range(expected)
                                             if start+i*MINUTE not in refs])
    daily, daily_error = reference(nse, day) if end == close else ({}, "not_due")
    daily_delta = {k: round(local["sampled_ohlc"][k]-v, 4) for k,v in daily.items()
                   if k in local["sampled_ohlc"]}
    flags = []
    if not local["index_samples"] or not local["paired_batches"]:
        flags.append("missing_index_or_paired_depth")
    if local["issues"] or local["gaps_over_6s"] or local["missing_index_ist"] or local["no_liquid_pair_ist"]:
        flags.append("feed_quality")
    if outliers:
        flags.append("minute_deviations")
    if any(abs(v)*10000/daily[k] > MAX_BPS for k,v in daily_delta.items()):
        flags.append("daily_deviations")
    if comparison["coverage"] < MIN_COVERAGE:
        flags.append("insufficient_minute_reference")
    if end == close and not daily:
        flags.append("daily_reference_unavailable")
    if end == close and (not replay or not replay["deterministic"] or not replay["coverage_matches"]
                         or replay["differences"] != 0 or replay["unresolved"]
                         or replay["longest_worker_gap_seconds"] > 6
                         or (replay.get("forward") or {}).get("unresolved")):
        flags.append("replay_review")
    status = "REVIEW" if flags else "INTRADAY" if end < close else "INDEX_MATCH"
    return dict(day=day, generated_at=now.isoformat(), through_exclusive_ist=label(end),
                status=status, flags=flags, local=local, minute_reference=comparison,
                daily_reference=dict(source="NSE NIFTY 50 daily index report", error=daily_error,
                                     ohlc=daily, sampled_minus_official_points=daily_delta),
                option_prices_independently_verified=False, review_required=True)
