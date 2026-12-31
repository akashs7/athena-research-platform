"""Read-only recorder telemetry, scoped to an approved IST session."""
import json
import time
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo
from research.quotes import depth_quality, recording_end, report_due

import psycopg2
if __package__:
    from .analytics import performance
    from .lab import router as lab_router
else:
    from analytics import performance
    from lab import router as lab_router
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse

app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
app.include_router(lab_router)
IST = ZoneInfo("Asia/Kolkata")
REPORTS = Path("/reports")
CALENDAR = Path("/sessions.json")


@app.get("/favicon.svg")
def favicon():
    return FileResponse("favicon.svg", media_type="image/svg+xml")


@app.get("/studio.js")
def studio():
    return FileResponse("studio.js", media_type="text/javascript")


@app.get("/charts.js")
def charts():
    return FileResponse("charts.js", media_type="text/javascript")


@app.get("/")
def home():
    return FileResponse("index.html", headers={"Cache-Control": "no-store"})


@app.get("/api/operations")
def operations(day: date | None = None):
    """Serve only recognized reports on the read-only mount."""
    now = datetime.now(IST)
    try:
        schedule = json.loads(CALENDAR.read_text())
        if not REPORTS.is_dir():
            raise OSError

        def read(name):
            path = REPORTS/name
            if path.is_symlink() or not path.is_file():
                return None
            return json.loads(path.read_text())

        dates = sorted((d for d in schedule if d <= now.date().isoformat() and
                        any((REPORTS/f"{d}.{kind}.json").is_file()
                            for kind in ("opening","timeline","summary"))), reverse=True)
        selected = day.isoformat() if day else next(iter(dates), None)
        if day and selected not in dates:
            raise HTTPException(404, "No session report")
        result = dict(days=dates, day=selected, live=read("operations.json"),
                      release=read("deployment.json"), now=now.isoformat())
        if selected:
            # Publish only five-minute aggregates, never raw responses or examples.
            for suffix in (".json", ".intraday.json"):
                try:
                    doc = read(selected+suffix)
                    if not doc or doc["day"] != selected:
                        continue
                    audit = doc["reconciliation"]
                    fields = ("age_ms", "request_ms", "skew_ms", "matched", "bid", "ask", "either", "mid")
                    rows = []
                    for item in audit["cross_broker"]["series"]:
                        at = datetime.fromisoformat(item["at"])
                        if at.astimezone(IST).date().isoformat() != selected:
                            continue
                        rows.append(dict(at=at.isoformat(), **{k:item[k] for k in fields
                            if type(item.get(k)) in (int, float) and 0 <= item[k] < float("inf")}))
                    result["brokers"] = dict(series=rows, generated_at=datetime.fromisoformat(
                        audit["generated_at"]).isoformat())
                    break
                except (OSError, KeyError, TypeError, ValueError):
                    continue
            for kind in ("opening","timeline","summary"):
                doc = read(f"{selected}.{kind}.json")
                if doc and doc["day"] == selected:
                    result[kind] = doc
        return result
    except (OSError, KeyError, ValueError, TypeError):
        raise HTTPException(503, "Operations reports unavailable") from None


