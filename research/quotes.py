"""Validation shared by subscription selection and persistence."""
from dataclasses import dataclass, field
from decimal import Decimal
from datetime import datetime, timedelta, timezone
from math import isfinite


AUCTION_SOURCE = "groww_closing_index"
PROBE_SOURCE = "groww_index_probe"


def contract_key(expiry, strike, side, lot):
    """NSE NIFTY index options only. Tokens and symbol formats are broker-specific."""
    price = format(Decimal(str(strike)).normalize(), "f")
    return f"{expiry}/{price}/{side}/{lot}"


@dataclass(frozen=True)
class IndexRead:
    """One SDK cache snapshot. Keep payloads out of diagnostic output."""
    response: dict | None = field(repr=False)
    raw_payload: bytes | None = field(default=None, repr=False)
    attempt: int = 1
    decode_error: bool = False
    invalid_at: datetime | None = None

    @property
    def spot(self):
        node = self.response
        for key in ("NSE", "CASH", "NIFTY"):
            node = node.get(key) if isinstance(node, dict) else None
        return node


def depth_quality(bid, ask, bid_size, ask_size):
    """Only a matched zero price and size with a valid opposite side is one-sided."""
    fields = bid, ask, bid_size, ask_size
    if None in fields:
        return "missing"
    if not all(map(isfinite, fields)):
        return "invalid"
    if bid == bid_size == 0 and min(ask, ask_size) > 0:
        return "no_bid"
    if ask == ask_size == 0 and min(bid, bid_size) > 0:
        return "no_ask"
    if min(fields) <= 0:
        return "invalid"
    return "crossed" if bid > ask else "ok"


def recording_end(day, calendar, close):
    """Extend only scheduled regular sessions under the revised NSE auction rules."""
    if day >= "2026-12-07" and tuple(calendar[day]) == ("09:15", "15:30"):
        return close + timedelta(minutes=15)
    return close


def report_due(day, calendar, close):
    return recording_end(day, calendar, close) + timedelta(minutes=2)


def parse_index(spot, observed, start=None):
    """Return event, price and rejection reason without exposing the raw feed."""
    if isinstance(spot, IndexRead):
        if spot.decode_error:
            return None, None, "decode_error"
        # A future tick must not become valid while waiting for option depth.
        observed = spot.invalid_at or observed
        spot = spot.spot
    if not spot:
        return None, None, "missing"
    try:
        event = datetime.fromtimestamp(int(spot["tsInMillis"]) / 1000, timezone.utc)
    except (KeyError, TypeError, ValueError, OverflowError, OSError):
        return None, None, "invalid_timestamp"
    try:
        price = float(spot["value"])
    except (KeyError, TypeError, ValueError, OverflowError):
        return event, None, "invalid_price"
    if not isfinite(price):
        return event, None, "nonfinite"
    if price <= 0:
        return event, None, "nonpositive"
    if start is not None and event < start:
        return event, None, "before_open"
    if event > observed:
        return event, None, "future"
    if (observed - event).total_seconds() > 10:
        return event, None, "stale"
    return event, price, None
