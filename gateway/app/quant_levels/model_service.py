"""
gateway/app/quant_levels/model_service.py

Proprietary SPX Quant Levels & Shadow Mode comparison service (FEAT-004).
Maps common_lib.calculators.quant_levels_model outputs onto QuantLevelItem / QuantLevelDataResponse.
"""

from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple
from zoneinfo import ZoneInfo

from app.quant_levels.schemas import (
    QuantLevelDataResponse,
    QuantLevelItem,
    QuantLevelSummary,
    ShadowComparisonSummary,
)


def _remaining_session_minutes(now_et: Optional[datetime] = None) -> float:
    eastern = ZoneInfo("America/New_York")
    now = now_et or datetime.now(eastern)
    close_dt = now.replace(hour=16, minute=0, second=0, microsecond=0)
    open_dt = now.replace(hour=9, minute=30, second=0, microsecond=0)
    if now < open_dt:
        return 390.0
    if now >= close_dt:
        return 390.0
    return max(5.0, (close_dt - now).total_seconds() / 60.0)


def _extract_breadth_tilt(quotes: Optional[Dict[str, Any]]) -> float:
    if not quotes:
        return 0.0
    rsp_chg = float((quotes.get("RSP") or {}).get("change_percent") or 0.0)
    spy_chg = float((quotes.get("SPY") or {}).get("change_percent") or 0.0)
    spread = rsp_chg - spy_chg
    return max(-1.0, min(1.0, spread / 1.5))


def _extract_vix(quotes: Optional[Dict[str, Any]]) -> Optional[float]:
    if not quotes:
        return None
    vix_price = (quotes.get("^VIX") or {}).get("price")
    return float(vix_price) if vix_price and float(vix_price) > 0 else None


def _extract_strike_rows(gex_data: Optional[Dict[str, Any]]) -> List[Dict[str, Any]]:
    if not gex_data or not isinstance(gex_data, dict):
        return []
    for key in ("strikes", "strike_rows", "distribution", "data"):
        val = gex_data.get(key)
        if isinstance(val, list) and val:
            return val
    return []


def _to_quant_level_item(lv: Any, spot_price: float) -> QuantLevelItem:
    mid = lv.midpoint
    dist_pts = round(mid - spot_price, 2)
    dist_pct = round((dist_pts / spot_price) * 100.0, 2) if spot_price > 0 else 0.0
    rel_pos = "AT_SPOT" if abs(dist_pct) <= 0.1 else ("ABOVE_SPOT" if dist_pts > 0 else "BELOW_SPOT")
    price_display = (
        f"{lv.start_price:,.2f} - {lv.end_price:,.2f}"
        if lv.end_price is not None and abs(lv.end_price - lv.start_price) > 0.01
        else f"{lv.start_price:,.2f}"
    )
    return QuantLevelItem(
        start_price=lv.start_price,
        end_price=lv.end_price,
        price_display=price_display,
        type=lv.type,
        comments=lv.comments,
        web_link=None,
        distance_pts=dist_pts,
        distance_pct=dist_pct,
        relative_position=rel_pos,
        prob_close_above=lv.prob_close_above,
        prob_close_below=lv.prob_close_below,
        raw_iv_prob_above=lv.raw_iv_prob_above,
    )


def build_proprietary_level_items(
    spot_price: Optional[float],
    gex_data: Optional[Dict[str, Any]],
    quotes: Optional[Dict[str, Any]],
    ohlcv_summary: Optional[Dict[str, float]] = None,
) -> Tuple[List[QuantLevelItem], Dict[str, Any]]:
    """Compute proprietary SPX QuantLevelItem list with calibrated close probabilities."""
    from common_lib.calculators.quant_levels_model import generate_spx_quant_levels

    if not spot_price or spot_price <= 0:
        return [], {"iv_annual": 0.0, "net_gex_z": 0.0}

    model_out = generate_spx_quant_levels(
        spot_price=spot_price,
        strike_rows=_extract_strike_rows(gex_data),
        vix=_extract_vix(quotes),
        ohlcv_summary=ohlcv_summary,
        remaining_minutes=_remaining_session_minutes(),
        breadth_tilt=_extract_breadth_tilt(quotes),
    )
    items = [_to_quant_level_item(lv, spot_price) for lv in model_out["levels"]]

    for item in reversed(items):
        mid = (item.start_price + item.end_price) / 2.0 if item.end_price else item.start_price
        if mid >= spot_price:
            item.is_immediate_resistance = True
            break
    for item in items:
        mid = (item.start_price + item.end_price) / 2.0 if item.end_price else item.start_price
        if mid <= spot_price:
            item.is_immediate_support = True
            break

    return items, model_out


