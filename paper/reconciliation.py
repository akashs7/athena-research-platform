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
from paper.cross_broker import Comparison
from paper.event_quality import event_report, grade
from research.quotes import contract_key
from paper.readiness import paired_books
from research.replay import IST, MINUTE, UTC, quality, session_bounds, utc
from research.quotes import AUCTION_SOURCE, PROBE_SOURCE, recording_end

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
    quote = data["indicators"]["quote"][0]
    for i, (epoch, close) in enumerate(zip(data["timestamp"], quote["close"], strict=True)):
        at = datetime.fromtimestamp(epoch, UTC)
        if start <= at < end and close is not None:
            if at.second or at.microsecond or at in prices or not math.isfinite(close) or close <= 0:
                raise ValueError("Invalid reference candle")
            bar = {"close": close}
            for key in ("open", "high", "low"):
                values = quote.get(key) or []
                value = values[i] if i < len(values) else None
                if value is not None and math.isfinite(value) and value > 0:
                    bar[key] = round(value, 2)
            if "low" in bar and "high" in bar and not bar["low"] <= round(close,2) <= bar["high"]:
                raise ValueError("Invalid reference range")
            prices[at] = bar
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


def probe_comparison(session, start, end, prices):
    """Compare the same session with and without the extra index observations."""
    extra = {}
    for tick in session.scalars(select(IndexSample).where(
            IndexSample.source == PROBE_SOURCE, IndexSample.simulated.is_(False),
            IndexSample.observed_at >= start, IndexSample.observed_at < end)):
        event, seen = utc(tick.event_at), utc(tick.observed_at)
        if start <= event <= seen <= event+timedelta(seconds=10) and math.isfinite(tick.price) and tick.price > 0:
            extra[seen] = (event, tick.price)
    if not extra:
        return None

    def measure(samples):
        times = sorted(samples)
        values = [samples[t][1] for t in times]
        gaps = [(b-a).total_seconds() for a,b in zip([start]+times, times+[end])]
        return dict(samples=len(times), unique_events=len({event for event,_ in samples.values()}),
                    first_delay=(times[0]-start).total_seconds() if times else None,
                    max_gap=round(max(gaps), 3), gaps_over_6s=sum(g > 6 for g in gaps),
                    high=max(values, default=None), low=min(values, default=None))

    return dict(regular=measure(prices), combined=measure(extra | prices))


def scan(session, start, end, bars=None, comparison=None):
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
        if comparison:
            comparison.compare(seen, tick.price)
    gaps.append((end-previous).total_seconds())
    if gaps[-1] > 6:
        interruptions.append(dict(after=previous.isoformat(), seconds=round(gaps[-1], 3)))
    closes = {}
    outside, checked, examples = 0, 0, []
    for event, price in sorted(prices.values(), key=lambda pair: pair[0]):
        closes[minute(event)] = price
        bar = (bars or {}).get(minute(event), {})
        if "low" in bar and "high" in bar:
            checked += 1
            if not bar["low"] <= round(price, 2) <= bar["high"]:
                outside += 1
                if len(examples) < 10:
                    examples.append(dict(event_at=event.isoformat(), price=price,
                                         low=bar["low"], high=bar["high"]))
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
            if comparison:
                comparison.compare(seen, (q.bid+q.ask)/2,
                    contract_key(c.expiry, c.strike, c.side, c.lot), c.tick,
                    sides=(q.bid, q.ask), event=book.event)
        if seen in prices and paired_books(seen, prices[seen][1], books, spread):
            liquid.add(minute(seen))
            paired += 1
    return dict(expected_minutes=len(expected), index_samples=len(prices), depth_samples=total,
                tick_ranges=dict(checked=checked, inside=checked-outside, outside=outside,
                                 unchecked=len(prices)-checked, examples=examples),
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
                index_probe=probe_comparison(session, start, end, prices),
                first_observed_at=next(iter(prices)).isoformat() if prices else None,
                last_observed_at=next(reversed(prices)).isoformat() if prices else None,
                sampled_ohlc=sampled), closes


def reference(loader, *args):
    try:
        data = loader(*args)
        return data, None if data else "empty"
    except (HTTPException, OSError, ValueError, TypeError, LookupError, OverflowError, AttributeError) as exc:
        return {}, str(getattr(exc, "code", type(exc).__name__))


