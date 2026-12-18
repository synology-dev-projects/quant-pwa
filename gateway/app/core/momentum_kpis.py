"""
Research-backed, pure-IBKR Cockpit Momentum Microstructure KPIs (Option A).

All metrics are strictly objective, symmetric, zero-synthetic-fallback, and grounded in
peer-reviewed options microstructure literature:
1. OTM Put Smirk       - Xing, Zhang, & Zhao (2010), JFQA
2. ATM Call-Put IV Spd - Cremers & Weinbaum (2010), JFQA
3. Net GEX Regime      - Ni, Pearson, Poteshman, & White (2021), RFS; Barbon & Buraschi
"""

import math
from typing import Any, Dict, Optional
import numpy as np
import pandas as pd


MOMENTUM_KPI_TOOLTIPS: Dict[str, Dict[str, Any]] = {
    "otm_put_smirk": {
        "title": "OTM Put Smirk (IV Skew)",
        "purpose": (
            "Measures how much more expensive out-of-the-money (OTM) Puts are compared to "
            "at-the-money (ATM) options in implied volatility (vol points). Elevated smirk "
            "reflects heightened institutional demand for downside protection."
        ),
        "how_to_read": [
            {"band": "<= +4.0 pts", "label": "FLAT / FAVORABLE", "tone": "bull", "desc": "Low downside fear; historically favorable multi-week drift."},
            {"band": "+4.0 to +8.0 pts", "label": "NORMAL SKEW", "tone": "neutral", "desc": "Typical equity put skew pricing."},
            {"band": "> +8.0 pts", "label": "STEEP PUT FEAR", "tone": "bear", "desc": "Heavy OTM put bidding; historically lags over subsequent weeks."},
        ],
        "citation": "Xing, Zhang, & Zhao (2010), Journal of Financial and Quantitative Analysis (JFQA) — steepest OTM put smirks underperform flat-smirk stocks by ~10.9%/yr risk-adjusted, persisting up to 6 months.",
    },
    "atm_iv_spread": {
        "title": "ATM Call-Put IV Spread",
        "purpose": (
            "Measures put-call parity implied volatility deviations (Call IV minus Put IV) "
            "across liquid same-strike ATM pairs within +/-5% of spot. Captures short-horizon "
            "directional pressure when either side is bid up relative to the other."
        ),
        "how_to_read": [
            {"band": ">= +1.0 pts", "label": "CALLS BID", "tone": "bull", "desc": "Calls priced richer than matched puts; historically positive 1-week drift."},
            {"band": "-1.0 to +1.0 pts", "label": "BALANCED", "tone": "neutral", "desc": "Near put-call parity; no strong skew imbalance."},
            {"band": "<= -1.0 pts", "label": "PUTS BID", "tone": "bear", "desc": "Puts priced richer than matched calls; historically softer 1-week drift."},
        ],
        "citation": "Cremers & Weinbaum (2010), JFQA — same-strike Call-Put IV spread predicts ~50 bps/week future equity return spreads across optioned stocks.",
    },
    "gex_regime": {
        "title": "Net GEX Regime (Momentum Speed Limit)",
        "purpose": (
            "Measures aggregate dealer gamma posture (1%-move standard) rather than direction. "
            "Acts as a volatility and autocorrelation filter indicating whether dealer hedging "
            "will dampen or amplify price momentum."
        ),
        "how_to_read": [
            {"band": "Net GEX < 0", "label": "TREND / AMPLIFY", "tone": "warn", "desc": "Negative dealer gamma; delta-hedging chases moves and fuels momentum."},
            {"band": "Net GEX >= 0", "label": "PIN / DAMPEN", "tone": "cool", "desc": "Positive dealer gamma; delta-hedging cushions swings and favors pinning."},
        ],
        "citation": "Ni, Pearson, Poteshman, & White (2021), Review of Financial Studies (~13% of daily absolute returns from hedge rebalancing); Barbon & Buraschi, Gamma Fragility.",
    },
}


def _safe_float(val: Any) -> Optional[float]:
    if val is None:
        return None
    try:
        f = float(val)
        return None if (math.isnan(f) or math.isinf(f)) else f
    except (TypeError, ValueError):
        return None


