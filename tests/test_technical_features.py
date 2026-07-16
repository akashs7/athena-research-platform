"""Unit tests for the causal technical indicators.

The "no lookahead" tests are the important ones: they encode the platform's
core anti-leakage guarantee (indicator value at row i must not change if you
append more rows after i) as an executable check, not just a design doc claim.
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.append(str(Path(__file__).resolve().parents[1]))

import numpy as np
import pandas as pd
import pytest

from data_platform.features import technical


def _sample_df(n: int = 80, seed: int = 42) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    close = pd.Series(25000 + rng.normal(0, 5, n).cumsum())
    high = close + rng.uniform(0, 5, n)
    low = close - rng.uniform(0, 5, n)
    open_ = close.shift(1).fillna(close.iloc[0])
    volume = pd.Series(rng.uniform(100, 1000, n))
    return pd.DataFrame({"open": open_, "high": high, "low": low, "close": close, "volume": volume})


@pytest.mark.parametrize(
    "fn,kwargs",
    [
        (lambda df: technical.ema(df["close"], 20), {}),
        (lambda df: technical.rsi(df["close"]), {}),
        (lambda df: technical.atr(df), {}),
        (lambda df: technical.adx(df), {}),
        (lambda df: technical.vwap(df), {}),
    ],
)
def test_no_lookahead(fn, kwargs):
    df = _sample_df()
    cutoff = 40
    full_result = fn(df)
    truncated_result = fn(df.iloc[: cutoff + 1])
    # The value at `cutoff` must be identical whether or not future rows exist.
    assert np.isclose(full_result.iloc[cutoff], truncated_result.iloc[cutoff], equal_nan=True)


def test_rsi_bounds():
    df = _sample_df()
    r = technical.rsi(df["close"]).dropna()
    assert (r >= 0).all() and (r <= 100).all()


def test_atr_non_negative():
    df = _sample_df()
    a = technical.atr(df).dropna()
    assert (a >= 0).all()


def test_macd_columns():
    df = _sample_df()
    m = technical.macd(df["close"])
    assert list(m.columns) == ["macd", "signal", "hist"]
    assert np.allclose(m["hist"], m["macd"] - m["signal"], equal_nan=True)
