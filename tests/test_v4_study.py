import numpy as np
import pandas as pd
import pytest

from research import v4_study as study


def fixture():
    rng = np.random.default_rng(123)
    dates = pd.bdate_range("2026-01-01",periods=50,tz="UTC")
    times = [d+np.timedelta64(i,"m") for d in dates for i in range(30)]
    inputs = study.FEATURES+study.FUTURES+study.VIX
    frame = pd.DataFrame(rng.normal(size=(len(times),len(inputs))),columns=inputs)
    frame["at"] = times
    frame["day"] = frame["at"].dt.strftime("%Y-%m-%d")
    frame["realized_vol_30"] = frame.realized_vol_30.abs()+.01
    for h in study.HORIZONS:
        frame[f"eligible_{h}"] = True
        frame[f"matures_{h}"] = frame["at"]+np.timedelta64(h,"m")
        frame[f"return_{h}"] = np.tile([-.003,0,.003],500)
        frame[f"direction_{h}"] = np.sign(frame[f"return_{h}"])
        frame[f"barrier_{h}"] = np.tile([0,1,-1],500)
        frame[f"max_up_return_{h}"] = frame.vix_fraction.abs()*h/10000
        frame[f"max_down_return_{h}"] = .002
        frame[f"future_range_{h}"] = frame[f"max_up_return_{h}"]+.002
    return frame


def test_context_features_preserve_common_rows_and_training_cutoffs():
    pytest.importorskip("sklearn")
    pytest.importorskip("xgboost")
    frame = fixture()
    baseline = study.calls(frame,90,study.FEATURES)
    features = study.FEATURES+study.VIX
    changed = study.calls(frame,90,features)
    report,pred = study.evaluate(changed,baseline)
    assert report["windows"]==200 and report["flat"]==100
    assert report["first_hit"]["calls"]==300
    assert pred.loc[pred.truth==0,"p_up_xgboost"].isna().all()
    assert pred.iloc[:150].platt_logistic.isna().all()
    assert pred.iloc[150:].platt_logistic.notna().sum()==100
    assert (pred.train_through<pred.day).all()
    frame.loc[1350:,"vix_fraction"] += 100
    later = study.calls(frame,90,features)
    pd.testing.assert_frame_equal(changed.iloc[:150],later.iloc[:150])
    with pytest.raises(ValueError,match="Unmatched"):
        study.evaluate(changed,baseline.iloc[:-1])


def test_tree_range_uses_only_earlier_outcomes():
    pytest.importorskip("sklearn")
    frame = fixture()
    features = study.FEATURES+study.VIX
    raw = study.ranges.forecasts(frame,tree_features=features)
    frame.loc[1200:,"return_90"] += 1
    later = study.ranges.forecasts(frame,tree_features=features)
    pd.testing.assert_frame_equal(raw.filter(regex="_q|_touch").iloc[:150],
                                  later.filter(regex="_q|_touch").iloc[:150])
    assert (raw.max_up_return_90_touch_25bp>=raw.max_up_return_60_touch_25bp).all()
    assert (raw.max_up_return_90_touch_25bp>=raw.max_up_return_90_touch_50bp).all()
