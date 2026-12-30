"""FastAPI router for Sector Rotation RRG, cumulative performance, and momentum."""

import logging
import time
from typing import Any, Dict, List, Optional, Tuple

import pandas as pd
import sqlalchemy as sa
from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field

from app.core.auth import get_current_user
from app.core.quote_feed import get_batch_quotes
from app.core.sectors_summary import (
    build_deterministic_summary,
    build_summary_context,
    enforce_two_sentences,
    generate_gemini_summary,
)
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

# Re-export helpers for backwards-compatible test imports
_enforce_two_sentences = enforce_two_sentences
_generate_gemini_summary = generate_gemini_summary


def get_engine() -> sa.Engine:
    if _custom_engine is not None:
        return _custom_engine
    from common_lib.config.main_config import load_config
    from common_lib.connectors.postgres import get_postgres_engine

    return get_postgres_engine(load_config())


def set_custom_engine(engine: Optional[sa.Engine]) -> None:
    global _custom_engine
    _custom_engine = engine


def clear_summary_cache() -> None:
    _SUMMARY_CACHE.clear()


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


def _safe_float(val: Any) -> Optional[float]:
    if val is None or pd.isna(val):
        return None
    try:
        return float(val)
    except (TypeError, ValueError):
        return None


def _load_sector_frames(engine: sa.Engine) -> Tuple[pd.DataFrame, pd.DataFrame]:
    try:
        with engine.connect() as conn:
            rrg_df = pd.read_sql_query(
                sa.text(
                    "SELECT symbol, trade_date, close, rs_ratio, rs_momentum, quadrant, "
                    "ret_1d, ret_3d, ret_1w, vol_1d_pct, vol_3d_pct, vol_1w_pct "
                    "FROM sector_rrg_daily WHERE benchmark = :bench ORDER BY trade_date ASC, symbol ASC"
                ),
                conn,
                params={"bench": BENCHMARK_SYMBOL},
            )
            ohlcv_df = pd.read_sql_query(
                sa.text("SELECT symbol, trade_date, adj_close FROM sector_daily_ohlcv ORDER BY trade_date ASC, symbol ASC"),
                conn,
            )
        return rrg_df, ohlcv_df
    except Exception as exc:
        logger.warning(f"Sector rotation DB read unavailable: {exc}")
        return pd.DataFrame(), pd.DataFrame()


def _build_rrg_and_momentum(
    trail_df: pd.DataFrame,
    live_quotes: Dict[str, Dict[str, Any]],
) -> Tuple[List[SectorRrgItem], List[SectorMomentumRow]]:
    rrg_items: List[SectorRrgItem] = []
    momentum_rows: List[SectorMomentumRow] = []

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
        quad = last["quadrant"] if pd.notna(last["quadrant"]) else None
        rrg_items.append(
            SectorRrgItem(
                symbol=sym, name=meta["name"], color=meta["color"],
                rs_ratio=_safe_float(last["rs_ratio"]), rs_momentum=_safe_float(last["rs_momentum"]),
                quadrant=quad, trail=trail_points,
            )
        )
        quote = live_quotes.get(sym)
        live_price = _safe_float(quote.get("price")) if isinstance(quote, dict) else None
        is_live = live_price is not None and live_price > 0
        price_val = live_price if is_live else (_safe_float(last["close"]) or 0.0)
        momentum_rows.append(
            SectorMomentumRow(
                symbol=sym, name=meta["name"], color=meta["color"],
                price=round(price_val, 2), is_live=is_live,
                ret_1d=_safe_float(last["ret_1d"]), ret_3d=_safe_float(last["ret_3d"]), ret_1w=_safe_float(last["ret_1w"]),
                vol_1d_pct=_safe_float(last["vol_1d_pct"]), vol_3d_pct=_safe_float(last["vol_3d_pct"]), vol_1w_pct=_safe_float(last["vol_1w_pct"]),
                quadrant=quad,
            )
        )
    return rrg_items, momentum_rows


