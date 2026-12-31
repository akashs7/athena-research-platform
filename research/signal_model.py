"""Serving/inference side of the signal model: combine every registered
indicator (`research.indicators`) into one bounded composite score using the
latest weights fitted by `research.tuning.retrain_weights()`.

New ridge fits store coefficients in units of training return RMS. Apply
tanh once to the weighted sum. The resulting score is not a probability.
Legacy snapshots and the equal-weight fallback retain their original scale.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from config.settings import settings
from data_platform.storage.models import FeatureVector, ModelWeightSnapshot
from research.indicators import RESEARCH_TECHNICAL, extract_raw, indicators


@dataclass(frozen=True)
class IndicatorWeight:
    weight: float
    mean: float
    std: float


@dataclass(frozen=True)
class SignalResult:
    score: float  # bounded composite signal in [-1, 1]
    raw: float  # bias + weighted z-scores, before tanh squashing
    contributions: dict[str, float]  # per-indicator weight * z-score, for explainability
    snapshot_id: int | None
    trained_at: datetime | None
    n_indicators_used: int


class SignalModel:
    """Loads the latest tuned weights for a symbol and scores FeatureVectors."""

    def __init__(
        self,
        symbol: str,
        bias: float,
        weights: dict[str, IndicatorWeight],
        snapshot_id: int | None = None,
        trained_at: datetime | None = None,
    ):
        self.symbol = symbol
        self.bias = bias
        self.weights = weights
        self.snapshot_id = snapshot_id
        self.trained_at = trained_at

    @classmethod
    def load(cls, session: Session, symbol: str, *, as_of: datetime | None = None) -> "SignalModel":
        """Loads the most recently trained snapshot for `symbol`. Falls back
        to an untrained equal-weight model if none exists yet, so the
        pipeline is sanity-checkable before enough live data has accumulated
        to retrain (see `research.tuning`)."""
        stmt = (
            select(ModelWeightSnapshot)
            .where(
                ModelWeightSnapshot.symbol == symbol,
                ModelWeightSnapshot.feature_version == settings.feature_version,
            )
            .order_by(ModelWeightSnapshot.created_at.desc(), ModelWeightSnapshot.id.desc())
            .limit(1)
        )
        if as_of is not None:
            if as_of.tzinfo is None:
                raise ValueError("as_of must be timezone-aware")
            stmt = stmt.where(ModelWeightSnapshot.created_at <= as_of.astimezone(timezone.utc))
        snap = session.execute(stmt).scalars().first()
        if snap is None:
            return cls._default(symbol)

        weights = {
            name: IndicatorWeight(weight=w["weight"], mean=w["mean"], std=w["std"])
            for name, w in snap.weights_json.items()
        }
        return cls(symbol=symbol, bias=snap.bias, weights=weights, snapshot_id=snap.id, trained_at=snap.created_at)

    @classmethod
    def _default(cls, symbol: str) -> "SignalModel":
        """Equal-weight, unstandardized fallback used only until the first
        retrain has happened for this symbol."""
        all_indicators = [i for i in indicators() if i.name not in RESEARCH_TECHNICAL]
        n = len(all_indicators)
        weights = {
            ind.name: IndicatorWeight(weight=(1.0 / n if n else 0.0), mean=0.0, std=1.0) for ind in all_indicators
        }
        return cls(symbol=symbol, bias=0.0, weights=weights, snapshot_id=None, trained_at=None)

    @property
    def is_tuned(self) -> bool:
        return self.snapshot_id is not None

    def score(self, fv: FeatureVector) -> SignalResult:
        raw_values = extract_raw(fv)
        contributions: dict[str, float] = {}
        total = self.bias
        for name, raw in raw_values.items():
            iw = self.weights.get(name)
            if iw is None or raw is None or iw.std == 0:
                continue
            z = (raw - iw.mean) / iw.std
            contribution = iw.weight * z
            contributions[name] = contribution
            total += contribution

        return SignalResult(
            score=math.tanh(total),
            raw=total,
            contributions=contributions,
            snapshot_id=self.snapshot_id,
            trained_at=self.trained_at,
            n_indicators_used=len(contributions),
        )
