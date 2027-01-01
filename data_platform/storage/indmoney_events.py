"""INDmoney market data only. Reuse the HTTP recorder's daily token."""
import json
import math
from datetime import datetime, timezone
from queue import Full
from threading import Event, Thread
from time import monotonic

from sqlalchemy.orm import sessionmaker
from websockets.sync.client import connect

from data_platform.storage.depth_events import BatchArchive
from data_platform.storage.models import FuturesTick, IndependentDepth

ENDPOINT = "wss://ws-prices.indstocks.com/api/v1/ws/prices"


def diagnostic(kind, **fields):
    print(json.dumps(dict(kind=kind, **fields)), flush=True)


def tick_time(ms):
    if type(ms) is int and 0 < ms < 253402300800000:
        return datetime.fromtimestamp(ms/1000, timezone.utc)
    return None


def quantity(value):
    return value if type(value) is int and 0 <= value < 2**63 else None


class FuturesArchive(BatchArchive):
    model = FuturesTick
    label = "indmoney_futures"

    def __init__(self, engine, start, end, instruments):
        super().__init__(start, end, sessionmaker(engine).begin, diagnostic)
        self.mapping = {code.removeprefix("NFO_"): name for name, code in instruments.items()}
        if not self.mapping or len(self.mapping) != len(instruments):
            raise ValueError("Missing or ambiguous NIFTY futures")
        self.counts = {name: dict(ticks=0, missing_oi=0, zero_oi=0, changes=0,
                                  missing_volume=0, bad_clocks=0) for name in instruments}
        self.previous = {}

    def enqueue(self, packet, raw, received):
        try:
            token = str(packet["instrument"]).upper().removeprefix("NFO:")
            contract = self.mapping[token]
            data = packet.get("data")
            if not isinstance(data, dict):
                data = {}
            price = data.get("ltp")
            if type(price) not in (int, float) or not 0 < price < math.inf:
                price = None
            self.queue.put_nowait(dict(token=token, contract=contract, received_at=received,
                sent_at=tick_time(packet.get("timestamp")), last_trade_at=tick_time(data.get("ltt")),
                oi=quantity(data.get("oi")), volume=quantity(data.get("volume")), ltp=price,
                raw_payload=raw.encode() if isinstance(raw, str) else raw))
            return True
        except (KeyError, Full):
            self.dropped += 1
            return False

    def prepare(self, row):
        name, oi = row["contract"], row["oi"]
        counts = self.counts[name]
        counts["ticks"] += 1
        counts["missing_oi"] += oi is None
        counts["zero_oi"] += oi == 0
        counts["missing_volume"] += row["volume"] is None
        if oi is not None and self.previous.get(name) is not None and self.previous[name] != oi:
            counts["changes"] += 1
        self.previous[name] = oi
        sent, trade = row["sent_at"], row["last_trade_at"]
        if sent is None:
            self.undated += 1
        if not (sent and trade and self.start <= trade <= sent <= row["received_at"]):
            counts["bad_clocks"] += 1

    def _stats(self):
        super()._stats()
        self.log("indmoney_futures_quality", contracts=self.counts)


class IndependentStream(BatchArchive):
    model = IndependentDepth
    label = "indmoney_depth"

    def __init__(self, engine, token, start, end, *, futures=None):
        super().__init__(start, end, sessionmaker(engine).begin, diagnostic)
        self.token = token
        self.futures = futures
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
            if not isinstance(packet, dict):
                return False
            if packet.get("mode") == "full" and self.futures is not None:
                queued = self.futures.enqueue(packet, raw, received)
                # Futures traffic must not mask a stalled option depth feed.
                return queued and not self.mapping
            if packet.get("mode") != "depth":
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
        if self.futures is not None:
            socket.send(json.dumps(dict(action="subscribe", mode="full",
                instruments=["NFO:"+t for t in sorted(self.futures.mapping)])))
            self.log("indmoney_futures_subscribed", contracts=len(self.futures.mapping))
        while not self.shutdown.is_set() and datetime.now(timezone.utc) < self.end:
            additions = self.mapping.keys() - active
            if additions:
                socket.send(json.dumps(dict(action="subscribe", mode="depth", level=5,
                    instruments=["NFO:"+t for t in sorted(additions)])))
                active.update(additions)
                self.log("indmoney_subscribed", contracts=len(active))
            if monotonic()-last > 60:
                raise TimeoutError("No market updates")
            try:
                raw = socket.recv(timeout=1)
            except TimeoutError:
                continue
            if self.record(raw, datetime.now(timezone.utc)):
                last = monotonic()

    def _listen(self):
        delay = 2
        while not self.shutdown.is_set() and datetime.now(timezone.utc) < self.end:
            if (not self.mapping and self.futures is None) or datetime.now(timezone.utc) < self.start:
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
        try:
            self.reader.start()
        except Exception:
            # Failed context entry leaves cleanup to us. Only the writer started.
            self.shutdown.set()
            super().__exit__()
            raise
        return self

    def __exit__(self, *exc):
        self.shutdown.set()
        self.reader.join(timeout=9)
        super().__exit__(*exc)