@router.get("/overview", response_model=SectorOverviewResponse)
async def get_sectors_overview(
    rrg_window: str = Query("1w", description="RRG trail lookback: 1w, 2w, or 1m"),
    perf_window: str = Query("3m", description="Performance window: 1m, 3m, 6m, ytd, or 1y"),
    live: bool = Query(True, description="Overlay live quote price when available"),
) -> SectorOverviewResponse:
    rrg_key = rrg_window.strip().lower()
    if rrg_key not in RRG_WINDOW_DAYS:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"Invalid rrg_window '{rrg_window}'.")
    perf_key = perf_window.strip().lower()
    if perf_key not in VALID_PERF_WINDOWS:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=f"Invalid perf_window '{perf_window}'.")

    sectors_meta = [SectorMeta(**m) for m in SECTOR_ETFS]
    rrg_df, ohlcv_df = _load_sector_frames(get_engine())
    if rrg_df.empty:
        return SectorOverviewResponse(
            status="empty", as_of_date=None, benchmark=BENCHMARK_SYMBOL, sectors=sectors_meta,
            rrg=SectorRrgPayload(window=rrg_key, benchmark=BENCHMARK_SYMBOL, items=[]),
            performance=SectorPerformancePayload(window=perf_key, start_date=None, dates=[], series={}),
            momentum=[],
        )

    rrg_df["trade_date"] = pd.to_datetime(rrg_df["trade_date"]).dt.date
    all_dates = sorted(rrg_df["trade_date"].unique())
    trail_df = rrg_df[rrg_df["trade_date"].isin(set(all_dates[-RRG_WINDOW_DAYS[rrg_key]:]))].copy()
    live_quotes: Dict[str, Dict[str, Any]] = {}
    if live:
        try:
            live_quotes = await get_batch_quotes(SECTOR_SYMBOLS)
        except Exception as exc:
            logger.debug(f"Live quote overlay skipped: {exc}")

    rrg_items, momentum_rows = _build_rrg_and_momentum(trail_df, live_quotes)
    perf_data = compute_cumulative_performance(ohlcv_df, window=perf_key, symbols=SECTOR_SYMBOLS)
    return SectorOverviewResponse(
        status="ok", as_of_date=all_dates[-1].isoformat(), benchmark=BENCHMARK_SYMBOL,
        sectors=sectors_meta, rrg=SectorRrgPayload(window=rrg_key, benchmark=BENCHMARK_SYMBOL, items=rrg_items),
        performance=SectorPerformancePayload(**perf_data), momentum=momentum_rows,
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
            status="empty", as_of_date=None, rrg_window=rrg_window.strip().lower(), perf_window=perf_window.strip().lower(),
            summary="No sector rotation data available yet. Sync sectors to generate an RRG summary.",
            source="deterministic", cached=False,
        )

    cache_key = (overview.as_of_date, overview.rrg.window, overview.performance.window)
    now_mono = time.monotonic()
    if not force and cache_key in _SUMMARY_CACHE and (now_mono - _SUMMARY_CACHE[cache_key][0]) < _SUMMARY_CACHE_TTL_SECONDS:
        return SectorSummaryResponse(**_SUMMARY_CACHE[cache_key][1], cached=True)

    ai_text = _generate_gemini_summary(build_summary_context(overview))
    final_summary = ai_text or build_deterministic_summary(
        overview.as_of_date, overview.rrg.items, overview.momentum, overview.performance.model_dump(), overview.performance.window,
    )
    payload = {
        "status": "ok", "as_of_date": overview.as_of_date, "rrg_window": overview.rrg.window,
        "perf_window": overview.performance.window, "summary": final_summary, "source": "gemini" if ai_text else "deterministic",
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
    if _LAST_SYNC_TS > 0 and (now - _LAST_SYNC_TS) < _SYNC_COOLDOWN_SECONDS:
        raise HTTPException(status_code=status.HTTP_429_TOO_MANY_REQUESTS, detail=f"Cooldown active ({int(_SYNC_COOLDOWN_SECONDS - (now - _LAST_SYNC_TS)) + 1}s).")

    _LAST_SYNC_TS = now
    try:
        result = run_sector_rotation_sync(engine=get_engine(), backfill=backfill)
        return SectorSyncResponse(status=result.get("status", "ok"), message="Sector rotation sync completed.", result=result)
    except Exception as exc:
        logger.exception(f"Sector rotation sync failed: {exc}")
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=f"Sector rotation sync failed: {str(exc)}")
