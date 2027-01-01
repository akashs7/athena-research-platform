"""Offline, date-grouped walk-forward study of archived NIFTY direction."""
import argparse
from collections import Counter
from hashlib import sha256
from importlib.metadata import version
import json
from pathlib import Path

import numpy as np
import pandas as pd

from research.historical_dataset import BARRIER_VERSION, FEATURES, INDEX, LEGACY_VERSION, NEUTRAL_RETURN, VERSION
from research.ml_dataset import HORIZONS
from research.technical_report import render

SEED = 42
RESERVE = 30
INITIAL = 40
STEP = 5
CLASSIFIERS = ("logistic_4", "logistic_12", "rolling60", "xgboost")


def selection_audit(metadata, development, rejects):
    """Count all exclusions, but compare full-session moves only before the holdout."""
    reasons = Counter(reason for flags in rejects.values() for reason in (flags or ["unclassified"]))
    moves = {}
    for name,dates in (("development",development),("excluded",rejects)):
        full = [metadata[d] for d in dates if d <= development[-1] and metadata[d]["audit"]["count"] == 375]
        values = [m["absolute_move_bps"] for m in full if "absolute_move_bps" in m]
        moves[name] = dict(full_sessions=len(full), measured=len(values),
                           median_absolute_bps=float(np.median(values)) if values else None)
    return dict(through=development[-1], reasons=dict(reasons), moves=moves)


def load_history(root):
    """Verify the export and withhold the final block before loading any predictors."""
    manifest = json.loads((root/"manifest.json").read_text(encoding="utf8"))
    digest = manifest.pop("dataset_id")
    if (digest != sha256(json.dumps(manifest, sort_keys=True).encode()).hexdigest()
            or manifest["version"] not in (VERSION,BARRIER_VERSION,LEGACY_VERSION) or manifest["features"] != FEATURES
            or manifest["horizons"] != list(HORIZONS) or manifest["source"] != "indmoney"):
        raise ValueError("Incompatible or modified dataset")
    sessions = {}
    rejects = {}
    for meta in manifest["sessions"]:
        day = meta["day"]
        if meta["instrument"] != INDEX:
            continue
        if day in sessions or day in rejects:
            raise ValueError("Duplicate date")
        path = (root/meta["file"]).resolve()
        if path.parent != root.resolve() or sha256(path.read_bytes()).hexdigest() != meta["sha256"]:
            raise ValueError("Session checksum failed")
        audit = meta["audit"]
        if audit["eligible"] and not audit["flags"] and audit["count"] == 375:
            sessions[day] = (path,meta)
        else:
            rejects[day] = audit["flags"]
    dates = sorted(sessions)
    if len(dates) < INITIAL+RESERVE+2*STEP:
        raise ValueError("Need at least 80 eligible sessions including 30 reserved dates")
    frames = []
    for day in dates[:-RESERVE]:
        path,meta = sessions[day]
        frame = pd.read_parquet(path)
        clock = pd.date_range(day+" 03:46", periods=375, freq="min", tz="UTC")
        if not frame.day.eq(day).all() or not pd.DatetimeIndex(frame["at"]).as_unit("ns").equals(clock.as_unit("ns")):
            raise ValueError("Unexpected session clock")
        for h in HORIZONS:
            mask = frame[f"eligible_{h}"]
            selected = frame.loc[mask]
            returns = selected[f"return_{h}"]
            if (selected.empty or len(selected) != meta["training_windows"][str(h)]
                    or not np.isfinite(selected[FEATURES].to_numpy()).all()
                    or not np.isfinite(returns).all()
                    or not selected[f"direction_{h}"].eq(np.sign(returns)).all()
                    or not selected[f"matures_{h}"].eq(selected["at"]+np.timedelta64(h,"m")).all()
                    or selected[f"matures_{h}"].max() > clock[-1]):
                raise ValueError("Invalid eligible window")
        frames.append(frame)
    metadata = {m["day"]:m for m in manifest["sessions"] if m["instrument"] == INDEX}
    audit = selection_audit(metadata, dates[:-RESERVE], rejects)
    return pd.concat(frames,ignore_index=True), dict(dataset_id=digest, excluded=rejects,
        dataset_version=manifest["version"], selection_audit=audit,
        development=dates[:-RESERVE], reserved=dates[-RESERVE:])


def folds(days):
    for stop in range(INITIAL, len(days), STEP):
        yield days[:stop], days[stop:stop+STEP]


