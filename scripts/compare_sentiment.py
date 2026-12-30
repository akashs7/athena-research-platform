"""Read-only paired sentiment study. Run from the repository root."""
import argparse
import json
import os
from datetime import datetime
from pathlib import Path

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from data_platform.storage.context_store import load_day
from monitor import lab
from research.context import Context, UTC
from research.finbert import FinBERT, MODEL, REVISION, paired
from research.replay import MINUTE, session_bounds

NAMES = ("VADER", "FinBERT")
HORIZONS = (60, 120)


def direction(value):
    return 1 if value >= .05 else -1 if value <= -.05 else 0


def forward(timeline, contexts):
    """One forecast per new snapshot, on its first decision minute."""
    seen, outcomes = set(), []
    for i, minute in enumerate(timeline):
        now = datetime.fromisoformat(minute["at"])
        values = [contexts[name].at(now).get("news_sentiment") for name in NAMES]
        if not all(values) or values[0]["reused"] or values[0]["observed"] in seen:
            continue
        seen.add(values[0]["observed"])
        for horizon in HORIZONS:
            window = timeline[i:i+horizon+1]
            if len(window) != horizon+1 or any(
                not m["spot"] or datetime.fromisoformat(m["at"]) != now+j*MINUTE
                or any(c in m["failed"] for c in ("Fresh index", "Index cadence", "Unique observations"))
                for j, m in enumerate(window)
            ):
                continue
            change = window[-1]["spot"]/minute["spot"]-1
            outcomes.append(dict(at=minute["at"], observed=values[0]["observed"], minutes=horizon,
                                 change_pct=100*change, scores={name:v["scaled"] for name,v in zip(NAMES, values)}))
    return outcomes


def accuracy(outcomes):
    result = {}
    for horizon in HORIZONS:
        samples = [x for x in outcomes if x["minutes"] == horizon]
        moves = [x for x in samples if x["change_pct"] != 0]
        shared = [x for x in moves if all(direction(v) for v in x["scores"].values())]
        def hit_rate(rows, name):
            return sum(direction(x["scores"][name])*x["change_pct"] > 0 for x in rows)/len(rows) if rows else None

        stats = dict(windows=len(samples), flat=len(samples)-len(moves), both_called=len(shared))
        for name in NAMES:
            calls = [x for x in moves if direction(x["scores"][name])]
            stats[name] = dict(calls=len(calls), abstained=len(moves)-len(calls),
                               hit_rate=hit_rate(calls, name), paired_hit_rate=hit_rate(shared, name))
        result[horizon] = stats
    return result


def study(session, day, schedule, rows, scorer, threshold):
    vader, finbert, pairs = paired(rows, scorer)
    report = dict(day=day, snapshots=len(rows), excluded_items=sum(len(r["news"]) for r in rows)-len(pairs),
                  observations=pairs, outcomes=[], strategy=None,
                  vader_versions=sorted({r.get("news_model", {}).get("version", "unknown") for r in rows if r["news"]}))
    if not pairs:
        return dict(report, status="no paired headlines")
    contexts = dict(zip(NAMES, (Context(vader), Context(finbert))))
    request = lab.Experiment(dataset=day, threshold=threshold, variants=[
        lab.Variant(name=name, threshold=threshold, factors={"news_sentiment":1}) for name in NAMES])
    run = lab.compare(session, request, day, schedule, study_contexts=contexts)
    report["outcomes"] = forward(run["timeline"], contexts)
    report["coverage"] = run["coverage"]
    runs = [run["results"][0], *run["variants"]]
    report["missing_minutes"] = {r["strategy"]:r["missing_context"] for r in run["variants"]}
    if not run["coverage"]["eligible"]:
        return dict(report, status="no eligible decisions")
    if any(not m["spot"] for m in run["timeline"][1:]):
        return dict(report, status="missing index minutes after open")
    if any(r["unresolved"] or r.get("missing_context") for r in runs):
        return dict(report, status="unresolved position or incomplete sentiment coverage")
    baseline = runs[0]["net"] or 0
    report["strategy"] = {r["strategy"]:dict(trades=r["trades"], wins=r["wins"],
        fees_paise=r["fees"], net_paise=r["net"] or 0, drawdown_paise=r["drawdown"],
        delta_paise=(r["net"] or 0)-baseline) for r in runs}
    return dict(report, status="evaluated")


def summarize(days):
    unique = {p["text_sha256"]:p for d in days for p in d["observations"]}
    results = [d["strategy"] for d in days if d["strategy"]]
    return dict(unique_titles=len(unique),
                label_agreement=(sum(direction(p["vader"]) == direction(p["finbert"]) for p in unique.values())
                                 / len(unique) if unique else None),
                accuracy=accuracy([x for d in days for x in d["outcomes"]]),
                comparable_sessions=len(results),
                strategy_totals={name:{key:sum(r[name][key] for r in results)
                                 for key in ("net_paise","delta_paise","trades","wins","fees_paise")}
                                 for name in results[0]} if results else None)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("days", nargs="+")
    parser.add_argument("--threshold", type=float, default=.60)
    args = parser.parse_args()
    schedule = json.loads(Path("config/sessions.json").read_text())
    days = sorted(set(args.days))
    for day in days:
        if day not in schedule or session_bounds(day, schedule)[1] > datetime.now(UTC):
            parser.error("Expected completed sessions in config/sessions.json")
    if not 0 < args.threshold <= 1:
        parser.error("Threshold must be in (0,1]")
    url = os.environ.get("DATABASE_URL")
    if not url:
        parser.error("Set DATABASE_URL to the market database")
    engine = create_engine(url)
    if engine.dialect.name == "postgresql":
        engine = engine.execution_options(isolation_level="REPEATABLE READ", postgresql_readonly=True)
    scorer = FinBERT()
    reports = []
    for day in days:
        with Session(engine) as session:
            reports.append(study(session, day, schedule, load_day(session, day), scorer, args.threshold))
    print(json.dumps(dict(model=MODEL, revision=REVISION, threshold=args.threshold,
                          summary=summarize(reports), sessions=reports), allow_nan=False, indent=2))


if __name__ == "__main__":
    main()
