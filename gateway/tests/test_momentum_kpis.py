"""Unit tests for pure-IBKR research-backed Cockpit Momentum KPIs (Option A)."""
import pandas as pd
import pytest

from app.core.momentum_kpis import (
    compute_otm_put_smirk,
    compute_atm_iv_spread,
    compute_gex_regime,
    build_momentum_kpis,
)


def _sample_chain(spot=100.0, atm_call_iv=0.32, atm_put_iv=0.30, otm_put_iv=0.35, oi=200.0):
    rows = []
    for exp in ("20270115", "20270122"):
        for k in (96.0, 100.0, 104.0):
            rows.append({"expiration": exp, "strike": k, "option_type": "C", "iv": atm_call_iv, "open_interest": oi})
            rows.append({"expiration": exp, "strike": k, "option_type": "P", "iv": atm_put_iv, "open_interest": oi})
        for k in (90.0, 92.0, 94.0):
            rows.append({"expiration": exp, "strike": k, "option_type": "P", "iv": otm_put_iv, "open_interest": oi})
    return pd.DataFrame(rows)


def test_otm_put_smirk_bands():
    # Flat/favorable: 0.34 - 0.31 = +3.0 pts
    flat_df = _sample_chain(atm_call_iv=0.31, atm_put_iv=0.31, otm_put_iv=0.34)
    res_flat = compute_otm_put_smirk(flat_df, 100.0)
    assert res_flat["value"] == pytest.approx(3.0, abs=0.1)
    assert res_flat["status"] == "FLAT / FAVORABLE"
    assert res_flat["tone"] == "bull"

    # Normal skew: 0.37 - 0.31 = +6.0 pts
    norm_df = _sample_chain(atm_call_iv=0.31, atm_put_iv=0.31, otm_put_iv=0.37)
    res_norm = compute_otm_put_smirk(norm_df, 100.0)
    assert res_norm["status"] == "NORMAL SKEW"
    assert res_norm["tone"] == "neutral"

    # Steep put fear: 0.42 - 0.31 = +11.0 pts
    steep_df = _sample_chain(atm_call_iv=0.31, atm_put_iv=0.31, otm_put_iv=0.42)
    res_steep = compute_otm_put_smirk(steep_df, 100.0)
    assert res_steep["status"] == "STEEP PUT FEAR"
    assert res_steep["tone"] == "bear"


def test_atm_iv_spread_and_outlier_rejection():
    df = _sample_chain(atm_call_iv=0.33, atm_put_iv=0.31, otm_put_iv=0.35, oi=200.0)
    # Inject extreme bad settlement artifact row (|C - P| = 0.50 > 0.20)
    bad = pd.DataFrame([
        {"expiration": "20270129", "strike": 100.0, "option_type": "C", "iv": 0.20, "open_interest": 500.0},
        {"expiration": "20270129", "strike": 100.0, "option_type": "P", "iv": 0.70, "open_interest": 500.0},
    ])
    combined = pd.concat([df, bad], ignore_index=True)
    res = compute_atm_iv_spread(combined, 100.0)
    assert res["value"] == pytest.approx(2.0, abs=0.1)
    assert res["status"] == "CALLS BID"
    assert res["tone"] == "bull"
    assert res["pairs_count"] == 6


def test_zero_synthetic_fallback_on_empty_or_thin_chain():
    empty_smirk = compute_otm_put_smirk(pd.DataFrame(), 100.0)
    assert empty_smirk["value"] is None
    assert empty_smirk["status"] == "N/A"

    # Illiquid chain with OI < 10 -> N/A
    thin_df = _sample_chain(oi=2.0)
    thin_spread = compute_atm_iv_spread(thin_df, 100.0)
    assert thin_spread["value"] is None
    assert thin_spread["status"] == "N/A"
    assert "Thin chain" in thin_spread["sublabel"]


def test_gex_regime_positive_and_negative():
    pos = compute_gex_regime(
        {"net_gex": 50_000_000.0, "strikes": [{"call_gex": 80.0, "put_gex": -30.0}]},
        source_label="IBKR",
    )
    assert pos["status"] == "PIN / DAMPEN"
    assert pos["tone"] == "cool"
    assert pos["gex_imbalance"] == pytest.approx(0.45, abs=0.01)

    neg = compute_gex_regime(
        {"net_gex": -20_000_000.0, "strikes": [{"call_gex": 20.0, "put_gex": -40.0}]},
        source_label="TradingEdge",
    )
    assert neg["status"] == "TREND / AMPLIFY"
    assert neg["tone"] == "warn"
    assert neg["gex_imbalance"] == pytest.approx(-0.33, abs=0.01)


def test_build_momentum_kpis_structure_and_citations():
    df = _sample_chain()
    bundle = build_momentum_kpis(
        chain_df=df,
        te_gex={"spot_price": 100.0, "net_gex": -5.0, "strikes": [{"call_gex": 10.0, "put_gex": -15.0}]},
        ibkr_gex={"spot_price": 100.0, "net_gex": 10.0, "strikes": [{"call_gex": 20.0, "put_gex": -10.0}]},
    )
    assert set(["otm_put_smirk", "atm_iv_spread", "gex_regime_ibkr", "gex_regime_te", "tooltips"]).issubset(bundle.keys())
    assert "Xing" in bundle["tooltips"]["otm_put_smirk"]["citation"]
    assert "Cremers" in bundle["tooltips"]["atm_iv_spread"]["citation"]
    assert "Ni, Pearson" in bundle["tooltips"]["gex_regime"]["citation"]
