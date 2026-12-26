"""Paper-only NIFTY ledger. All monetary amounts are integer paise."""
from contextlib import nullcontext
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from math import isfinite

from paper.fees import charges
from sqlalchemy import Column, Integer, JSON, MetaData, String, Table, select
from sqlalchemy.engine import Connection

metadata = MetaData()
events = Table("paper_events", metadata,
               Column("account", String(100), primary_key=True),
               Column("at", String(40), primary_key=True),
               Column("action", String(20), nullable=False),
               Column("reason", String(64), nullable=False),
               Column("details", JSON, nullable=False),
               Column("state", JSON, nullable=False))


@dataclass(frozen=True)
class Rules:
    capital: int = 10_000_000
    deployed: int = 1_000_000
    daily_loss: int = 50_000
    stop: int = 25_000
    trades: int = 3
    losses: int = 2
    lots: int = 1
    positions: int = 1
    threshold: float = .60
    spread: int = 100
    hold_minutes: int = 90
    latency_seconds: int = 1
    order_seconds: int = 30
    brokerage: int = 2000
    fee_from: str = "2026-04-01"

    def __post_init__(self):
        for k, v in asdict(self).items():
            if k not in ("threshold", "fee_from") and (type(v) is not int or v <= 0):
                raise ValueError(k)
        if self.lots != 1 or self.positions != 1 or not 0 < self.threshold <= 1:
            raise ValueError("v1 only supports one position of one lot")
        datetime.strptime(self.fee_from, "%Y-%m-%d")


def paise(value):
    amount = Decimal(str(value)) * 100
    if not amount.is_finite() or amount != amount.to_integral_value():
        raise ValueError("Expected finite rupee price with at most two decimals")
    return int(amount)


@dataclass(frozen=True)
class Book:
    symbol: str
    side: str
    expiry: str
    strike: float
    lot: int
    tick: int
    bid: int
    ask: int
    bid_size: int
    ask_size: int
    event: datetime

    def valid(self, at):
        return (self.symbol.startswith("NIFTY") and self.side in ("CE", "PE")
                and self.expiry >= at.astimezone(IST).date().isoformat()
                and 0 <= (at-self.event).total_seconds() <= 10
                and self.lot > 0 and self.tick > 0 and 0 < self.bid <= self.ask
                and min(self.bid_size, self.ask_size) > 0
                and self.bid % self.tick == self.ask % self.tick == 0)


IST = timezone(timedelta(hours=5, minutes=30))


