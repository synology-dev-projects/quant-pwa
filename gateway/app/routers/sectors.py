"""FastAPI router for Sector Rotation RRG, cumulative performance, and momentum."""

import logging
import re
import time
from typing import Any, Dict, List, Optional, Tuple

import pandas as pd
import sqlalchemy as sa
from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field

from app.config import settings
from app.core.auth import get_current_user
from app.core.quote_feed import get_batch_quotes
from common_lib.sector_rotation import (
    BENCHMARK_SYMBOL,
    SECTOR_ETFS,
    SECTOR_META_MAP,
    SECTOR_SYMBOLS,
    compute_cumulative_performance,
    run_sector_rotation_sync,
)

logger = logging.getLogger("quant.gateway.sectors")

router = APIRouter(prefix="/api/sectors", tags=["Sector Rotation & RRG"])

_LAST_SYNC_TS: float = 0.0
_SYNC_COOLDOWN_SECONDS: float = 60.0
_SUMMARY_CACHE: Dict[Tuple[str, str, str], Tuple[float, Dict[str, Any]]] = {}
_SUMMARY_CACHE_TTL_SECONDS: float = 300.0
_custom_engine: Optional[sa.Engine] = None

RRG_WINDOW_DAYS: Dict[str, int] = {"1w": 6, "2w": 11, "1m": 22}
VALID_PERF_WINDOWS = {"1m", "3m", "6m", "ytd", "1y"}


def get_engine() -> sa.Engine:
    if _custom_engine is not None:
        return _custom_engine
    from common_lib.config.main_config import load_config
    from common_lib.connectors.postgres import get_postgres_engine

    return get_postgres_engine(load_config())


def set_custom_engine(engine: Optional[sa.Engine]) -> None:
    global _custom_engine
    _custom_engine = engine


class SectorMeta(BaseModel):
    symbol: str
    name: str
    short_name: str
    color: str


class RrgTrailPoint(BaseModel):
    date: str
    rs_ratio: Optional[float] = None
    rs_momentum: Optional[float] = None
    quadrant: Optional[str] = None


class SectorRrgItem(BaseModel):
    symbol: str
    name: str
    color: str
    rs_ratio: Optional[float] = None
    rs_momentum: Optional[float] = None
    quadrant: Optional[str] = None
    trail: List[RrgTrailPoint] = Field(default_factory=list)


class SectorRrgPayload(BaseModel):
    window: str
    benchmark: str = BENCHMARK_SYMBOL
    items: List[SectorRrgItem] = Field(default_factory=list)


class SectorPerformancePayload(BaseModel):
    window: str
    start_date: Optional[str] = None
    dates: List[str] = Field(default_factory=list)
    series: Dict[str, List[Optional[float]]] = Field(default_factory=dict)


class SectorMomentumRow(BaseModel):
    symbol: str
    name: str
    color: str
    price: float
    is_live: bool = False
    ret_1d: Optional[float] = None
    ret_3d: Optional[float] = None
    ret_1w: Optional[float] = None
    vol_1d_pct: Optional[float] = None
    vol_3d_pct: Optional[float] = None
    vol_1w_pct: Optional[float] = None
    quadrant: Optional[str] = None


class SectorOverviewResponse(BaseModel):
    status: str
    as_of_date: Optional[str] = None
    benchmark: str = BENCHMARK_SYMBOL
    sectors: List[SectorMeta]
    rrg: SectorRrgPayload
    performance: SectorPerformancePayload
    momentum: List[SectorMomentumRow]


class SectorSyncResponse(BaseModel):
    status: str
    message: str
    result: Optional[Dict[str, Any]] = None


class SectorSummaryResponse(BaseModel):
    status: str
    as_of_date: Optional[str] = None
    rrg_window: str
    perf_window: str
    summary: str
    source: str
    cached: bool = False


def clear_summary_cache() -> None:
    _SUMMARY_CACHE.clear()


def _enforce_two_sentences(text: str) -> str:
    """Normalizes whitespace and caps output strictly at 2 sentences."""
    cleaned = re.sub(r"\s+", " ", (text or "").strip())
    if not cleaned:
        return ""
    parts = re.split(r"(?<=[.!?])\s+", cleaned)
    capped = " ".join(p.strip() for p in parts[:2] if p.strip())
    return capped


