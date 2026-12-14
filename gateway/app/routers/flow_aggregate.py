import logging
import json
import asyncio
from typing import Dict, Any, List, Optional
from datetime import date, datetime
from fastapi import APIRouter, HTTPException, Query, Depends, Request
from fastapi.responses import StreamingResponse
import sqlalchemy as sa
import pandas as pd

from app.config import settings
from app.core.auth import get_current_user
from app.routers.flow_status import get_last_market_day
from app.core.flow_synthesis import flow_synthesis_registry

logger = logging.getLogger("quant.gateway.flow_aggregate")

router = APIRouter(prefix="/api/flow", tags=["Flow Ingestion Status"])


def _get_engine():
    from common_lib.config.main_config import load_config
    from common_lib.connectors.postgres import get_postgres_engine
    config = load_config()
    return get_postgres_engine(config)


def _format_currency(val: Optional[float]) -> str:
    if val is None:
        return "$0"
    abs_val = abs(val)
    if abs_val >= 1_000_000_000:
        return f"${val / 1_000_000_000:.2f}B"
    elif abs_val >= 1_000_000:
        return f"${val / 1_000_000:.1f}M"
    elif abs_val >= 1_000:
        return f"${val / 1_000:.0f}K"
    return f"${val:,.0f}"


def _fetch_window_aggregates(conn: sa.Connection, dates: List[str]) -> Dict[str, Any]:
    if not dates:
        return {
            "market_dates": [],
            "top_premium_bullish": [],
            "top_hits_bullish": [],
            "top_premium_bearish": [],
            "top_hits_bearish": [],
            "top_net_premium": []
        }

    # 1. Top 5 Bullish by Premium Spent
    q_prem = sa.text("""
        SELECT 
            symbol,
            COALESCE(SUM(premium), 0) AS total_premium,
            COUNT(*) AS contract_count,
            COUNT(DISTINCT trade_date) AS active_days
        FROM unusual_option_flow_te
        WHERE trade_date = ANY(:dates)
          AND order_type IN ('BUY_CALL', 'SELL_PUT')
          AND strike_price > 0
        GROUP BY symbol
        ORDER BY total_premium DESC, contract_count DESC
        LIMIT 5
    """)
    rows_prem = conn.execute(q_prem, {"dates": dates}).mappings().all()
    top_premium_bullish = []
    for idx, r in enumerate(rows_prem, start=1):
        prem = float(r["total_premium"])
        top_premium_bullish.append({
            "rank": idx,
            "symbol": str(r["symbol"]).upper(),
            "total_premium": prem,
            "formatted_premium": _format_currency(prem),
            "contract_count": int(r["contract_count"]),
            "active_days": int(r["active_days"])
        })

    # 2. Top 5 Bullish by Number of Hits / Contracts
    q_bull_hits = sa.text("""
        SELECT 
            symbol,
            COUNT(*) AS contract_count,
            COALESCE(SUM(premium), 0) AS total_premium,
            COUNT(DISTINCT trade_date) AS active_days
        FROM unusual_option_flow_te
        WHERE trade_date = ANY(:dates)
          AND order_type IN ('BUY_CALL', 'SELL_PUT')
          AND strike_price > 0
        GROUP BY symbol
        ORDER BY contract_count DESC, total_premium DESC
        LIMIT 5
    """)
    rows_bull = conn.execute(q_bull_hits, {"dates": dates}).mappings().all()
    top_hits_bullish = []
    for idx, r in enumerate(rows_bull, start=1):
        prem = float(r["total_premium"])
        top_hits_bullish.append({
            "rank": idx,
            "symbol": str(r["symbol"]).upper(),
            "contract_count": int(r["contract_count"]),
            "total_premium": prem,
            "formatted_premium": _format_currency(prem),
            "active_days": int(r["active_days"])
        })

    # 3. Top 5 Bearish by Premium Spent
    q_bear_prem = sa.text("""
        SELECT 
            symbol,
            COALESCE(SUM(premium), 0) AS total_premium,
            COUNT(*) AS contract_count,
            COUNT(DISTINCT trade_date) AS active_days
        FROM unusual_option_flow_te
        WHERE trade_date = ANY(:dates)
          AND order_type IN ('BUY_PUT', 'SELL_CALL')
          AND strike_price > 0
        GROUP BY symbol
        ORDER BY total_premium DESC, contract_count DESC
        LIMIT 5
    """)
    rows_bear_prem = conn.execute(q_bear_prem, {"dates": dates}).mappings().all()
    top_premium_bearish = []
    for idx, r in enumerate(rows_bear_prem, start=1):
        prem = float(r["total_premium"])
        top_premium_bearish.append({
            "rank": idx,
            "symbol": str(r["symbol"]).upper(),
            "total_premium": prem,
            "formatted_premium": _format_currency(prem),
            "contract_count": int(r["contract_count"]),
            "active_days": int(r["active_days"])
        })

    # 4. Top 5 Bearish by Number of Hits / Contracts
    q_bear_hits = sa.text("""
        SELECT 
            symbol,
            COUNT(*) AS contract_count,
            COALESCE(SUM(premium), 0) AS total_premium,
            COUNT(DISTINCT trade_date) AS active_days
        FROM unusual_option_flow_te
        WHERE trade_date = ANY(:dates)
          AND order_type IN ('BUY_PUT', 'SELL_CALL')
          AND strike_price > 0
        GROUP BY symbol
        ORDER BY contract_count DESC, total_premium DESC
        LIMIT 5
    """)
    rows_bear = conn.execute(q_bear_hits, {"dates": dates}).mappings().all()
    top_hits_bearish = []
    for idx, r in enumerate(rows_bear, start=1):
        prem = float(r["total_premium"])
        top_hits_bearish.append({
            "rank": idx,
            "symbol": str(r["symbol"]).upper(),
            "contract_count": int(r["contract_count"]),
            "total_premium": prem,
            "formatted_premium": _format_currency(prem),
            "active_days": int(r["active_days"])
        })

    # 5. Top 10 by Net Premium Magnitude (Bull vs. Bear Split)
    q_net = sa.text("""
        SELECT
            symbol,
            COALESCE(SUM(CASE WHEN order_type IN ('BUY_CALL', 'SELL_PUT') THEN premium ELSE 0 END), 0) AS bull_premium,
            COALESCE(SUM(CASE WHEN order_type IN ('BUY_PUT', 'SELL_CALL') THEN premium ELSE 0 END), 0) AS bear_premium,
            COUNT(*) FILTER (WHERE order_type IN ('BUY_CALL', 'SELL_PUT')) AS bull_hits,
            COUNT(*) FILTER (WHERE order_type IN ('BUY_PUT', 'SELL_CALL')) AS bear_hits,
            COUNT(DISTINCT trade_date) AS active_days
        FROM unusual_option_flow_te
        WHERE trade_date = ANY(:dates)
          AND strike_price > 0
        GROUP BY symbol
        ORDER BY ABS(
            COALESCE(SUM(CASE WHEN order_type IN ('BUY_CALL', 'SELL_PUT') THEN premium ELSE 0 END), 0) -
            COALESCE(SUM(CASE WHEN order_type IN ('BUY_PUT', 'SELL_CALL') THEN premium ELSE 0 END), 0)
        ) DESC
        LIMIT 10
    """)
    rows_net = conn.execute(q_net, {"dates": dates}).mappings().all()
    top_net_premium = []
    for idx, r in enumerate(rows_net, start=1):
        bull_p = float(r["bull_premium"])
        bear_p = float(r["bear_premium"])
        net_p = bull_p - bear_p
        net_fmt = f"+{_format_currency(net_p)}" if net_p > 0 else _format_currency(net_p)
        top_net_premium.append({
            "rank": idx,
            "symbol": str(r["symbol"]).upper(),
            "net_premium": net_p,
            "formatted_net": net_fmt,
            "bull_premium": bull_p,
            "formatted_bull": _format_currency(bull_p),
            "bear_premium": bear_p,
            "formatted_bear": _format_currency(bear_p),
            "bull_hits": int(r["bull_hits"]),
            "bear_hits": int(r["bear_hits"]),
            "active_days": int(r["active_days"]),
        })

    return {
        "market_dates": dates,
        "top_premium_bullish": top_premium_bullish,
        "top_hits_bullish": top_hits_bullish,
        "top_premium_bearish": top_premium_bearish,
        "top_hits_bearish": top_hits_bearish,
        "top_net_premium": top_net_premium,
    }


