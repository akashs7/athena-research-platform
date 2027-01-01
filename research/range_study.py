"""Offline walk-forward benchmarks for NIFTY excursions and terminal returns."""
import argparse
from hashlib import sha256
import json
from pathlib import Path

import numpy as np
import pandas as pd

from research.historical_dataset import VERSION
from research.ml_dataset import HORIZONS
from research.range_report import render
from research.technical_study import INITIAL, STEP, folds, load_history, paired

QUANTILES = (10, 25, 50, 75, 90)
LEVELS_BPS = (10, 25, 50, 75, 100)
TARGETS = ("max_up_return", "max_down_return", "future_range", "return")


def forecasts(frame, *, tree_features=None):
    """Match the samples across horizons so touch probabilities share a denominator."""
    days = sorted(frame.day.unique())
    eligible = frame[[f"eligible_{h}" for h in HORIZONS]].all(axis=1)
    sample = frame.loc[eligible & (frame.realized_vol_30 > 0)].sort_values("at").copy()
    if sorted(sample.day.unique()) != days or len(days) <= INITIAL:
        raise ValueError("Need positive-volatility common windows on each development date")
    sample["slot"] = sample["at"].dt.hour*2 + sample["at"].dt.minute//30
    columns = [f"{target}_{h}" for h in HORIZONS for target in TARGETS]
    if not np.isfinite(sample[columns].to_numpy()).all():
        raise ValueError("Missing or non-finite range target")
    for side in TARGETS[:2]:
        values = sample[[f"{side}_{h}" for h in HORIZONS]].to_numpy()
        if (values < 0).any() or (np.diff(values,axis=1) < 0).any():
            raise ValueError("Inconsistent excursion across horizons")

    pieces = []
    for past, future in folds(days):
        train = sample.loc[sample.day.isin(past)]
        test = sample.loc[sample.day.isin(future)]
        if train[f"matures_{max(HORIZONS)}"].max() >= test["at"].min():
            raise ValueError("Training target overlaps evaluation")
        if tree_features is not None:
            from sklearn.tree import DecisionTreeRegressor

            # One partition for every horizon preserves nested touch probabilities.
            tree = DecisionTreeRegressor(max_depth=4,min_samples_leaf=500,random_state=42)
            tree.fit(train[tree_features],train[columns])
            train_group = tree.apply(train[tree_features])
            test_group = tree.apply(test[tree_features])
            methods = ("tree",)
        else:
            train_group, test_group = train.slot, test.slot
            methods = ("historical", "volatility_scaled")
        for slot, current in test.groupby(test_group):
            prior = train.loc[train_group == slot]
            if prior.empty:
                raise ValueError("No earlier observations for forecast time slot")
            history = prior[columns].to_numpy()
            for method in methods:
                if method != "volatility_scaled":
                    values = history
                    scale = np.ones(len(current))
                else:
                    values = history / prior.realized_vol_30.to_numpy()[:,None]
                    scale = current.realized_vol_30.to_numpy()
                quantiles = np.quantile(values,np.array(QUANTILES)/100,axis=0)
                result = dict(day=current.day, at=current["at"], train_through=past[-1],
                              method=method, training_windows=len(prior))
                for i,col in enumerate(columns):
                    result[col] = current[col]
                    for q,estimate in zip(QUANTILES,quantiles[:,i]):
                        result[f"{col}_q{q}"] = scale*estimate
                    if col.startswith("max_"):
                        ordered = np.sort(values[:,i])
                        for level in LEVELS_BPS:
                            threshold = (level/10000)/scale
                            below = np.searchsorted(ordered,threshold,side="left")
                            result[f"{col}_touch_{level}bp"] = (len(prior)-below)/len(prior)
                pieces.append(pd.DataFrame(result))
    return pd.concat(pieces,ignore_index=True).sort_values(["at","method"]).reset_index(drop=True)


def score(rows, horizon):
    metrics = {}
    for target in TARGETS:
        col = f"{target}_{horizon}"
        observed = rows[col].to_numpy()
        losses = {}
        for q in QUANTILES:
            error = observed-rows[f"{col}_q{q}"].to_numpy()
            losses[q] = float(np.maximum(q/100*error,(q/100-1)*error).mean())
        low, high = rows[f"{col}_q10"], rows[f"{col}_q90"]
        item = dict(median_mae=float(np.abs(observed-rows[f"{col}_q50"]).mean()),
                    pinball=losses, coverage80=float(((low <= observed) & (observed <= high)).mean()),
                    width80=float((high-low).mean()))
        if target.startswith("max_"):
            item["touch_brier"] = {
                b:float(((rows[f"{col}_touch_{b}bp"]-(observed >= b/10000))**2).mean())
                for b in LEVELS_BPS}
            item["touch_rates"] = {
                b:dict(predicted=float(rows[f"{col}_touch_{b}bp"].mean()),
                       observed=float((observed >= b/10000).mean()))
                for b in LEVELS_BPS}
        metrics[target] = item
    return metrics


def compare(rows, horizon):
    """Scaled minus historical loss, pairing the same decisions within each date."""
    keys = ["day", "at", "train_through"]
    raw, scaled = (rows.loc[rows.method == method].set_index(keys).sort_index()
                   for method in ("historical", "volatility_scaled"))
    if not raw.index.is_unique or not raw.index.equals(scaled.index) or raw.empty:
        raise ValueError("Range methods must share unique forward windows")

    def daily(frame, name):
        errors = np.column_stack([frame[name] - frame[f"{name}_q{q}"] for q in QUANTILES])
        q = np.array(QUANTILES)/100
        losses = pd.DataFrame(dict(
            mean_pinball=np.maximum(q*errors, (q-1)*errors).mean(axis=1),
            median_mae=np.abs(errors[:,QUANTILES.index(50)])), index=frame.index)
        return losses.groupby(level="day").mean()

    comparisons = {}
    for target in TARGETS:
        name = f"{target}_{horizon}"
        if not raw[name].equals(scaled[name]):
            raise ValueError("Range targets disagree")
        a, b = daily(raw,name), daily(scaled,name)
        comparisons[target] = {k:paired(b[k].to_numpy(), a[k].to_numpy()) for k in a}
    return comparisons


def run(root, output):
    frame,report = load_history(root)
    if report["dataset_version"] != VERSION:
        raise ValueError("Range study requires a v3 historical export")
    rows = forecasts(frame)
    report.update(primary_minutes=90,initial_dates=INITIAL,refit_dates=STEP,
                  scaled_minus_historical={h:compare(rows,h) for h in HORIZONS},
                  script_sha256=sha256(Path(__file__).read_bytes()).hexdigest(),
                  results={method:dict(windows=len(group),sessions=int(group.day.nunique()),
                                       horizons={h:score(group,h) for h in HORIZONS})
                           for method,group in rows.groupby("method")})
    output.mkdir(parents=True,exist_ok=False)
    rows.to_parquet(output/"range-predictions.parquet",index=False)
    (output/"range-report.json").write_text(json.dumps(report,indent=2,allow_nan=False),encoding="utf8")
    (output/"range-report.html").write_text(render(report),encoding="utf8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dataset",type=Path)
    parser.add_argument("output",type=Path)
    args = parser.parse_args()
    run(args.dataset,args.output)
