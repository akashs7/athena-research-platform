"""Batch raw market messages off the feed threads."""
from datetime import datetime, timezone
from queue import Empty, Queue
from threading import Event, Thread
from time import monotonic

from growwapi.groww.constants import FeedConstants
from growwapi.groww.proto.proto_parser import StocksSocketResponseProtoDto

from data_platform.storage.models import DepthEvent


class BatchArchive:
    def __init__(self, start, end, session, diagnostic):
        self.start, self.end = start, end
        self.session, self.log = session, diagnostic
        self.queue = Queue(maxsize=4096)
        self.stop = Event()
        self.worker = Thread(target=self._write, daemon=True)
        self.dropped = self.failed = self.saved = self.undated = 0

    def _stats(self):
        self.log(self.label, saved=self.saved, dropped=self.dropped,
                 write_failed=self.failed, undated=self.undated, queued=self.queue.qsize())

    def _write(self):
        report = monotonic() + 60
        while not self.stop.is_set() or not self.queue.empty():
            batch = []
            deadline = monotonic() + .25
            while len(batch) < 256:
                try:
                    row = self.queue.get(timeout=max(0, deadline-monotonic()))
                except Empty:
                    break
                self.prepare(row)
                batch.append(row)
            if batch:
                try:
                    with self.session() as session:
                        session.execute(self.model.__table__.insert().values(
                            written_at=datetime.now(timezone.utc)), batch)
                    self.saved += len(batch)
                except Exception as error:
                    self.failed += len(batch)
                    if self.failed == len(batch):
                        self.log(self.label+"_error", error=type(error).__name__)
            if monotonic() >= report:
                self._stats()
                report = monotonic() + 60

    def __enter__(self):
        self.worker.start()
        return self

    def __exit__(self, *exc):
        self.stop.set()
        self.worker.join(timeout=10)
        self._stats()
        if self.worker.is_alive():
            self.log(self.label+"_timeout")


class DepthArchive(BatchArchive):
    model = DepthEvent
    label = "depth_archive"

    def __init__(self, start, end, session, diagnostic):
        super().__init__(start, end, session, diagnostic)
        self.topics = {}

    def prepare(self, row):
        try:
            message = StocksSocketResponseProtoDto.FromString(row["raw_payload"])
            ms = int(message.stocksMarketDepth.tsInMillis)
            if ms <= 0:
                raise ValueError
            row["event_at"] = datetime.fromtimestamp(ms/1000, timezone.utc)
        except Exception:
            row["event_at"] = None
            self.undated += 1

    def register(self, contracts):
        for symbol, terms in contracts.items():
            token = str(terms["exchange_token"])
            topic = FeedConstants.get_market_depth("FNO", "NSE", token)
            self.topics[token] = symbol, topic.get_topic()

    def callback(self, meta):
        received = datetime.now(timezone.utc)
        if self.stop.is_set() or not self.start <= received < self.end:
            return
        try:
            token = str(meta[FeedConstants.FEED_KEY])
            symbol, topic = self.topics[token]
            raw = self.feed._feed_station.get_feed(topic).get_data()
            self.queue.put_nowait(dict(token=token, symbol=symbol, received_at=received,
                                       raw_payload=bytes(raw)))
        except Exception:
            # Neither SDK errors nor queue pressure should break the polling feed.
            self.dropped += 1
