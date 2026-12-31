"""Periodic batch retraining of the weighted signal model against realized
forward returns.

Run on demand, or on a schedule (e.g. nightly), once enough live/backfilled
`FeatureVector` history has accumulated -- see `scripts/retrain_model.py`.
Each call fits a fresh ridge regression of forward return ~ standardized
indicator values and stores the result as a new, append-only
`ModelWeightSnapshot` row, so tuning history stays auditable and
`SignalModel.load()` always picks up the latest one.

Why ridge, not OLS: with new indicators appearing over time and a limited
lookback window, the design matrix can be small/collinear -- L2
regularization keeps weights stable instead of blowing up.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import numpy as np
from sqlalchemy import select
from sqlalchemy.orm import Session

from config.settings import settings
from data_platform.storage.models import Candle, FeatureVector, ModelWeightSnapshot
from research.indicators import extract_raw, indicators

MIN_TRAINING_SAMPLES = 30
DEFAULT_RIDGE_ALPHA = 1.0


class InsufficientDataError(RuntimeError):
    """Raised when there isn't enough labeled history yet to retrain."""


def _load_feature_vectors(session: Session, symbol: str, since: datetime) -> list[FeatureVector]:
    stmt = (
        select(FeatureVector)
        .where(
            FeatureVector.symbol == symbol,
            FeatureVector.feature_version == settings.feature_version,
            FeatureVector.ts >= since,
        )
        .order_by(FeatureVector.ts.asc())
    )
    return list(session.execute(stmt).scalars().all())


def _load_candles(session: Session, symbol: str, since: datetime) -> list[Candle]:
    stmt = (
        select(Candle)
        .where(Candle.symbol == symbol, Candle.interval_minutes == 1, Candle.ts >= since)
        .order_by(Candle.ts.asc())
    )
    return list(session.execute(stmt).scalars().all())


def _forward_return_labels(
    feature_vectors: list[FeatureVector],
    candles: list[Candle],
    horizon_minutes: int,
    max_gap_minutes: int = 15,
) -> list[float | None]:
    """For each feature vector, finds the first candle at/after
    ts + horizon_minutes (within `max_gap_minutes` of the target, so
    overnight/weekend gaps produce no label rather than a bogus one) and
    returns the realized forward return. `None` where no such candle exists
    yet (label not available)."""
    candle_ts = [c.ts for c in candles]
    labels: list[float | None] = []
    j = 0
    for fv in feature_vectors:
        target = fv.ts + timedelta(minutes=horizon_minutes)
        while j < len(candle_ts) and candle_ts[j] < target:
            j += 1
        if j >= len(candles) or not fv.price:
            labels.append(None)
            continue
        gap_minutes = (candle_ts[j] - target).total_seconds() / 60.0
        if gap_minutes > max_gap_minutes:
            labels.append(None)
            continue
        labels.append((candles[j].close / fv.price) - 1.0)
    return labels


def _fit_ridge(X: np.ndarray, y: np.ndarray, alpha: float) -> np.ndarray:
    """Closed-form ridge regression: w = (X^T X + alpha*I)^-1 X^T y.
    `X` must already include an intercept column of ones as column 0
    (left unregularized)."""
    n_features = X.shape[1]
    penalty = alpha * np.eye(n_features)
    penalty[0, 0] = 0.0
    return np.linalg.solve(X.T @ X + penalty, X.T @ y)


def retrain_weights(
    session: Session,
    symbol: str,
    horizon_minutes: int = 90,
    lookback_days: int = 30,
    alpha: float = DEFAULT_RIDGE_ALPHA,
) -> ModelWeightSnapshot:
    """Fits fresh indicator weights for `symbol` from the last
    `lookback_days` of live/backfilled data and persists them as a new
    snapshot (added to `session`, not committed -- caller controls the
    transaction, matching the rest of the storage layer).

    Raises `InsufficientDataError` if there isn't enough labeled history yet.
    """
    if horizon_minutes <= 0:
        raise ValueError("positive horizon required")
    now = datetime.now(timezone.utc)
    since = now - timedelta(days=lookback_days)
    feature_vectors = _load_feature_vectors(session, symbol, since)
    candles = _load_candles(session, symbol, since)

    # Exclude unclosed minute bars and observations not available at fit time.
    def utc(ts):
        return ts.replace(tzinfo=timezone.utc) if ts.tzinfo is None else ts.astimezone(timezone.utc)

    candles = [c for c in candles if utc(c.ts) + timedelta(minutes=1) <= now]
    feature_vectors = [
        f for f in feature_vectors
        if utc(f.ingested_at) <= now
        and utc(f.ingested_at) < utc(f.ts) + timedelta(minutes=horizon_minutes)
    ]
    labels = _forward_return_labels(feature_vectors, candles, horizon_minutes)
    all_names = [ind.name for ind in indicators()]

    raw_rows: list[dict[str, float | None]] = []
    ys: list[float] = []
    for fv, label in zip(feature_vectors, labels):
        if label is None:
            continue
        raw_rows.append(extract_raw(fv))
        ys.append(label)

    if len(raw_rows) < MIN_TRAINING_SAMPLES:
        raise InsufficientDataError(
            f"Only {len(raw_rows)} labeled samples available for {symbol} "
            f"(need >= {MIN_TRAINING_SAMPLES}). Collect more live data and retry."
        )

    names = [
        name
        for name in all_names
        if sum(row.get(name) is not None for row in raw_rows) >= MIN_TRAINING_SAMPLES
    ]
    if not names:
        raise InsufficientDataError(
            f"No indicator has at least {MIN_TRAINING_SAMPLES} usable samples for {symbol}."
        )

    X_raw = np.array(
        [[np.nan if row.get(name) is None else row[name] for name in names] for row in raw_rows],
        dtype=float,
    )
    y = np.array(ys, dtype=float)

    # A fractional return cannot be compared directly with a bounded conviction
    # threshold. Use training-only RMS without centering, preserving the sign
    # and zero of expected return. Ridge is linear in its targets.
    return_rms = float(np.sqrt(np.mean(np.square(y))))
    if not np.isfinite(return_rms) or return_rms <= 0 or np.ptp(y) == 0:
        raise InsufficientDataError("Need finite, varying forward returns")
    y = y / return_rms

    means = np.nanmean(X_raw, axis=0)
    X_raw = np.where(np.isnan(X_raw), means, X_raw)
    stds = X_raw.std(axis=0)
    stds[stds == 0] = 1.0
    X_std = (X_raw - means) / stds
    X = np.hstack([np.ones((X_std.shape[0], 1)), X_std])

    coefs = _fit_ridge(X, y, alpha)
    bias, weights = float(coefs[0]), coefs[1:]

    predictions = X @ coefs
    ss_res = float(np.sum((y - predictions) ** 2))
    ss_tot = float(np.sum((y - y.mean()) ** 2))
    r2 = 1.0 - ss_res / ss_tot if ss_tot > 0 else 0.0

    weights_json = {
        name: {"weight": float(w), "mean": float(m), "std": float(s),
               "return_rms": return_rms}
        for name, w, m, s in zip(names, weights, means, stds)
    }

    snapshot = ModelWeightSnapshot(
        symbol=symbol,
        bias=bias,
        weights_json=weights_json,
        horizon_minutes=horizon_minutes,
        n_samples=len(raw_rows),
        train_score=r2,
        feature_version=settings.feature_version,
        created_at=datetime.now(timezone.utc),
    )
    session.add(snapshot)
    return snapshot