def _build_deterministic_summary(
    as_of_date: str,
    rrg_items: List[SectorRrgItem],
    momentum_rows: List[SectorMomentumRow],
    perf_data: Dict[str, Any],
    perf_window: str,
) -> str:
    if not rrg_items:
        return "No sector rotation data is stored yet. Run a sector sync to populate historical RRG and momentum metrics."

    quad_counts = {"LEADING": 0, "IMPROVING": 0, "WEAKENING": 0, "LAGGING": 0}
    for item in rrg_items:
        if item.quadrant in quad_counts:
            quad_counts[item.quadrant] += 1

    by_rs = sorted([i for i in rrg_items if i.rs_ratio is not None], key=lambda x: x.rs_ratio, reverse=True)
    lead_sym = by_rs[0] if by_rs else None
    lag_sym = by_rs[-1] if by_rs else None

    by_1w = sorted([m for m in momentum_rows if m.ret_1w is not None], key=lambda x: x.ret_1w, reverse=True)
    top_1w = by_1w[0] if by_1w else None
    bot_1w = by_1w[-1] if by_1w else None

    s1 = (
        f"As of {as_of_date}, {quad_counts['LEADING']} sectors sit in Leading, "
        f"{quad_counts['IMPROVING']} Improving, {quad_counts['WEAKENING']} Weakening, "
        f"and {quad_counts['LAGGING']} Lagging vs SPY."
    )
    if lead_sym and lag_sym:
        s1 = (
            f"As of {as_of_date}, {lead_sym.symbol} ({lead_sym.rs_ratio:+.2f}%) leads relative strength "
            f"while {lag_sym.symbol} ({lag_sym.rs_ratio:+.2f}%) lags SPY "
            f"({quad_counts['LEADING']} Leading, {quad_counts['IMPROVING']} Improving, "
            f"{quad_counts['WEAKENING']} Weakening, {quad_counts['LAGGING']} Lagging)."
        )

    perf_series = (perf_data or {}).get("series") or {}
    perf_ends = []
    for sym, vals in perf_series.items():
        valid = [v for v in vals if v is not None]
        if valid:
            perf_ends.append((sym, valid[-1]))
    perf_ends.sort(key=lambda x: x[1], reverse=True)

    if perf_ends and top_1w and bot_1w:
        s2 = (
            f"Over 1W, {top_1w.symbol} ({top_1w.ret_1w:+.1f}%) paced moves while "
            f"{bot_1w.symbol} ({bot_1w.ret_1w:+.1f}%) trailed; "
            f"{perf_window.upper()} cumulative performance is led by {perf_ends[0][0]} ({perf_ends[0][1]:+.1f}%)."
        )
    elif top_1w and bot_1w:
        s2 = (
            f"Over 1W, {top_1w.symbol} ({top_1w.ret_1w:+.1f}%) recorded the strongest gain "
            f"while {bot_1w.symbol} ({bot_1w.ret_1w:+.1f}%) posted the weakest return."
        )
    else:
        s2 = "Relative volume and 1-week momentum metrics reflect current institutional sector rotation."

    return _enforce_two_sentences(f"{s1} {s2}")


def _generate_gemini_summary(context_text: str) -> Optional[str]:
    """Generates a strictly objective <=2 sentence sector rotation summary using Tier 2 Gemini 3.7 Flash."""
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
        resp = client.models.generate_content(
            model=settings.TIER2_STRATEGIC_MODEL,
            contents=prompt,
        )
        text = getattr(resp, "text", None)
        capped = _enforce_two_sentences(text or "")
        return capped or None
    except Exception as exc:
        logger.warning(f"Gemini sector summary fallback triggered: {exc}")
        return None


def _safe_float(val: Any) -> Optional[float]:
    if val is None or pd.isna(val):
        return None
    try:
        return float(val)
    except (TypeError, ValueError):
        return None


