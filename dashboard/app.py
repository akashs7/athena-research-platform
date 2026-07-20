"""Streamlit monitoring dashboard -- Phase 0/1 of the research platform.

Run with: streamlit run dashboard/app.py

Shows, per symbol: live candlestick chart, computed technical indicators,
the latest full feature vector, the current option-chain snapshot, and
ingestion job health -- everything the data platform is producing, so you
can sanity-check it before any strategy/ML logic is layered on top.
"""

from __future__ import annotations

import sys
from datetime import datetime, time as dtime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

sys.path.append(str(Path(__file__).resolve().parents[1]))

import pandas as pd
import plotly.graph_objects as go
import streamlit as st
from sqlalchemy import select

from config.settings import settings
from data_platform.storage.db import get_session, init_db
from data_platform.storage.models import Candle, FeatureVector, IngestionRun, OptionChainSnapshot, SentimentSnapshot
from research.signal_model import SignalModel, SignalResult
from research.tuning import InsufficientDataError, retrain_weights

st.set_page_config(page_title="Athena Research Platform", layout="wide")
init_db()

IST = ZoneInfo("Asia/Kolkata")
MARKET_OPEN = dtime(9, 15)
MARKET_CLOSE = dtime(15, 30)


def _market_status(now_ist: datetime | None = None) -> tuple[str, str, bool]:
    now_ist = now_ist or datetime.now(IST)
    current_time = now_ist.time().replace(tzinfo=None)

    if now_ist.weekday() >= 5:
        return "Closed", "Weekend — no new NSE live ticks are expected.", False
    if current_time < MARKET_OPEN:
        return "Pre-market", "NSE continuous trading begins at 09:15 IST.", False
    if current_time > MARKET_CLOSE:
        return "Closed", "NSE continuous trading ended at 15:30 IST.", False
    return "Open", "NSE is within regular trading hours (09:15–15:30 IST).", True


def _freshness_label(last_ts: datetime | None, max_age_minutes: int = 10) -> tuple[str, str, bool]:
    if last_ts is None:
        return "Unavailable", "No data has been stored yet for this section.", False

    now = datetime.now(last_ts.tzinfo)
    age = now - last_ts
    if age <= timedelta(minutes=max_age_minutes):
        return "Fresh", f"Updated {age.seconds // 60} minute(s) ago.", True
    return "Stale", f"Latest timestamp is {last_ts} ({age.days}d {(age.seconds // 3600)}h old).", False


def _confidence_label(score: float, is_tuned: bool, n_indicators_used: int, is_fresh: bool) -> tuple[str, float]:
    confidence = min(abs(score), 1.0)
    if is_tuned:
        confidence += 0.15
    if n_indicators_used >= 5:
        confidence += 0.1
    if not is_fresh:
        confidence -= 0.45
    confidence = max(0.0, min(confidence, 1.0))

    if confidence >= 0.75:
        return "High", confidence
    if confidence >= 0.45:
        return "Medium", confidence
    return "Low", confidence


def _position_label(score: float, confidence: float, is_fresh: bool) -> str:
    if not is_fresh:
        return "No position: data is stale"
    if confidence < 0.45 or abs(score) < 0.2:
        return "Wait / no-trade"
    if score >= 0.5:
        return "Paper-trading long bias"
    if score <= -0.5:
        return "Paper-trading short bias"
    if score > 0:
        return "Small long bias"
    return "Small short bias"


