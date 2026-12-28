"""Validation shared by subscription selection and persistence."""
from datetime import datetime, timezone
from math import isfinite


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
