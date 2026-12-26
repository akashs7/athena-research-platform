"""Rolling checks on real recorder snapshots, independent of execution mode."""
from datetime import timedelta


def paired_books(now, spot, books, spread):
    pairs = {}
    for b in books:
        if (b.valid(now) and b.ask-b.bid <= spread and min(b.ask_size,b.bid_size) >= b.lot
                and spot and abs(b.strike-spot) <= 100):
            pairs.setdefault((b.expiry,b.strike,b.lot,b.tick),set()).add(b.side)
    return [b for b in books if b.valid(now) and b.ask-b.bid <= spread
            and min(b.ask_size,b.bid_size) >= b.lot
            and pairs.get((b.expiry,b.strike,b.lot,b.tick)) == {"CE","PE"}]


def assess(now, spot, books, ticks, spread):
    recent = [(seen, event) for seen, event in ticks if now-seen <= timedelta(seconds=10)]
    times = [seen for seen, _ in recent]
    delays = [(seen-event).total_seconds() for seen, event in recent]
    count = len({(b.expiry,b.strike,b.lot,b.tick) for b in paired_books(now, spot, books, spread)})
    checks = {
        "Fresh index": bool(spot and spot > 0),
        "Index cadence": len(times) >= 2 and all((b-a).total_seconds() <= 6
            for a,b in zip(times, times[1:]+[now])),
        "Unique observations": bool(times) and len(set(times)) == len(times),
        "Near-ATM CE + PE": count > 0,
    }
    return dict(at=now.isoformat(), checks=checks, ok=all(checks.values()), pairs=count,
                ticks=len(times), max_lag=max(delays, default=None))


def record_check(info, day, check):
    if info.get("coverage", {}).get("day") != day:
        info["coverage"] = dict(day=day, samples=0, passed=0, incidents=0)
        info.pop("feed", None)
        info.pop("signal", None)
    counts = info["coverage"]
    counts["samples"] += 1
    counts["passed"] += int(check["ok"])
    if not check["ok"] and info.get("feed", {}).get("ok", True):
        counts["incidents"] += 1
    info["feed"] = check