def _trend_summary(last: FeatureVector, signal: SignalResult) -> list[str]:
    notes: list[str] = []

    if last.ema20 is not None and last.ema50 is not None:
        if last.ema20 > last.ema50:
            notes.append("Short-term trend is above the medium trend: EMA20 is above EMA50, which usually supports a bullish regime.")
        elif last.ema20 < last.ema50:
            notes.append("Short-term trend is below the medium trend: EMA20 is below EMA50, which usually supports a bearish regime.")

    if last.price is not None and last.vwap is not None:
        if last.price > last.vwap:
            notes.append("Price is above VWAP, so buyers are currently paying above the session average price.")
        elif last.price < last.vwap:
            notes.append("Price is below VWAP, so intraday control is leaning weaker than the session average.")

    if last.rsi is not None:
        if last.rsi >= 70:
            notes.append("RSI is over 70, which often means the move is stretched and prone to pullbacks even if trend remains strong.")
        elif last.rsi <= 30:
            notes.append("RSI is below 30, which often means the move is stretched downward and vulnerable to a bounce.")
        else:
            notes.append("RSI is in the middle zone, so momentum is not at an extreme.")

    if last.macd is not None and last.macd_signal is not None:
        if last.macd > last.macd_signal:
            notes.append("MACD is above its signal line, which points to improving momentum.")
        elif last.macd < last.macd_signal:
            notes.append("MACD is below its signal line, which points to weakening momentum.")

    if last.india_vix is not None:
        if last.india_vix >= 18:
            notes.append("India VIX is elevated, so any directional view should assume wider swings and lower conviction.")
        elif last.india_vix <= 13:
            notes.append("India VIX is relatively calm, so trend continuation setups are easier to manage if the rest of the signals align.")

    if last.sp500_change_pct is not None:
        if last.sp500_change_pct >= 0.5:
            notes.append("Global risk tone is supportive today because the S&P 500 overnight move is positive.")
        elif last.sp500_change_pct <= -0.5:
            notes.append("Global risk tone is cautious today because the S&P 500 overnight move is negative.")

    if last.news_sentiment is not None:
        if last.news_sentiment >= 0.15:
            notes.append("Recent symbol-specific news sentiment leans positive, which supports the bullish side of the hypothesis.")
        elif last.news_sentiment <= -0.15:
            notes.append("Recent symbol-specific news sentiment leans negative, which adds downside risk to the hypothesis.")
        else:
            notes.append("Recent symbol-specific news sentiment is mixed or neutral, so news is not providing a strong directional push.")

    if last.pcr is None or last.max_pain is None or last.atm_iv is None:
        notes.append("Options-derived signals are missing right now, so the hypothesis is based mostly on technicals and global market context.")
    else:
        if last.pcr > 1.1:
            notes.append("PCR is above 1.1, which can indicate defensive positioning or stronger put interest.")
        elif last.pcr < 0.9:
            notes.append("PCR is below 0.9, which can indicate more call-heavy positioning or optimism.")

    if signal.n_indicators_used < 4:
        notes.append("Only a small number of indicators were available for scoring, so the model view is narrower than intended.")

    return notes


def _hypothesis_text(score: float, confidence_label: str, is_fresh: bool) -> str:
    if not is_fresh:
        return (
            "The latest stored market state is stale, so the platform should be treated as a historical snapshot rather than a live trading read. "
            "Use the explanation below to understand the setup, but do not act on it until ingestion is healthy again."
        )

    if score >= 0.5:
        return (
            f"The current hypothesis is bullish over the next 1 to 2 hours. The model is leaning toward continuation or a rebound higher, "
            f"with {confidence_label.lower()} confidence based on the available indicators."
        )
    if score <= -0.5:
        return (
            f"The current hypothesis is bearish over the next 1 to 2 hours. The model is leaning toward continuation lower or failed rallies, "
            f"with {confidence_label.lower()} confidence based on the available indicators."
        )
    return (
        f"The current hypothesis is mixed to neutral over the next 1 to 2 hours. Signals are not aligned strongly enough to justify a clear directional view, "
        f"so patience is more appropriate than conviction right now."
    )


def _run_status_summary(recent_runs: list[IngestionRun]) -> tuple[str, list[str]]:
    if not recent_runs:
        return "No recent ingestion runs found.", []

    latest_by_source: dict[str, IngestionRun] = {}
    for run in recent_runs:
        latest_by_source.setdefault(run.source, run)

    failed = [run for run in latest_by_source.values() if run.status == "FAILED"]
    skipped = [run for run in latest_by_source.values() if run.status == "SKIPPED"]
    if not failed:
        if skipped:
            details = [f"{_friendly_source_name(run.source)}: {_friendly_run_message(run)}" for run in skipped]
            return "The ingestion cycle completed, but some unavailable sources were skipped.", details
        return "All recent ingestion steps succeeded.", []

    details = [f"{_friendly_source_name(run.source)}: {_friendly_run_message(run)}" for run in failed + skipped]
    return "Some ingestion steps are failing, so parts of the narrative may be stale or missing.", details


