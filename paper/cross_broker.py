"""Receipt-time comparison of independent quotes, for diagnostics only."""
from bisect import bisect_left

from sqlalchemy import inspect, select

from data_platform.storage.models import BrokerSnapshot as Snapshot
from research.quotes import contract_key
from research.replay import utc

MAX_SKEW = 1.5
INDEX_BPS = 5
OPTION_BPS = 50
MIN_TICKS = 2


def counters():
    return dict(eligible=0, matched=0, outside=0, missing_time=0,
                missing_contract=0, missing_price=0, max_points=0, examples=[])


class Comparison:
    def __init__(self, session, start, end):
        self.index, self.options = counters(), counters()
        self.times, self.samples = [], []
        self.slow = 0
        if not inspect(session.connection()).has_table(Snapshot.__tablename__):
            return
        rows = session.execute(select(Snapshot.observed_at, Snapshot.requested_at,
            Snapshot.snapshot).where(Snapshot.source == "indmoney", Snapshot.requested_at >= start,
            Snapshot.observed_at >= start, Snapshot.observed_at < end).order_by(Snapshot.observed_at))
        for received, sent, snapshot in rows:
            if not 0 <= (utc(received)-utc(sent)).total_seconds() <= MAX_SKEW:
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

    def compare(self, seen, price, key=None, tick=0):
        option = key is not None
        counts = self.options if option else self.index
        counts["eligible"] += 1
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
            other = sum(book)/2 if book else None
        else:
            other = sample["spot"]
        if not other:
            counts["missing_price"] += 1
            return
        counts["matched"] += 1
        delta = round(price-other, 6)
        counts["max_points"] = max(counts["max_points"], abs(delta))
        tolerance = max(MIN_TICKS*tick, other*(OPTION_BPS if option else INDEX_BPS)/10000)
        if abs(delta) > tolerance:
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
        elif self.index["outside"] or self.options["outside"]:
            state = "divergent"
        elif min(self.index["coverage"], self.options["coverage"]) < .95:
            state = "incomplete"
        else:
            state = "within_tolerance"
        return dict(state=state, source="indmoney", alignment="receipt_time",
                    usable_batches=len(self.times), slow_batches=self.slow,
                    max_skew_seconds=MAX_SKEW, index_bps=INDEX_BPS,
                    option_mid_bps=OPTION_BPS, minimum_ticks=MIN_TICKS,
                    index=self.index, options=self.options)
