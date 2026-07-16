"""Streamlit monitoring dashboard -- Phase 0/1 of the research platform.

Run with: streamlit run dashboard/app.py

Shows, per symbol: live candlestick chart, computed technical indicators,
the latest full feature vector, the current option-chain snapshot, and
ingestion job health -- everything the data platform is producing, so you
can sanity-check it before any strategy/ML logic is layered on top.
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.append(str(Path(__file__).resolve().parents[1]))

import pandas as pd
import plotly.graph_objects as go
import streamlit as st
from sqlalchemy import select

from config.settings import settings
from data_platform.storage.db import get_session, init_db
from data_platform.storage.models import Candle, FeatureVector, IngestionRun, OptionChainSnapshot
from research.signal_model import SignalModel
from research.tuning import InsufficientDataError, retrain_weights

st.set_page_config(page_title="Athena Research Platform", layout="wide")
init_db()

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

    recent_runs = session.execute(
        select(IngestionRun).order_by(IngestionRun.id.desc()).limit(10)
    ).scalars().all()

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
        st.plotly_chart(fig, use_container_width=True)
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
        st.caption(f"As of {last.ts} (feature_version={last.feature_version})")
    else:
        st.info("No feature vectors computed yet.")

    st.subheader("Signal model")
    with get_session() as model_session:
        model = SignalModel.load(model_session, symbol)
        if features:
            result = model.score(features[-1])
            st.metric("Composite score", f"{result.score:+.2f}", help="-1 (bearish) to +1 (bullish)")
            if model.is_tuned:
                st.caption(f"Weights tuned at {model.trained_at} (snapshot id={model.snapshot_id})")
                with st.expander("Indicator contributions"):
                    st.dataframe(
                        pd.DataFrame(
                            [{"indicator": k, "contribution": v} for k, v in result.contributions.items()]
                        ).sort_values("contribution", key=abs, ascending=False),
                        hide_index=True,
                    )
            else:
                st.caption("Untuned (equal-weight) fallback — retrain below once you have enough live data.")
        else:
            st.info("No feature vectors to score yet.")

        if st.button("Retrain weights now", help="Batch-refits indicator weights against realized forward returns"):
            try:
                snapshot = retrain_weights(model_session, symbol)
                model_session.commit()
                st.success(f"Retrained on {snapshot.n_samples} samples (R²={snapshot.train_score:.3f}).")
            except InsufficientDataError as e:
                st.warning(str(e))

    st.subheader("Ingestion health")
    if recent_runs:
        rdf = pd.DataFrame(
            [{"source": r.source, "status": r.status, "started_at": r.started_at, "message": r.message} for r in recent_runs]
        )
        st.dataframe(rdf, use_container_width=True, hide_index=True)
    else:
        st.info("No ingestion runs recorded yet.")

st.divider()
st.subheader("Option chain snapshot (nearest expiry)")
if option_rows:
    odf = pd.DataFrame(
        [{"strike": o.strike, "type": o.option_type, "ltp": o.ltp, "OI": o.open_interest, "volume": o.volume, "IV": o.iv} for o in option_rows]
    )
    pivot = odf.pivot_table(index="strike", columns="type", values=["ltp", "OI", "IV"])
    st.dataframe(pivot, use_container_width=True)
else:
    st.info("No option chain data yet.")