def _friendly_source_name(source: str) -> str:
    if source.startswith("feature_pipeline:"):
        return f"Feature pipeline ({source.split(':', 1)[1]})"
    if source.startswith("option_chain:"):
        return f"Options data ({source.split(':', 1)[1]})"
    if source.startswith("market_data:"):
        return f"Market data ({source.split(':', 1)[1]})"
    if source.startswith("sentiment:"):
        return f"News sentiment ({source.split(':', 1)[1]})"
    if source == "global_markets":
        return "Global markets"
    return source.replace("_", " ").title()


def _friendly_run_message(run: IngestionRun) -> str:
    message = run.message or run.status
    source = run.source

    if "UNIQUE constraint failed: feature_vectors" in message and source.startswith("feature_pipeline:"):
        return "No new feature row was written because the latest timestamp already exists in storage. The feature view did not advance."
    if "Access forbidden for this request." in message and source.startswith("option_chain:"):
        return "Options-chain data is not available on the current Groww subscription tier."
    if "'NoneType' object has no attribute 'get'" in message and source.startswith("market_data:"):
        return "The live-price fallback returned an empty payload, so the app could not refresh the latest market candle."
    if run.status == "SKIPPED" and source.startswith("market_data:"):
        if "market is closed" in message.lower():
            return "Market is closed, so no new live candle is expected. Existing stored data was left unchanged."
        return "No new live candle was available during market hours. Existing stored data was left unchanged."
    if run.status == "SKIPPED" and source.startswith("option_chain:"):
        return "Options-chain data is unavailable on the current Groww subscription, so this source was skipped."
    if run.status == "SKIPPED" and source.startswith("sentiment:"):
        return "No recent matching news items were available, so sentiment was omitted from the feature input."
    if run.status == "SUCCESS":
        return "Completed successfully."
    return "This step failed. Open the raw data tab if you need the backend-level diagnostic details."

st.title("Athena Research Platform — Live Monitoring")
if settings.groww_api_key is None or settings.groww_totp_secret is None:
    st.warning(
        "Running with MOCK DATA (no Groww credentials configured in .env). "
        "Set GROWW_API_KEY and GROWW_TOTP_SECRET to use live data.",
        icon="⚠️",
    )

symbol = st.sidebar.selectbox("Symbol", settings.symbols)
lookback = st.sidebar.slider("Candles to show", 30, 500, 120)
st.sidebar.caption(f"Feature version: {settings.feature_version}")
st.sidebar.caption(
    "No live data? Run:\n\n"
    "`python -m data_platform.scheduler.run_ingestion --force`"
)

with get_session() as session:
    candles = list(
        reversed(
            session.execute(
                select(Candle)
                .where(Candle.symbol == symbol, Candle.interval_minutes == 1)
                .order_by(Candle.ts.desc())
                .limit(lookback)
            ).scalars().all()
        )
    )

    features = list(
        reversed(
            session.execute(
                select(FeatureVector)
                .where(FeatureVector.symbol == symbol, FeatureVector.feature_version == settings.feature_version)
                .order_by(FeatureVector.ts.desc())
                .limit(lookback)
            ).scalars().all()
        )
    )

    latest_option_ts = session.execute(
        select(OptionChainSnapshot.ts)
        .where(OptionChainSnapshot.symbol == symbol)
        .order_by(OptionChainSnapshot.ts.desc())
        .limit(1)
    ).scalar()

    option_rows = []
    if latest_option_ts is not None:
        option_rows = session.execute(
            select(OptionChainSnapshot).where(
                OptionChainSnapshot.symbol == symbol, OptionChainSnapshot.ts == latest_option_ts
            )
        ).scalars().all()

    latest_sentiment = session.execute(
        select(SentimentSnapshot)
        .where(SentimentSnapshot.symbol == symbol)
        .order_by(SentimentSnapshot.ts.desc())
        .limit(1)
    ).scalars().first()

    recent_runs = session.execute(
        select(IngestionRun)
        .where(
            (IngestionRun.source == "global_markets")
            | IngestionRun.source.like(f"%:{symbol}")
        )
        .order_by(IngestionRun.id.desc())
        .limit(10)
    ).scalars().all()

with get_session() as model_session:
    model = SignalModel.load(model_session, symbol)
    signal_result = model.score(features[-1]) if features else None