def predict(train, test, horizon, ablate, features=FEATURES):
    from sklearn.linear_model import LogisticRegression, Ridge
    from sklearn.preprocessing import StandardScaler
    from xgboost import XGBClassifier

    scale = StandardScaler()
    x = scale.fit_transform(train[features])
    future = scale.transform(test[features])
    y = train[f"direction_{horizon}"].to_numpy()
    if len(np.unique(y)) < 2:
        raise ValueError("Both directions required in training")
    predictions = {"majority":np.full(len(test), 1 if y.sum() >= 0 else -1)}
    ridge = Ridge(alpha=1).fit(x,train[f"return_{horizon}"])
    predictions["ridge"] = np.sign(ridge.predict(future))
    specs = {"logistic_4":slice(4),"logistic_12":slice(None)}
    if ablate:
        for i,name in enumerate(features):
            specs["without_"+name] = np.arange(len(features)) != i
    fit = dict(mean=scale.mean_.tolist(),std=scale.scale_.tolist())
    probabilities = {}
    for name,columns in specs.items():
        model = LogisticRegression(max_iter=500).fit(x[:,columns],y)
        predictions[name] = model.predict(future[:,columns])
        if name in CLASSIFIERS:
            probabilities[name] = model.predict_proba(future[:,columns])[:,1]
        if name == "logistic_12":
            fit.update(weights=model.coef_[0].tolist(),bias=float(model.intercept_[0]))
    tree = XGBClassifier(n_estimators=60,max_depth=3,learning_rate=.05,
                         tree_method="hist",n_jobs=2,random_state=SEED)
    tree.fit(x,(y>0).astype(int))
    predictions["xgboost"] = 2*tree.predict(future).astype(int)-1
    probabilities["xgboost"] = tree.predict_proba(future)[:,1]
    return predictions,probabilities,fit


def confidence_report(truth, guesses, p_up, days):
    """Describe non-flat forward calls. Ranked subsets are retrospective, not entry rules."""
    from sklearn.metrics import log_loss, roc_auc_score

    p_up = np.asarray(p_up, dtype=float)
    if not np.isfinite(p_up).all() or np.any((p_up < 0) | (p_up > 1)):
        raise ValueError("Invalid UP probability")
    up = truth == 1
    correct = guesses == truth
    confidence = np.maximum(p_up, 1-p_up)

    def subset(mask):
        count = int(mask.sum())
        return dict(calls=count, sessions=int(np.unique(days[mask]).size),
                    coverage=count/len(truth),
                    confidence=float(confidence[mask].mean()) if count else None,
                    accuracy=float(correct[mask].mean()) if count else None)

    edges = (50,52,55,60,65,70,80,100)
    bins = np.searchsorted(np.array(edges[1:-1])/100, confidence, side="right")
    bands = {f"{low}-{high}":subset(bins == i)
             for i,(low,high) in enumerate(zip(edges,edges[1:]))}
    ranked = {}
    ordered = np.sort(confidence)
    for pct in (1,5,10,20):
        cutoff = ordered[-int(np.ceil(len(ordered)*pct/100))]
        ranked[f"top {pct}%"] = dict(cutoff=float(cutoff), **subset(confidence >= cutoff))
    return dict(brier=float(np.mean((p_up-up)**2)),
                log_loss=float(log_loss(up.astype(int),p_up,labels=[0,1])),
                roc_auc=float(roc_auc_score(up,p_up)) if up.any() and not up.all() else None,
                bands=bands, ranked=ranked)


def summarize(truth, guesses, groups):
    calls = guesses != 0
    correct = guesses == truth
    scores = pd.Series(correct).groupby(groups).mean().to_numpy()
    recall = [correct[truth == sign].mean() for sign in (-1,1) if np.any(truth==sign)]
    return dict(calls=int(calls.sum()),abstentions=int((~calls).sum()),
                accuracy=float(correct.mean()),balanced_accuracy=float(np.mean(recall)),
                session_accuracy=float(scores.mean())),scores