@router.get("/dates", response_model=List[str])
def get_flow_dates(_: str = Depends(get_current_user)) -> List[str]:
    """Returns list of distinct trade dates available in unusual_option_flow_te."""
    try:
        engine = _get_engine()
        with engine.connect() as conn:
            q = sa.text("""
                SELECT DISTINCT trade_date
                FROM unusual_option_flow_te
                WHERE strike_price > 0
                ORDER BY trade_date DESC
                LIMIT 60
            """)
            rows = conn.execute(q).scalars().all()
            return [str(r) for r in rows]
    except Exception as ex:
        logger.error(f"Failed to query flow available dates: {ex}")
        return []


@router.get("/aggregate")
def get_flow_aggregate(
    as_of_date: Optional[str] = Query(None, description="Anchor trade date (YYYY-MM-DD). Defaults to latest completed market session."),
    _: str = Depends(get_current_user)
) -> Dict[str, Any]:
    """
    Returns aggregated institutional options flow rankings across two duration windows (3-day and 1-week/5-session).
    Includes:
      1. Top 5 Bullish by Premium Spent
      2. Top 5 Bullish by Contract Hits
      3. Top 5 Bearish by Premium Spent
      4. Top 5 Bearish by Contract Hits
    Zero client derivation required.
    """
    try:
        engine = _get_engine()
        with engine.connect() as conn:
            # 1. Discover distinct trade dates
            if as_of_date:
                anchor_dt = str(pd.to_datetime(as_of_date.strip()).date())
                date_query = sa.text("""
                    SELECT DISTINCT trade_date
                    FROM unusual_option_flow_te
                    WHERE trade_date <= :anchor_date
                      AND strike_price > 0
                    ORDER BY trade_date DESC
                    LIMIT 10
                """)
                distinct_dates = conn.execute(date_query, {"anchor_date": anchor_dt}).scalars().all()
            else:
                last_mkt_day = str(get_last_market_day())
                date_query = sa.text("""
                    SELECT DISTINCT trade_date
                    FROM unusual_option_flow_te
                    WHERE trade_date <= :last_market_day
                      AND strike_price > 0
                    ORDER BY trade_date DESC
                    LIMIT 10
                """)
                distinct_dates = conn.execute(date_query, {"last_market_day": last_mkt_day}).scalars().all()
                if not distinct_dates:
                    fallback_query = sa.text("""
                        SELECT DISTINCT trade_date
                        FROM unusual_option_flow_te
                        WHERE strike_price > 0
                        ORDER BY trade_date DESC
                        LIMIT 10
                    """)
                    distinct_dates = conn.execute(fallback_query).scalars().all()

            distinct_dates_str = [str(d) for d in distinct_dates]
            resolved_as_of = distinct_dates_str[0] if distinct_dates_str else None

            # Discover all recent available session dates for UI stepping/selection
            avail_query = sa.text("""
                SELECT DISTINCT trade_date
                FROM unusual_option_flow_te
                WHERE strike_price > 0
                ORDER BY trade_date DESC
                LIMIT 60
            """)
            available_dates_str = [str(d) for d in conn.execute(avail_query).scalars().all()]

            dates_3d = distinct_dates_str[:3]
            dates_1w = distinct_dates_str[:5]

            window_3d = _fetch_window_aggregates(conn, dates_3d)
            window_1w = _fetch_window_aggregates(conn, dates_1w)

            synthesis_markdown = ""
            if resolved_as_of:
                try:
                    features = flow_synthesis_registry.extract_all_features(conn, resolved_as_of)
                    synthesis_markdown = flow_synthesis_registry.generate_deterministic_synthesis(features)
                except Exception as synth_err:
                    logger.warning(f"Error computing flow synthesis in aggregate payload: {synth_err}")

            return {
                "as_of_date": resolved_as_of,
                "latest_market_day": str(get_last_market_day()),
                "available_dates": available_dates_str,
                "synthesis_markdown": synthesis_markdown,
                "window_3d": window_3d,
                "window_1w": window_1w,
                "window_7d": window_1w,  # Backward-compatible alias for 1W
                "generated_at": datetime.now().isoformat()
            }

    except Exception as ex:
        logger.error(f"Failed to calculate flow aggregates: {ex}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"Database error querying flow aggregates: {ex}")


@router.post("/synthesis/stream")
@router.get("/synthesis/stream")
async def stream_flow_synthesis(
    request: Request,
    as_of_date: Optional[str] = Query(None, description="Anchor trade date (YYYY-MM-DD)"),
    _: str = Depends(get_current_user)
):
    """
    Streams the Flow Executive Synthesis (Notable Flow) directly from PostgreSQL queries.
    Delivers Server-Sent Events (SSE) instantly for real-time rendering on the Flow Hero Card.
    """
    async def sse_generator():
        try:
            target_date = as_of_date
            features = {}
            try:
                engine = _get_engine()
                with engine.connect() as conn:
                    if not target_date:
                        last_mkt_day = str(get_last_market_day())
                        date_query = sa.text("""
                            SELECT DISTINCT trade_date
                            FROM unusual_option_flow_te
                            WHERE trade_date <= :last_market_day
                              AND strike_price > 0
                            ORDER BY trade_date DESC
                            LIMIT 1
                        """)
                        row = conn.execute(date_query, {"last_market_day": last_mkt_day}).first()
                        if not row:
                            fallback_query = sa.text("""
                                SELECT DISTINCT trade_date
                                FROM unusual_option_flow_te
                                WHERE strike_price > 0
                                ORDER BY trade_date DESC
                                LIMIT 1
                            """)
                            row = conn.execute(fallback_query).first()
                        target_date = str(row[0]) if row else str(date.today())

                    features = flow_synthesis_registry.extract_all_features(conn, target_date)
            except Exception as db_err:
                logger.warning(f"Database error while extracting flow synthesis features: {db_err}")
                target_date = target_date or str(date.today())
                features = {}

            # Direct instant deterministic synthesis from database features (0ms LLM latency)
            synth_text = flow_synthesis_registry.generate_deterministic_synthesis(features)
            payload_json = json.dumps({"type": "token", "content": synth_text})
            yield f"data: {payload_json}\n\n"
            yield "data: [DONE]\n\n"
            return


        except Exception as e:
            logger.error(f"Flow synthesis streaming failure: {e}", exc_info=True)
            err_payload = json.dumps({"type": "error", "message": str(e)})
            yield f"data: {err_payload}\n\n"
            yield "data: [DONE]\n\n"

    return StreamingResponse(
        sse_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no"
        }
    )