@router.get("/overview", response_model=SectorOverviewResponse)
async def get_sectors_overview(
    rrg_window: str = Query("1w", description="RRG trail lookback: 1w, 2w, or 1m"),
    perf_window: str = Query("3m", description="Performance window: 1m, 3m, 6m, ytd, or 1y"),
    live: bool = Query(True, description="Overlay live quote price when available"),
) -> SectorOverviewResponse:
    rrg_key = rrg_window.strip().lower()
    if rrg_key not in RRG_WINDOW_DAYS:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Invalid rrg_window '{rrg_window}'. Allowed: {sorted(RRG_WINDOW_DAYS.keys())}",
        )

    perf_key = perf_window.strip().lower()
    if perf_key not in VALID_PERF_WINDOWS:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Invalid perf_window '{perf_window}'. Allowed: {sorted(VALID_PERF_WINDOWS)}",
        )

    engine = get_engine()
    try:
        with engine.connect() as conn:
            rrg_df = pd.read_sql_query(
                sa.text(
                    "SELECT symbol, trade_date, close, rs_ratio, rs_momentum, quadrant, "
                    "ret_1d, ret_3d, ret_1w, vol_1d_pct, vol_3d_pct, vol_1w_pct "
                    "FROM sector_rrg_daily WHERE benchmark = :bench "
                    "ORDER BY trade_date ASC, symbol ASC"
                ),
                conn,
                params={"bench": BENCHMARK_SYMBOL},
            )
            ohlcv_df = pd.read_sql_query(
                sa.text(
                    "SELECT symbol, trade_date, adj_close FROM sector_daily_ohlcv "
                    "ORDER BY trade_date ASC, symbol ASC"
                ),
                conn,
            )
    except Exception as exc:
        logger.warning(f"Sector rotation DB read unavailable: {exc}")
        rrg_df = pd.DataFrame()
        ohlcv_df = pd.DataFrame()

    sectors_meta = [SectorMeta(**m) for m in SECTOR_ETFS]

    if rrg_df.empty:
        return SectorOverviewResponse(
            status="empty",
            as_of_date=None,
            benchmark=BENCHMARK_SYMBOL,
            sectors=sectors_meta,
            rrg=SectorRrgPayload(window=rrg_key, benchmark=BENCHMARK_SYMBOL, items=[]),
            performance=SectorPerformancePayload(window=perf_key, start_date=None, dates=[], series={}),
            momentum=[],
        )

    rrg_df["trade_date"] = pd.to_datetime(rrg_df["trade_date"]).dt.date
    all_dates = sorted(rrg_df["trade_date"].unique())
    latest_date = all_dates[-1]
    trail_days = RRG_WINDOW_DAYS[rrg_key]
    trail_dates = set(all_dates[-trail_days:])
    trail_df = rrg_df[rrg_df["trade_date"].isin(trail_dates)].copy()

    rrg_items: List[SectorRrgItem] = []
    momentum_rows: List[SectorMomentumRow] = []

    live_quotes: Dict[str, Dict[str, Any]] = {}
    if live:
        try:
            live_quotes = await get_batch_quotes(SECTOR_SYMBOLS)
        except Exception as exc:
            logger.debug(f"Live quote overlay skipped: {exc}")

    for sym in SECTOR_SYMBOLS:
        meta = SECTOR_META_MAP[sym]
        sdf = trail_df[trail_df["symbol"] == sym].sort_values("trade_date")
        if sdf.empty:
            continue

        trail_points = [
            RrgTrailPoint(
                date=row["trade_date"].isoformat(),
                rs_ratio=_safe_float(row["rs_ratio"]),
                rs_momentum=_safe_float(row["rs_momentum"]),
                quadrant=row["quadrant"] if pd.notna(row["quadrant"]) else None,
            )
            for _, row in sdf.iterrows()
        ]
        last = sdf.iloc[-1]

        rrg_items.append(
            SectorRrgItem(
                symbol=sym,
                name=meta["name"],
                color=meta["color"],
                rs_ratio=_safe_float(last["rs_ratio"]),
                rs_momentum=_safe_float(last["rs_momentum"]),
                quadrant=last["quadrant"] if pd.notna(last["quadrant"]) else None,
                trail=trail_points,
            )
        )

        quote = live_quotes.get(sym)
        live_price = _safe_float(quote.get("price")) if isinstance(quote, dict) else None
        is_live = live_price is not None and live_price > 0
        price_val = live_price if is_live else (_safe_float(last["close"]) or 0.0)

        momentum_rows.append(
            SectorMomentumRow(
                symbol=sym,
                name=meta["name"],
                color=meta["color"],
                price=round(price_val, 2),
                is_live=is_live,
                ret_1d=_safe_float(last["ret_1d"]),
                ret_3d=_safe_float(last["ret_3d"]),
                ret_1w=_safe_float(last["ret_1w"]),
                vol_1d_pct=_safe_float(last["vol_1d_pct"]),
                vol_3d_pct=_safe_float(last["vol_3d_pct"]),
                vol_1w_pct=_safe_float(last["vol_1w_pct"]),
                quadrant=last["quadrant"] if pd.notna(last["quadrant"]) else None,
            )
        )

    perf_data = compute_cumulative_performance(ohlcv_df, window=perf_key, symbols=SECTOR_SYMBOLS)

    return SectorOverviewResponse(
        status="ok",
        as_of_date=latest_date.isoformat(),
        benchmark=BENCHMARK_SYMBOL,
        sectors=sectors_meta,
        rrg=SectorRrgPayload(window=rrg_key, benchmark=BENCHMARK_SYMBOL, items=rrg_items),
        performance=SectorPerformancePayload(**perf_data),
        momentum=momentum_rows,
    )


