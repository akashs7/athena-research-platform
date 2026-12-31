import json
from hashlib import sha256

import numpy as np
import pandas as pd
import pytest

from research import technical_study as study
from research import range_study
from research import matched_study


def test_matched_study_blocks_source_and_split_drift_before_v3_read(tmp_path,monkeypatch):
    old,new = tmp_path/"old",tmp_path/"new"
    old.mkdir()
    new.mkdir()
    row = dict(day="a",instrument=study.INDEX,digest="one",audit={},training_windows={})
    original = dict(version=study.LEGACY_VERSION,dataset_id="original",sessions=[row])
    current = dict(version=study.VERSION,dataset_id="new",sessions=[row])
    (old/"manifest.json").write_text(json.dumps(original))
    (new/"manifest.json").write_text(json.dumps(current))
    prior = dict(dataset_id="original",development=["a"],reserved=["b"],excluded={})
    reads = []
    def load(path):
        reads.append(path)
        return pd.DataFrame(dict(feature=[1.])),prior
    monkeypatch.setattr(study,"load_history",load)
    with pytest.raises(ValueError,match="reserved"):
        matched_study.verify(old,dict(prior,reserved=["c"]),new)
    assert reads == [old]
    assert matched_study.verify(old,prior,new) == prior
    reads.clear()
    row["digest"] = "revised"
    (new/"manifest.json").write_text(json.dumps(current))
    with pytest.raises(ValueError, match="Source dates"):
        matched_study.verify(old,prior,new)
    assert not reads


def test_walk_forward_range_output_is_matched_and_causal(tmp_path, monkeypatch):
    dates = pd.bdate_range("2025-01-01",periods=46,tz="UTC")
    data = pd.DataFrame(dict(day=dates.strftime("%Y-%m-%d"),at=dates,realized_vol_30=1.))
    data.loc[40:,"realized_vol_30"] = 2.
    for h in study.HORIZONS:
        data[f"eligible_{h}"] = True
        data[f"matures_{h}"] = data["at"]+np.timedelta64(h,"m")
        data[f"max_up_return_{h}"] = np.tile([0.,.0025],23)*h/90
        data[f"max_down_return_{h}"] = .001
        data[f"future_range_{h}"] = data[f"max_up_return_{h}"]+.001
        data[f"return_{h}"] = 0.
    monkeypatch.setattr(range_study,"load_history",lambda _: (data,dict(dataset_version=study.VERSION)))
    output = tmp_path/"ranges"
    range_study.run(tmp_path,output)
    rows = pd.read_parquet(output/"range-predictions.parquet")
    assert len(rows) == 12 and (rows.train_through < rows.day).all()
    raw,scaled = rows.iloc[0],rows.iloc[1]
    assert raw.max_up_return_90_q50 == pytest.approx(.00125)
    assert scaled.max_up_return_90_q50 == pytest.approx(.0025)
    assert raw.max_up_return_90_touch_25bp == .5
    assert scaled.max_up_return_90_touch_50bp == .5
    assert (rows.max_up_return_90_touch_25bp >= rows.max_up_return_90_touch_50bp).all()
    assert (rows.max_up_return_120_touch_25bp >= rows.max_up_return_90_touch_25bp).all()
    report = json.loads((output/"range-report.json").read_text())
    assert "90 minutes · primary" in (output/"range-report.html").read_text(encoding="utf8")
    metrics = report["results"]
    assert report["scaled_minus_historical"]["90"]["max_down_return"]["median_mae"]["delta"] == pytest.approx(.001)
    assert metrics["historical"]["horizons"]["90"]["max_up_return"]["touch_rates"]["25"] == dict(
        predicted=pytest.approx((5*.5+22/45)/6), observed=.5)
    with pytest.raises(ValueError,match="unique forward windows"):
        range_study.compare(rows.iloc[1:],90)
    assert metrics["historical"]["horizons"]["90"]["max_down_return"]["median_mae"] == 0
    data.loc[40:,"max_up_return_120"] += .1
    changed = range_study.forecasts(data)
    pd.testing.assert_frame_equal(rows.filter(regex="_q|_touch").iloc[:10],
                                  changed.filter(regex="_q|_touch").iloc[:10])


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
                    version=study.LEGACY_VERSION,sessions=sessions)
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
    assert plan["selection_audit"]["moves"]["development"]["measured"] == 0
    (tmp_path/days[0]).write_bytes(b"changed")
    with pytest.raises(ValueError,match="checksum"):
        study.load_history(tmp_path)


