"""Read-only operating reports. All amounts are integer paise."""
import json
import shutil
from collections import Counter
from datetime import datetime, timedelta
from pathlib import Path

from sqlalchemy import select, text
from sqlalchemy.exc import SQLAlchemyError

from paper.worker import ACCOUNT, commands, events, observations, reports, status
from research.replay import IST, session_bounds


def publish(path, body):
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(body, allow_nan=False))
    temp.replace(path)


def pulse_age(path, now):
    try:
        return round(now.timestamp()-path.stat().st_mtime)
    except OSError:
        return None


def resources(folder, proc=Path("/proc")):
    disk = shutil.disk_usage(folder)
    result = dict(free_gib=round(disk.free/2**30, 2),
                  disk_pct=round(100*disk.used/disk.total, 1))
    try:
        mem = {line.split(":")[0]: int(line.split()[1])
               for line in (proc/"meminfo").read_text().splitlines() if line.startswith(("MemTotal:", "MemAvailable:"))}
        result["memory_pct"] = round(100*(1-mem["MemAvailable"]/mem["MemTotal"]), 1)
        result["load_1m"] = float((proc/"loadavg").read_text().split()[0])
        values = list(map(int, (proc/"stat").read_text().splitlines()[0].split()[1:9]))
        result["cpu_ticks"] = [sum(values), values[3]+values[4]]
    except (OSError, ValueError, IndexError, KeyError, ZeroDivisionError):
        pass
    return result


def snapshot(market, ledger, now, folder, pulse):
    stats = resources(folder)
    live = folder/"operations.json"
    if live.exists() and "cpu_ticks" in stats:
        try:
            prior = json.loads(live.read_text())["resources"].get("cpu_ticks")
        except (ValueError, KeyError, TypeError, AttributeError):
            prior = None
        if prior:
            total, idle = (a-b for a,b in zip(stats["cpu_ticks"], prior))
            if 0 <= idle <= total and total:
                stats["cpu_pct"] = round(100*(1-idle/total), 1)
    recorder = pulse_age(pulse, now)
    checks = {"Recorder heartbeat": recorder is not None and 0 <= recorder < 30,
              "Report disk": stats["disk_pct"] < 90,
              "Market database": False, "Paper database": False}
    data = dict(generated_at=now.isoformat(), resources=stats, recorder_age=recorder, checks=checks)
    try:
        with market.connect() as conn:
            conn.execute(text("SELECT id FROM index_samples LIMIT 0"))
            conn.execute(text("SELECT id FROM quote_samples LIMIT 0"))
            checks["Market database"] = True
    except SQLAlchemyError:
        pass
    try:
        with ledger.connect() as conn:
            info = conn.scalar(select(status.c.info).where(status.c.id == 1)) or {}
            last = conn.scalar(select(events.c.state).where(events.c.account == ACCOUNT)
                               .order_by(events.c.at.desc()).limit(1))
            queued = conn.scalar(select(commands.c.seq).where(commands.c.result.is_(None)).limit(1))
            beat = info.get("heartbeat")
            age = round((now-datetime.fromisoformat(beat)).total_seconds()) if beat else None
            data.update(mode=info.get("mode"), worker_age=age, feed_verified=info.get("feed_verified") is True)
            checks.update({"Paper database": True, "Worker heartbeat": age is not None and -3 <= age < 30,
                           "Account flat": bool(last) and not any(last.get(k) for k in ("position","pending","unresolved")),
                           "No queued commands": queued is None, "Feed verified": data["feed_verified"]})
    except SQLAlchemyError:
        pass
    data["status"] = "OK" if all(checks.values()) else "REVIEW"
    publish(live, data)
    return data


def timeline(conn, day, start, end):
    # Read only minute decisions plus broker events between them, including delayed fills.
    rows = conn.execute(select(observations.c.at, observations.c.sample).where(
        observations.c.day == day, observations.c.sample["decide"].as_boolean().is_(True)))
    points = {at: dict(at=at, decision=True, action="OBSERVE", reason="Mode: "+sample["mode"],
                       score=sample.get("score"), spot=sample.get("spot"),
                       failed=[k for k,v in sample["checks"].items() if not v])
              for at, sample in rows}
    query = select(events.c.at, events.c.action, events.c.reason, events.c.details).where(
        events.c.account == ACCOUNT, events.c.at.between(start.isoformat(timespec="microseconds"),
                                                         end.isoformat(timespec="microseconds")))
    for at, action, reason, detail in conn.execute(query):
        point = points.setdefault(at, dict(at=at, decision=False, failed=[], score=detail.get("score"), spot=detail.get("spot")))
        if action == "WAIT" and reason == "neutral or unavailable":
            reason = "Score unavailable" if point["score"] is None else "Neutral score"
        point.update(action=action, reason=reason, symbol=detail.get("symbol"))
    ordered = [points[k] for k in sorted(points)]
    reasons = Counter(p["reason"] for p in ordered if p["action"] in ("BLOCK","CANCEL"))
    waits = Counter(p["reason"] for p in ordered if p["action"] == "WAIT")
    return dict(rows=ordered, actions=dict(Counter(p["action"] for p in ordered)),
                rejections=dict(reasons.most_common()), waits=dict(waits.most_common()))


def update(market, ledger, calendar, now, folder, pulse=Path("/heartbeat/pulse")):
    live = snapshot(market, ledger, now, folder, pulse)
    today = now.astimezone(IST).date().isoformat()
    previous = max((d for d in calendar if d < today), default=None)
    for day in (today, previous):
        if day not in calendar:
            continue
        start, end = session_bounds(day, calendar)
        if start-timedelta(minutes=15) <= now < start:
            publish(folder/(day+".opening.json"), dict(live, day=day, opens_at=start.isoformat()))
        path = folder/(day+".timeline.json")
        if now < start or (now >= end and (folder/(day+".summary.json")).exists() and path.exists()):
            continue
        with ledger.connect() as conn:
            if ledger.dialect.name == "postgresql":
                conn.execution_options(isolation_level="REPEATABLE READ")
            forward = conn.scalar(select(reports.c.summary).where(reports.c.day == day))
            details = timeline(conn, day, start, end)
        publish(path, dict(day=day, generated_at=now.isoformat(), **details))
        if now >= end and forward is not None:
            publish(folder/(day+".summary.json"), dict(day=day, generated_at=now.isoformat(),
                    realised=forward["realised"], fees=forward["fees"], drawdown=forward["drawdown"],
                    exposure=bool(forward.get("position") or forward.get("unresolved")),
                    coverage=forward.get("coverage"), actions=forward["actions"], rejections=details["rejections"]))
