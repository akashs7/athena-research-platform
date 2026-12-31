"""Tests for the weighted signal model: indicator registry extensibility,
weight tuning against synthetic labeled data, and serving/inference.
"""

from __future__ import annotations

import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.append(str(Path(__file__).resolve().parents[1]))

import numpy as np
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from config.settings import settings
from data_platform.storage.models import Base, Candle, FeatureVector
from research import indicators as indicators_module
from research.signal_model import SignalModel
from research.tuning import MIN_TRAINING_SAMPLES, InsufficientDataError, retrain_weights

SYMBOL = "TESTSYM"


@pytest.fixture()
def session():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    with Session(engine) as s:
        yield s


def _make_feature_vector(ts: datetime, price: float, ema_gap: float) -> FeatureVector:
    return FeatureVector(
        ts=ts,
        symbol=SYMBOL,
        price=price,
        vwap=price,
        ema20=price + ema_gap,
        ema50=price,
        rsi=50.0 + ema_gap,
        macd=ema_gap,
        macd_signal=0.0,
        atr=1.0,
        adx=20.0,
        pcr=1.0,
        oi_change=0.0,
        max_pain=price,
        atm_iv=15.0,
        india_vix=13.0,
        us_vix=15.0,
        sp500_change_pct=0.0,
        feature_version=settings.feature_version,
        ingested_at=ts,
    )


def _seed_synthetic_history(session, n: int = 80, horizon_minutes: int = 90):
    """Builds a synthetic history where forward return is a clean linear
    function of `ema_cross` (ema20 above ema50 => price goes up later), so
    ridge regression should recover a positive weight for it.

    Feature-vector timestamps are spaced further apart than `horizon_minutes`
    so each row's "current" candle and "future" candle never collide with
    another row's -- keeps the synthetic labels unambiguous.
    """
    rng = np.random.default_rng(0)
    start = datetime(2026, 1, 5, 9, 15, tzinfo=timezone.utc)
    spacing_minutes = horizon_minutes + 10
    price = 100.0

    feature_vectors = []
    for i in range(n):
        ts = start + timedelta(minutes=i * spacing_minutes)
        ema_gap = rng.normal(0, 1)
        fv = _make_feature_vector(ts, price, ema_gap)
        feature_vectors.append(fv)
        session.add(fv)

        session.add(
            Candle(ts=ts, symbol=SYMBOL, interval_minutes=1, open=price, high=price, low=price, close=price, volume=100)
        )

        future_ts = ts + timedelta(minutes=horizon_minutes)
        future_price = price * (1 + 0.01 * ema_gap)
        session.add(
            Candle(ts=future_ts, symbol=SYMBOL, interval_minutes=1, open=future_price, high=future_price,
                   low=future_price, close=future_price, volume=100)
        )
        price += 0.01  # slow drift so prices aren't degenerate

    session.commit()
    return feature_vectors


def test_indicator_registry_is_extensible():
    before = {ind.name for ind in indicators_module.indicators()}
    indicators_module.register_indicator("dummy_test_indicator", lambda fv: 1.0, "always 1.0")
    try:
        after = {ind.name for ind in indicators_module.indicators()}
        assert after - before == {"dummy_test_indicator"}
        fv = _make_feature_vector(datetime.now(timezone.utc), 100.0, 0.0)
        assert indicators_module.extract_raw(fv)["dummy_test_indicator"] == 1.0
    finally:
        del indicators_module._REGISTRY["dummy_test_indicator"]


def test_retrain_raises_when_insufficient_data(session):
    _seed_synthetic_history(session, n=MIN_TRAINING_SAMPLES // 2)
    with pytest.raises(InsufficientDataError):
        retrain_weights(session, SYMBOL, horizon_minutes=90, lookback_days=365)


def test_retrain_recovers_positive_ema_cross_weight(session):
    _seed_synthetic_history(session, n=150)
    snapshot = retrain_weights(session, SYMBOL, horizon_minutes=90, lookback_days=365)
    session.commit()

    assert snapshot.n_samples >= MIN_TRAINING_SAMPLES
    assert snapshot.weights_json["ema_cross"]["weight"] > 0


def test_signal_model_load_and_score_after_tuning(session):
    _seed_synthetic_history(session, n=150)
    retrain_weights(session, SYMBOL, horizon_minutes=90, lookback_days=365)
    session.commit()

    model = SignalModel.load(session, SYMBOL)
    assert model.is_tuned

    bullish_fv = _make_feature_vector(datetime.now(timezone.utc), 100.0, ema_gap=5.0)
    bearish_fv = _make_feature_vector(datetime.now(timezone.utc), 100.0, ema_gap=-5.0)

    bullish_score = model.score(bullish_fv)
    bearish_score = model.score(bearish_fv)

    assert -1.0 <= bullish_score.score <= 1.0
    assert bullish_score.score > bearish_score.score
    from paper.broker import Rules
    assert bullish_score.score > Rules().threshold
    assert bearish_score.score < -Rules().threshold
    assert abs(model.score(_make_feature_vector(datetime.now(timezone.utc), 100, 0)).score) < .1


def test_return_scale_uses_training_returns_and_survives_reload(session):
    import math
    from data_platform.storage.models import ModelWeightSnapshot
    vectors = _seed_synthetic_history(session, n=80)
    snapshot = retrain_weights(session, SYMBOL, horizon_minutes=90, lookback_days=365)
    session.commit()
    scale = snapshot.weights_json["ema_cross"]["return_rms"]
    expected = np.sqrt(np.mean([(.01*(v.ema20-v.price))**2 for v in vectors]))
    assert scale == pytest.approx(expected)
    model = SignalModel.load(session, SYMBOL)
    result = model.score(vectors[0])
    assert result.score == pytest.approx(math.tanh(result.raw))
    assert result.raw*scale == pytest.approx(.01*(vectors[0].ema20-vectors[0].price), abs=.0001)
    session.add(ModelWeightSnapshot(symbol=SYMBOL, bias=.005, weights_json={},
        created_at=datetime.now(timezone.utc)+timedelta(seconds=1), horizon_minutes=90,
        train_score=0, n_samples=80, feature_version=settings.feature_version))
    session.commit()
    assert SignalModel.load(session, SYMBOL).score(vectors[0]).score == pytest.approx(math.tanh(.005))


def test_signal_model_falls_back_to_equal_weights_when_untuned(session):
    model = SignalModel.load(session, "SYMBOL_NEVER_TRAINED")
    assert not model.is_tuned
    fv = _make_feature_vector(datetime.now(timezone.utc), 100.0, ema_gap=1.0)
    result = model.score(fv)
    assert -1.0 <= result.score <= 1.0
