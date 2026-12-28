"""Validation shared by subscription selection and persistence."""
from datetime import datetime, timedelta, timezone
from math import isfinite


AUCTION_SOURCE = "groww_closing_index"


def recording_end(day, calendar, close):
    """Extend only scheduled regular sessions under the revised NSE auction rules."""
    if day >= "2026-12-07" and tuple(calendar[day]) == ("09:15", "15:30"):
        return close + timedelta(minutes=15)
    return close


def report_due(day, calendar, close):
    return recording_end(day, calendar, close) + timedelta(minutes=2)


def parse_index(spot, observed, start=None):
    """Return event, price and rejection reason without exposing the raw feed."""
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
