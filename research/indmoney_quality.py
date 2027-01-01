"""Post-close recorder diagnostics. No broker requests or trading decisions."""
from collections import Counter
from statistics import median

from sqlalchemy import inspect, select

from data_platform.storage.models import BrokerSnapshot, ResearchChain
from paper.cross_broker import MAX_SKEW, p95
from research.replay import IST, MINUTE, utc

QUOTE_INTERVAL = 3
STRIKE_COUNT = 10


def cadence(conn, start, end):
    b = BrokerSnapshot
    times = []
    slow = 0
    if inspect(conn).has_table(b.__tablename__):
        query = select(b.requested_at, b.observed_at).where(
            b.source == "indmoney", b.requested_at >= start,
            b.observed_at >= start, b.observed_at < end).order_by(b.observed_at)
        for requested, observed in conn.execute(query):
            times.append(utc(observed))
            if not 0 <= (utc(observed)-utc(requested)).total_seconds() <= MAX_SKEW:
                slow += 1
    intervals = [(right-left).total_seconds() for left, right in zip(times, times[1:])]
    # Include outages before the first and after the last receipt in gap checks.
    gaps = intervals + ([(times[0]-start).total_seconds(), (end-times[-1]).total_seconds()]
                        if times else [(end-start).total_seconds()])
    return dict(receipts=len(times), expected=int((end-start).total_seconds()/QUOTE_INTERVAL),
                slow_or_invalid=slow,
                median_seconds=round(median(intervals), 3) if intervals else None,
                gaps_over_6s=sum(gap > 6 for gap in gaps), max_gap_seconds=round(max(gaps), 3))


def chain_coverage(conn, start, end, expiry):
    c = ResearchChain
    minutes = set()
    latency = []
    fields = Counter()
    partial = invalid = late = 0
    if inspect(conn).has_table(c.__tablename__):
        query = select(c.minute, c.requested_at, c.observed_at, c.snapshot).where(
            c.expiry == expiry, c.minute >= start, c.minute < end).order_by(c.minute)
        for minute, requested, observed, snapshot in conn.execute(query.execution_options(yield_per=20)):
            slot, sent, received = map(utc, (minute, requested, observed))
            if not (slot == sent.replace(second=0, microsecond=0) and start <= sent <= received < end):
                invalid += 1
                continue
            minutes.add(slot)
            latency.append((received-sent).total_seconds()*1000)
            late += received >= slot + MINUTE
            fields.update(snapshot.get("missing_fields", []))
            pairs = 2 * STRIKE_COUNT + 1
            if (snapshot.get("partial") is not False or snapshot.get("strike_count") != pairs
                    or snapshot.get("paired_strikes") != pairs or snapshot.get("missing_fields")
                    or snapshot.get("missing_legs") or snapshot.get("missing_strikes")):
                partial += 1
    expected = (end-start)//MINUTE
    missing = [start+i*MINUTE for i in range(expected) if start+i*MINUTE not in minutes]
    return dict(expected=expected, received=len(minutes), complete=len(minutes)-partial,
                partial=partial, missing=len(missing), invalid_clock=invalid, late=late,
                first_missing_ist=[at.astimezone(IST).strftime("%H:%M") for at in missing[:5]],
                missing_field_minutes=dict(fields), p95_latency_ms=p95(latency))


def capture_report(engine, start, end, expiries, history_counts):
    with engine.connect() as conn:
        quotes = cadence(conn, start, end)
        chains = {str(expiry): chain_coverage(conn, start, end, expiry) for expiry in expiries}
    issues = []
    if len(chains) != 2 or any(row["complete"] != row["expected"] or row["late"]
                               for row in chains.values()):
        issues.append("chain_coverage")
    if quotes["receipts"] < quotes["expected"] or quotes["gaps_over_6s"] or quotes["slow_or_invalid"]:
        issues.append("quote_timing")
    if (len(history_counts) != 3 or "INDIA-VIX" not in history_counts
            or any(count != 375 for count in history_counts.values())):
        issues.append("history_coverage")
    return dict(kind="indmoney_research_quality", day=str(start.astimezone(IST).date()),
                review=issues, chains=chains, quotes=quotes, history_bars=history_counts)