@router.get("/summary", response_model=SectorSummaryResponse)
async def get_sectors_summary(
    rrg_window: str = Query("1w", description="RRG trail lookback: 1w, 2w, or 1m"),
    perf_window: str = Query("3m", description="Performance window: 1m, 3m, 6m, ytd, or 1y"),
    force: bool = Query(False, description="Bypass 5-minute TTL cache"),
) -> SectorSummaryResponse:
    overview = await get_sectors_overview(rrg_window=rrg_window, perf_window=perf_window, live=False)
    if overview.status != "ok" or not overview.as_of_date:
        return SectorSummaryResponse(
            status="empty",
            as_of_date=None,
            rrg_window=rrg_window.strip().lower(),
            perf_window=perf_window.strip().lower(),
            summary="No sector rotation data available yet. Sync sectors to generate an RRG summary.",
            source="deterministic",
            cached=False,
        )

    cache_key = (overview.as_of_date, overview.rrg.window, overview.performance.window)
    now_mono = time.monotonic()
    if not force and cache_key in _SUMMARY_CACHE:
        ts, payload = _SUMMARY_CACHE[cache_key]
        if now_mono - ts < _SUMMARY_CACHE_TTL_SECONDS:
            return SectorSummaryResponse(**payload, cached=True)

    quad_counts = {"LEADING": 0, "IMPROVING": 0, "WEAKENING": 0, "LAGGING": 0}
    for item in overview.rrg.items:
        if item.quadrant in quad_counts:
            quad_counts[item.quadrant] += 1

    context_lines = [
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
        context_lines.append(
            f"{row.symbol} ({row.name}): Q={row.quadrant}, RS={rs_r}, Mom={rs_m}, 1W={r1w}, {overview.performance.window.upper()}={p_end}, Vol1D={v1d}"
        )

    ai_text = _generate_gemini_summary("\n".join(context_lines))
    source = "gemini" if ai_text else "deterministic"
    final_summary = ai_text or _build_deterministic_summary(
        as_of_date=overview.as_of_date,
        rrg_items=overview.rrg.items,
        momentum_rows=overview.momentum,
        perf_data=overview.performance.model_dump(),
        perf_window=overview.performance.window,
    )

    payload = {
        "status": "ok",
        "as_of_date": overview.as_of_date,
        "rrg_window": overview.rrg.window,
        "perf_window": overview.performance.window,
        "summary": final_summary,
        "source": source,
    }
    _SUMMARY_CACHE[cache_key] = (now_mono, payload)
    return SectorSummaryResponse(**payload, cached=False)


@router.post("/sync", response_model=SectorSyncResponse)
def sync_sectors(
    backfill: bool = Query(False, description="If true, backfills 2 years of daily history"),
    _user: str = Depends(get_current_user),
) -> SectorSyncResponse:
    global _LAST_SYNC_TS
    now = time.monotonic()
    elapsed = now - _LAST_SYNC_TS
    if _LAST_SYNC_TS > 0 and elapsed < _SYNC_COOLDOWN_SECONDS:
        wait_sec = int(_SYNC_COOLDOWN_SECONDS - elapsed) + 1
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=f"Sector rotation sync is on cooldown. Try again in {wait_sec}s.",
        )

    _LAST_SYNC_TS = now
    try:
        result = run_sector_rotation_sync(engine=get_engine(), backfill=backfill)
        return SectorSyncResponse(
            status=result.get("status", "ok"),
            message="Sector rotation sync completed.",
            result=result,
        )
    except Exception as exc:
        logger.exception(f"Sector rotation sync failed: {exc}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Sector rotation sync failed: {str(exc)}",
        )
