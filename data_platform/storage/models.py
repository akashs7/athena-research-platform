"""SQLAlchemy models for the data platform.

Three tables, matching the "timestamped feature vector" design:
  * Candle              -- raw OHLCV, the immutable ground truth.
  * OptionChainSnapshot  -- per-strike option chain rows at a point in time.
  * FeatureVector        -- one computed row per (ts, symbol, feature_version),
                            the thing the research platform actually consumes.
  * IngestionRun         -- observability: did each ingestion cycle succeed?

`feature_version` on FeatureVector and `ingested_at` (distinct from the event
time `ts`) are deliberate: they are what let later backtests detect and avoid
look-ahead bias / silently mixing feature logic versions together.
"""

from __future__ import annotations

from datetime import date, datetime

from sqlalchemy import JSON, BigInteger, ForeignKey, DateTime, Float, Integer, LargeBinary, String, UniqueConstraint
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column
from sqlalchemy.dialects.postgresql import JSONB


class Base(DeclarativeBase):
    pass


class ConstituentSnapshot(Base):
    """One NIFTY 50 cash-equity request, never a reconstructed candle."""
    __tablename__ = "indmoney_constituents"
    minute: Mapped[datetime] = mapped_column(DateTime(timezone=True), primary_key=True)
    requested_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    observed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    roster_digest: Mapped[str] = mapped_column(String(64))
    snapshot: Mapped[dict] = mapped_column(JSON().with_variant(JSONB(), "postgresql"))


class ResearchChain(Base):
    """INDmoney NIFTY snapshots, never independent execution evidence."""
    __tablename__ = "indmoney_research_chains"
    minute: Mapped[datetime] = mapped_column(DateTime(timezone=True), primary_key=True)
    expiry: Mapped[date] = mapped_column(primary_key=True)
    requested_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    observed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    snapshot: Mapped[dict] = mapped_column(JSON().with_variant(JSONB(), "postgresql"))


class HistoricalSession(Base):
    """A versioned broker backfill, isolated from all observed and live candle tables."""
    __tablename__ = "indmoney_history_1m"
    trading_day: Mapped[date] = mapped_column(primary_key=True)
    instrument: Mapped[str] = mapped_column(String(64), primary_key=True)
    digest: Mapped[str] = mapped_column(String(64), primary_key=True)
    fetched_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    candles: Mapped[list] = mapped_column(JSON().with_variant(JSONB(), "postgresql"))
    audit: Mapped[dict] = mapped_column(JSON().with_variant(JSONB(), "postgresql"))


class Candle(Base):
    __tablename__ = "candles"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    ts: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    symbol: Mapped[str] = mapped_column(String(32), index=True)
    interval_minutes: Mapped[int] = mapped_column(Integer)
    open: Mapped[float] = mapped_column(Float)
    high: Mapped[float] = mapped_column(Float)
    low: Mapped[float] = mapped_column(Float)
    close: Mapped[float] = mapped_column(Float)
    volume: Mapped[float] = mapped_column(Float, default=0.0)

    __table_args__ = (
        UniqueConstraint("ts", "symbol", "interval_minutes", name="uq_candle_ts_symbol_interval"),
    )


class OptionChainSnapshot(Base):
    __tablename__ = "option_chain_snapshots"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    ts: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    symbol: Mapped[str] = mapped_column(String(32), index=True)
    expiry: Mapped[str] = mapped_column(String(16))
    strike: Mapped[float] = mapped_column(Float)
    option_type: Mapped[str] = mapped_column(String(2))
    ltp: Mapped[float] = mapped_column(Float, default=0.0)
    open_interest: Mapped[float] = mapped_column(Float, default=0.0)
    volume: Mapped[float] = mapped_column(Float, default=0.0)
    iv: Mapped[float] = mapped_column(Float, default=0.0)