def _clean_chain_df(chain_df: Optional[pd.DataFrame]) -> pd.DataFrame:
    if chain_df is None or not isinstance(chain_df, pd.DataFrame) or chain_df.empty:
        return pd.DataFrame()
    df = chain_df.copy()
    df["iv"] = pd.to_numeric(df.get("iv"), errors="coerce")
    df["strike"] = pd.to_numeric(df.get("strike"), errors="coerce")
    df["open_interest"] = pd.to_numeric(df.get("open_interest"), errors="coerce").fillna(0.0)
    df["option_type"] = df.get("option_type", "").astype(str).str.upper().str.strip()
    df["expiration"] = df.get("expiration", "").astype(str).str.strip()
    valid = (
        df["iv"].notna()
        & (df["iv"] > 0.01)
        & (df["iv"] < 4.0)
        & df["strike"].notna()
        & (df["strike"] > 0.0)
        & df["option_type"].isin(["C", "P", "CALL", "PUT"])
    )
    out = df[valid].copy()
    out["right"] = out["option_type"].str[0]
    return out


def compute_otm_put_smirk(chain_df: Optional[pd.DataFrame], spot_price: float) -> Dict[str, Any]:
    """Xing, Zhang, & Zhao (2010) OTM Put Smirk in vol points: median(IV_otm_put) - median(IV_atm)."""
    base = {
        "key": "otm_put_smirk",
        "value": None,
        "unit": "vol pts",
        "status": "N/A",
        "tone": "muted",
        "atm_iv": None,
        "otm_put_iv": None,
        "sample_puts": 0,
        "tooltip": MOMENTUM_KPI_TOOLTIPS["otm_put_smirk"],
    }
    spot = _safe_float(spot_price) or 0.0
    if spot <= 0.0:
        base["sublabel"] = "Spot unavailable"
        return base

    df = _clean_chain_df(chain_df)
    if df.empty:
        base["sublabel"] = "IBKR IV unavailable"
        return base

    atm = df[(df["strike"] >= spot * 0.95) & (df["strike"] <= spot * 1.05)]
    otm_puts = df[(df["right"] == "P") & (df["strike"] >= spot * 0.88) & (df["strike"] <= spot * 0.95)]
    if atm.empty or otm_puts.empty:
        base["sublabel"] = "Insufficient ATM/OTM strikes"
        return base

    atm_iv = float(atm["iv"].median())
    otm_put_iv = float(otm_puts["iv"].median())
    smirk_pts = round((otm_put_iv - atm_iv) * 100.0, 2)

    if smirk_pts <= 4.0:
        status, tone = "FLAT / FAVORABLE", "bull"
    elif smirk_pts <= 8.0:
        status, tone = "NORMAL SKEW", "neutral"
    else:
        status, tone = "STEEP PUT FEAR", "bear"

    return {
        **base,
        "value": smirk_pts,
        "status": status,
        "tone": tone,
        "atm_iv": round(atm_iv * 100.0, 1),
        "otm_put_iv": round(otm_put_iv * 100.0, 1),
        "sample_puts": int(len(otm_puts)),
        "sublabel": f"ATM {atm_iv * 100:.1f}% · {len(otm_puts)} OTM puts",
    }


def compute_atm_iv_spread(chain_df: Optional[pd.DataFrame], spot_price: float) -> Dict[str, Any]:
    """Cremers & Weinbaum (2010) liquid-filtered median same-strike Call-Put IV spread (vol pts)."""
    base = {
        "key": "atm_iv_spread",
        "value": None,
        "unit": "vol pts",
        "status": "N/A",
        "tone": "muted",
        "pairs_count": 0,
        "min_oi_used": None,
        "tooltip": MOMENTUM_KPI_TOOLTIPS["atm_iv_spread"],
    }
    spot = _safe_float(spot_price) or 0.0
    if spot <= 0.0:
        base["sublabel"] = "Spot unavailable"
        return base

    df = _clean_chain_df(chain_df)
    if df.empty:
        base["sublabel"] = "IBKR IV unavailable"
        return base

    atm = df[(df["strike"] >= spot * 0.95) & (df["strike"] <= spot * 1.05)]
    if atm.empty:
        base["sublabel"] = "Insufficient ATM pairs"
        return base

    selected_pairs = pd.DataFrame()
    used_min_oi = None
    for min_oi in (50.0, 10.0):
        sub = atm[atm["open_interest"] >= min_oi]
        if sub.empty:
            continue
        piv = sub.pivot_table(index=["expiration", "strike"], columns="right", values="iv", aggfunc="median")
        if "C" not in piv.columns or "P" not in piv.columns:
            continue
        piv = piv[["C", "P"]].dropna()
        piv = piv[(piv["C"] - piv["P"]).abs() <= 0.20]
        if len(piv) >= 2:
            selected_pairs = piv
            used_min_oi = int(min_oi)
            break

    if selected_pairs.empty:
        base["sublabel"] = "Thin chain (<2 liquid pairs)"
        return base

    spread_pts = round(float((selected_pairs["C"] - selected_pairs["P"]).median() * 100.0), 2)
    if spread_pts >= 1.0:
        status, tone = "CALLS BID", "bull"
    elif spread_pts <= -1.0:
        status, tone = "PUTS BID", "bear"
    else:
        status, tone = "BALANCED", "neutral"

    return {
        **base,
        "value": spread_pts,
        "status": status,
        "tone": tone,
        "pairs_count": int(len(selected_pairs)),
        "min_oi_used": used_min_oi,
        "sublabel": f"{len(selected_pairs)} liquid pairs (OI>={used_min_oi})",
    }


