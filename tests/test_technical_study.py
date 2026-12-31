import json
from hashlib import sha256

import numpy as np
import pandas as pd
import pytest

from research import technical_study as study


def test_folds_and_paired_intervals():
    days = list(range(220))
    folds = list(study.folds(days))
    assert len(folds) == 36
    assert [day for _,test in folds for day in test] == days[40:]
    assert all(max(train)<min(test) for train,test in folds)
    assert study.paired(np.ones(12),np.zeros(12)) == dict(delta=1,interval95=[1,1])


def test_study_reserves_final_dates_and_verifies_input(tmp_path,monkeypatch):
    days = [str(d.date()) for d in pd.bdate_range("2025-01-01",periods=80)]
    sessions = []
    for day in days:
        path = tmp_path/day
        path.write_bytes(b"data")
        sessions.append(dict(day=day,instrument=study.INDEX,file=day,
            sha256=sha256(b"data").hexdigest(),audit=dict(count=375,flags=[],eligible=True),
            training_windows={str(h):375-h-49 for h in study.HORIZONS}))
    manifest = dict(features=study.FEATURES,source="indmoney",horizons=list(study.HORIZONS),
                    version=study.VERSION,sessions=sessions)
    manifest["dataset_id"] = sha256(json.dumps(manifest,sort_keys=True).encode()).hexdigest()
    (tmp_path/"manifest.json").write_text(json.dumps(manifest))
    def read(path):
        assert path.name not in days[-30:]
        frame = pd.DataFrame(dict(day=path.name,at=pd.date_range(path.name+" 03:46",
            periods=375,freq="min",tz="UTC").as_unit("us"),**dict.fromkeys(study.FEATURES,1.)))
        for h in study.HORIZONS:
            frame[f"eligible_{h}"] = frame.index.to_series().between(49,374-h)
            frame[f"return_{h}"] = .01
            frame[f"direction_{h}"] = 1
            frame[f"matures_{h}"] = frame["at"]+np.timedelta64(h,"m")
        return frame
    monkeypatch.setattr(pd,"read_parquet",read)
    data,plan = study.load_history(tmp_path)
    assert list(data.day.unique()) == days[:-30]
    assert plan["reserved"] == days[-30:]
    (tmp_path/days[0]).write_bytes(b"changed")
    with pytest.raises(ValueError,match="checksum"):
        study.load_history(tmp_path)


def test_walk_forward_is_causal_and_ablation_is_paired():
    pytest.importorskip("sklearn")
    pytest.importorskip("xgboost")
    rng = np.random.default_rng(42)
    frame = pd.DataFrame(rng.normal(size=(460,12)),columns=study.FEATURES)
    frame["at"] = [d+np.timedelta64(i,"m") for d in pd.bdate_range("2025-01-01",periods=46)
                   for i in range(10)]
    frame["day"] = frame["at"].dt.date.astype(str)
    frame["direction_90"] = np.sign(frame.ema_cross)
    frame["return_90"] = frame.direction_90*.01
    frame["matures_90"] = frame["at"]+np.timedelta64(90,"m")
    frame["eligible_90"] = True
    report,rows = study.study(frame,90)
    assert report["windows"] == 60
    assert set(report["indicator_effects"]) == set(study.FEATURES)
    assert report["fits"][0]["mean"] == pytest.approx(frame.iloc[:400][study.FEATURES].mean())
    frame.loc[450:,study.FEATURES] *= -100
    _,changed = study.study(frame,90)
    pd.testing.assert_frame_equal(rows.iloc[:50],changed.iloc[:50])
    frame.loc[399,"matures_90"] = frame.loc[400,"at"]
    with pytest.raises(ValueError,match="overlaps"):
        study.study(frame,90)


def test_paired_learning_curve_and_report():
    pytest.importorskip("sklearn")
    pytest.importorskip("xgboost")
    from threadpoolctl import threadpool_limits
    pytest.importorskip("sklearn.linear_model")

    dates = pd.bdate_range("2025-01-01",periods=125)
    frame = pd.DataFrame(np.random.default_rng(42).normal(size=(250,12)),columns=study.FEATURES)
    frame["at"] = dates.repeat(2)
    frame["day"] = frame["at"].dt.date.astype(str)
    frame["direction_90"] = np.tile([-1,1],125)
    frame["return_90"] = frame.direction_90*.01
    frame["matures_90"] = frame["at"]+np.timedelta64(90,"m")
    frame["eligible_90"] = True
    with threadpool_limits(limits=1):
        result,_ = study.study(frame,90)
    curve = result["learning_curve"]
    assert curve["dates"] == list(dates[-5:].date.astype(str))
    assert {m["calls"] for m in curve["metrics"].values()} == {10}
    html = study.render(dict(results={90:result},development=dates,reserved=[],
                             excluded={},dataset_id="example"))
    assert "example" in html and "XGBoost" in html and "ema_cross" in html