def _format_tape_rows(rows: Any) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    for r in rows:
        prem = float(r["premium"] or 0.0)
        stk = float(r["strike_price"] or 0.0)
        otm = float(r["strike_otm_pct"]) if r["strike_otm_pct"] is not None else None
        out.append({
            "symbol": str(r["symbol"]).upper(),
            "strike_price": stk,
            "strike_otm_pct": otm,
            "expiration_date": str(r["expiration_date"]) if r["expiration_date"] else "",
            "premium": prem,
            "formatted_premium": _format_currency(prem),
            "open_interest": int(r["open_interest"] or 0),
            "is_unusual_oi": bool(r["is_unusual_oi"]),
        })
    return out


def _format_oi_rows(rows: Any) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    for r in rows:
        out.append({
            "symbol": str(r["symbol"]).upper(),
            "strike_price": float(r["strike_price"] or 0.0),
            "strike_otm_pct": float(r["strike_otm_pct"]) if r["strike_otm_pct"] is not None else None,
            "expiration_date": str(r["expiration_date"]) if r["expiration_date"] else "",
            "ioi": int(r["ioi"] or 0),
            "daily_pct": float(r["daily_pct"]) if r["daily_pct"] is not None else None,
            "overall_pct": float(r["overall_pct"]) if r["overall_pct"] is not None else None,
        })
    return out


