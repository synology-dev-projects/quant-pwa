"""Helper module for Sector Rotation 2-sentence AI summary generation."""

import logging
import re
from typing import Any, Dict, List, Optional

from app.config import settings

logger = logging.getLogger("quant.gateway.sectors.summary")


def enforce_two_sentences(text: str) -> str:
    """Normalizes whitespace and caps output strictly at 2 sentences."""
    cleaned = re.sub(r"\s+", " ", (text or "").strip())
    if not cleaned:
        return ""
    parts = re.split(r"(?<=[.!?])\s+", cleaned)
    return " ".join(p.strip() for p in parts[:2] if p.strip())


def count_quadrants(rrg_items: List[Any]) -> Dict[str, int]:
    counts = {"LEADING": 0, "IMPROVING": 0, "WEAKENING": 0, "LAGGING": 0}
    for item in rrg_items:
        if item.quadrant in counts:
            counts[item.quadrant] += 1
    return counts


def build_summary_context(overview: Any) -> str:
    quad_counts = count_quadrants(overview.rrg.items)
    lines = [
        f"As of: {overview.as_of_date} | Benchmark: {overview.benchmark} | RRG Window: {overview.rrg.window} | Perf Window: {overview.performance.window}",
        f"Exact Quadrant Counts (total 11): Leading={quad_counts['LEADING']}, Improving={quad_counts['IMPROVING']}, Weakening={quad_counts['WEAKENING']}, Lagging={quad_counts['LAGGING']}",
    ]
    perf_series = overview.performance.series or {}
    for row in overview.momentum:
        p_vals = [v for v in perf_series.get(row.symbol, []) if v is not None]
        p_end = f"{p_vals[-1]:+.1f}%" if p_vals else "n/a"
        rrg_match = next((i for i in overview.rrg.items if i.symbol == row.symbol), None)
        rs_r = f"{rrg_match.rs_ratio:+.2f}%" if rrg_match and rrg_match.rs_ratio is not None else "n/a"
        rs_m = f"{rrg_match.rs_momentum:+.2f}%" if rrg_match and rrg_match.rs_momentum is not None else "n/a"
        r1w = f"{row.ret_1w:+.1f}%" if row.ret_1w is not None else "n/a"
        v1d = f"{row.vol_1d_pct:+.0f}%" if row.vol_1d_pct is not None else "n/a"
        lines.append(
            f"{row.symbol} ({row.name}): Q={row.quadrant}, RS={rs_r}, Mom={rs_m}, 1W={r1w}, {overview.performance.window.upper()}={p_end}, Vol1D={v1d}"
        )
    return "\n".join(lines)


def build_deterministic_summary(
    as_of_date: str,
    rrg_items: List[Any],
    momentum_rows: List[Any],
    perf_data: Dict[str, Any],
    perf_window: str,
) -> str:
    if not rrg_items:
        return "No sector rotation data is stored yet. Run a sector sync to populate historical RRG and momentum metrics."

    qc = count_quadrants(rrg_items)
    by_rs = sorted([i for i in rrg_items if i.rs_ratio is not None], key=lambda x: x.rs_ratio, reverse=True)
    by_1w = sorted([m for m in momentum_rows if m.ret_1w is not None], key=lambda x: x.ret_1w, reverse=True)

    if by_rs:
        s1 = (
            f"As of {as_of_date}, {by_rs[0].symbol} ({by_rs[0].rs_ratio:+.2f}%) leads relative strength "
            f"while {by_rs[-1].symbol} ({by_rs[-1].rs_ratio:+.2f}%) lags SPY "
            f"({qc['LEADING']} Leading, {qc['IMPROVING']} Improving, {qc['WEAKENING']} Weakening, {qc['LAGGING']} Lagging)."
        )
    else:
        s1 = (
            f"As of {as_of_date}, {qc['LEADING']} sectors are Leading, {qc['IMPROVING']} Improving, "
            f"{qc['WEAKENING']} Weakening, and {qc['LAGGING']} Lagging vs SPY."
        )

    perf_ends = sorted(
        [(sym, valid[-1]) for sym, vals in ((perf_data or {}).get("series") or {}).items() if (valid := [v for v in vals if v is not None])],
        key=lambda x: x[1],
        reverse=True,
    )
    if perf_ends and by_1w:
        s2 = (
            f"Over 1W, {by_1w[0].symbol} ({by_1w[0].ret_1w:+.1f}%) paced moves while "
            f"{by_1w[-1].symbol} ({by_1w[-1].ret_1w:+.1f}%) trailed; "
            f"{perf_window.upper()} cumulative performance is led by {perf_ends[0][0]} ({perf_ends[0][1]:+.1f}%)."
        )
    elif by_1w:
        s2 = f"Over 1W, {by_1w[0].symbol} ({by_1w[0].ret_1w:+.1f}%) led while {by_1w[-1].symbol} ({by_1w[-1].ret_1w:+.1f}%) trailed."
    else:
        s2 = "Relative volume and 1-week momentum metrics reflect current institutional sector rotation."

    return enforce_two_sentences(f"{s1} {s2}")


def generate_gemini_summary(context_text: str) -> Optional[str]:
    """Generates a strictly objective <=2 sentence summary using Tier 2 Gemini 3.7 Flash."""
    api_key = (settings.GEMINI_API_KEY or "").strip()
    if not api_key:
        return None
    try:
        from google import genai

        client = genai.Client(api_key=api_key)
        prompt = (
            "Summarize this US Sector Rotation RRG snapshot in AT MOST 2 concise, punchy sentences.\n"
            "Rules:\n"
            "- STRICTLY objective quantitative facts only (quadrant counts, RS-Ratio leaders/laggards, 1W returns, volume).\n"
            "- ZERO trade advice, zero buy/sell/hold/overweight/underweight language, zero predictions.\n"
            "- Maximum 2 sentences total. No bullet points, no preamble, no markdown headers.\n\n"
            f"Data:\n{context_text}"
        )
        resp = client.models.generate_content(model=settings.TIER2_STRATEGIC_MODEL, contents=prompt)
        return enforce_two_sentences(getattr(resp, "text", None) or "") or None
    except Exception as exc:
        logger.warning(f"Gemini sector summary fallback triggered: {exc}")
        return None
