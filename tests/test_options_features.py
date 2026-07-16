"""Tests for options-chain derived features (PCR, max pain, ATM IV, OI change)."""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.append(str(Path(__file__).resolve().parents[1]))

from data_platform.features.options import compute_atm_iv, compute_max_pain, compute_oi_change, compute_pcr

SAMPLE_CHAIN = {
    "underlying_ltp": 25100.0,
    "strikes": {
        "25000": {
            "CE": {"open_interest": 1000, "greeks": {"iv": 14.0}},
            "PE": {"open_interest": 4000, "greeks": {"iv": 15.0}},
        },
        "25100": {
            "CE": {"open_interest": 2000, "greeks": {"iv": 13.5}},
            "PE": {"open_interest": 2500, "greeks": {"iv": 13.7}},
        },
        "25200": {
            "CE": {"open_interest": 5000, "greeks": {"iv": 13.0}},
            "PE": {"open_interest": 500, "greeks": {"iv": 14.5}},
        },
    },
}


def test_compute_pcr():
    pcr = compute_pcr(SAMPLE_CHAIN)
    assert pcr == (4000 + 2500 + 500) / (1000 + 2000 + 5000)


def test_compute_max_pain_is_a_valid_strike():
    strikes = {float(k) for k in SAMPLE_CHAIN["strikes"]}
    assert compute_max_pain(SAMPLE_CHAIN) in strikes


def test_compute_atm_iv_picks_closest_strike():
    # underlying_ltp=25100 exactly matches the 25100 strike.
    iv = compute_atm_iv(SAMPLE_CHAIN, SAMPLE_CHAIN["underlying_ltp"])
    assert iv == (13.5 + 13.7) / 2


def test_compute_oi_change_none_when_no_history():
    assert compute_oi_change(SAMPLE_CHAIN, None) is None


def test_compute_oi_change_positive_when_oi_grew():
    previous = {
        "strikes": {
            k: {t: {"open_interest": v["open_interest"] - 100} for t, v in legs.items()}
            for k, legs in SAMPLE_CHAIN["strikes"].items()
        }
    }
    assert compute_oi_change(SAMPLE_CHAIN, previous) == pytest_approx_600()


def pytest_approx_600():
    # 6 legs (3 strikes x CE/PE) each grew by 100 => total OI change of 600.
    return 600
