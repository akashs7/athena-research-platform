"""Extensible registry of indicators the signal model can use.

To add a new indicator in the future: write an extractor function
(`FeatureVector -> float | None`) and call `register_indicator(...)` once,
anywhere it gets imported (e.g. append to the bottom of this file, or in a
new module imported from here). The next `research.tuning.retrain_weights()`
run automatically fits it a weight -- no other code needs to change.

Every extractor returns `None` when the underlying data isn't available yet
(e.g. options fields in mock mode, or indicators still warming up). `None`
values are skipped both during training and at serving time -- they are
never silently treated as zero.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

from data_platform.storage.models import FeatureVector

Extractor = Callable[[FeatureVector], "float | None"]


@dataclass(frozen=True)
class Indicator:
    name: str
    extractor: Extractor
    description: str = ""


_REGISTRY: dict[str, Indicator] = {}


def register_indicator(name: str, extractor: Extractor, description: str = "") -> None:
    """Register (or replace) an indicator by name."""
    _REGISTRY[name] = Indicator(name=name, extractor=extractor, description=description)


def indicators() -> list[Indicator]:
    """All currently registered indicators, in a stable (insertion) order."""
    return list(_REGISTRY.values())


def extract_raw(fv: FeatureVector) -> dict[str, "float | None"]:
    """Extract every registered indicator's raw value from one FeatureVector."""
    return {ind.name: ind.extractor(fv) for ind in indicators()}


# ---------------------------------------------------------------------------
# Built-in indicators, all derived from fields already on FeatureVector.
# Raw scales don't need to match -- research.tuning standardizes each column
# (mean/std) before fitting weights, so a wide-range indicator can't dominate
# a narrow-range one just because of units.
# ---------------------------------------------------------------------------


def _ema_cross(fv: FeatureVector) -> "float | None":
    if fv.ema20 is None or fv.ema50 is None or not fv.price:
        return None
    return (fv.ema20 - fv.ema50) / fv.price


def _price_vs_vwap(fv: FeatureVector) -> "float | None":
    if fv.vwap is None or not fv.vwap or fv.price is None:
        return None
    return (fv.price - fv.vwap) / fv.vwap


def _rsi_centered(fv: FeatureVector) -> "float | None":
    if fv.rsi is None:
        return None
    return (fv.rsi - 50.0) / 50.0


def _macd_hist_norm(fv: FeatureVector) -> "float | None":
    if fv.macd is None or fv.macd_signal is None:
        return None
    denom = fv.atr or None
    if not denom:
        return None
    return (fv.macd - fv.macd_signal) / denom


def _adx_strength(fv: FeatureVector) -> "float | None":
    if fv.adx is None:
        return None
    return fv.adx / 100.0


def _pcr(fv: FeatureVector) -> "float | None":
    return fv.pcr


def _oi_change_norm(fv: FeatureVector) -> "float | None":
    if fv.oi_change is None:
        return None
    return fv.oi_change / 1_000_000.0  # crude scale-down; standardization does the rest


def _atm_iv(fv: FeatureVector) -> "float | None":
    return fv.atm_iv


def _india_vix(fv: FeatureVector) -> "float | None":
    return fv.india_vix


def _us_vix(fv: FeatureVector) -> "float | None":
    return fv.us_vix


def _sp500_change_pct(fv: FeatureVector) -> "float | None":
    return fv.sp500_change_pct


def _news_sentiment(fv: FeatureVector) -> "float | None":
    return fv.news_sentiment


register_indicator("ema_cross", _ema_cross, "Fast/slow EMA divergence, normalized by price")
register_indicator("price_vs_vwap", _price_vs_vwap, "Price distance from session VWAP")
register_indicator("rsi_centered", _rsi_centered, "RSI(14) centered at 50, scaled to [-1, 1]")
register_indicator("macd_hist", _macd_hist_norm, "MACD histogram normalized by ATR")
register_indicator("adx_strength", _adx_strength, "ADX(14) trend strength, scaled to [0, 1]")
register_indicator("pcr", _pcr, "Put-call ratio by open interest")
register_indicator("oi_change", _oi_change_norm, "Aggregate OI change vs previous snapshot")
register_indicator("atm_iv", _atm_iv, "At-the-money implied volatility (%)")
register_indicator("india_vix", _india_vix, "India VIX (NSE fear gauge)")
register_indicator("us_vix", _us_vix, "US VIX (CBOE fear gauge)")
register_indicator("sp500_change_pct", _sp500_change_pct, "S&P 500 overnight session % change (global market sentiment)")
register_indicator("news_sentiment", _news_sentiment, "Recency-weighted news sentiment in [-1, 1]")

# These features require fitted weights. Never dilute the original fallback.
RESEARCH_TECHNICAL = {
    "atr_pct": "Average true range (14) as a percentage of close",
    "bb_width": "Bollinger band width (20, 2 sigma) as a percentage of the mean",
    "bb_percent_b": "Position between the lower and upper Bollinger bands",
    "roc_10": "Ten-minute rate of change in percent",
    "di_spread": "Positive minus negative directional indicator (14)",
    "efficiency_ratio": "Kaufman efficiency ratio (10)",
    "orb_15": "Signed percentage beyond the first 15-minute range",
    "realized_vol_30": "Root sum of squared 1-minute log returns over 30 minutes, percent",
}
for _name, _description in RESEARCH_TECHNICAL.items():
    register_indicator(_name, lambda fv, k=_name: (fv.research_technical or {}).get(k), _description)
