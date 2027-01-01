"""Matched V3 and V4 development experiments. No worker or holdout scoring."""
import argparse
from hashlib import sha256
from importlib.metadata import version
import json
from pathlib import Path

import numpy as np
import pandas as pd

from research import range_study as ranges
from research import technical_study as tech
from research.historical_dataset import FEATURES, NEUTRAL_RETURN
from research.ml_dataset import HORIZONS
from research.v4_context import inventory

FUTURES = ["front_basis_bps","front_relative_volume_30","next_basis_bps","next_relative_volume_30"]
VIX = ["vix_fraction","vix_return_10"]
GROUPS = {"V3":[], "V4.1":FUTURES, "V4.2":VIX, "combined":FUTURES+VIX}
CLASSIFIERS = ("logistic","rolling60","xgboost")


def load(base, context, original):
    source, prior = inventory(base, original/"report.json")
    manifest = json.loads((context/"manifest.json").read_text(encoding="utf8"))
    digest = manifest.pop("dataset_id")
    if (sha256(json.dumps(manifest,sort_keys=True).encode()).hexdigest()!=digest
            or manifest["version"]!="indmoney-context-v1" or manifest["parent"]!=prior["dataset_id"]
            or manifest["features"]!=FUTURES+VIX
            or any(manifest[k]!=prior[k] for k in ("development","reserved"))
            or [s["day"] for s in manifest["sessions"]]!=sorted(source)):
        raise ValueError("Context manifest or split mismatch")
    data,plan = tech.load_history(base)
    if any(plan[k]!=prior[k] for k in ("development","reserved","excluded","dataset_id")):
        raise ValueError("Baseline changed")
    parts = []
    for meta in manifest["sessions"]:
        path = (context/meta["file"]).resolve()
        if (meta["index_digest"]!=source[meta["day"]] or path.parent!=context.resolve()
                or sha256(path.read_bytes()).hexdigest()!=meta["sha256"]):
            raise ValueError("Context provenance mismatch")
        if meta["day"] in plan["development"]:
            parts.append(pd.read_parquet(path,columns=["at",*FUTURES,*VIX]))
    extra = pd.concat(parts,ignore_index=True)
    if not extra["at"].equals(data["at"]) or not extra["at"].is_unique:
        raise ValueError("Context clocks differ")
    eligible = data[[f"eligible_{h}" for h in HORIZONS]].any(axis=1)
    if not np.isfinite(extra.loc[eligible,FUTURES+VIX].to_numpy()).all():
        raise ValueError("Missing eligible context. Rebuild the matched cohort before fitting")
    plan.update(context_id=digest, lost_windows=0, lost_sessions=0)
    return pd.concat([data,extra.drop(columns="at")],axis=1),plan


def calls(frame, h, features):
    days = sorted(frame.day.unique())
    target = f"direction_{h}"
    barrier = f"barrier_{h}"
    data = frame.loc[frame[f"eligible_{h}"]].sort_values("at").copy()
    change = data[f"return_{h}"]
    data["neutral"] = np.sign(change).where(change.abs()>NEUTRAL_RETURN+1e-12,0)
    if data[barrier].isna().any():
        raise ValueError("Ambiguous or missing barrier labels require an explicit matched subset")
    pieces = []
    for past,future in tech.folds(days):
        train = data.loc[data.day.isin(past)]
        test = data.loc[data.day.isin(future)]
        if train[f"matures_{h}"].max() >= test["at"].min():
            raise ValueError("Overlapping training targets")
        nonflat = train.loc[train[target]!=0]
        forward = test.loc[test[target]!=0]
        preds,probs,_ = tech.predict(nonflat,forward,h,False,features)
        if len(past)>60:
            rolling = tech.rolling_model(nonflat,target,past[-60:],features)
            preds["rolling60"] = rolling.predict(forward[features])
            probs["rolling60"] = rolling.predict_proba(forward[features])[:,1]
        else:
            preds["rolling60"],probs["rolling60"] = preds["logistic_12"],probs["logistic_12"]
        result = test[["day","at",target]].rename(columns={target:"truth"}).copy()
        result["train_through"] = past[-1]
        result["high_vol"] = test.realized_vol_30 > train.realized_vol_30.median()
        for key in ("majority","ridge",*CLASSIFIERS):
            name = "logistic_12" if key=="logistic" else key
            result.loc[forward.index,key] = preds[name]
            if key in CLASSIFIERS:
                result.loc[forward.index,"p_up_"+key] = probs[name]
        for key,label in (("neutral","neutral"),("first_hit",barrier)):
            fitted = tech.rolling_model(train,label,past,features)
            result[key+"_truth"] = test[label]
            result[key] = fitted.predict(test[features])
            result[key+"_majority"] = train[label].mode().iloc[0]
        pieces.append(result)
    return pd.concat(pieces,ignore_index=True)


def effect(out, control, key, truth):
    if not out[["day","at","train_through",truth]].equals(control[["day","at","train_through",truth]]):
        raise ValueError("Unmatched calls")
    def daily(frame):
        return frame[key].eq(frame[truth]).groupby(frame.day).mean().to_numpy()
    return tech.paired(daily(out),daily(control))


