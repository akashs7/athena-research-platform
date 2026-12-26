"""All completed forward trades. Inputs are chronological, in paise."""
from datetime import datetime, timedelta, timezone


def performance(rows):
    trades = []
    opened = None
    for stamp, action, details in rows:
        at = datetime.fromisoformat(stamp)
        if action == "BUY":
            opened = (at, details["symbol"])
        elif action == "SELL" and opened and opened[1] == details["symbol"]:
            hour = opened[0].astimezone(timezone(timedelta(hours=5, minutes=30))).hour
            trades.append((details["pnl"], (at-opened[0]).total_seconds(), opened[1][-2:], hour))
            opened = None
    wins = [p for p,*_ in trades if p > 0]
    losses = [-p for p,*_ in trades if p < 0]
    count = len(trades)
    streak = longest = 0
    breakdown = {}
    for pnl, seconds, side, hour in trades:
        streak = streak+1 if pnl < 0 else 0
        longest = max(longest, streak)
        for group in (side, f"{hour:02d}:00 IST"):
            item = breakdown.setdefault(group, dict(trades=0, net=0))
            item["trades"] += 1
            item["net"] += pnl
    return dict(trades=count, win_rate=100*len(wins)/count if count else None,
                profit_factor=sum(wins)/sum(losses) if losses else None,
                payoff=sum(wins)*len(losses)/(sum(losses)*len(wins)) if losses and wins else None,
                expectancy=(sum(wins)-sum(losses))/count if count else None,
                minutes=sum(t[1] for t in trades)/60/count if count else None,
                loss_streak=longest, groups=breakdown)
