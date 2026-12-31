"""The feature assembly pipeline: turns raw Candle history + the latest
options aggregates into one FeatureVector row.

This is deliberately the ONE place that knows how to build a feature vector.
Both the live scheduler and (later) the backtesting engine should call
`compute_feature_vector` so live and backtest features are guaranteed to be
computed identically -- the single biggest practical defense against
train/serve skew and look-ahead bias.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pandas as pd
from sqlalchemy import select
from sqlalchemy.orm import Session

from config.settings import settings
from data_platform.features import technical
from data_platform.storage.models import Candle, FeatureVector


def _load_recent_candles(session: Session, symbol: str, interval_minutes: int, lookback: int = 300) -> pd.DataFrame:
    stmt = (
        select(Candle)
        .where(Candle.symbol == symbol, Candle.interval_minutes == interval_minutes,
               Candle.ts <= datetime.now(timezone.utc)-timedelta(minutes=interval_minutes))
        .order_by(Candle.ts.desc())
        .limit(lookback)
    )
    rows = list(reversed(session.execute(stmt).scalars().all()))  # oldest -> newest
    if not rows:
        return pd.DataFrame(columns=["ts", "open", "high", "low", "close", "volume"])
    return pd.DataFrame(
        [{"ts": r.ts, "open": r.open, "high": r.high, "low": r.low, "close": r.close, "volume": r.volume} for r in rows]
    )


def compute_feature_vector(
    session: Session,
    symbol: str,
    pcr: float | None = None,
    max_pain: float | None = None,
    atm_iv: float | None = None,
    oi_change: float | None = None,
    india_vix: float | None = None,
    us_vix: float | None = None,
    sp500_change_pct: float | None = None,
    news_sentiment: float | None = None,
    news_volume: float | None = None,
) -> FeatureVector | None:
    """Builds and persists one FeatureVector row using only candles already
    in the store (i.e. ts <= now). Returns None if there's no candle data yet.
    """
    df = _load_recent_candles(session, symbol, interval_minutes=1, lookback=400)
    if df.empty:
        return None

    last = df.iloc[-1]
    existing = session.execute(
        select(FeatureVector).where(
            FeatureVector.ts == last["ts"],
            FeatureVector.symbol == symbol,
            FeatureVector.feature_version == settings.feature_version,
        )
    ).scalars().first()
    if existing is not None:
        return existing

    fv = technical_vector(
        df, symbol, datetime.now(timezone.utc),
        pcr=pcr,
        oi_change=oi_change,
        max_pain=max_pain,
        atm_iv=atm_iv,
        india_vix=india_vix,
        us_vix=us_vix,
        sp500_change_pct=sp500_change_pct,
        news_sentiment=news_sentiment,
        news_volume=news_volume,
    )
    session.add(fv)
    return fv


def _safe_float(value) -> float | None:
    if value is None or pd.isna(value):
        return None
    return float(value)


def opening_range(bars, start):
    """Require all 15 opening minutes, including the end of each sampled bar."""
    if len(bars) < 15 or start is None:
        return None
    for i, bar in enumerate(bars[:15]):
        if (bar["ts"] != start+timedelta(minutes=i)
                or not 0 < bar["low"] <= bar["close"] <= bar["high"]
                or ("event" in bar and bar["event"].second < 50)):
            return None
    return min(b["low"] for b in bars[:15]), max(b["high"] for b in bars[:15])


def technical_vector(df, symbol, observed_at, *, session_start=None, opening=None, **context):
    """Compute a transient vector from chronological bars supplied by the caller."""
    if session_start is None:
        # Stored candle times are UTC, including naive timestamps from SQLite.
        # Worker and replay supply the exact approved open for special sessions.
        last_ts = pd.Timestamp(df.iloc[-1]["ts"])
        utc_ts = last_ts.tz_convert("UTC") if last_ts.tzinfo else last_ts
        session_start = utc_ts.replace(hour=3, minute=45, second=0, microsecond=0)
        today = df.loc[df["ts"] >= session_start]
        if len(today) > 15:
            opening = opening_range(today.iloc[:15].to_dict("records"), session_start)
    df = df.tail(300).copy()
    readings = technical.research_readings(df.loc[df["ts"] >= session_start], opening)
    df["ema20"] = technical.ema(df["close"], 20)
    df["ema50"] = technical.ema(df["close"], 50)
    df["rsi"] = technical.rsi(df["close"], 14)
    macd_df = technical.macd(df["close"])
    df["atr"] = technical.atr(df)
    df["adx"] = technical.adx(df)
    df["vwap"] = technical.vwap(df)

    last = df.iloc[-1]

    return FeatureVector(
        ts=last["ts"],
        symbol=symbol,
        price=float(last["close"]),
        vwap=_safe_float(last["vwap"]),
        ema20=_safe_float(last["ema20"]),
        ema50=_safe_float(last["ema50"]),
        rsi=_safe_float(last["rsi"]),
        macd=_safe_float(macd_df["macd"].iloc[-1]),
        macd_signal=_safe_float(macd_df["signal"].iloc[-1]),
        atr=_safe_float(last["atr"]),
        adx=_safe_float(last["adx"]),
        research_technical=readings,
        feature_version=settings.feature_version,
        ingested_at=observed_at,
        **context,
    )
