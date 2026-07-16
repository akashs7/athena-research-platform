"""Options-chain ingestion: persists per-strike snapshots and returns the
aggregate features (PCR, max pain, ATM IV, OI change) for the feature pipeline.
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone

from data_platform.groww_client import GrowwClient
from data_platform.features.options import compute_atm_iv, compute_max_pain, compute_oi_change, compute_pcr
from data_platform.storage.db import get_session
from data_platform.storage.models import OptionChainSnapshot

logger = logging.getLogger(__name__)


def _reconstruct_chain_shape(session, symbol: str, expiry_date: str, ts: datetime) -> dict:
    """Rebuilds a minimal {"strikes": {...: {"CE"/"PE": {"open_interest": ...}}}}
    dict from previously stored rows, just enough for compute_oi_change."""
    rows = (
        session.query(OptionChainSnapshot)
        .filter_by(symbol=symbol, expiry=expiry_date, ts=ts)
        .all()
    )
    shape: dict = {"strikes": {}}
    for row in rows:
        shape["strikes"].setdefault(str(row.strike), {})[row.option_type] = {
            "open_interest": row.open_interest
        }
    return shape


def ingest_option_chain(client: GrowwClient, symbol: str, expiry_date: str) -> dict:
    chain = client.get_option_chain("NSE", symbol, expiry_date)
    now = datetime.now(timezone.utc).replace(second=0, microsecond=0)

    with get_session() as session:
        previous_row = (
            session.query(OptionChainSnapshot)
            .filter_by(symbol=symbol, expiry=expiry_date)
            .order_by(OptionChainSnapshot.ts.desc())
            .first()
        )
        previous_chain = (
            _reconstruct_chain_shape(session, symbol, expiry_date, previous_row.ts)
            if previous_row is not None
            else None
        )

        rows_written = 0
        for strike_str, data in chain.get("strikes", {}).items():
            for opt_type in ("CE", "PE"):
                leg = data.get(opt_type)
                if not leg:
                    continue
                session.add(
                    OptionChainSnapshot(
                        ts=now,
                        symbol=symbol,
                        expiry=expiry_date,
                        strike=float(strike_str),
                        option_type=opt_type,
                        ltp=leg.get("ltp", 0.0) or 0.0,
                        open_interest=leg.get("open_interest", 0.0) or 0.0,
                        volume=leg.get("volume", 0.0) or 0.0,
                        iv=(leg.get("greeks") or {}).get("iv", 0.0) or 0.0,
                    )
                )
                rows_written += 1

    logger.info("%s: wrote %d option-chain rows for expiry %s", symbol, rows_written, expiry_date)

    return {
        "pcr": compute_pcr(chain),
        "max_pain": compute_max_pain(chain),
        "atm_iv": compute_atm_iv(chain, chain.get("underlying_ltp")),
        "oi_change": compute_oi_change(chain, previous_chain),
    }