def paired(scores, reference):
    """Paired session differences, resampled in consecutive five-session blocks."""
    delta = scores-reference
    rng = np.random.default_rng(SEED)
    starts = rng.integers(len(delta), size=(2000, (len(delta)+STEP-1)//STEP))
    indices = (starts[:,:,None]+np.arange(STEP))%len(delta)
    means = delta[indices.reshape(2000,-1)[:,:len(delta)]].mean(axis=1)
    return dict(delta=float(delta.mean()),interval95=np.quantile(means,[.025,.975]).tolist())


def rolling_model(training, target, days, features=FEATURES):
    from sklearn.linear_model import LogisticRegression
    from sklearn.pipeline import make_pipeline
    from sklearn.preprocessing import StandardScaler

    recent = training.loc[training.day.isin(days)]
    rolling = make_pipeline(StandardScaler(),LogisticRegression(max_iter=500))
    return rolling.fit(recent[features],recent[target])


def calibrate(out, classifiers=CLASSIFIERS):
    """Each fold can use only earlier out-of-sample calls with mature labels."""
    from sklearn.isotonic import IsotonicRegression
    from sklearn.linear_model import LogisticRegression
    from sklearn.metrics import log_loss

    truth = (out.truth.to_numpy() == 1).astype(int)
    report = {}
    for name in classifiers:
        raw = out[f"p_up_{name}"].to_numpy(dtype=float)
        p = np.clip(raw,1e-7,1-1e-7)
        logits = np.log(p/(1-p)).reshape(-1,1)
        platt = np.full(len(out),np.nan)
        isotonic = np.full(len(out),np.nan)
        for cutoff,indices in out.groupby("train_through").indices.items():
            prior = (out.day <= cutoff).to_numpy()
            if np.unique(truth[prior]).size < 2:
                continue
            sigmoid = LogisticRegression().fit(logits[prior],truth[prior])
            platt[indices] = sigmoid.predict_proba(logits[indices])[:,1]
            iso = IsotonicRegression(out_of_bounds="clip").fit(raw[prior],truth[prior])
            isotonic[indices] = iso.predict(raw[indices])
        out[f"platt_{name}"] = platt
        out[f"isotonic_{name}"] = isotonic
        keep = np.isfinite(platt) & np.isfinite(isotonic)
        scores = {}
        if keep.any():
            for method,values in (("raw",raw),("platt",platt),("isotonic",isotonic)):
                scores[method] = dict(brier=float(np.mean((values[keep]-truth[keep])**2)),
                    log_loss=float(log_loss(truth[keep],values[keep],labels=[0,1])))
        report[name] = dict(calls=int(keep.sum()),sessions=int(out.day[keep].nunique()),scores=scores)
    return report


def movement_study(eligible, horizon, days):
    """Match a three-class logistic model and binary baseline on the same evaluation rows."""
    data = eligible.sort_values("at").copy()
    change = data[f"return_{horizon}"]
    data["neutral"] = np.sign(change).where(change.abs() > NEUTRAL_RETURN+1e-12,0)
    barrier = f"barrier_{horizon}"
    targets = ["neutral"]
    if barrier in data:
        targets.append(barrier)
    comparison = {}
    for target in targets:
        correct = baseline = calls = skipped = 0
        counts = Counter()
        for past,future in folds(days):
            train = data.loc[data.day.isin(past) & data[target].notna()]
            test = data.loc[data.day.isin(future) & data[target].notna()]
            if train[f"matures_{horizon}"].max() >= data.loc[data.day.isin(future),"at"].min():
                raise ValueError("Training target overlaps evaluation")
            directional = train.loc[train[target]!=0]
            if test.empty or directional[target].nunique() < 2:
                skipped += len(test)
                continue
            model = rolling_model(train,target,past)
            binary = rolling_model(directional,target,past).predict(test[FEATURES])
            actual = test[target].to_numpy()
            correct += int((model.predict(test[FEATURES]) == actual).sum())
            baseline += int((binary == actual).sum())
            counts.update(map(int,actual))
            calls += len(test)
        evaluated = data.loc[data.day.isin(days[INITIAL:])]
        comparison[target] = dict(calls=calls, skipped=skipped, excluded=int(evaluated[target].isna().sum()),
            distribution=dict(counts),accuracy=correct/calls if calls else None,
            binary_accuracy=baseline/calls if calls else None)
        if target == barrier:
            comparison[target]["ambiguous"] = int(evaluated[f"barrier_exclude_{horizon}"].eq("ambiguous").sum())
    return comparison


def study(frame,horizon):
    eligible = frame.loc[frame[f"eligible_{horizon}"]]
    target = f"direction_{horizon}"
    sample = eligible.loc[eligible[target]!=0].sort_values("at")
    days = sorted(frame.day.unique())
    if sorted(sample.day.unique()) != days:
        raise ValueError("No directional labels for a development date")
    pieces, fits, curve = [], [], []
    for past, future in folds(days):
        training = sample.loc[sample.day.isin(past)]
        test = sample.loc[sample.day.isin(future)]
        if training[f"matures_{horizon}"].max() >= test["at"].min():
            raise ValueError("Training target overlaps evaluation")
        guesses,probabilities,fit = predict(training,test,horizon,horizon==90)
        if len(past) > 60:
            rolling = rolling_model(training,target,past[-60:])
            guesses["rolling60"] = rolling.predict(test[FEATURES])
            probabilities["rolling60"] = rolling.predict_proba(test[FEATURES])[:,1]
        else:
            guesses["rolling60"] = guesses["logistic_12"]
            probabilities["rolling60"] = probabilities["logistic_12"]
        if horizon == 90 and len(past) >= 120:
            # Compare history lengths over identical forward dates.
            runs = {str(n):rolling_model(training,target,past[-n:]).predict(test[FEATURES])
                    for n in (30,90,120)}
            curve.append(pd.DataFrame(dict(day=test.day,truth=test[target],
                expanding=guesses["logistic_12"],**{"60":guesses["rolling60"]},**runs)))
        fits.append(dict(train_through=past[-1],train_days=len(past),test_days=future,**fit))
        pieces.append(pd.DataFrame(dict(day=test.day,at=test["at"],truth=test[target],**guesses,
            train_through=past[-1], **{f"p_up_{k}":v for k,v in probabilities.items()})))
    out = pd.concat(pieces,ignore_index=True)
    metrics, scores = {}, {}
    for name in guesses:
        metrics[name],scores[name] = summarize(out.truth.to_numpy(),out[name].to_numpy(),out.day.to_numpy())
    confidence = {name:confidence_report(out.truth.to_numpy(),out[name].to_numpy(),
                  out[f"p_up_{name}"].to_numpy(),out.day.to_numpy()) for name in CLASSIFIERS}
    for name,series in scores.items():
        metrics[name]["vs_majority"] = paired(series,scores["majority"])
        metrics[name]["vs_logistic_12"] = paired(series,scores["logistic_12"])
    effects = {k.removeprefix("without_"):paired(scores["logistic_12"],v)
               for k,v in scores.items() if k.startswith("without_")}
    evaluation = eligible.loc[eligible.day.isin(days[INITIAL:])]
    learning = {}
    if curve:
        paired_dates = pd.concat(curve,ignore_index=True)
        learning["dates"] = sorted(paired_dates.day.unique())
        learning["metrics"] = {name:summarize(paired_dates.truth.to_numpy(),
            paired_dates[name].to_numpy(),paired_dates.day.to_numpy())[0]
            for name in ("30","60","90","120","expanding")}
    blocks = []
    for start in range(0,len(days)-INITIAL,30):
        dates = days[INITIAL+start:INITIAL+start+30]
        accuracy = {k:float(v[start:start+30].mean()) for k,v in scores.items()
                    if not k.startswith("without_")}
        blocks.append(dict(first=dates[0],last=dates[-1],count=len(dates),accuracy=accuracy))
    return dict(fits=fits, metrics=metrics, confidence=confidence, calibration=calibrate(out),
                movement=movement_study(eligible,horizon,days), indicator_effects=effects,
                blocks=blocks, learning_curve=learning, coverage=len(out)/len(evaluation),
                added_eight=paired(scores["logistic_12"],scores["logistic_4"]),
                evaluated_sessions=len(days)-INITIAL, windows=len(out),
                flat_excluded=len(evaluation)-len(out), up=int((out.truth==1).sum())),out


def run(root, output):
    from threadpoolctl import threadpool_limits
    import xgboost  # Load native libraries before applying thread limits.
    import sklearn.linear_model

    frame,report = load_history(root)
    output.mkdir(parents=True,exist_ok=False)
    report.update(features=FEATURES,seed=SEED,script_sha256=sha256(Path(__file__).read_bytes()).hexdigest(),
                  primary_minutes=90, initial_dates=INITIAL, refit_dates=STEP,
                  packages={k:version(k) for k in ("numpy","pandas","scikit-learn","xgboost","pyarrow")},
                  results={})
    with threadpool_limits(limits=1):
        for h in HORIZONS:
            result,rows = study(frame,h)
            report["results"][h] = result
            rows.to_parquet(output/f"predictions-{h}.parquet",index=False)
            print(h,result["windows"],{k:round(v["accuracy"],5) for k,v in result["metrics"].items()
                                       if not k.startswith("without_")},flush=True)
    (output/"report.json").write_text(json.dumps(report,indent=2,allow_nan=False),encoding="utf8")
    (output/"report.html").write_text(render(report),encoding="utf8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dataset",type=Path)
    parser.add_argument("output",type=Path)
    args = parser.parse_args()
    run(args.dataset,args.output)