class Broker:
    """Single writer. Every event and its resulting portfolio commit together."""
    def __init__(self, engine, account, rules, *, simulated):
        self.engine, self.account, self.r = engine, account, rules
        self.config = dict(version="nifty-long-v1.1", simulated=simulated, rules=asdict(rules))
        self.transaction = isinstance(engine, Connection)
        if not self.transaction:
            metadata.create_all(engine)
        with (nullcontext(engine) if self.transaction else engine.connect()) as conn:
            last = conn.execute(select(events).where(events.c.account == account)
                                .order_by(events.c.at.desc()).limit(1)).mappings().first()
        if last and last["state"]["config"] != self.config:
            raise ValueError("Use a new account for different inputs or rules")
        self.last = last["at"] if last else ""
        self.state = last["state"] if last else dict(
            config=self.config, cash=rules.capital, realised=0, unrealised=0,
            day=None, daily=0, trades=0, losses=0, locked=False,
            position=None, pending=None, unresolved=False)

    def step(self, at, start, end, books, *, score=None, spot=None, control="run", explanation=None):
        if at.tzinfo is None or not start <= at <= end:
            raise ValueError("Outside session")
        stamp = at.astimezone(timezone.utc).isoformat(timespec="microseconds")
        if stamp == self.last:
            return "DUPLICATE"
        if stamp < self.last:
            raise ValueError("Non-chronological input")
        day = start.astimezone(IST).date().isoformat()
        if day < self.r.fee_from:
            raise ValueError("No fee schedule")
        s = self.state.copy()
        if day != s["day"]:
            if s["position"]:
                raise ValueError("Unresolved prior session: reconcile before continuing")
            s.update(day=day, daily=0, trades=0, losses=0, locked=False, pending=None)
        valid = {q.symbol: q for q in books if q.valid(at)}
        details = dict(score=score, spot=spot, explanation=explanation)
        if control != "run" and not s["position"]:
            action, reason = ("CANCEL" if s["pending"] else "BLOCK"), control
            s["pending"] = None
        else:
            action, reason = self._advance(s, at, end, valid, score, spot, details, control)
        with (nullcontext(self.engine) if self.transaction else self.engine.begin()) as conn:
            conn.execute(events.insert().values(account=self.account, at=stamp, action=action,
                                                reason=reason, details=details, state=s))
        self.last, self.state = stamp, s
        return action

    def _advance(self, s, at, end, books, score, spot, details, control):
        r, p, order = self.r, s["position"], s["pending"]
        cutoff = end - timedelta(minutes=10)
        if p:
            q = books.get(p["symbol"])
            if q and (q.lot != p["lot"] or q.tick != p["tick"] or q.bid_size < p["lot"] or q.bid <= q.tick):
                q = None
            pnl = None
            if q:
                proceeds = (q.bid-q.tick)*p["lot"]
                fees = charges(proceeds, "SELL", r.brokerage)
                pnl = proceeds-sum(fees.values())-p["cost"]
            s.update(unrealised=pnl, unresolved=q is None)
            if pnl is not None and s["daily"]+pnl <= -r.daily_loss:
                s["locked"] = True
            if at >= end:
                s.update(unresolved=True, locked=True, unrealised=None)
                return "UNRESOLVED", "session closed without fill"
            if order:
                if not q or q.event < datetime.fromisoformat(order["ready"]):
                    return "WAIT", "await executable bid"
                s.update(position=None, pending=None, unrealised=0, cash=s["cash"]+p["cost"]+pnl,
                         realised=s["realised"]+pnl, daily=s["daily"]+pnl,
                         losses=s["losses"]+1 if pnl < 0 else 0)
                s["locked"] |= s["losses"] >= r.losses or s["daily"] <= -r.daily_loss
                details.update(symbol=q.symbol, price=q.bid-q.tick, quantity=p["lot"], fee=sum(fees.values()), charges=fees, pnl=pnl)
                return "SELL", order["reason"]
            reason = None
            if control in ("close", "emergency"):
                reason = control
            elif at >= end-timedelta(minutes=5):
                reason = "square off"
            elif s["locked"] or (pnl is not None and pnl <= -r.stop):
                reason = "loss trigger"
            elif at >= datetime.fromisoformat(p["until"]):
                reason = "holding limit"
            if reason:
                s["pending"] = dict(symbol=p["symbol"], reason=reason,
                                    ready=(at+timedelta(seconds=r.latency_seconds)).isoformat())
                return "EXIT_ORDER", reason
            return "HOLD", "marked to bid" if q else "missing executable bid"

        if at >= cutoff or s["locked"] or s["trades"] >= r.trades:
            s["pending"] = None
            return "BLOCK", "entry cutoff" if at >= cutoff else "daily limit"
        if order:
            q = books.get(order["symbol"])
            if at >= datetime.fromisoformat(order["expires"]):
                s["pending"] = None
                return "CANCEL", "order expired"
            if not q or q.event < datetime.fromisoformat(order["ready"]) or q.ask_size < q.lot:
                return "WAIT", "await executable ask"
            if q.lot != order["lot"] or q.tick != order["tick"]:
                s["pending"] = None
                return "CANCEL", "terms changed"
        else:
            if score is None or not isfinite(score) or not r.threshold <= abs(score) <= 1:
                return "WAIT", "neutral or unavailable"
            side = "CE" if score > 0 else "PE"
            if not spot or not isfinite(spot) or spot <= 0:
                return "BLOCK", "missing index"
            q = min((b for b in books.values() if b.side == side),
                    key=lambda b: (b.expiry, abs(b.strike-spot), b.strike, b.symbol), default=None)
            if not q:
                return "BLOCK", "no fresh contract"
        details.update(symbol=q.symbol, quantity=q.lot)
        if q.ask-q.bid > r.spread or min(q.ask_size, q.bid_size) < q.lot or q.bid <= q.tick:
            s["pending"] = None
            return "BLOCK", "liquidity"
        premium = (q.ask+q.tick)*q.lot
        fees = charges(premium, "BUY", r.brokerage)
        cost = premium + sum(fees.values())
        proceeds = (q.bid-q.tick)*q.lot
        risk = cost - proceeds + sum(charges(proceeds, "SELL", r.brokerage).values())
        if cost > min(s["cash"], r.deployed) or risk >= min(r.stop, r.daily_loss+s["daily"]):
            s["pending"] = None
            return "BLOCK", "capital or loss budget"
        if not order:
            s["pending"] = dict(symbol=q.symbol, lot=q.lot, tick=q.tick,
                                ready=(at+timedelta(seconds=r.latency_seconds)).isoformat(),
                                expires=(at+timedelta(seconds=r.order_seconds)).isoformat())
            return "ENTRY_ORDER", "bullish" if q.side == "CE" else "bearish"
        s.update(cash=s["cash"]-cost, trades=s["trades"]+1, pending=None, unrealised=-risk,
                 position=dict(symbol=q.symbol, lot=q.lot, tick=q.tick, cost=cost,
                               until=(at+timedelta(minutes=r.hold_minutes)).isoformat()))
        details.update(price=q.ask+q.tick, fee=sum(fees.values()), charges=fees)
        return "BUY", "next ask"