latest_feature = features[-1] if features else None
latest_candle_ts = candles[-1].ts if candles else None
latest_feature_ts = latest_feature.ts if latest_feature else None
freshness_title, freshness_detail, is_fresh = _freshness_label(latest_feature_ts or latest_candle_ts)
run_summary, run_failures = _run_status_summary(recent_runs)
market_status, market_status_detail, market_is_open = _market_status()

guided_tab, data_tab = st.tabs(["Guided View", "Raw Data"])

with guided_tab:
    st.subheader(f"{symbol} — What the platform thinks")

    status_cols = st.columns(4)
    with status_cols[0]:
        st.metric("Market session", market_status)
    with status_cols[1]:
        st.metric("Data freshness", freshness_title)
    with status_cols[2]:
        st.metric("Signal status", "Ready" if signal_result is not None else "Unavailable")
    with status_cols[3]:
        st.metric("Model mode", "Tuned" if model.is_tuned else "Fallback")

    if market_is_open:
        st.success(market_status_detail)
    else:
        st.info(market_status_detail)
    st.caption("Market status is schedule-based and does not yet account for NSE exchange holidays.")

    if is_fresh:
        st.success(freshness_detail)
    else:
        st.warning(freshness_detail)

    if run_summary:
        if run_failures:
            st.warning(run_summary)
            for detail in run_failures:
                st.caption(detail)
        else:
            st.info(run_summary)

    if latest_sentiment is not None:
        with st.expander(f"Latest news snapshot — {latest_sentiment.article_count} article(s)"):
            st.write(
                f"Aggregate score: {latest_sentiment.score:+.2f} "
                f"({latest_sentiment.positive_count} positive, "
                f"{latest_sentiment.negative_count} negative, "
                f"{latest_sentiment.neutral_count} neutral)"
            )
            source_label = {
                "marketaux_entity_sentiment": "MarketAux entity sentiment",
                "google_news_rss": "Google News RSS + VADER fallback",
            }.get(latest_sentiment.source, latest_sentiment.source)
            st.caption(f"Fetched at {latest_sentiment.ts}; source: {source_label}")
            if latest_sentiment.headlines_json:
                evidence = pd.DataFrame(latest_sentiment.headlines_json)
                evidence_columns = [
                    column
                    for column in ["published_at", "publisher", "title", "score", "link"]
                    if column in evidence.columns
                ]
                st.dataframe(
                    evidence[evidence_columns],
                    width="stretch",
                    hide_index=True,
                )

    if latest_feature is None or signal_result is None:
        st.info("No feature vector is available yet, so the dashboard cannot explain the market state.")
    else:
        confidence_label, confidence_value = _confidence_label(
            signal_result.score,
            model.is_tuned,
            signal_result.n_indicators_used,
            is_fresh,
        )
        position_label = _position_label(signal_result.score, confidence_value, is_fresh)

        st.markdown("### Guide to main signals")
        explainer_df = pd.DataFrame(
            [
                {"Signal": "EMA20 vs EMA50", "What it means": "Whether short-term trend is stronger or weaker than the medium trend."},
                {"Signal": "Price vs VWAP", "What it means": "Whether price is trading above or below the average traded price of the session."},
                {"Signal": "RSI", "What it means": "Whether momentum is stretched up, stretched down, or balanced."},
                {"Signal": "MACD", "What it means": "Whether momentum is improving or fading."},
                {"Signal": "India VIX / US VIX", "What it means": "How calm or fearful the market backdrop is."},
                {"Signal": "News sentiment", "What it means": "Whether recent symbol-specific news leans positive, negative, or mixed."},
                {"Signal": "PCR / Max Pain / ATM IV", "What it means": "How options positioning and implied volatility may be shaping sentiment."},
            ]
        )
        st.dataframe(explainer_df, width="stretch", hide_index=True)

        st.markdown("### Current indicator readout")
        indicator_rows = [
            {
                "Indicator": "EMA20 vs EMA50",
                "Current view": "Bullish trend structure" if latest_feature.ema20 is not None and latest_feature.ema50 is not None and latest_feature.ema20 > latest_feature.ema50 else "Bearish trend structure" if latest_feature.ema20 is not None and latest_feature.ema50 is not None and latest_feature.ema20 < latest_feature.ema50 else "Unavailable",
                "Why it matters": "Shows whether short-term price is stronger or weaker than the medium-term trend.",
            },
            {
                "Indicator": "Price vs VWAP",
                "Current view": "Above VWAP" if latest_feature.price is not None and latest_feature.vwap is not None and latest_feature.price > latest_feature.vwap else "Below VWAP" if latest_feature.price is not None and latest_feature.vwap is not None and latest_feature.price < latest_feature.vwap else "Unavailable",
                "Why it matters": "Shows whether the market is trading above or below the session's average traded price.",
            },
            {
                "Indicator": "RSI",
                "Current view": "Overbought / stretched up" if latest_feature.rsi is not None and latest_feature.rsi >= 70 else "Oversold / stretched down" if latest_feature.rsi is not None and latest_feature.rsi <= 30 else "Balanced momentum" if latest_feature.rsi is not None else "Unavailable",
                "Why it matters": "Helps judge whether the recent move is stretched or still balanced.",
            },
            {
                "Indicator": "MACD",
                "Current view": "Momentum improving" if latest_feature.macd is not None and latest_feature.macd_signal is not None and latest_feature.macd > latest_feature.macd_signal else "Momentum weakening" if latest_feature.macd is not None and latest_feature.macd_signal is not None and latest_feature.macd < latest_feature.macd_signal else "Unavailable",
                "Why it matters": "Shows whether momentum is accelerating or fading.",
            },
            {
                "Indicator": "Options context",
                "Current view": "Unavailable on current data" if latest_feature.pcr is None or latest_feature.max_pain is None or latest_feature.atm_iv is None else "Available",
                "Why it matters": "Adds positioning and implied volatility context beyond pure price action.",
            },
            {
                "Indicator": "News sentiment",
                "Current view": "Positive news" if latest_feature.news_sentiment is not None and latest_feature.news_sentiment >= 0.15 else "Negative news" if latest_feature.news_sentiment is not None and latest_feature.news_sentiment <= -0.15 else "Mixed / neutral news" if latest_feature.news_sentiment is not None else "Unavailable",
                "Why it matters": "Adds recent public-news tone for the selected symbol to the model input.",
            },
        ]
        st.dataframe(pd.DataFrame(indicator_rows), width="stretch", hide_index=True)

        st.markdown("### Trend and hypothesis")
        summary_cols = st.columns(3)
        with summary_cols[0]:
            st.metric("Directional bias", "Bullish" if signal_result.score > 0.2 else "Bearish" if signal_result.score < -0.2 else "Neutral")
        with summary_cols[1]:
            st.metric("Confidence", f"{confidence_label} ({confidence_value:.0%})")
        with summary_cols[2]:
            st.metric("Suggested stance", position_label)

        st.write(_hypothesis_text(signal_result.score, confidence_label, is_fresh))
        st.caption(
            "This is a research hypothesis for paper trading, not execution advice. It is built from the latest stored feature vector and the current model weights."
        )

        st.markdown("### Why the platform thinks that")
        for note in _trend_summary(latest_feature, signal_result):
            st.write(f"- {note}")

        with st.expander("Model detail"):
            st.metric("Composite score", f"{signal_result.score:+.2f}", help="-1 = bearish, +1 = bullish")
            st.write(f"Indicators used in this score: {signal_result.n_indicators_used}")
            if model.is_tuned:
                st.write(f"Weights tuned at {model.trained_at} (snapshot id={model.snapshot_id}).")
            else:
                st.write("The model is still using equal-weight fallback because no trained snapshot exists yet.")
            if signal_result.contributions:
                st.dataframe(
                    pd.DataFrame(
                        [{"indicator": k, "contribution": v} for k, v in signal_result.contributions.items()]
                    ).sort_values("contribution", key=abs, ascending=False),
                    hide_index=True,
                    width="stretch",
                )