def closing_observations(session, close, stop):
    """Passive index events only. A poll does not establish a new exchange event."""
    last, minutes = None, set()
    invalid = polls = 0
    seen_events = set()
    for tick in session.scalars(select(IndexSample).where(
            IndexSample.source == AUCTION_SOURCE, IndexSample.simulated.is_(False),
            IndexSample.observed_at >= close, IndexSample.observed_at < stop
    ).order_by(IndexSample.event_at, IndexSample.observed_at)):
        event, observed = utc(tick.event_at), utc(tick.observed_at)
        if (event < close or not 0 <= (observed-event).total_seconds() <= 10
                or not math.isfinite(tick.price) or tick.price <= 0):
            invalid += 1
            continue
        polls += 1
        if event in seen_events:
            continue
        seen_events.add(event)
        minutes.add(minute(event))
        last = dict(event_at=event.isoformat(), observed_at=observed.isoformat(), price=tick.price)
    return dict(start=close.isoformat(), end_exclusive=stop.isoformat(), polls=polls,
                unique_events=len(seen_events), invalid=invalid, minutes=len(minutes),
                expected_minutes=(stop-close)//MINUTE, last=last,
                final_candidate=last if seen_events and max(seen_events) >= close+10*MINUTE else None)


def reconcile(market, day, calendar, now, replay=None):
    start, close = session_bounds(day, calendar)
    end = min(close, minute(now))
    if end <= start:
        raise ValueError("No completed minutes")
    stop = recording_end(day, calendar, close)
    bars, error = reference(yahoo, start, end)
    refs = {at: bar["close"] for at,bar in bars.items()}
    auction = None
    with Session(market) as session:
        if market.dialect.name == "postgresql":
            session.connection(execution_options={"isolation_level":"REPEATABLE READ"})
        comparison_feed = Comparison(session, start, end)
        local, prices = scan(session, start, end, bars, comparison_feed)
        cross = comparison_feed.report()
        stream = event_report(session, start, end) if now >= stop else dict(state="pending")
        quality_grade = grade(local, cross, stream, MIN_COVERAGE) if now >= stop else None
        if stop > close and now >= stop:
            auction = closing_observations(session, close, stop)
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
    daily, daily_error = reference(nse, day) if now >= stop else ({}, "not_due")
    fetched = datetime.now(UTC).isoformat() if daily else None
    daily_delta = {k: round(local["sampled_ohlc"][k]-v, 4) for k,v in daily.items()
                   if k in local["sampled_ohlc"]}
    flags = []
    if cross["state"] == "divergent":
        flags.append("broker_divergence")
    if ((cross["usable_batches"] or cross["slow_batches"])
            and min(cross["index"]["coverage"], cross["options"]["coverage"]) < MIN_COVERAGE):
        flags.append("broker_coverage")
    if not local["index_samples"] or not local["paired_batches"]:
        flags.append("missing_index_or_paired_depth")
    if local["issues"] or local["gaps_over_6s"] or local["missing_index_ist"] or local["no_liquid_pair_ist"]:
        flags.append("feed_quality")
    if outliers:
        flags.append("minute_deviations")
    ranges = local["tick_ranges"]
    if ranges["outside"]:
        flags.append("tick_range_deviations")
    if ranges["checked"] < MIN_COVERAGE*local["index_samples"]:
        flags.append("insufficient_tick_ranges")
    differences = [k for k,v in daily_delta.items() if abs(v)*10000/daily[k] > MAX_BPS]
    if auction is not None:
        candidate = auction["final_candidate"]
        auction["verification"] = "pending_reference" if candidate else "no_final_tick"
        if not candidate:
            flags.append("closing_tick_unavailable")
        elif daily:
            delta = candidate["price"] - daily["closing"]
            auction["difference_points"] = round(delta, 4)
            auction["verification"] = "match" if round(delta, 2) == 0 else "mismatch"
            if auction["verification"] == "mismatch":
                flags.append("closing_tick_mismatch")
        if auction["invalid"]:
            flags.append("invalid_closing_ticks")
        # The last continuous trade is not the daily close. A confirmed auction
        # close can also establish a new daily extreme.
        differences = [k for k in differences if k != "closing" and not (
            k in ("high","low") and auction["verification"] == "match"
            and daily[k] == daily["closing"] and
            ((k == "high" and daily_delta[k] < 0) or (k == "low" and daily_delta[k] > 0)))]
    if differences:
        flags.append("daily_deviations")
    if comparison["coverage"] < MIN_COVERAGE:
        flags.append("insufficient_minute_reference")
    if now >= stop and not daily:
        flags.append("daily_reference_unavailable")
    if end == close and (not replay or not replay["deterministic"] or not replay["coverage_matches"]
                         or replay["differences"] != 0 or replay["unresolved"]
                         or replay["longest_worker_gap_seconds"] > 6
                         or (replay.get("forward") or {}).get("unresolved")):
        flags.append("replay_review")
    status = "REVIEW" if flags else "INTRADAY" if now < stop else "INDEX_MATCH"
    return dict(day=day, generated_at=now.isoformat(), through_exclusive_ist=label(end),
                status=status, flags=flags, local=local, minute_reference=comparison,
                closing_observations=auction, cross_broker=cross,
                event_comparison=stream, data_quality=quality_grade,
                daily_reference=dict(source="NSE NIFTY 50 daily index report", error=daily_error,
                                     retrieved_at=fetched, review_fields=differences,
                                     ohlc=daily, sampled_minus_official_points=daily_delta),
                option_prices_independently_verified=False, review_required=True)
