"""Post-close audit. Market and forward data are read only; replay ledgers are in RAM."""
import argparse
import json
import time
from collections import Counter
from datetime import datetime, timedelta
from hashlib import sha256
from pathlib import Path

from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from paper.broker import Broker, Rules, events
from paper.decision import observation
from paper.readiness import record_check
from paper.replay import run_session
from paper.worker import database, observations, reports
from research.replay import UTC, session_bounds


def audit(market, ledger, day, calendar):
    start, end = session_bounds(day, calendar)
    with ledger.connect() as conn:
        forward = conn.scalar(select(reports.c.summary).where(reports.c.day == day))
        samples = {datetime.fromisoformat(at): sample for at, sample in conn.execute(
            select(observations.c.at, observations.c.sample)
            .where(observations.c.day == day).order_by(observations.c.at))}
    clock = [(at, row["decide"]) for at, row in samples.items()]
    times = [start, *samples, end]
    result = dict(day=day, source="groww", simulated_inputs=False,
                  clock="worker" if clock else "nominal 3s", forward=forward,
                  worker_samples=len(clock), modes=dict(Counter(r["mode"] for r in samples.values())),
                  longest_worker_gap_seconds=max((b-a).total_seconds() for a,b in zip(times,times[1:])),
                  review_required=True)
    runs = []
    for _ in range(2):
        memory = create_engine("sqlite://")
        broker = Broker(memory, "validation", Rules(), simulated=False)
        info, failures, differences = {}, Counter(), []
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

        with Session(market) as session:
            state = run_session(session, broker, day, calendar, "groww",
                                clock=clock or None, observe=inspect)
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
                  coverage_matches=bool(samples and forward and forward.get("coverage") == info["coverage"]),
                  hypothetical_actions=dict(actions), unresolved=bool(state["unresolved"] or state["position"]))
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--day", help="Print one completed session instead of watching for reports")
    args = parser.parse_args()
    calendar = json.loads(Path("/sessions.json").read_text())
    market, ledger = database("athena_market"), database("athena_paper")
    if args.day:
        if args.day not in calendar or datetime.now(UTC) < session_bounds(args.day, calendar)[1]:
            parser.error("Expected a completed trading session")
        print(json.dumps(audit(market, ledger, args.day, calendar), indent=2))
        return
    print("Watching for closed sessions; no forward writes")
    while True:
        now = datetime.now(UTC)
        for day in sorted(calendar, reverse=True):
            if now < session_bounds(day, calendar)[1] + timedelta(minutes=2):
                continue
            target = Path("/reports") / (day + ".json")
            if target.exists():
                continue
            result = audit(market, ledger, day, calendar)
            temp = target.with_suffix(".tmp")
            temp.write_text(json.dumps(result, indent=2))
            temp.replace(target)
            print(day, "review required:", json.dumps(result))
        Path("/reports/pulse").touch()
        time.sleep(60)


if __name__ == "__main__":
    main()
