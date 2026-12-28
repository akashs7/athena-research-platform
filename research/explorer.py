"""Recorded-session diagnostics. Future labels are attached only after replay."""
from datetime import timedelta

from paper.readiness import paired_books
from research.replay import UTC

HORIZONS = (5, 15, 30, 60, 120)
MINUTE = timedelta(minutes=1)


class Explorer:
    def __init__(self, broker, end):
        self.broker = broker
        self.flat = broker.state.copy()
        self.end = end
        self.active = []
        self.signals = {}
        self.index = {}
        self.segment = 0

    def observe(self, now, decide, spot, score, books, check, signal, action, flat):
        checks = check["checks"]
        healthy = spot and all(checks[k] for k in ("Fresh index", "Index cadence", "Unique observations"))
        if not healthy:
            self.segment += 1
        if decide and healthy:
            self.index[now] = (self.segment, spot)
        if decide and score is not None:
            side = ("CE" if score > 0 else "PE") if abs(score) >= self.broker.r.threshold else None
            previous = self.signals.get(now-MINUTE)
            crossed = bool(side and previous and previous["side"] != side and now in self.index
                           and self.index.get(now-MINUTE, (None,))[0] == self.segment)
            row = dict(at=now.astimezone(UTC).isoformat(timespec="microseconds"),
                       score=score, side=side, crossed=crossed, spot=spot, model=signal["model"],
                       contributions=signal["contributions"], action=action,
                       failed=[k for k, passed in checks.items() if not passed])
            self.signals[now] = row
            if flat and action in ("WAIT", "BLOCK") and score != 0:
                trial = dict(side="CE" if score > 0 else "PE", net=None, fees=0,
                             mfe=None, mae=None, missing_marks=0)
                row["trial"] = trial
                self.active.append((self.flat.copy(), trial))

        if not self.active:
            return
        valid = {b.symbol: b for b in books if b.valid(now)}
        paired = {b.symbol: b for b in paired_books(now, spot, books, self.broker.r.spread)}
        remaining = []
        for state, trial in self.active:
            holding = state["position"] is not None
            if not holding and (not check["ok"] or not paired):
                trial.update(status="unfilled", reason="feed gap", failed=[
                    k for k, passed in checks.items() if not passed])
                continue
            details = {}
            # Reuse the broker's ledger-free transition on an independent flat account.
            # Only the initial direction bypasses the threshold. Pending orders use depth.
            direction = 1 if trial["side"] == "CE" else -1
            event, reason = self.broker._advance(state, now, self.end, valid if holding else paired,
                                                 direction, spot, details, "run")
            if "symbol" in details:
                trial["symbol"] = details["symbol"]
            if holding:
                mark = details["pnl"] if event == "SELL" else state["unrealised"]
                if mark is None:
                    trial["missing_marks"] += 1
                else:
                    trial.update(mfe=max(trial["mfe"] or 0, mark), mae=min(trial["mae"] or 0, mark))
            if event == "BUY":
                trial.update(entry=now.isoformat(), buy=details["price"], quantity=details["quantity"],
                             fees=details["fee"])
            if event == "SELL":
                trial.update(status="closed", reason=reason, exit=now.isoformat(), sell=details["price"],
                             fees=trial["fees"]+details["fee"], net=details["pnl"])
            elif event in ("BLOCK", "CANCEL"):
                trial.update(status="unfilled", reason=reason)
            else:
                remaining.append((state, trial))
        self.active = remaining

    def finish(self, reasons):
        for state, trial in self.active:
            trial.update(status="unresolved" if state["position"] else "unfilled", reason="session ended")
        for now, row in self.signals.items():
            row["reason"] = reasons[row["at"]]
            moves = row["moves"] = {}
            for minutes in HORIZONS:
                future = self.index.get(now+minutes*MINUTE)
                moves[str(minutes)] = (future[1]-row["spot"] if future and now in self.index
                                       and future[0] == self.index[now][0] else None)
        return dict(horizons=HORIZONS, signals=list(self.signals.values()))
