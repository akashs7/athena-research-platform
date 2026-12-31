"""Receipt-time comparison of independent quotes, for diagnostics only."""
from bisect import bisect_left
from math import ceil
from decimal import InvalidOperation

from sqlalchemy import inspect, select

from data_platform.storage.models import BrokerSnapshot as Snapshot
from paper.broker import paise
from research.quotes import contract_key
from research.replay import utc

MAX_SKEW = 1.5
INDEX_BPS = 5
OPTION_BPS = 50
MIN_TICKS = 2


def option_flags(pair, reference, tick):
    """Compare each side and twice the midpoint without fractional paise."""
    bid, ask = map(paise, pair)
    ref_bid, ref_ask = map(paise, reference)
    return paise_flags(bid, ask, ref_bid, ref_ask, paise(tick))


def paise_flags(bid, ask, ref_bid, ref_ask, tick):
    floor = MIN_TICKS * tick
    if not (0 < bid <= ask and 0 < ref_bid <= ref_ask and floor > 0):
        raise ValueError("Invalid option book")

    def outside(a, b, units=1):
        return abs(a-b)*10000 > max(units*floor*10000, b*OPTION_BPS)

    return outside(bid, ref_bid), outside(ask, ref_ask), outside(bid+ask, ref_bid+ref_ask, 2)


def p95(values):
    return round(sorted(values)[ceil(.95*len(values))-1], 1) if values else None


def counters():
    return dict(eligible=0, matched=0, outside=0, missing_time=0,
                missing_contract=0, missing_price=0, max_points=0, examples=[])


class Comparison:
    def __init__(self, session, start, end):
        self.index, self.options = counters(), counters()
        self.options.update(bid_outside=0, ask_outside=0, either_outside=0, side_only=0,
                            side_examples=[])
        self.buckets = {}
        self.last_poll = None
        self.times, self.samples = [], []
        self.slow = 0
        if not inspect(session.connection()).has_table(Snapshot.__tablename__):
            return
        rows = session.execute(select(Snapshot.observed_at, Snapshot.requested_at,
            Snapshot.snapshot).where(Snapshot.source == "indmoney", Snapshot.requested_at >= start,
            Snapshot.observed_at >= start, Snapshot.observed_at < end).order_by(Snapshot.observed_at))
        for received, sent, snapshot in rows:
            duration = (utc(received)-utc(sent)).total_seconds()
            if duration >= 0:
                self.bucket(utc(received))["request"].append(duration*1000)
            if not 0 <= duration <= MAX_SKEW:
                self.slow += 1
                continue
            self.times.append(utc(received))
            self.samples.append(snapshot)

    def nearest(self, seen, cutoff=None):
        i = bisect_left(self.times, seen)
        nearest = min((j for j in (i-1, i) if 0 <= j < len(self.times)
                       and (cutoff is None or self.times[j] <= cutoff)),
                      key=lambda j: abs(self.times[j]-seen), default=None)
        if nearest is None or abs((self.times[nearest]-seen).total_seconds()) > MAX_SKEW:
            return None
        return nearest

    def bucket(self, seen):
        at = seen.replace(minute=seen.minute//5*5, second=0, microsecond=0)
        return self.buckets.setdefault(at, dict(request=[], age=[], skew=[], matched=0,
                                                bid=0, ask=0, either=0, mid=0))

    def compare(self, seen, price, key=None, tick=0, *, sides=None, event=None):
        option = key is not None
        counts = self.options if option else self.index
        counts["eligible"] += 1
        if option:
            bucket = self.bucket(seen)
            bucket["age"].append((seen-event).total_seconds()*1000)
        nearest = self.nearest(seen)
        if nearest is None:
            counts["missing_time"] += 1
            return
        sample = self.samples[nearest]
        if option:
            if key not in sample["books"]:
                counts["missing_contract"] += 1
                return
            book = sample["books"][key]
            try:
                bid, ask, mid = option_flags(sides, book, tick)
            except (ValueError, TypeError, InvalidOperation):
                counts["missing_price"] += 1
                return
            other = sum(map(paise, book))/200
            counts["bid_outside"] += bid
            counts["ask_outside"] += ask
            either = bid or ask
            counts["either_outside"] += either
            counts["side_only"] += either and not mid
            if either and len(counts["side_examples"]) < 20:
                counts["side_examples"].append(dict(contract=key, groww_at=seen.isoformat(),
                    indmoney_at=self.times[nearest].isoformat(), groww=sides, indmoney=book,
                    bid_outside=bid, ask_outside=ask, mid_outside=mid))
            bucket["matched"] += 1
            bucket["bid"] += bid
            bucket["ask"] += ask
            bucket["either"] += either
            bucket["mid"] += mid
            if self.last_poll != seen:
                bucket["skew"].append(abs((self.times[nearest]-seen).total_seconds())*1000)
                self.last_poll = seen
        else:
            other = sample["spot"]
        if not other:
            counts["missing_price"] += 1
            return
        counts["matched"] += 1
        delta = round(price-other, 6)
        counts["max_points"] = max(counts["max_points"], abs(delta))
        tolerance = max(MIN_TICKS*tick, other*(OPTION_BPS if option else INDEX_BPS)/10000)
        outside = mid if option else abs(delta) > tolerance
        if outside:
            counts["outside"] += 1
            if len(counts["examples"]) < 20:
                counts["examples"].append(dict(contract=key or "NIFTY",
                    groww_at=seen.isoformat(), indmoney_at=self.times[nearest].isoformat(),
                    groww=price, indmoney=other, points=delta, tolerance=round(tolerance, 6)))

    def report(self):
        for counts in (self.index, self.options):
            counts["coverage"] = counts["matched"] / max(1, counts["eligible"])
        if not self.times:
            state = "unavailable"
        elif self.index["outside"] or self.options["outside"] or self.options["either_outside"]:
            state = "divergent"
        elif min(self.index["coverage"], self.options["coverage"]) < .95:
            state = "incomplete"
        else:
            state = "within_tolerance"
        series = [dict(at=at.isoformat(), age_ms=p95(b["age"]), request_ms=p95(b["request"]),
                       skew_ms=p95(b["skew"]), matched=b["matched"], bid=b["bid"],
                       ask=b["ask"], mid=b["mid"], either=b["either"])
                  for at,b in sorted(self.buckets.items())]
        return dict(state=state, source="indmoney", alignment="receipt_time", series=series,
                    usable_batches=len(self.times), slow_batches=self.slow,
                    max_skew_seconds=MAX_SKEW, index_bps=INDEX_BPS,
                    option_mid_bps=OPTION_BPS, minimum_ticks=MIN_TICKS,
                    index=self.index, options=self.options)
