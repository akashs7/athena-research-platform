"""Create the isolated forward-paper account once. Never seed test trades."""
from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy import create_engine
from sqlalchemy.engine import URL

from paper.broker import Broker, Rules, events

engine = create_engine(URL.create("postgresql+psycopg2", username="athena",
    password=Path("/password").read_text().strip(), host="db", database="athena_paper"))
broker = Broker(engine, "nifty-forward", Rules(), simulated=False)
if not broker.last:
    with engine.begin() as conn:
        conn.execute(events.insert().values(account=broker.account,
            at=datetime.now(timezone.utc).isoformat(timespec="microseconds"), action="OPEN",
            reason="Virtual capital", details={}, state=broker.state))
print("Verified paper account", broker.account)