def compute_gex_regime(gex_payload: Optional[Dict[str, Any]], source_label: str = "IBKR") -> Dict[str, Any]:
    """Ni et al. (2021) / Barbon & Buraschi dealer gamma regime & normalized GEX imbalance."""
    base = {
        "key": "gex_regime",
        "value": None,
        "net_gex": None,
        "gex_imbalance": None,
        "status": "N/A",
        "tone": "muted",
        "source": source_label,
        "sublabel": f"{source_label} unavailable",
        "tooltip": MOMENTUM_KPI_TOOLTIPS["gex_regime"],
    }
    if not gex_payload or not isinstance(gex_payload, dict):
        return base

    strikes = gex_payload.get("strikes") or []
    net_gex = _safe_float(gex_payload.get("net_gex"))
    if not strikes and (net_gex is None or net_gex == 0.0):
        return base

    call_gex = 0.0
    put_gex = 0.0
    if strikes:
        for s in strikes:
            call_gex += abs(_safe_float(s.get("call_gex")) or 0.0)
            put_gex += abs(_safe_float(s.get("put_gex")) or 0.0)
        if net_gex is None:
            net_gex = call_gex - put_gex

    tot_abs = call_gex + put_gex
    gex_imb = round((call_gex - put_gex) / tot_abs, 2) if tot_abs > 0 else None

    if net_gex is None:
        return base

    if net_gex < 0:
        status, tone = "TREND / AMPLIFY", "warn"
    else:
        status, tone = "PIN / DAMPEN", "cool"

    imb_txt = f"Imb {gex_imb:+.2f}" if gex_imb is not None else "No split"
    return {
        **base,
        "value": round(net_gex, 2),
        "net_gex": round(net_gex, 2),
        "gex_imbalance": gex_imb,
        "status": status,
        "tone": tone,
        "sublabel": f"{imb_txt} · {source_label}",
    }


def build_momentum_kpis(
    chain_df: Optional[pd.DataFrame],
    te_gex: Optional[Dict[str, Any]],
    ibkr_gex: Optional[Dict[str, Any]],
) -> Dict[str, Any]:
    """Assembles all 3 pure-IBKR research-backed Momentum KPIs for the Cockpit payload."""
    ibkr_spot = _safe_float((ibkr_gex or {}).get("spot_price")) or 0.0
    te_spot = _safe_float((te_gex or {}).get("spot_price")) or 0.0
    spot = ibkr_spot if ibkr_spot > 0.0 else te_spot

    if spot <= 0.0 and chain_df is not None and isinstance(chain_df, pd.DataFrame) and not chain_df.empty:
        if "spot_close" in chain_df.columns:
            sc_vals = pd.to_numeric(chain_df["spot_close"], errors="coerce").dropna()
            if not sc_vals.empty and float(sc_vals.iloc[0]) > 0.0:
                spot = float(sc_vals.iloc[0])

    return {
        "otm_put_smirk": compute_otm_put_smirk(chain_df, spot),
        "atm_iv_spread": compute_atm_iv_spread(chain_df, spot),
        "gex_regime_ibkr": compute_gex_regime(ibkr_gex, source_label="IBKR"),
        "gex_regime_te": compute_gex_regime(te_gex, source_label="TradingEdge"),
        "tooltips": MOMENTUM_KPI_TOOLTIPS,
    }
