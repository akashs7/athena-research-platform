"""Technical-only backfill dataset. No access to live weights, news or fills."""
import argparse
from datetime import date, datetime
from hashlib import sha256
import json
import math

import pandas as pd
from sqlalchemy import select
from sqlalchemy.orm import Session

from data_platform.features import technical
from data_platform.storage.models import FeatureVector
from data_platform.features.pipeline import opening_range, technical_vector
from data_platform.storage.models import HistoricalSession as Archive
from research.article_study import market_engine
from research.indicators import RESEARCH_TECHNICAL, extract_raw
from research.ml_dataset import HORIZONS, labels
from research.replay import MINUTE, UTC, utc

FEATURES = ["ema_cross", "rsi_centered", "macd_hist", "adx_strength", *RESEARCH_TECHNICAL]
LEGACY_VERSION = "indmoney-technical-v1"
BARRIER_VERSION = "indmoney-technical-v2"
VERSION = "indmoney-technical-v3"
INDEX = "NIDX_40000001"
NEUTRAL_RETURN = .002


def excursions(candles, index, horizon):
    """Fractional movements from entry; minute zero wins ties with the entry price."""
    entry = candles[index]["c"]
    high = low = entry
    high_minute = low_minute = 0
    for minute in range(1,horizon+1):
        bar = candles[index+minute]
        if bar["h"] > high:
            high, high_minute = bar["h"], minute
        if bar["l"] < low:
            low, low_minute = bar["l"], minute
    return (high-entry)/entry, (entry-low)/entry, high_minute, low_minute


def barrier_label(candles, index, horizon, volatility_pct):
    """Call only for a verified, contiguous same-session forward window."""
    if volatility_pct is None or not math.isfinite(volatility_pct) or volatility_pct <= 0:
        return None, None, "unavailable_volatility"
    entry = candles[index]["c"]
    distance = entry * volatility_pct / 100 * math.sqrt(horizon/30)
    for minutes in range(1, horizon+1):
        bar = candles[index+minutes]
        upper = bar["h"] >= entry+distance
        lower = bar["l"] <= entry-distance
        if upper and lower:
            return None, minutes, "ambiguous"
        if upper or lower:
            return (1 if upper else -1), minutes, None
    return 0, horizon, None


def readings(bars, opening):
    """Batch causal series until the worker's 300-bar window starts sliding."""
    frame = pd.DataFrame(bars)
    initial = frame.iloc[:300]
    close = initial["close"]
    macd = technical.macd(close)
    series = pd.DataFrame(dict(price=close, ema20=technical.ema(close,20),
        ema50=technical.ema(close,50), rsi=technical.rsi(close), atr=technical.atr(initial),
        adx=technical.adx(initial), macd=macd["macd"], macd_signal=macd["signal"]))
    for i, bar in enumerate(bars):
        if i < 49:
            yield {}
        elif i < 300:
            fields = {k:None if pd.isna(v) else float(v) for k,v in series.iloc[i].items()}
            fields["research_technical"] = technical.research_readings(initial.iloc[:i+1], opening)
            yield extract_raw(FeatureVector(**fields))
        else:
            yield extract_raw(technical_vector(frame.iloc[i-299:i+1], "NIFTY", bar["ts"]+MINUTE,
                                              session_start=bars[0]["ts"], opening=opening))


def packet(record):
    digest = sha256(json.dumps([record.candles,record.audit],sort_keys=True,allow_nan=False).encode()).hexdigest()
    if digest != record.digest:
        raise ValueError("Archive digest mismatch")
    day = record.trading_day.isoformat()
    sequences, rows = [], []
    for bar in record.candles:
        stamp = datetime.fromtimestamp(bar["ts"], UTC)
        if not sequences or stamp != sequences[-1][-1]["ts"]+MINUTE:
            sequences.append([])
        sequences[-1].append(dict(ts=stamp, open=bar["o"], high=bar["h"], low=bar["l"],
                                  close=bar["c"], volume=0))
    opening = None
    for bars in sequences:
        if bars[0]["ts"].strftime("%H:%M") == "03:45":
            opening = opening_range(bars, bars[0]["ts"])
        for i, (bar, values) in enumerate(zip(bars, readings(bars,opening), strict=True), 1):
            rows.append(dict(day=day, at=bar["ts"]+MINUTE, spot=bar["close"], bars=i,
                             **{k:values.get(k) for k in FEATURES}))
    labels(rows, set())
    for i,row in enumerate(rows):
        del row["spot"]
        ready = (record.instrument == INDEX and record.audit["eligible"]
                 and all(row[k] is not None for k in FEATURES))
        for h in HORIZONS:
            row[f"eligible_{h}"] = ready and row[f"return_{h}"] is not None
            result = (None, None, row[f"exclude_{h}"] or "ineligible")
            up = down = peak = trough = None
            if row[f"eligible_{h}"]:
                result = barrier_label(record.candles,i,h,row["realized_vol_30"])
                up,down,peak,trough = excursions(record.candles,i,h)
            row[f"max_up_return_{h}"],row[f"max_down_return_{h}"] = up,down
            row[f"time_to_high_{h}"],row[f"time_to_low_{h}"] = peak,trough
            row[f"future_range_{h}"] = up+down if up is not None else None
            row[f"barrier_{h}"],row[f"barrier_minutes_{h}"],row[f"barrier_exclude_{h}"] = result
    move = abs(record.candles[-1]["c"]/record.candles[0]["o"]-1)*10000
    return dict(version=VERSION, instrument=record.instrument, day=day, digest=digest,
                fetched_at=utc(record.fetched_at).isoformat(), audit=record.audit,
                absolute_move_bps=move, rows=rows)


def packets(session, first, last, instrument=INDEX):
    if first > last:
        raise ValueError("Invalid date range")
    query = select(Archive).where(Archive.instrument == instrument,
        Archive.trading_day.between(first,last)).order_by(Archive.trading_day,Archive.fetched_at.desc(),
                                                         Archive.digest.desc())
    prior = None
    for record in session.scalars(query.execution_options(yield_per=2)):
        if record.trading_day != prior:
            prior = record.trading_day
            yield packet(record)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("first", type=date.fromisoformat)
    parser.add_argument("last", type=date.fromisoformat)
    parser.add_argument("--instrument", default=INDEX)
    args = parser.parse_args()
    with Session(market_engine(parser)) as session:
        for item in packets(session, args.first, args.last, args.instrument):
            print(json.dumps(item, default=datetime.isoformat, allow_nan=False), flush=True)


if __name__ == "__main__":
    main()
