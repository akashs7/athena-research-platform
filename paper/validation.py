"""Read-only session audits and independent external context collection."""
import argparse
import json
import os
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from hashlib import sha256
from pathlib import Path

from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from paper.broker import Broker, Rules, events
from paper.decision import observation
from paper import operations
from paper.readiness import record_check
from paper.reconciliation import MIN_COVERAGE, reconcile
from paper.replay import run_session
from paper.worker import database, observations, reports
from research.replay import IST, UTC, session_bounds
from research.quotes import report_due
from research.context import capture
from research.finbert import FinBERT
from research.articles import capture_articles
from data_platform.storage.context_store import prepare


def audit(market, ledger, day, calendar):
    start, end = session_bounds(day, calendar)
    with ledger.connect() as conn:
        forward = conn.scalar(select(reports.c.summary).where(reports.c.day == day))
        samples = {datetime.fromisoformat(at): sample for at, sample in conn.execute(
            select(observations.c.at, observations.c.sample)
            .where(observations.c.day == day).order_by(observations.c.at))}
    clock = [(at, row["decide"]) for at, row in samples.items()]
    visibility = {at: row["visible"] for at, row in samples.items() if row.get("visible") is not None}
    times = [start, *samples, end]
    result = dict(day=day, source="groww", simulated_inputs=False,
                  clock="worker" if clock else "nominal 3s", forward=forward,
                  visibility_samples=len(visibility), legacy_samples=len(samples)-len(visibility),
                  worker_samples=len(clock), modes=dict(Counter(r["mode"] for r in samples.values())),
                  longest_worker_gap_seconds=max((b-a).total_seconds() for a,b in zip(times,times[1:])),
                  review_required=True)
    runs = []
    for _ in range(2):
        memory = create_engine("sqlite://")
        broker = Broker(memory, "validation", Rules(), simulated=False)
        info, failures, differences, pinned = {}, Counter(), [], []
        digest = sha256()
        eligible = 0

        def inspect(now, decide, spot, score, books, check):
            nonlocal eligible
            record_check(info, day, check)
            failures.update(k for k, passed in check["checks"].items() if not passed)
            eligible += int(decide and check["ok"] and score is not None)
            actual = observation(decide, spot, score, books, check)
            digest.update(json.dumps([now.isoformat(), actual], sort_keys=True).encode())
            if samples:
                fields = [k for k, v in actual.items() if samples[now].get(k) != v]
                if fields:
                    differences.append(dict(at=now.isoformat(), fields=fields))
                    if now in visibility:
                        pinned.append(differences[-1])

        with Session(market) as session:
            state = run_session(session, broker, day, calendar, "groww",
                                clock=clock or None, observe=inspect, visibility=visibility)
        actions = Counter()
        with memory.connect() as conn:
            for row in conn.execute(select(events).order_by(events.c.at)).mappings():
                digest.update(json.dumps(dict(row), sort_keys=True).encode())
                actions[row["action"]] += 1
        memory.dispose()
        runs.append(digest.hexdigest())
    result.update(replay_digests=runs, deterministic=runs[0] == runs[1],
                  coverage=info["coverage"], failed_checks=dict(failures),
                  eligible_minutes=eligible, differences=len(differences) if samples else None,
                  first_differences=differences[:10],
                  visibility_differences=len(pinned) if visibility else None,
                  legacy_differences=len(differences)-len(pinned) if len(samples)>len(visibility) else None,
                  first_visibility_differences=pinned[:10],
                  coverage_matches=bool(samples and forward and forward.get("coverage") == info["coverage"]),
                  hypothetical_actions=dict(actions), unresolved=bool(state["unresolved"] or state["position"]))
    return result


def save_report(path, result):
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(result, indent=2, allow_nan=False))
    temp.replace(path)