with data_tab:
    col1, col2 = st.columns([2, 1])

    with col1:
        st.subheader(f"{symbol} — Price")
        if candles:
            df = pd.DataFrame(
                [{"ts": c.ts, "open": c.open, "high": c.high, "low": c.low, "close": c.close} for c in candles]
            )
            fig = go.Figure(
                data=[go.Candlestick(x=df["ts"], open=df["open"], high=df["high"], low=df["low"], close=df["close"])]
            )
            fig.update_layout(height=420, margin=dict(l=10, r=10, t=30, b=10), xaxis_rangeslider_visible=False)
            st.plotly_chart(fig, width="stretch")
        else:
            st.info("No candle data yet. Run the ingestion pipeline (see sidebar).")

        if features:
            fdf = pd.DataFrame(
                [
                    {"ts": f.ts, "EMA20": f.ema20, "EMA50": f.ema50, "RSI": f.rsi, "MACD": f.macd, "MACD signal": f.macd_signal}
                    for f in features
                ]
            ).set_index("ts")
            st.subheader("Technical indicators")
            st.line_chart(fdf[["EMA20", "EMA50"]])
            st.line_chart(fdf[["RSI"]])
            st.line_chart(fdf[["MACD", "MACD signal"]])

    with col2:
        st.subheader("Latest feature vector")
        if features:
            last = features[-1]
            st.metric("Price", f"{last.price:.2f}" if last.price is not None else "—")
            st.metric("VWAP", f"{last.vwap:.2f}" if last.vwap is not None else "—")
            st.metric("RSI (14)", f"{last.rsi:.1f}" if last.rsi is not None else "—")
            st.metric("PCR", f"{last.pcr:.2f}" if last.pcr is not None else "—")
            st.metric("Max Pain", f"{last.max_pain:.0f}" if last.max_pain is not None else "—")
            st.metric("ATM IV", f"{last.atm_iv:.1f}%" if last.atm_iv is not None else "—")
            st.metric("India VIX", f"{last.india_vix:.2f}" if last.india_vix is not None else "—")
            st.metric("US VIX", f"{last.us_vix:.2f}" if last.us_vix is not None else "—")
            st.metric("S&P 500 change", f"{last.sp500_change_pct:+.2f}%" if last.sp500_change_pct is not None else "—")
            st.metric("News sentiment", f"{last.news_sentiment:+.2f}" if last.news_sentiment is not None else "—")
            st.metric("News articles", f"{last.news_volume:.0f}" if last.news_volume is not None else "—")
            st.caption(f"As of {last.ts} (feature_version={last.feature_version})")
        else:
            st.info("No feature vectors computed yet.")

        st.subheader("Signal model")
        if signal_result is not None:
            st.metric("Composite score", f"{signal_result.score:+.2f}", help="-1 (bearish) to +1 (bullish)")
            if model.is_tuned:
                st.caption(f"Weights tuned at {model.trained_at} (snapshot id={model.snapshot_id})")
                with st.expander("Indicator contributions"):
                    st.dataframe(
                        pd.DataFrame(
                            [{"indicator": k, "contribution": v} for k, v in signal_result.contributions.items()]
                        ).sort_values("contribution", key=abs, ascending=False),
                        hide_index=True,
                    )
            else:
                st.caption("Untuned (equal-weight) fallback — retrain below once you have enough live data.")
        else:
            st.info("No feature vectors to score yet.")

        if st.button("Retrain weights now", help="Batch-refits indicator weights against realized forward returns"):
            try:
                with get_session() as retrain_session:
                    snapshot = retrain_weights(retrain_session, symbol)
                    retrain_session.commit()
                st.success(f"Retrained on {snapshot.n_samples} samples (R²={snapshot.train_score:.3f}).")
            except InsufficientDataError as e:
                st.warning(str(e))

        st.subheader("Ingestion health")
        if recent_runs:
            rdf = pd.DataFrame(
                [
                    {
                        "source": _friendly_source_name(r.source),
                        "status": r.status,
                        "started_at": r.started_at,
                        "summary": _friendly_run_message(r),
                    }
                    for r in recent_runs
                ]
            )
            st.dataframe(rdf, width="stretch", hide_index=True)
        else:
            st.info("No ingestion runs recorded yet.")

    st.divider()
    st.subheader("Option chain snapshot (nearest expiry)")
    if option_rows:
        odf = pd.DataFrame(
            [{"strike": o.strike, "type": o.option_type, "ltp": o.ltp, "OI": o.open_interest, "volume": o.volume, "IV": o.iv} for o in option_rows]
        )
        pivot = odf.pivot_table(index="strike", columns="type", values=["ltp", "OI", "IV"])
        st.dataframe(pivot, width="stretch")
    else:
        st.info("No option chain data yet.")