def evaluate(all_rows, control):
    out = all_rows.loc[all_rows.truth!=0].copy()
    ref = control.loc[control.truth!=0]
    y,days = out.truth.to_numpy(),out.day.to_numpy()
    results = dict(windows=len(out),flat=len(all_rows)-len(out),metrics={},
                   calibration=tech.calibrate(out,CLASSIFIERS))
    for key in ("majority","ridge",*CLASSIFIERS):
        pred = out[key].to_numpy()
        scores,_ = tech.summarize(y,pred,days)
        scores["vs_v3"] = effect(out,ref,key,"truth")
        scores["regime"] = {str(k):dict(calls=len(g),accuracy=float(g[key].eq(g.truth).mean()))
                            for k,g in out.groupby("high_vol")}
        if key in CLASSIFIERS:
            p = out["p_up_"+key].to_numpy()
            scores["confidence"] = tech.confidence_report(y,pred,p,days)
            mask = np.maximum(p,1-p)>=.6
            scores["confidence60"] = dict(calls=int(mask.sum()),coverage=float(mask.mean()),
                accuracy=float((pred[mask]==y[mask]).mean()) if mask.any() else None)
        results["metrics"][key] = scores
    for key in ("neutral","first_hit"):
        truth = key+"_truth"
        correct = all_rows[key].eq(all_rows[truth])
        results[key] = dict(calls=len(correct),accuracy=float(correct.mean()),
            majority=float(all_rows[key+"_majority"].eq(all_rows[truth]).mean()),
            recall={str(int(k)):float(g[key].eq(g[truth]).mean()) for k,g in all_rows.groupby(truth)},
            vs_v3=effect(all_rows,control,key,truth))
    return results,all_rows.join(out.filter(regex="^(platt|isotonic)_"))


def verify_baseline(predictions, original, h):
    previous = pd.read_parquet(original/f"predictions-{h}.parquet")
    baseline = predictions.loc[predictions.truth!=0].reset_index(drop=True)
    for name in ("at","day","train_through","truth","majority","ridge",*CLASSIFIERS,
                 *(f"{p}_{k}" for k in CLASSIFIERS for p in ("p_up","platt","isotonic"))):
        old = name.replace("logistic","logistic_12")
        pd.testing.assert_series_equal(baseline[name],previous[old],check_names=False,
                                       check_dtype=False,rtol=1e-7,atol=1e-8)


def run(base,context,original,output):
    import sklearn.linear_model
    import xgboost
    from threadpoolctl import threadpool_limits

    data,report = load(base,context,original)
    output.mkdir(exist_ok=False,parents=True)
    report.update(primary_minutes=90,initial=tech.INITIAL,step=tech.STEP,seed=tech.SEED,
        packages={k:version(k) for k in ("numpy","pandas","pyarrow","scikit-learn","xgboost")},
        hashes={p.name:sha256(p.read_bytes()).hexdigest() for p in
                map(Path,(__file__,tech.__file__,ranges.__file__))},results={})
    print("Verified development and reserved dates",len(report["development"]),len(report["reserved"]),flush=True)
    with threadpool_limits(limits=1):
        for h in (90,60,120):
            for group,extra in GROUPS.items():
                predictions = calls(data,h,FEATURES+extra)
                if group=="V3":
                    control = predictions
                result,rows = evaluate(predictions,control)
                if group=="V3":
                    verify_baseline(rows,original,h)
                rows.to_parquet(output/f"{group}-{h}.parquet",index=False)
                report["results"].setdefault(group,dict(features=FEATURES+extra,direction={}))["direction"][h]=result
                print(group,h,[round(result["metrics"][k]["accuracy"],5) for k in CLASSIFIERS],
                      "first hit",round(result["first_hit"]["accuracy"],5),flush=True)
        reference = ranges.forecasts(data)
        report["benchmarks"] = {method:{h:ranges.score(rows,h) for h in HORIZONS}
                                for method,rows in reference.groupby("method")}
        scaled = reference.loc[reference.method=="volatility_scaled"]
        for group,extra in GROUPS.items():
            rows = ranges.forecasts(data,tree_features=FEATURES+extra)
            if group=="V3":
                baseline = rows
            results = report["results"][group]
            results["range"] = {h:ranges.score(rows,h) for h in HORIZONS}
            results["range_windows"] = len(rows)
            for key,ref in (("vs_v3_tree",baseline),("vs_scaled",scaled)):
                matched = pd.concat([ref.assign(method="historical"),rows.assign(method="volatility_scaled")])
                results[key] = {h:ranges.compare(matched,h) for h in HORIZONS}
            rows.to_parquet(output/f"{group}-ranges.parquet",index=False)
            print(group,len(rows),"range bp",results["range"][90]["future_range"]["median_mae"]*10000,flush=True)
    (output/"report.json").write_text(json.dumps(report,indent=2,allow_nan=False),encoding="utf8")


if __name__=="__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ("base","context","original","output"):
        parser.add_argument(arg,type=Path)
    run(**vars(parser.parse_args()))