@router.get("/daily-tape")
def get_flow_daily_tape(
    as_of_date: Optional[str] = Query(None, description="Target trade date (YYYY-MM-DD). Defaults to latest session."),
    _: str = Depends(get_current_user),
) -> Dict[str, Any]:
    """
    Returns the daily TradingEdge Flow tables:
      - Calls Bought (BUY_CALL), Puts Sold (SELL_PUT), Puts Bought (BUY_PUT), Calls Sold (SELL_CALL)
      - Large OI Increase & Large OI Decrease (from unusual_oi_changes_te)
    """
    try:
        engine = _get_engine()
        with engine.connect() as conn:
            if as_of_date and as_of_date.strip():
                target_dt = str(pd.to_datetime(as_of_date.strip()).date())
            else:
                last_mkt = str(get_last_market_day())
                row = conn.execute(
                    sa.text("SELECT MAX(trade_date) FROM unusual_option_flow_te WHERE trade_date <= :dt AND strike_price > 0"),
                    {"dt": last_mkt},
                ).first()
                if not row or not row[0]:
                    row = conn.execute(
                        sa.text("SELECT MAX(trade_date) FROM unusual_option_flow_te WHERE strike_price > 0")
                    ).first()
                target_dt = str(row[0]) if row and row[0] else last_mkt

            tape_sql = sa.text("""
                SELECT symbol, strike_price, strike_otm_pct, expiration_date, premium, open_interest, is_unusual_oi
                FROM unusual_option_flow_te
                WHERE trade_date = :dt
                  AND order_type = :otype
                  AND strike_price > 0
                ORDER BY premium DESC
                LIMIT 50
            """)

            calls_bought = _format_tape_rows(conn.execute(tape_sql, {"dt": target_dt, "otype": "BUY_CALL"}).mappings().all())
            puts_sold = _format_tape_rows(conn.execute(tape_sql, {"dt": target_dt, "otype": "SELL_PUT"}).mappings().all())
            puts_bought = _format_tape_rows(conn.execute(tape_sql, {"dt": target_dt, "otype": "BUY_PUT"}).mappings().all())
            calls_sold = _format_tape_rows(conn.execute(tape_sql, {"dt": target_dt, "otype": "SELL_CALL"}).mappings().all())

            oi_increases: List[Dict[str, Any]] = []
            oi_decreases: List[Dict[str, Any]] = []
            try:
                oi_sql = sa.text("""
                    SELECT symbol, strike_price, strike_otm_pct, expiration_date, ioi, daily_pct, overall_pct
                    FROM unusual_oi_changes_te
                    WHERE trade_date = :dt
                      AND direction = :dir
                    ORDER BY ABS(COALESCE(ioi, 0)) DESC
                    LIMIT 50
                """)
                oi_increases = _format_oi_rows(conn.execute(oi_sql, {"dt": target_dt, "dir": "INCREASE"}).mappings().all())
                oi_decreases = _format_oi_rows(conn.execute(oi_sql, {"dt": target_dt, "dir": "DECREASE"}).mappings().all())
            except Exception as oi_err:
                logger.info(f"unusual_oi_changes_te not populated or unavailable: {oi_err}")

            return {
                "status": "ok",
                "session_date": target_dt,
                "calls_bought": calls_bought,
                "puts_sold": puts_sold,
                "puts_bought": puts_bought,
                "calls_sold": calls_sold,
                "oi_increases": oi_increases,
                "oi_decreases": oi_decreases,
            }
    except Exception as ex:
        logger.error(f"Failed querying daily flow tape: {ex}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"Failed to query daily flow tape: {ex}")


