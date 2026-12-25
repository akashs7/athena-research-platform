"""Read-only recorder telemetry, scoped to an approved IST session."""
import json
import time
from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import psycopg2
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse

app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
IST = ZoneInfo("Asia/Kolkata")


@app.get("/")
def home():
    return FileResponse("index.html", headers={"Cache-Control": "no-store"})


@app.get("/api/session")
def session(day: date | None = None):
    now = datetime.now(IST)
    calendar = json.loads(Path("/sessions.json").read_text())
    selected = str(day or now.date())
    if selected not in calendar and selected != str(now.date()):
        raise HTTPException(404, "Session not configured")
    scheduled = calendar.get(selected)
    opening, closing = scheduled or ("09:15", "15:30")
    start, end = [datetime.fromisoformat(selected+"T"+t).replace(tzinfo=IST) for t in (opening, closing)]
    upcoming = next((d for d in sorted(calendar) if d+"T"+calendar[d][0] > now.strftime("%Y-%m-%dT%H:%M")), None)
    try:
        age = max(0, int(time.time()-Path("/heartbeat/pulse").stat().st_mtime))
    except OSError:
        age = None
    try:
        db = psycopg2.connect(host="db", dbname="athena_market", user="athena_monitor",
                              password=Path("/password").read_text().strip(), connect_timeout=4,
                              options="-c statement_timeout=5000 -c default_transaction_read_only=on")
        try:
            with db.cursor() as cur:
                cur.execute("""SELECT date_trunc('minute',observed_at), count(*),
                    (array_agg(price ORDER BY observed_at DESC))[1], max(event_at)
                    FROM index_samples WHERE observed_at >= %s AND observed_at < %s
                    AND NOT simulated AND source='groww' GROUP BY 1 ORDER BY 1""", (start,end))
                series = cur.fetchall()
                cur.execute("""WITH samples AS (
                    SELECT i.symbol, i.strike, i.side, i.expiry, q.bid,q.ask,q.bid_size,q.ask_size,
                    q.event_at,q.observed_at, count(*) OVER () AS total,
                    row_number() OVER (PARTITION BY i.symbol ORDER BY q.observed_at DESC,q.id DESC) AS rn
                    FROM quote_samples q JOIN instrument_versions i ON q.instrument_id=i.id
                    WHERE q.observed_at >= %s AND q.observed_at < %s AND NOT q.simulated
                    AND i.source='groww')
                    SELECT symbol,strike,side,expiry,bid,ask,bid_size,ask_size,event_at,observed_at,total
                    FROM samples WHERE rn=1 ORDER BY expiry,strike,side""", (start,end))
                rows = cur.fetchall()
        finally:
            db.close()
    except psycopg2.Error:
        raise HTTPException(503, "Market database unavailable") from None
    quotes = []
    for symbol,strike,side,expiry,bid,ask,bs,qty,event,seen,total in rows:
        quality = "Valid"
        if not event or None in (bid,ask,bs,qty):
            quality = "Missing"
        elif min(bid,ask,bs,qty) <= 0 or bid > ask or event > seen:
            quality = "Invalid"
        elif ((now if start <= now < end else seen)-event).total_seconds() > 10:
            quality = "Stale"
        quotes.append([symbol,side,bid,ask,bs,qty,seen,quality])
    return dict(day=selected, days=sorted(set(calendar) | {str(now.date())}), now=now,
                next=upcoming, hours=scheduled, heartbeat=age, active=bool(scheduled and start<=now<end),
                ticks=sum(r[1] for r in series), samples=rows[0][-1] if rows else 0,
                points=[[r[0],r[2]] for r in series], latest=series[-1][3] if series else None,
                quotes=quotes)
