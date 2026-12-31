"""Causal technical indicators: every function only ever uses data at or
before the current row.

This matters more than it looks: it's what lets the exact same function be
used for live feature computation AND historical backtesting without
look-ahead bias. See tests/test_technical_features.py for the leakage checks
(appending future rows must never change a past indicator value).
"""

from __future__ import annotations

import numpy as np
import pandas as pd


def research_readings(df, opening=None):
    """Latest readings from consecutive completed one-minute bars, oldest first.

    opening is the complete first 15-minute (low, high) for this session.
    Percentages use percentage points. Realized volatility is not annualized.
    """
    values = dict.fromkeys(("atr_pct", "bb_width", "bb_percent_b", "roc_10",
                            "di_spread", "efficiency_ratio", "orb_15", "realized_vol_30"))
    if df.empty:
        return values
    high, low, close = (df[k].to_numpy(dtype=float) for k in ("high", "low", "close"))
    valid = (np.isfinite(high) & np.isfinite(low) & np.isfinite(close)
             & (high >= close) & (close >= low) & (low > 0))
    # Restart lookbacks at the last malformed, missing or duplicate minute.
    times = df["ts"].to_numpy(dtype="datetime64[us]")
    breaks = np.flatnonzero(~valid[:-1] | (np.diff(times) != np.timedelta64(1, "m")))
    if not valid[-1]:
        return values
    if len(breaks):
        start = breaks[-1]+1
        high, low, close = high[start:], low[start:], close[start:]
    price = close[-1]
    if opening is not None:
        bottom, top = opening
        if 0 < bottom <= top and np.isfinite(top):
            boundary = min(top, max(bottom, price))
            values["orb_15"] = 100*(price/boundary-1)
    if len(close) >= 11:
        values["roc_10"] = 100*(price/close[-11]-1)
        path = np.abs(np.diff(close[-11:])).sum()
        if path:
            values["efficiency_ratio"] = abs(price-close[-11])/path
    if len(close) >= 14:
        previous = np.r_[close[0], close[:-1]]
        ranges = np.maximum(high, previous)-np.minimum(low, previous)
        # Same Wilder recurrence as atr() and adx(), evaluated at the final bar.
        weights = (13/14)**np.arange(len(close)-1, -1, -1) / 14
        weights[0] *= 14
        average = ranges @ weights
        values["atr_pct"] = 100*average/price
        if average and len(close) >= 15:
            up, down = np.diff(high), -np.diff(low)
            movement = np.where((up > down) & (up > 0), up,
                                np.where((down > up) & (down > 0), -down, 0))
            values["di_spread"] = 100*(movement @ weights[1:])/average
    if len(close) >= 20:
        recent = close[-20:]
        middle, width = recent.mean(), 4*recent.std(ddof=0)
        if recent.max() == recent.min():
            width = 0.
        values["bb_width"] = 100*width/middle
        if width:
            values["bb_percent_b"] = .5+(price-middle)/width
    if len(close) >= 31:
        values["realized_vol_30"] = 100*np.linalg.norm(np.diff(np.log(close[-31:])))
    return {k:float(v) if v is not None and np.isfinite(v) else None for k,v in values.items()}


def ema(series: pd.Series, span: int) -> pd.Series:
    """Exponential moving average."""
    return series.ewm(span=span, adjust=False).mean()


def rsi(series: pd.Series, period: int = 14) -> pd.Series:
    """Relative Strength Index (Wilder's smoothing)."""
    delta = series.diff()
    gain = delta.clip(lower=0)
    loss = -delta.clip(upper=0)
    avg_gain = gain.ewm(alpha=1 / period, adjust=False).mean()
    avg_loss = loss.ewm(alpha=1 / period, adjust=False).mean()
    rs = avg_gain / avg_loss.replace(0, np.nan)
    return 100 - (100 / (1 + rs))


def macd(series: pd.Series, fast: int = 12, slow: int = 26, signal: int = 9) -> pd.DataFrame:
    """Returns a DataFrame with columns: macd, signal, hist."""
    macd_line = ema(series, fast) - ema(series, slow)
    signal_line = macd_line.ewm(span=signal, adjust=False).mean()
    return pd.DataFrame({"macd": macd_line, "signal": signal_line, "hist": macd_line - signal_line})


def true_range(df: pd.DataFrame) -> pd.Series:
    high, low, close = df["high"], df["low"], df["close"]
    prev_close = close.shift(1)
    return pd.concat(
        [high - low, (high - prev_close).abs(), (low - prev_close).abs()], axis=1
    ).max(axis=1)


def atr(df: pd.DataFrame, period: int = 14) -> pd.Series:
    """Average True Range (Wilder's smoothing)."""
    return true_range(df).ewm(alpha=1 / period, adjust=False).mean()


def adx(df: pd.DataFrame, period: int = 14) -> pd.Series:
    """Average Directional Index -- trend strength, 0-100."""
    high, low = df["high"], df["low"]
    up_move = high.diff()
    down_move = -low.diff()

    plus_dm = pd.Series(
        np.where((up_move > down_move) & (up_move > 0), up_move, 0.0), index=df.index
    )
    minus_dm = pd.Series(
        np.where((down_move > up_move) & (down_move > 0), down_move, 0.0), index=df.index
    )

    atr_smooth = true_range(df).ewm(alpha=1 / period, adjust=False).mean()
    plus_di = 100 * plus_dm.ewm(alpha=1 / period, adjust=False).mean() / atr_smooth
    minus_di = 100 * minus_dm.ewm(alpha=1 / period, adjust=False).mean() / atr_smooth

    dx = ((plus_di - minus_di).abs() / (plus_di + minus_di).replace(0, np.nan)) * 100
    return dx.ewm(alpha=1 / period, adjust=False).mean()


def vwap(df: pd.DataFrame) -> pd.Series:
    """Session VWAP. Caller is responsible for passing only rows belonging to
    the current trading session (VWAP resets every session, not every day
    boundary in wall-clock time)."""
    typical_price = (df["high"] + df["low"] + df["close"]) / 3
    cum_vol = df["volume"].cumsum().replace(0, np.nan)
    return (typical_price * df["volume"]).cumsum() / cum_vol
