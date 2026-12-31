"""Offline walk-forward study. No changes to the worker, market database or model registry."""
import argparse
from collections import Counter
from decimal import InvalidOperation
from datetime import date, datetime
import json
import math
import os
from pathlib import Path

import numpy as np
from sqlalchemy import create_engine, inspect, select
from sqlalchemy.engine import URL
from sqlalchemy.orm import Session

from data_platform.storage.models import ArticleVersion
from paper.broker import Broker, Rules, events
from paper.cross_broker import Comparison, INDEX_BPS, option_flags
from paper.decision import advance
from paper.replay import frames
from research.articles import paired_scores
from research.finbert import REVISION
from research.quotes import contract_key
from research.replay import MINUTE, UTC, session_bounds, utc
from research.tuning import _fit_ridge

VARIANTS = ("headline", "content", "combined", "divergence")
MIN_DAYS = 5
MIN_ROWS = 30


class Verified(Comparison):
    """Only accept evidence already received at the replay clock, including exit quotes."""
    def tick(self, tick, now):
        index = self.nearest(utc(tick.observed_at), now)
        other = self.samples[index]["spot"] if index is not None else None
        return bool(other and abs(tick.price-other) <= other*INDEX_BPS/10000)

    def book(self, q, terms, now):
        index = self.nearest(utc(q.observed_at), now)
        if index is None or q.bid is None or q.ask is None:
            return False
        key = contract_key(terms.expiry, terms.strike, terms.side, terms.lot)
        pair = self.samples[index]["books"].get(key)
        try:
            bid, ask, _ = option_flags((q.bid, q.ask), pair, terms.tick)
            return not (bid or ask)
        except (TypeError, ValueError, InvalidOperation):
            return False


def fit(history):
    """Ridge on 90-minute up/down labels from earlier completed sessions only."""
    if len(history) < MIN_ROWS or len({r["day"] for r in history}) < MIN_DAYS:
        return None
    y = np.array([r["direction"] for r in history])
    if len(set(y)) < 2:
        return None
    columns, stats = [], {}
    for name in sorted(set().union(*(r["features"] for r in history))):
        values = np.array([r["features"].get(name, np.nan) for r in history], dtype=float)
        good = np.isfinite(values)
        if good.sum() < MIN_ROWS:
            continue
        mean, std = float(values[good].mean()), float(values[good].std())
        if std < 1e-10:
            continue
        columns.append(np.where(good, (values-mean)/std, 0))
        stats[name] = dict(mean=mean, std=std, available=int(good.sum()))
    if not columns:
        return None
    beta = _fit_ridge(np.column_stack([np.ones(len(history)), *columns]), y, alpha=1.0)
    for name, coef in zip(stats, beta[1:], strict=True):
        stats[name]["weight"] = float(coef)
    return dict(through=max(r["day"] for r in history), samples=len(history),
                bias=float(beta[0]), indicators=stats)


def predict(model, features):
    terms = {k: p["weight"]*(features[k]-p["mean"])/p["std"]
             for k, p in model["indicators"].items() if k in features}
    return math.tanh(model["bias"]+sum(terms.values())), terms


def outcomes(day, minutes):
    labels, results = [], {}
    for horizon in (60, 90, 120):
        counts, shared = {}, Counter()
        for i, row in enumerate(minutes[:-horizon]):
            if not row["scores"]:
                continue
            window = minutes[i:i+horizon+1]
            if any(not m["price"] or m["at"] != row["at"]+j*MINUTE for j,m in enumerate(window)):
                continue
            move = window[-1]["price"]-row["price"]
            if horizon == 90 and move:
                labels.append(dict(day=day, features=row["features"], direction=1 if move > 0 else -1))
            if move and all(abs(row["scores"].get(k, 0)) >= .05 for k in ("headline", "content")):
                shared["calls"] += 1
                for key in ("headline", "content"):
                    shared[key] += int(row["scores"][key]*move > 0)
            for name, score in row["scores"].items():
                metrics = counts.setdefault(name, dict(windows=0, calls=0, correct=0, flat=0, abstained=0))
                metrics["windows"] += 1
                if not move:
                    metrics["flat"] += 1
                elif abs(score) < .05:
                    metrics["abstained"] += 1
                else:
                    metrics["calls"] += 1
                    metrics["correct"] += int(score*move > 0)
        for metrics in counts.values():
            metrics["accuracy"] = metrics["correct"]/metrics["calls"] if metrics["calls"] else None
        if shared["calls"]:
            counts["paired_sentiment"] = dict(calls=shared["calls"],
                headline_accuracy=shared["headline"]/shared["calls"],
                content_accuracy=shared["content"]/shared["calls"],
                gain_pp=100*(shared["content"]-shared["headline"])/shared["calls"])
        results[horizon] = counts
    return labels, results