class FeatureVector(Base):
    __tablename__ = "feature_vectors"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    ts: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    symbol: Mapped[str] = mapped_column(String(32), index=True)

    price: Mapped[float | None] = mapped_column(Float, nullable=True)
    vwap: Mapped[float | None] = mapped_column(Float, nullable=True)
    ema20: Mapped[float | None] = mapped_column(Float, nullable=True)
    ema50: Mapped[float | None] = mapped_column(Float, nullable=True)
    rsi: Mapped[float | None] = mapped_column(Float, nullable=True)
    macd: Mapped[float | None] = mapped_column(Float, nullable=True)
    macd_signal: Mapped[float | None] = mapped_column(Float, nullable=True)
    atr: Mapped[float | None] = mapped_column(Float, nullable=True)
    adx: Mapped[float | None] = mapped_column(Float, nullable=True)
    research_technical: Mapped[dict | None] = mapped_column(JSON, nullable=True)

    pcr: Mapped[float | None] = mapped_column(Float, nullable=True)
    oi_change: Mapped[float | None] = mapped_column(Float, nullable=True)
    max_pain: Mapped[float | None] = mapped_column(Float, nullable=True)
    atm_iv: Mapped[float | None] = mapped_column(Float, nullable=True)

    india_vix: Mapped[float | None] = mapped_column(Float, nullable=True)
    us_vix: Mapped[float | None] = mapped_column(Float, nullable=True)
    sp500_change_pct: Mapped[float | None] = mapped_column(Float, nullable=True)

    news_sentiment: Mapped[float | None] = mapped_column(Float, nullable=True)
    news_volume: Mapped[float | None] = mapped_column(Float, nullable=True)

    feature_version: Mapped[str] = mapped_column(String(16))
    ingested_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))

    __table_args__ = (
        UniqueConstraint("ts", "symbol", "feature_version", name="uq_fv_ts_symbol_version"),
    )


class GlobalMarketSnapshot(Base):
    """Raw global-market context values (India VIX, US VIX, S&P 500 overnight
    change, etc.), one row per indicator per cycle. Generic key/value shape
    (rather than fixed columns) so new global indicators can be added later
    without a schema migration -- only the ones actually wired into
    FeatureVector (above) flow into the signal model.
    """

    __tablename__ = "global_market_snapshots"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    ts: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    indicator: Mapped[str] = mapped_column(String(32), index=True)
    value: Mapped[float] = mapped_column(Float)

    __table_args__ = (
        UniqueConstraint("ts", "indicator", name="uq_global_market_ts_indicator"),
    )


class SentimentSnapshot(Base):
    """Auditable aggregate and source headlines for one symbol and cycle."""

    __tablename__ = "sentiment_snapshots"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    ts: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    symbol: Mapped[str] = mapped_column(String(32), index=True)
    score: Mapped[float] = mapped_column(Float)
    article_count: Mapped[int] = mapped_column(Integer)
    positive_count: Mapped[int] = mapped_column(Integer)
    negative_count: Mapped[int] = mapped_column(Integer)
    neutral_count: Mapped[int] = mapped_column(Integer)
    source: Mapped[str] = mapped_column(String(64))
    headlines_json: Mapped[list] = mapped_column(JSON)

    __table_args__ = (
        UniqueConstraint("ts", "symbol", "source", name="uq_sentiment_ts_symbol_source"),
    )


class ModelWeightSnapshot(Base):
    """One fitted set of signal-model weights for a symbol, produced by
    `research.tuning.retrain_weights()`. Append-only: every retrain adds a
    new row rather than overwriting, so `research.signal_model.SignalModel`
    can fall back to the latest one while older snapshots stay around for
    auditing how tuning has drifted over time.
    """

    __tablename__ = "model_weight_snapshots"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    symbol: Mapped[str] = mapped_column(String(32), index=True)
    bias: Mapped[float] = mapped_column(Float)
    # {indicator_name: {"weight": float, "mean": float, "std": float}}
    weights_json: Mapped[dict] = mapped_column(JSON)
    horizon_minutes: Mapped[int] = mapped_column(Integer)
    n_samples: Mapped[int] = mapped_column(Integer)
    train_score: Mapped[float] = mapped_column(Float)
    feature_version: Mapped[str] = mapped_column(String(16))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)


class IngestionRun(Base):
    __tablename__ = "ingestion_runs"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    source: Mapped[str] = mapped_column(String(64), index=True)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    status: Mapped[str] = mapped_column(String(16), default="RUNNING")
    message: Mapped[str | None] = mapped_column(String(512), nullable=True)

class InstrumentVersion(Base):
    """Immutable contract terms; exchange tokens can be reused after expiry."""
    __tablename__ = "instrument_versions"
    id: Mapped[int] = mapped_column(primary_key=True)
    source: Mapped[str] = mapped_column(String(32))
    symbol: Mapped[str] = mapped_column(String(64))
    token: Mapped[str] = mapped_column(String(32))
    expiry: Mapped[str] = mapped_column(String(10))
    strike: Mapped[float]
    side: Mapped[str] = mapped_column(String(2))
    lot: Mapped[int]
    tick: Mapped[float]
    __table_args__ = (UniqueConstraint("source", "symbol", "token", "expiry", "strike",
                                       "side", "lot", "tick"),)


