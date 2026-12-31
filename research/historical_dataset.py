"""Technical-only backfill dataset. No access to live weights, news or fills."""
import argparse
from datetime import date, datetime
from hashlib import sha256
import json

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
VERSION = "indmoney-technical-v1"
INDEX = "NIDX_40000001"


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
    for row in rows:
        del row["spot"]
        ready = (record.instrument == INDEX and record.audit["eligible"]
                 and all(row[k] is not None for k in FEATURES))
        for h in HORIZONS:
            row[f"eligible_{h}"] = ready and row[f"return_{h}"] is not None
    return dict(version=VERSION, instrument=record.instrument, day=day, digest=digest,
                fetched_at=utc(record.fetched_at).isoformat(), audit=record.audit, rows=rows)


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