def performance(conn, broker):
    peak = drawdown = fees = trades = wins = 0
    query = select(events).where(events.c.account == broker.account).order_by(events.c.at)
    for row in conn.execute(query):
        value = row.state["realised"] + (row.state["unrealised"] or 0)
        peak = max(peak, value)
        drawdown = max(drawdown, peak-value)
        fees += row.details.get("fee", 0)
        if row.action == "SELL":
            trades += 1
            wins += int(row.details["pnl"] > 0)
    unresolved = bool(broker.state["position"] or broker.state["unresolved"])
    return dict(trades=trades, wins=wins, fees_paise=fees, unresolved=unresolved,
                net_paise=None if unresolved else broker.state["realised"],
                drawdown_paise=None if unresolved else drawdown)


def study(session, day, calendar, history):
    if any(row["day"] >= day for row in history):
        raise ValueError("Training sessions must precede evaluation")
    start, end = session_bounds(day, calendar)
    gate = Verified(session, start, end)
    report = dict(day=day, independent_batches=len(gate.times), slow_batches=gate.slow,
                  minutes=int((end-start)/MINUTE))
    if not gate.times:
        return dict(report, status="no independent observations"), []
    if not inspect(session.connection()).has_table("article_versions"):
        return dict(report, status="no article archive"), []
    versions = [(utc(at), payload) for at,payload in session.execute(
        select(ArticleVersion.observed_at, ArticleVersion.payload).where(
            ArticleVersion.trading_day == date.fromisoformat(day), ArticleVersion.observed_at < end)
        .order_by(ArticleVersion.observed_at))]
    complete = [p for _,p in versions if p.get("content_at") and p.get("revision") == REVISION]
    publishers = {}
    for available, p in versions:
        publisher = publishers.setdefault(p["publisher"], Counter())
        publisher["versions"] += 1
        publisher[p["status"]] += 1
        if p.get("content_at") and p.get("revision") == REVISION:
            publisher["scored"] += 1
            publisher["total_delay_seconds"] += (available-datetime.fromisoformat(p["retrieved_at"])).total_seconds()
    report.update(article_versions=len(versions), scored_versions=len(complete),
                  publishers=publishers,
                  opposite_signs=sum(p["opposite"] for p in complete),
                  unique_bodies=len({p["content_hash"] for p in complete}))
    if not complete:
        return dict(report, status="no scored full articles"), []

    candidate = fit(history)
    rules = Rules()
    ledger = create_engine("sqlite://")
    names = (*VARIANTS, "optimized") if candidate else VARIANTS
    brokers = {name: Broker(ledger, name, rules, simulated=False) for name in names}
    minutes, contributions, baseline = [], Counter(), Counter()
    eligible = paired = 0
    session.info["lab_detail"] = True
    try:
        for now, decide, spot, score, books, check in frames(session, day, calendar, "groww",
                False, rules.spread, technical_baseline=True, validation=gate):
            scores, features, signals = {}, {}, {}
            if decide:
                if check["ok"] and score is not None:
                    eligible += 1
                    news = paired_scores(versions, now)
                    if news:
                        paired += 1
                        info = session.info["lab_inputs"]
                        signal = session.info["signal"]
                        base = info["bias"] + sum(signal["contributions"].values())
                        weight = info["weights"].get("news_sentiment")
                        if not weight or not weight["std"] or not weight["weight"]:
                            raise ValueError("No active sentiment weight in historical model")
                        for name, value in news.items():
                            scores[name] = value
                            signals[name] = math.tanh(base+weight["weight"]*(value-weight["mean"])/weight["std"])
                        baseline.update({k:abs(v) for k,v in signal["contributions"].items()})
                        baseline["news_sentiment"] += abs(weight["weight"]*(news["headline"]-weight["mean"])/weight["std"])
                        features = {k: v for k,v in info["raw"].items() if v is not None and math.isfinite(v)}
                        features.update(headline=news["headline"], content=news["content"])
                        if candidate:
                            signals["optimized"], terms = predict(candidate, features)
                            contributions.update({k: abs(v) for k,v in terms.items()})
                            total = candidate["bias"] + sum(terms.values())
                            for name in candidate["indicators"]:
                                scores["without_"+name] = math.tanh(total-terms.get(name, 0))
                        scores.update({"model_"+k:v for k,v in signals.items()})
                valid = all(check["checks"][k] for k in ("Fresh index", "Index cadence", "Unique observations"))
                minutes.append(dict(at=now, price=spot if valid else None, scores=scores, features=features))
            for name, broker in brokers.items():
                advance(broker, now, start, end, books, spot, signals.get(name), check, decide, "run", None)
        for broker in brokers.values():
            if broker.state["position"] or broker.state["pending"]:
                broker.step(end, start, end, [], control="pause")
        with ledger.connect() as conn:
            strategies = {k:performance(conn,b) for k,b in brokers.items()} if paired else None
    finally:
        session.info.pop("lab_detail", None)
        ledger.dispose()
    labels, accuracy = outcomes(day, minutes)
    ablation = {}
    for horizon, metrics in accuracy.items():
        full = metrics.get("model_optimized", {}).get("accuracy")
        ablation[horizon] = {key[8:]: 100*(full-result["accuracy"])
            for key,result in metrics.items() if key.startswith("without_")
            and full is not None and result["accuracy"] is not None}
    report.update(status="evaluated" if paired else "no eligible paired decisions",
                  eligible=eligible, paired=paired, missing_content_minutes=eligible-paired,
                  coverage=paired/report["minutes"], accuracy=accuracy, strategy=strategies,
                  candidate=candidate, accuracy_gain_pp_vs_omission=ablation,
                  baseline_mean_absolute_contribution={k:v/paired for k,v in baseline.items()},
                  mean_absolute_contribution={k:v/paired for k,v in contributions.items()})
    return report, labels


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("days", nargs="+")
    args = parser.parse_args()
    calendar = json.loads(Path("config/sessions.json").read_text())
    days = sorted(set(args.days))
    if any(d not in calendar or session_bounds(d, calendar)[1] > datetime.now(UTC) for d in days):
        parser.error("Expected completed calendar sessions")
    engine = market_engine(parser)
    run_studies(days, calendar, engine)


def market_engine(parser):
    url = os.environ.get("DATABASE_URL")
    if not url and Path("/password").is_file():
        url = URL.create("postgresql+psycopg2", username="athena", host="db",
                         password=Path("/password").read_text().strip(), database="athena_market")
    if not url:
        parser.error("Set DATABASE_URL or run in the validation container")
    engine = create_engine(url, hide_parameters=True)
    if engine.dialect.name == "postgresql":
        engine = engine.execution_options(isolation_level="REPEATABLE READ", postgresql_readonly=True)
    return engine


def run_studies(days, calendar, engine):
    history, results = [], []
    for day in days:
        with Session(engine) as session:
            report, labels = study(session, day, calendar, history)
        history.extend(labels)
        results.append(report)
    print(json.dumps(dict(revision=REVISION, sessions=results, training_rows=len(history),
                          candidate_for_next_session=fit(history)), allow_nan=False, indent=2))


if __name__ == "__main__":
    main()