def update_report(market, ledger, day, calendar, now, folder):
    start, end = session_bounds(day, calendar)
    if now < start + timedelta(minutes=1):
        return
    live = now < end
    if not live and now < report_due(day, calendar, end):
        return
    target = folder / (day + (".intraday.json" if live else ".json"))
    result = None
    if target.exists():
        if not live and now > end + timedelta(hours=24):
            return
        result = json.loads(target.read_text())
        previous = result.get("reconciliation")
        if previous:
            age = now - datetime.fromisoformat(previous["generated_at"])
            if live and age < timedelta(minutes=15):
                return
            if not live:
                if (not previous["daily_reference"]["error"]
                        and previous["minute_reference"]["coverage"] >= MIN_COVERAGE
                        and "insufficient_tick_ranges" not in previous.get("flags", [])):
                    return
                if age < timedelta(minutes=30):
                    return
    if live:
        result = dict(day=day, phase="intraday", review_required=True)
    elif result is None:
        result = audit(market, ledger, day, calendar)
        # Preserve the deterministic audit even if a reference service fails.
        save_report(target, result)
    report = reconcile(market, day, calendar, now, replay=None if live else result)
    if not live and "reconciliation" in result:
        # Keep the prior evidence if a retry loses an already available source.
        old = result["reconciliation"]
        if (old["minute_reference"]["matched"] > report["minute_reference"]["matched"]
                or old["local"].get("tick_ranges", {}).get("checked", 0)
                > report["local"]["tick_ranges"]["checked"]
                or (old["daily_reference"]["ohlc"] and not report["daily_reference"]["ohlc"])):
            save_report(folder / (day + ".previous.json"), old)
    result["reconciliation"] = report
    save_report(target, result)
    print(day, report["through_exclusive_ist"], report["status"], report["flags"],
          "matched minutes", report["minute_reference"]["matched"], flush=True)


def capture_context(day, schedule, market, scorer):
    try:
        capture(day, *session_bounds(day, schedule), market, scorer)
    except Exception as exc:
        print("External context unavailable:", type(exc).__name__, flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--day", help="Print one completed session instead of watching for reports")
    args = parser.parse_args()
    calendar = json.loads(Path("/sessions.json").read_text())
    market, ledger = database("athena_market"), database("athena_paper")
    if args.day:
        if args.day not in calendar or datetime.now(UTC) < report_due(
                args.day, calendar, session_bounds(args.day, calendar)[1]):
            parser.error("Expected a completed trading session")
        result = audit(market, ledger, args.day, calendar)
        result["reconciliation"] = reconcile(market, args.day, calendar, datetime.now(UTC), result)
        print(json.dumps(result, indent=2))
        return
    imported = prepare(market, Path("/reports"))
    print(f"Imported {imported} external snapshots. Monitoring reconciliation with no forward writes.")
    collector = ThreadPoolExecutor(max_workers=2)
    article_model = FinBERT()
    article_task = next_articles = None
    scorer = FinBERT()
    task = None
    while True:
        now = datetime.now(UTC)
        day = now.astimezone(IST).date().isoformat()
        if day in calendar and (task is None or task.done()):
            task = collector.submit(capture_context, day, calendar, market, scorer)
        if (day in calendar and os.getenv("ATHENA_ARTICLE_FEEDS")
                and (article_task is None or article_task.done())
                and (next_articles is None or now >= next_articles)):
            start, end = session_bounds(day, calendar)
            if start-timedelta(minutes=10) <= now < end:
                if article_task and article_task.exception():
                    print("Article archive failed", type(article_task.exception()).__name__, flush=True)
                article_task = collector.submit(capture_articles, market, day, article_model)
                next_articles = now + timedelta(minutes=10)
        try:
            operations.update(market, ledger, calendar, now, Path("/reports"))
        except Exception as exc:
            # Keep daily reconciliation independent of supplementary reporting.
            print("Operations report failed:", type(exc).__name__, flush=True)
        for day in sorted(calendar, reverse=True):
            update_report(market, ledger, day, calendar, now, Path("/reports"))
        Path("/reports/pulse").touch()
        time.sleep(60)


if __name__ == "__main__":
    main()