def test_audit_counts_overlapping_reasons_without_using_holdout_moves():
    meta = {d:dict(audit=dict(count=375),absolute_move_bps=v)
            for d,v in zip("abcde",[10,20,30,100,200])}
    meta["b"]["audit"]["count"] = 120
    audit = study.selection_audit(meta,["a","d"],{"b":["short"],"c":["range","overlap"],"e":["range"]})
    assert audit["reasons"] == {"short":1,"range":2,"overlap":1}
    assert audit["moves"]["development"]["median_absolute_bps"] == 55
    assert audit["moves"]["excluded"] == dict(full_sessions=1,measured=1,median_absolute_bps=30)


def test_calibration_excludes_current_fold_and_single_class_history():
    pytest.importorskip("sklearn")
    def run(last):
        rows = pd.DataFrame(dict(day=[1,1,2,2,3,3],train_through=[0,0,1,1,2,2],
            truth=[1,1,-1,-1,*last],
            **{f"p_up_{m}":[.8,.9,.1,.2,.05,.95] for m in study.CLASSIFIERS}))
        report = study.calibrate(rows)
        assert report["xgboost"]["calls"] == 2
        assert report["xgboost"]["scores"]["raw"]["brier"] == pytest.approx(
            np.mean((np.array([.05,.95])-(np.array(last)==1))**2))
        calibrated = rows[["platt_xgboost","isotonic_xgboost"]]
        assert calibrated.iloc[:4].isna().all().all()
        assert calibrated.iloc[4:].notna().all().all()
        return calibrated
    pd.testing.assert_frame_equal(run([-1,1]),run([1,-1]))


def test_confidence_bands_ties_and_single_class():
    pytest.importorskip("sklearn")
    truth = np.array([-1,1,1,-1])
    calls = np.array([-1,1,-1,1])
    days = np.array(["a","a","b","c"])
    report = study.confidence_report(truth,calls,[0,1,.5,.6],days)
    assert report["brier"] == pytest.approx((.25+.36)/4)
    assert report["roc_auc"] == pytest.approx(.75)
    assert sum(b["calls"] for b in report["bands"].values()) == 4
    assert report["bands"]["60-65"]["accuracy"] == 0
    assert report["bands"]["80-100"]["sessions"] == 1
    assert report["bands"]["70-80"]["accuracy"] is None
    assert report["ranked"]["top 1%"]["coverage"] == .5
    single = study.confidence_report(truth[1:3],calls[1:3],[.75,.25],days[1:3])
    assert single["roc_auc"] is None
    assert single["log_loss"] == pytest.approx(-np.log(.75*.25)/2)
    with pytest.raises(ValueError,match="probability"):
        study.confidence_report(truth,calls,[0,1,np.nan,.6],days)


def test_walk_forward_is_causal_and_ablation_is_paired(tmp_path):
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
    assert report["calibration"]["rolling60"]["calls"] == 10
    rows.to_parquet(tmp_path/"calls.parquet",index=False)
    saved = pd.read_parquet(tmp_path/"calls.parquet")
    assert (saved.train_through < saved.day).all()
    assert set(report["confidence"]) == {"logistic_4","logistic_12","rolling60","xgboost"}
    for name in report["confidence"]:
        p = saved[f"p_up_{name}"]
        assert p.between(0,1).all()
        assert ((p-.5)*saved[name] >= 0).all()
        assert f"p_up_{name}" not in report["metrics"]
    json.dumps(report,allow_nan=False)
    assert set(report["indicator_effects"]) == set(study.FEATURES)
    assert report["fits"][0]["mean"] == pytest.approx(frame.iloc[:400][study.FEATURES].mean())
    frame.loc[450:,study.FEATURES] *= -100
    _,changed = study.study(frame,90)
    pd.testing.assert_frame_equal(rows.iloc[:50],changed.iloc[:50])
    frame.loc[450:453,"return_90"] = [-.002,.002,0,.0021]
    frame["barrier_90"] = frame.direction_90.astype(float)
    frame["barrier_exclude_90"] = None
    frame.loc[451,["barrier_90","barrier_exclude_90"]] = [np.nan,"ambiguous"]
    labels = study.movement_study(frame,90,sorted(frame.day.unique()))
    assert labels["neutral"]["distribution"][0] == 3
    assert labels["barrier_90"]["calls"] == 59
    assert labels["barrier_90"]["ambiguous"] == 1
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
        result,rows = study.study(frame,90)
    assert not rows.p_up_rolling60.equals(rows.p_up_logistic_12)
    curve = result["learning_curve"]
    assert curve["dates"] == list(dates[-5:].date.astype(str))
    assert {m["calls"] for m in curve["metrics"].values()} == {10}
    html = study.render(dict(results={90:result},development=dates,reserved=[],
                             excluded={},dataset_id="example"))
    assert "example" in html and "XGBoost" in html and "ema_cross" in html
    assert "Raw forecast confidence" in html and "top 5%" in html and "ROC-AUC" in html
    assert "Matched calibration" in html and "isotonic" in html and "Movement labels" in html
