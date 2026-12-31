"""INDmoney market depth only. Reuse the HTTP recorder's daily token."""
import json
from datetime import datetime, timezone
from queue import Full
from threading import Event, Thread
from time import monotonic

from sqlalchemy.orm import sessionmaker
from websockets.sync.client import connect

from data_platform.storage.depth_events import BatchArchive
from data_platform.storage.models import IndependentDepth

ENDPOINT = "wss://ws-prices.indstocks.com/api/v1/ws/prices"


def diagnostic(kind, **fields):
    print(json.dumps(dict(kind=kind, **fields)), flush=True)


class IndependentStream(BatchArchive):
    model = IndependentDepth
    label = "indmoney_depth"

    def __init__(self, engine, token, start, end):
        super().__init__(start, end, sessionmaker(engine).begin, diagnostic)
        self.token = token
        self.mapping = {}
        self.shutdown = Event()
        self.reader = Thread(target=self._listen, daemon=True)

    def select(self, selected):
        # Publish a complete snapshot. Never guess between conflicting contract terms.
        mapping = {}
        for key, code in selected.items():
            token = code.removeprefix("NFO_")
            if code.startswith("NFO_") and token.isdigit():
                mapping[token] = key if token not in mapping else None
        self.mapping = {k:v for k,v in mapping.items() if v}

    def prepare(self, row):
        if row["sent_at"] is None:
            self.undated += 1

    def record(self, raw, received):
        if not self.start <= received < self.end or self.shutdown.is_set():
            return False
        try:
            packet = json.loads(raw)
            if not isinstance(packet, dict) or packet.get("mode") != "depth":
                return False
            token = str(packet["instrument"]).upper().removeprefix("NFO:")
            contract = self.mapping[token]
            try:
                ms = int(packet["timestamp"])
                sent = datetime.fromtimestamp(ms/1000, timezone.utc) if ms > 0 else None
            except (ValueError, KeyError, TypeError, OSError, OverflowError):
                sent = None
            self.queue.put_nowait(dict(token=token, contract=contract, received_at=received,
                sent_at=sent, raw_payload=raw.encode() if isinstance(raw, str) else raw))
            return True
        except (KeyError, TypeError, ValueError, Full):
            self.dropped += 1
            return False

    def _read(self, socket):
        active = set()
        last = monotonic()
        while not self.shutdown.is_set() and datetime.now(timezone.utc) < self.end:
            additions = self.mapping.keys() - active
            if additions:
                socket.send(json.dumps(dict(action="subscribe", mode="depth", level=5,
                    instruments=["NFO:"+t for t in sorted(additions)])))
                active.update(additions)
                self.log("indmoney_subscribed", contracts=len(active))
            if monotonic()-last > 60:
                raise TimeoutError("No depth updates")
            try:
                raw = socket.recv(timeout=1)
            except TimeoutError:
                continue
            if self.record(raw, datetime.now(timezone.utc)):
                last = monotonic()

    def _listen(self):
        delay = 2
        while not self.shutdown.is_set() and datetime.now(timezone.utc) < self.end:
            if not self.mapping or datetime.now(timezone.utc) < self.start:
                self.shutdown.wait(.2)
                continue
            connected = monotonic()
            try:
                with connect(ENDPOINT, additional_headers={"Authorization": self.token},
                             open_timeout=5, close_timeout=2, proxy=None) as socket:
                    self._read(socket)
            except Exception as exc:
                status = getattr(getattr(exc, "response", None), "status_code", None)
                self.log("indmoney_stream_error", error=type(exc).__name__, status=status)
                if status in (401, 403):
                    return  # HTTP polling continues without another broker login.
            if monotonic()-connected > 90:
                delay = 2
            self.shutdown.wait(delay)
            delay = min(60, delay*2)

    def __enter__(self):
        super().__enter__()
        self.reader.start()
        return self

    def __exit__(self, *exc):
        self.shutdown.set()
        self.reader.join(timeout=9)
        super().__exit__(*exc)