def build_shadow_comparison(
    te_items: List[QuantLevelItem],
    model_items: List[QuantLevelItem],
    model_meta: Dict[str, Any],
) -> ShadowComparisonSummary:
    """Compute side-by-side TE vs Proprietary overlap metrics for Shadow Mode."""
    from common_lib.calculators.quant_levels_calibrator import evaluate_te_fidelity

    te_mids = [
        (it.start_price + it.end_price) / 2.0 if it.end_price else it.start_price
        for it in te_items
    ]
    model_mids = [
        (it.start_price + it.end_price) / 2.0 if it.end_price else it.start_price
        for it in model_items
    ]
    fidelity = evaluate_te_fidelity(model_mids, te_mids)
    return ShadowComparisonSummary(
        te_count=fidelity["te_count"],
        model_count=fidelity["model_count"],
        mae_pts=fidelity["mae_pts"],
        match_5pt_pct=fidelity["match_5pt_pct"],
        match_10pt_pct=fidelity["match_10pt_pct"],
        iv_annual=model_meta.get("iv_annual"),
        net_gex_z=model_meta.get("net_gex_z"),
        model_levels=model_items,
    )


def summarize_level_items(
    ticker: str,
    as_of_date: Optional[str],
    spot_price: Optional[float],
    spot_type: str,
    spot_label: str,
    items: List[QuantLevelItem],
) -> QuantLevelSummary:
    imm_res = next((it.start_price for it in items if it.is_immediate_resistance), None)
    imm_sup = next((it.start_price for it in items if it.is_immediate_support), None)
    channel = round(imm_res - imm_sup, 2) if (imm_res and imm_sup) else None
    return QuantLevelSummary(
        ticker=ticker,
        as_of_date=as_of_date,
        spot_price=spot_price,
        spot_type=spot_type,
        spot_label=spot_label,
        immediate_resistance=imm_res,
        immediate_support=imm_sup,
        channel_width=channel,
        total_levels=len(items),
        buy_levels_count=sum(1 for it in items if it.type == "BUY"),
        sell_levels_count=sum(1 for it in items if it.type == "SELL"),
    )


def resolve_quant_levels_response(
    source: str,
    ticker: str,
    as_of_date: Optional[str],
    available_dates: List[str],
    spot_price: Optional[float],
    ref_spot: float,
    spot_type: str,
    spot_label: str,
    te_summary: QuantLevelSummary,
    te_items: List[QuantLevelItem],
    macro_context: Any,
    conviction_context: Any,
    gex_data: Optional[Dict[str, Any]],
    quotes: Optional[Dict[str, Any]],
) -> QuantLevelDataResponse:
    """Resolve TE, proprietary MODEL, or side-by-side SHADOW response."""
    norm = (source or "te").strip().lower()
    if norm not in ("te", "model", "shadow"):
        norm = "te"
    if norm == "te":
        return QuantLevelDataResponse(
            status="ok", ticker=ticker, source="te", as_of_date=as_of_date,
            available_dates=available_dates, spot_price=spot_price, spot_type=spot_type,
            spot_label=spot_label, summary=te_summary, levels=te_items,
            macro_context=macro_context, conviction_context=conviction_context,
        )
    m_items, m_meta = build_proprietary_level_items(spot_price or ref_spot, gex_data, quotes)
    if norm == "model":
        m_summary = summarize_level_items(ticker, as_of_date, spot_price or ref_spot, spot_type, spot_label, m_items)
        return QuantLevelDataResponse(
            status="ok" if m_items else "empty", ticker=ticker, source="model", as_of_date=as_of_date,
            available_dates=available_dates, spot_price=spot_price or ref_spot, spot_type=spot_type,
            spot_label=spot_label, summary=m_summary, levels=m_items,
            macro_context=macro_context, conviction_context=conviction_context,
        )
    shadow_cmp = build_shadow_comparison(te_items, m_items, m_meta)
    return QuantLevelDataResponse(
        status="ok", ticker=ticker, source="shadow", as_of_date=as_of_date,
        available_dates=available_dates, spot_price=spot_price, spot_type=spot_type,
        spot_label=spot_label, summary=te_summary, levels=te_items,
        macro_context=macro_context, conviction_context=conviction_context,
        shadow_comparison=shadow_cmp,
    )