class QuoteSample(Base):
    __tablename__ = "quote_samples"
    id: Mapped[int] = mapped_column(primary_key=True)
    instrument_id: Mapped[int] = mapped_column(ForeignKey("instrument_versions.id"))
    observed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    event_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    simulated: Mapped[bool]
    bid: Mapped[float | None]
    ask: Mapped[float | None]
    bid_size: Mapped[int | None]
    ask_size: Mapped[int | None]
    __table_args__ = (UniqueConstraint("instrument_id", "observed_at", "simulated"),)

class IndexSample(Base):
    """Observed index ticks, not exchange OHLC bars."""
    __tablename__ = "index_samples"
    id: Mapped[int] = mapped_column(primary_key=True)
    source: Mapped[str] = mapped_column(String(32))
    observed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    event_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    price: Mapped[float]
    simulated: Mapped[bool]
    __table_args__ = (UniqueConstraint("source", "observed_at", "simulated"),)


class ContextSnapshot(Base):
    """Immutable external market and news context as seen at collection time."""
    __tablename__ = "context_snapshots"
    trading_day: Mapped[date] = mapped_column(primary_key=True)
    observed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), primary_key=True)
    payload: Mapped[dict] = mapped_column(JSON().with_variant(JSONB(), "postgresql"))


class ArticleVersion(Base):
    """Append-only publisher observations with separate retrieval and inference times."""
    __tablename__ = "article_versions"
    trading_day: Mapped[date] = mapped_column(primary_key=True)
    observed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), primary_key=True)
    story_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    payload: Mapped[dict] = mapped_column(JSON().with_variant(JSONB(), "postgresql"))


class DepthEvent(Base):
    """One Groww depth callback, isolated from the deterministic poll ledger."""
    __tablename__ = "groww_depth_events"
    id: Mapped[int] = mapped_column(primary_key=True)
    token: Mapped[str] = mapped_column(String(32))
    symbol: Mapped[str] = mapped_column(String(64))
    event_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    written_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    raw_payload: Mapped[bytes] = mapped_column(LargeBinary)


class FuturesTick(Base):
    """INDmoney research ticks. Last trade time is not the OI publication time."""
    __tablename__ = "indmoney_futures_ticks"
    id: Mapped[int] = mapped_column(primary_key=True)
    contract: Mapped[str] = mapped_column(String(32))
    token: Mapped[str] = mapped_column(String(32))
    oi: Mapped[int | None] = mapped_column(BigInteger)
    volume: Mapped[int | None] = mapped_column(BigInteger)
    ltp: Mapped[float | None] = mapped_column(Float)
    last_trade_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    written_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    raw_payload: Mapped[bytes] = mapped_column(LargeBinary)


class IndependentDepth(Base):
    """An independent stream message. sent_at is the broker's send clock."""
    __tablename__ = "indmoney_depth_events"
    id: Mapped[int] = mapped_column(primary_key=True)
    token: Mapped[str] = mapped_column(String(32))
    contract: Mapped[str] = mapped_column(String(96))
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    written_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    raw_payload: Mapped[bytes] = mapped_column(LargeBinary)


class BrokerSnapshot(Base):
    """One independent request. Receipt time is not an exchange timestamp."""
    __tablename__ = "broker_snapshots"
    source: Mapped[str] = mapped_column(String(32), primary_key=True)
    observed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), primary_key=True)
    requested_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    snapshot: Mapped[dict] = mapped_column(JSON().with_variant(JSONB(), "postgresql"))
    response: Mapped[dict] = mapped_column(JSON().with_variant(JSONB(), "postgresql"))


class IndexAnomaly(Base):
    """One row per invalid NIFTY read, including repeated reads of the same event."""
    __tablename__ = "index_anomalies"
    id: Mapped[int] = mapped_column(primary_key=True)
    source: Mapped[str] = mapped_column(String(32))
    simulated: Mapped[bool]
    observed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    event_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    attempt: Mapped[int]
    retried: Mapped[bool]
    reason: Mapped[str] = mapped_column(String(32))
    response: Mapped[dict | None] = mapped_column(JSON(none_as_null=True))
    raw_payload: Mapped[bytes | None] = mapped_column(LargeBinary)