@app.get("/api/reconciliation")
def reconciliation(day: date | None = None):
    """Publish only closed-session audits; never expose scratch or intraday files."""
    now = datetime.now(IST)
    try:
        calendar = json.loads(CALENDAR.read_text())
        closes = {d: datetime.fromisoformat(d+"T"+hours[1]).replace(tzinfo=IST)
                  for d, hours in calendar.items() if str(date.fromisoformat(d)) == d}
        closed = sorted((d for d, close in closes.items() if close <= now), reverse=True)
        if not REPORTS.is_dir():
            raise OSError("Report mount unavailable")
        paths = {p.stem: p for p in REPORTS.glob("*.json")
                 if p.stem in closes and not p.is_symlink() and p.is_file()}
        days = [d for d in closed if d in paths]
        latest = closed[0] if closed else None
        selected = str(day) if day else latest
        if day and selected not in closed:
            raise HTTPException(404, "Not a completed exchange session")
        upcoming = min((report_due(d, calendar, v) for d,v in closes.items() if v > now), default=None)
        info = dict(days=days, latest=latest, day=selected, report=None,
                    next_run=upcoming)
        if not selected:
            return dict(info, state="waiting")
        due = report_due(selected, calendar, closes[selected])
        info["scheduled"] = due
        data = json.loads(paths[selected].read_text()) if selected in paths else {}
        if not data.get("reconciliation"):
            return dict(info, state="delayed" if now > due+timedelta(minutes=10) else "pending")
        summary = data["reconciliation"]
        if (data["day"] != selected or summary["day"] != selected or data.get("phase") == "intraday"
                or summary["through_exclusive_ist"] != calendar[selected][1]
                or datetime.fromisoformat(summary["generated_at"]) < closes[selected]
                or not isinstance(data["deterministic"], bool)
                or not all(isinstance(summary[k], dict) for k in ("local","minute_reference","daily_reference"))):
            raise ValueError("Invalid close report")
        info.update(state="published", report=data)
        return info
    except (OSError, ValueError, TypeError, AttributeError, KeyError, IndexError):
        raise HTTPException(503, "Daily report unavailable") from None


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
    stop = recording_end(selected, calendar, end) if scheduled else end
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
                    (array_agg(price ORDER BY observed_at DESC, id DESC))[1], max(event_at),
                    (array_agg(price ORDER BY observed_at, id))[1], max(price), min(price)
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
        elif event > seen:
            quality = "Invalid"
        elif ((now if start <= now < end else seen)-event).total_seconds() > 10:
            quality = "Stale"
        else:
            state = depth_quality(bid, ask, bs, qty)
            quality = "Valid" if state == "ok" else state.replace("_", " ").capitalize()
        quotes.append([symbol,side,bid,ask,bs,qty,seen,quality])
    return dict(day=selected, days=sorted(set(calendar) | {str(now.date())}), now=now,
                next=upcoming, hours=scheduled, heartbeat=age, active=bool(scheduled and start<=now<end),
                observing_close=end <= now < stop,
                ticks=sum(r[1] for r in series), samples=rows[0][-1] if rows else 0,
                points=[[r[0],r[2]] for r in series], latest=series[-1][3] if series else None,
                candles=[dict(at=r[0], open=r[4], high=r[5], low=r[6], close=r[2],
                              samples=r[1]) for r in series],
                quotes=quotes)


@app.get("/api/paper")
def portfolio():
    """Only the forward account, never development or historical replay accounts."""
    try:
        db = psycopg2.connect(host="db", dbname="athena_paper", user="athena_monitor",
                              password=Path("/password").read_text().strip(), connect_timeout=4,
                              options="-c statement_timeout=5000 -c default_transaction_read_only=on")
        try:
            with db.cursor() as cur:
                cur.execute("SELECT at, state FROM public.forward_ledger ORDER BY at DESC LIMIT 1")
                last = cur.fetchone()
                if not last:
                    raise HTTPException(503, "Account not initialized")
                cur.execute("""SELECT at, action, details, reason FROM public.forward_ledger
                               WHERE action IN ('BUY','SELL') ORDER BY at DESC LIMIT 50""")
                fills = cur.fetchall()
                cur.execute("""SELECT at,action,details FROM public.forward_ledger
                               WHERE action IN ('BUY','SELL') ORDER BY at""")
                stats = performance(cur)
                cur.execute("""SELECT at, action, reason, details FROM public.forward_ledger
                               ORDER BY at DESC LIMIT 8""")
                decisions = cur.fetchall()
                cur.execute("SELECT info FROM paper_worker WHERE id=1")
                worker = cur.fetchone()[0]
                if worker.get("heartbeat"):
                    worker["age"] = int(time.time()-datetime.fromisoformat(worker["heartbeat"]).timestamp())
                cur.execute("SELECT day, summary FROM paper_reports ORDER BY day DESC LIMIT 1")
                report = cur.fetchone()
                cur.execute("""SELECT token,command,operator_name,requested_at,result,acknowledged_at
                               FROM paper_commands ORDER BY seq DESC LIMIT 10""")
                history = cur.fetchall()
                cur.execute("""SELECT at, (state->>'realised')::bigint +
                               (state->>'unrealised')::bigint AS pnl,
                               coalesce((details->>'fee')::bigint,0)
                               FROM forward_ledger ORDER BY at""")
                curve = []
                fees = peak = drawdown = 0
                for stamp, value, fee in cur:
                    fees += fee
                    if value is not None:
                        peak = max(peak, value)
                        drawdown = max(drawdown, peak-value)
                        if not curve or curve[-1][1] != value:
                            curve.append([stamp, value])
        finally:
            db.close()
    except psycopg2.Error:
        raise HTTPException(503, "Paper ledger unavailable") from None
    at, state = last
    return dict(at=at, state=state, fills=fills, decisions=decisions, worker=worker, report=report, stats=stats,
                history=history, fees=fees, drawdown=drawdown, curve=curve)
"""One operator, opaque sessions held only in the single web process."""
import hashlib
import re
import jwt
from starlette.concurrency import run_in_threadpool
import os
import secrets
import time
from pathlib import Path
from typing import Literal
from uuid import UUID

from fastapi import Request, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel

sessions = {}
TEAM = os.getenv("CF_ACCESS_TEAM", "").strip().lower()
AUD = os.getenv("CF_ACCESS_AUD", "").strip()
ACCESS = bool(TEAM or AUD)
if ACCESS and not (re.fullmatch(r"[a-z0-9-]+\.cloudflareaccess\.com", TEAM)
                   and re.fullmatch(r"[a-f0-9]{64}", AUD)):
    raise RuntimeError("Configure both the Access team domain and Athena application AUD")
ISSUER = "https://" + TEAM
keys = jwt.PyJWKClient(ISSUER + "/cdn-cgi/access/certs", timeout=5) if ACCESS else None


def identity(token):
    key = keys.get_signing_key_from_jwt(token)
    claims = jwt.decode(token, key.key, algorithms=["RS256"], issuer=ISSUER,
                        audience=AUD, options={"require": ["exp", "iat", "sub", "email"]})
    email = claims["email"]
    if not isinstance(email, str) or not email.strip() or claims.get("type") != "app":
        raise jwt.InvalidTokenError("Human Access identity required")
    return email
ORIGINS = {"https://athena.s7labs.dev", "http://127.0.0.1:3100"}
if os.getenv("TAIL_IP"):
    ORIGINS.add("http://" + os.environ["TAIL_IP"] + ":3100")


def password_hash():
    return Path("/operator.sha256").read_text().strip()


@app.middleware("http")
async def protect(request: Request, call_next):
    path = request.url.path
    origin = request.headers.get("origin", "")
    token = request.cookies.get("athena_session", "")
    if request.method not in ("GET", "HEAD") and (
        origin not in ORIGINS or origin.split("//")[1] != request.headers.get("host")
        or request.headers.get("x-athena") != "paper"
    ):
        return JSONResponse({"detail": "Untrusted request"}, status_code=403)
    request.state.operator = "owner"
    if ACCESS and path != "/health":
        assertion = request.headers.get("cf-access-jwt-assertion")
        if path == "/login" or not assertion or request.headers.get("host") != "athena.s7labs.dev":
            return JSONResponse({"detail": "Use Cloudflare Access"}, status_code=401)
        try:
            request.state.operator = await run_in_threadpool(identity, assertion)
        except (jwt.PyJWTError, ValueError, TypeError):
            return JSONResponse({"detail": "Invalid Access identity"}, status_code=401)
        response = await call_next(request)
    elif path not in ("/login", "/health", "/favicon.svg") and sessions.get(token, 0) <= time.monotonic():
        if path == "/":
            response = FileResponse("login.html")
        else:
            response = JSONResponse({"detail": "Sign in required"}, status_code=401)
    else:
        response = await call_next(request)
    response.headers["Cache-Control"] = "no-store"
    response.headers["Content-Security-Policy"] = "default-src 'self'; style-src 'self' 'unsafe-inline'; script-src 'self' 'unsafe-inline'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'"
    response.headers["X-Content-Type-Options"] = "nosniff"
    return response


@app.get("/health")
def health():
    return {"ok": True}


class Login(BaseModel):
    password: str


@app.post("/login")
async def login(body: Login, request: Request, response: Response):
    if not secrets.compare_digest(hashlib.sha256(body.password.encode()).hexdigest(), password_hash()):
        raise HTTPException(401, "Invalid access key")
    now = time.monotonic()
    for old in list(sessions):
        if sessions[old] <= now:
            sessions.pop(old)
    token = secrets.token_urlsafe(32)
    sessions[token] = now + 3600
    response.set_cookie("athena_session", token, max_age=3600, httponly=True,
                        secure=request.headers["origin"].startswith("https:"), samesite="strict")
    return {"operator": "owner"}


@app.post("/logout")
async def logout(request: Request, response: Response):
    if ACCESS:
        return {"redirect": "/cdn-cgi/access/logout"}
    sessions.pop(request.cookies.get("athena_session"), None)
    response.delete_cookie("athena_session")
    return {"ok": True}


class Command(BaseModel):
    token: UUID
    command: Literal["pause", "start", "close", "emergency"]


@app.post("/api/commands")
def submit(body: Command, request: Request):
    try:
        db = psycopg2.connect(host="db", dbname="athena_paper", user="athena_monitor",
            password=Path("/password").read_text().strip(), connect_timeout=4,
            options="-c default_transaction_read_only=off -c statement_timeout=5000")
        try:
            db.set_session(readonly=False)
            with db, db.cursor() as cur:
                cur.execute("SELECT set_config('athena.operator',%s,true)", (request.state.operator,))
                cur.execute("SELECT public.request_paper(%s,%s)", (str(body.token), body.command))
                result = cur.fetchone()[0]
        finally:
            db.close()
    except psycopg2.Error:
        raise HTTPException(503, "Unable to confirm request; check command history") from None
    if result.startswith("blocked"):
        raise HTTPException(409, result)
    return {"result": result}
