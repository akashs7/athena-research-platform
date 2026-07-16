"""Options-chain derived features: PCR, max pain, ATM IV, OI change.

All functions take the raw dict returned by GrowwClient.get_option_chain
(mirrors the Groww `get_option_chain` payload shape: {"underlying_ltp": ...,
"strikes": {"<strike>": {"CE": {...}, "PE": {...}}}}).
"""

from __future__ import annotations


def compute_pcr(option_chain: dict) -> float | None:
    """Put-Call Ratio by open interest."""
    call_oi = put_oi = 0.0
    for strike_data in option_chain.get("strikes", {}).values():
        call_oi += (strike_data.get("CE") or {}).get("open_interest", 0) or 0
        put_oi += (strike_data.get("PE") or {}).get("open_interest", 0) or 0
    if call_oi == 0:
        return None
    return put_oi / call_oi


def compute_max_pain(option_chain: dict) -> float | None:
    """The strike at which option writers, in aggregate, have the minimum payout
    at expiry -- a commonly-watched (if debated) "gravity point" for price."""
    strikes_data = option_chain.get("strikes", {})
    strikes = sorted(float(k) for k in strikes_data.keys())
    if not strikes:
        return None

    def total_payout(expiry_price: float) -> float:
        payout = 0.0
        for strike_str, data in strikes_data.items():
            strike = float(strike_str)
            ce = data.get("CE") or {}
            pe = data.get("PE") or {}
            payout += max(expiry_price - strike, 0) * (ce.get("open_interest", 0) or 0)
            payout += max(strike - expiry_price, 0) * (pe.get("open_interest", 0) or 0)
        return payout

    return min(strikes, key=total_payout)


def compute_atm_iv(option_chain: dict, underlying_ltp: float | None) -> float | None:
    """Average of CE/PE implied volatility at the at-the-money strike."""
    strikes_data = option_chain.get("strikes", {})
    if not strikes_data or not underlying_ltp:
        return None
    atm_strike = min(strikes_data.keys(), key=lambda s: abs(float(s) - underlying_ltp))
    atm = strikes_data[atm_strike]
    ivs = [
        leg["greeks"]["iv"]
        for leg in (atm.get("CE"), atm.get("PE"))
        if leg and leg.get("greeks", {}).get("iv") is not None
    ]
    return sum(ivs) / len(ivs) if ivs else None


def _total_oi(option_chain: dict) -> float:
    total = 0.0
    for strike_data in option_chain.get("strikes", {}).values():
        total += (strike_data.get("CE") or {}).get("open_interest", 0) or 0
        total += (strike_data.get("PE") or {}).get("open_interest", 0) or 0
    return total


def compute_oi_change(current: dict, previous: dict | None) -> float | None:
    """Aggregate OI change vs the previous snapshot.

    `previous` MUST come from an earlier timestamp than `current` -- callers
    are responsible for that ordering, since this module has no notion of time.
    """
    if previous is None:
        return None
    return _total_oi(current) - _total_oi(previous)
