import asyncio
import logging
from datetime import date, datetime, timedelta, time, timezone
from typing import Any, Dict, List, Optional
from zoneinfo import ZoneInfo

import pandas as pd
from fastapi import APIRouter, Depends, HTTPException, status

from common_lib.config.main_config import load_config
from common_lib.connectors import postgres
from app.core.auth import get_current_user
from app.core.quote_feed import get_batch_quotes
from app.quant_levels.candles_repository import (
    _CANDLES_CACHE,
    _compute_candle_session_metrics,
    _get_candles_bars,
    _get_session_close,
)
from app.quant_levels.macro_correlation import compute_macro_correlation
from app.quant_levels.move_conviction import (
    _fetch_spx_flow_sync,
    _fetch_spx_gex_sync,
    compute_move_conviction,
)
from app.quant_levels.schedule import get_expected_quant_levels_date, pd_not_na
from app.quant_levels.schemas import (
    CandlestickBar,
    GammaConvictionItem,
    LevelAlertItem,
    LevelAlertMonitorStatusResponse,
    LevelAlertPendingCooldown,
    LevelAlertsRecentResponse,
    MacroCorrelationContext,
    MacroItem,
    MarketInternalsItem,
    MoveConvictionContext,
    NetDeltaFlowItem,
    QuantLevelCandlesResponse,
    QuantLevelDataResponse,
    QuantLevelExtractDateResponse,
    QuantLevelItem,
    QuantLevelStatusResponse,
    QuantLevelSummary,
    QuantLevelSyncResponse,
    TestAlertRequest,
    TestAlertResponse,
    VolTermStructureItem,
)

logger = logging.getLogger('quant.gateway.quant_levels_status')

router = APIRouter(tags=['Quant Levels Ingestion Status'])

@router.get("/status", response_model=QuantLevelStatusResponse)
async def get_quant_levels_status():
    """
    Returns the freshness status of the Quant Levels dataset in PostgreSQL.
    """
    expected_str = datetime.now().strftime("%Y-%m-%d")
    try:
        expected_date = get_expected_quant_levels_date()
        expected_str = expected_date.strftime("%Y-%m-%d")
        config = load_config()
        sql_summary = """
        SELECT 
            MAX(DATE(datetime)) AS max_date,
            COUNT(*) AS total_count,
            COUNT(*) FILTER (WHERE DATE(datetime) = :expected_date) AS expected_day_count
        FROM quant_lvl_data_te;
        """
        df = postgres.sql(config, sql_summary, params={"expected_date": expected_str})

        if df.empty:
            return QuantLevelStatusResponse(
                status="stale",
                is_fresh=False,
                latest_record_date=None,
                latest_date=None,
                expected_date=expected_str,
                total_records=0,
                expected_day_records=0,
                message="No quant level records found in database."
            )

        row = {str(k).lower(): v for k, v in df.iloc[0].items()}
        max_date_val = str(row.get("max_date")) if pd_not_na(row.get("max_date")) else None
        total_count = int(row.get("total_count", 0))
        expected_day_count = int(row.get("expected_day_count", 0))

        # Freshness Check: max_date >= expected_date and expected_day_count > 0
        is_fresh = False
        if max_date_val:
            try:
                latest_d = datetime.strptime(max_date_val.split()[0], "%Y-%m-%d").date()
                is_fresh = (latest_d >= expected_date and expected_day_count > 0)
            except Exception:
                is_fresh = (max_date_val >= expected_str and expected_day_count > 0)

        status_str = "synced" if is_fresh else "stale"
        message_str = (
            f"Quant levels are up to date (Session: {max_date_val})."
            if is_fresh
            else f"Quant levels missing latest session (Expected: {expected_str}, Latest: {max_date_val or 'None'})."
        )

        return QuantLevelStatusResponse(
            status=status_str,
            is_fresh=is_fresh,
            latest_record_date=max_date_val,
            latest_date=max_date_val,
            expected_date=expected_str,
            total_records=total_count,
            expected_day_records=expected_day_count,
            message=message_str
        )

    except Exception as ex:
        logger.error(f"Error querying quant levels status: {ex}", exc_info=True)
        return QuantLevelStatusResponse(
            status="error",
            is_fresh=False,
            latest_record_date=None,
            latest_date=None,
            expected_date=expected_str,
            total_records=0,
            expected_day_records=0,
            message=f"Database query error: {str(ex)}"
        )


@router.post("/sync", response_model=QuantLevelSyncResponse)
async def trigger_quant_levels_sync(current_user: str = Depends(get_current_user)):
    """
    Manually triggers the daily incremental quant levels ingestion pipeline.
    Auth protected (requires valid session token).
    """
    logger.info(f"User '{current_user}' triggered manual Quant Levels sync.")

    try:
        from common_lib.quant_levels.runner import run_daily_incremental
        config = load_config()
        rows = run_daily_incremental(config)
        return QuantLevelSyncResponse(
            status="ok",
            message=f"Quant Levels sync completed successfully. Ingested {rows} records.",
            rows_upserted=rows
        )
    except Exception as ex:
        logger.error(f"In-process quant levels pipeline sync failed: {ex}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Pipeline execution failed: {str(ex)}"
        )


@router.get("/dates", response_model=List[str])
async def get_quant_levels_dates(ticker: str = "SPX"):
    """
    Returns distinct available historical as-of dates for SPX in descending order.
    The Quant Levels tab is strictly locked to ticker SPX.
    """
    clean_ticker = "SPX"
    try:
        config = load_config()
        query = """
            SELECT DISTINCT datetime::date AS d
            FROM quant_lvl_data_te
            WHERE ticker = :ticker
            ORDER BY d DESC;
        """
        df = postgres.sql(config, query, params={"ticker": clean_ticker})
        if df.empty:
            return []
        dates = [
            str(row["d"] if "d" in row else row["D"]).split()[0]
            for _, row in df.iterrows()
            if pd_not_na(row.get("d") if "d" in row else row.get("D"))
        ]
        return dates
    except Exception as ex:
        logger.warning(f"Error fetching quant level dates for {clean_ticker}: {ex}")
        return []



@router.get("/data", response_model=QuantLevelDataResponse)
async def get_quant_levels_data(
    ticker: str = "SPX",
    as_of_date: Optional[str] = None,
    source: str = "te",
):
    """
    Fetches structured quant levels strictly locked to ticker SPX, enriched with live spot prices,
    spot distance deltas, and immediate support/resistance flags.
    """
    clean_ticker = "SPX"

    config = load_config()
    target_date: Optional[date] = None

    # 1. Fetch available dates for SPX
    dates_query = """
        SELECT DISTINCT datetime::date AS d
        FROM quant_lvl_data_te
        WHERE ticker = :ticker
        ORDER BY d DESC;
    """
    try:
        df_dates = postgres.sql(config, dates_query, params={"ticker": clean_ticker})
        available_dates = [
            str(row["d"]).split()[0]
            for _, row in df_dates.iterrows()
            if pd_not_na(row["d"])
        ] if not df_dates.empty else []
    except Exception as ex:
        logger.warning(f"Failed fetching dates for {clean_ticker}: {ex}")
        available_dates = []

    # Resolve target date
    if as_of_date and as_of_date.strip():
        try:
            target_date = datetime.strptime(as_of_date.strip(), "%Y-%m-%d").date()
        except ValueError:
            target_date = None
    elif available_dates:
        try:
            target_date = datetime.strptime(available_dates[0], "%Y-%m-%d").date()
        except ValueError:
            target_date = None

    # 2. Query quant levels from postgres
    try:
        df_levels = postgres.get_quant_levels(config, ticker=clean_ticker, as_of_date=target_date)
    except Exception as ex:
        logger.error(f"Error querying quant levels for {clean_ticker}: {ex}")
        df_levels = pd.DataFrame()

    # Filter to exact target_date if resolved and DATETIME present
    if target_date is not None and "DATETIME" in df_levels.columns and not df_levels.empty:
        df_levels["DATE_ONLY"] = pd.to_datetime(df_levels["DATETIME"]).dt.date
        date_filtered = df_levels[df_levels["DATE_ONLY"] == target_date].copy()
        if not date_filtered.empty:
            df_levels = date_filtered
        else:
            # Fallback to latest available date in DataFrame
            max_d = pd.to_datetime(df_levels["DATETIME"]).dt.date.max()
            df_levels = df_levels[pd.to_datetime(df_levels["DATETIME"]).dt.date == max_d].copy()
            target_date = max_d
    elif "DATETIME" in df_levels.columns and not df_levels.empty:
        max_d = pd.to_datetime(df_levels["DATETIME"]).dt.date.max()
        df_levels = df_levels[pd.to_datetime(df_levels["DATETIME"]).dt.date == max_d].copy()
        target_date = max_d

    # 3. Spot price resolution (Live vs Historical Close)
    eastern = ZoneInfo("America/New_York")
    now_eastern = datetime.now(eastern)
    is_historical = (target_date is not None and target_date < now_eastern.date())

    spot_price: Optional[float] = None
    macro_context: Optional[MacroCorrelationContext] = None
    if is_historical:
        spot_type = "HISTORICAL_CLOSE"
        spot_label = "SPX Session Close"
        try:
            spot_price = await _get_session_close(target_date)
        except Exception as ex:
            logger.warning(f"Failed resolving historical session close for {target_date}: {ex}")
    else:
        spot_type = "LIVE"
        spot_label = "SPX Live Spot"
        quote_syms = []
        if clean_ticker == "SPX":
            quote_syms.extend(["^GSPC", "^SPX", "SPX"])
        elif clean_ticker == "NDX":
            quote_syms.extend(["^NDX", "^IXIC", "NDX"])
        else:
            quote_syms.append(clean_ticker)

        # Include macro and breadth conviction assets in single batch fetch
        quote_syms.extend(["^VIX", "^TNX", "^VIX9D", "RSP", "SPY", "^NYA"])

        quotes: Dict[str, Any] = {}
        try:
            quotes = await get_batch_quotes(quote_syms)
            for sym in quote_syms:
                if sym not in ("^VIX", "^TNX", "^VIX9D", "RSP", "SPY", "^NYA") and sym in quotes and quotes[sym].get("price"):
                    spot_price = float(quotes[sym]["price"])
                    break
            macro_context = compute_macro_correlation(quotes, spot_price)
        except Exception as ex:
            logger.warning(f"Failed fetching quotes for {clean_ticker}: {ex}")

        # If live quote feed failed, fallback to latest intraday candle close
        if spot_price is None and clean_ticker == "SPX":
            try:
                today_eastern = now_eastern.date()
                bars = await _get_candles_bars(today_eastern)
                if bars:
                    spot_price = bars[-1].close
            except Exception as ex:
                logger.warning(f"Failed falling back to latest candle close for {clean_ticker}: {ex}")

    # 4. Cross-Asset Macro Correlation Context (^VIX & ^TNX) fallback if historical
    if macro_context is None:
        try:
            quotes = await get_batch_quotes(["^VIX", "^TNX", "^VIX9D", "RSP", "SPY", "^NYA"])
            macro_context = compute_macro_correlation(quotes, spot_price)
        except Exception as ex:
            logger.warning(f"Failed resolving macro correlation context: {ex}")

    # 5. Move Conviction Context (4-card confirmation suite)
    conviction_context: Optional[MoveConvictionContext] = None
    try:
        gex_task = asyncio.create_task(asyncio.to_thread(_fetch_spx_gex_sync))
        flow_task = asyncio.create_task(asyncio.to_thread(_fetch_spx_flow_sync))
        gex_res, flow_res = await asyncio.gather(gex_task, flow_task, return_exceptions=True)
        gex_data = gex_res if (gex_res and not isinstance(gex_res, Exception) and isinstance(gex_res, dict)) else {}
        flow_df = flow_res if (flow_res is not None and not isinstance(flow_res, Exception) and isinstance(flow_res, pd.DataFrame)) else pd.DataFrame()
        active_quotes = quotes if 'quotes' in locals() and quotes else {}
        conviction_context = compute_move_conviction(spot_price, active_quotes, gex_data, flow_df)
    except Exception as ex:
        logger.warning(f"Failed computing conviction context for {clean_ticker}: {ex}")

    if df_levels.empty:
        summary = QuantLevelSummary(
            ticker=clean_ticker,
            as_of_date=str(target_date) if target_date else None,
            spot_price=spot_price,
            spot_type=spot_type,
            spot_label=spot_label,
            immediate_resistance=None,
            immediate_support=None,
            channel_width=None,
            total_levels=0,
            buy_levels_count=0,
            sell_levels_count=0
        )
        return QuantLevelDataResponse(
            status="empty",
            ticker=clean_ticker,
            as_of_date=str(target_date) if target_date else None,
            available_dates=available_dates,
            spot_price=spot_price,
            spot_type=spot_type,
            spot_label=spot_label,
            summary=summary,
            levels=[],
            macro_context=macro_context,
            conviction_context=conviction_context,
            message=f"No quant levels found for {clean_ticker} as of {target_date or 'latest'}."
        )

    # Convert to structured items
    items: List[QuantLevelItem] = []
    buy_count = 0
    sell_count = 0

    df_levels["START_LVL_PRICE"] = pd.to_numeric(df_levels["START_LVL_PRICE"], errors="coerce")
    df_levels = df_levels.dropna(subset=["START_LVL_PRICE"])

    # Defensively filter out non-SPX outlier records (e.g. SPY/QQQ levels ~700 from multi-ticker scraper posts)
    if clean_ticker == "SPX":
        df_levels = df_levels[df_levels["START_LVL_PRICE"] >= 2500.0]

    ref_spot = spot_price or (
        float(df_levels["START_LVL_PRICE"].median()) if not df_levels.empty else 0.0
    )
    if ref_spot > 0:
        df_levels = df_levels[
            (df_levels["START_LVL_PRICE"] >= ref_spot * 0.50) &
            (df_levels["START_LVL_PRICE"] <= ref_spot * 1.50)
        ]

    df_levels = df_levels.sort_values(by="START_LVL_PRICE", ascending=False)
    if spot_price is None and is_historical and not df_levels.empty:
        spot_price = ref_spot

    for _, row in df_levels.iterrows():
        start_p = float(row["START_LVL_PRICE"])
        end_p = float(row["END_LVL_PRICE"]) if pd_not_na(row.get("END_LVL_PRICE")) else None

        raw_ind = str(row.get("BUY_SELL_IND") or "").strip().upper()
        if raw_ind in ("BUY", "LONG"):
            lvl_type = "BUY"
            buy_count += 1
        elif raw_ind in ("SELL", "SHORT"):
            lvl_type = "SELL"
            sell_count += 1
        else:
            lvl_type = "PIVOT"

        comments = str(row.get("COMMENTS")).strip() if pd_not_na(row.get("COMMENTS")) else None
        if comments == "":
            comments = None
        web_link = str(row.get("WEB_LINK")).strip() if pd_not_na(row.get("WEB_LINK")) else None
        if web_link == "":
            web_link = None

        mid_p = (start_p + end_p) / 2.0 if end_p is not None else start_p
        dist_pts = round(mid_p - ref_spot, 2)
        dist_pct = round((dist_pts / ref_spot) * 100, 2) if ref_spot > 0 else 0.0

        if abs(dist_pct) <= 0.1:
            rel_pos = "AT_SPOT"
        elif dist_pts > 0:
            rel_pos = "ABOVE_SPOT"
        else:
            rel_pos = "BELOW_SPOT"

        price_display = f"{start_p:,.2f}"
        if end_p is not None and abs(end_p - start_p) > 0.01:
            price_display = f"{start_p:,.2f} - {end_p:,.2f}"

        items.append(QuantLevelItem(
            start_price=start_p,
            end_price=end_p,
            price_display=price_display,
            type=lvl_type,
            comments=comments,
            web_link=web_link,
            distance_pts=dist_pts,
            distance_pct=dist_pct,
            relative_position=rel_pos
        ))

    # Identify immediate support & resistance
    imm_res: Optional[QuantLevelItem] = None
    imm_sup: Optional[QuantLevelItem] = None

    for item in reversed(items):
        mid_p = (item.start_price + item.end_price) / 2.0 if item.end_price else item.start_price
        if mid_p >= ref_spot:
            imm_res = item
            break

    for item in items:
        mid_p = (item.start_price + item.end_price) / 2.0 if item.end_price else item.start_price
        if mid_p <= ref_spot:
            imm_sup = item
            break

    if imm_res:
        imm_res.is_immediate_resistance = True
    if imm_sup:
        imm_sup.is_immediate_support = True

    imm_res_val = imm_res.start_price if imm_res else None
    imm_sup_val = imm_sup.start_price if imm_sup else None
    channel_w = round(imm_res_val - imm_sup_val, 2) if (imm_res_val and imm_sup_val) else None

    summary = QuantLevelSummary(
        ticker=clean_ticker,
        as_of_date=str(target_date) if target_date else None,
        spot_price=spot_price,
        spot_type=spot_type,
        spot_label=spot_label,
        immediate_resistance=imm_res_val,
        immediate_support=imm_sup_val,
        channel_width=channel_w,
        total_levels=len(items),
        buy_levels_count=buy_count,
        sell_levels_count=sell_count
    )

    from app.quant_levels.model_service import resolve_quant_levels_response
    return resolve_quant_levels_response(
        source=source, ticker=clean_ticker, as_of_date=str(target_date) if target_date else None,
        available_dates=available_dates, spot_price=spot_price, ref_spot=ref_spot,
        spot_type=spot_type, spot_label=spot_label, te_summary=summary, te_items=items,
        macro_context=macro_context, conviction_context=conviction_context,
        gex_data=gex_data if "gex_data" in locals() else None,
        quotes=active_quotes if "active_quotes" in locals() else None,
    )



@router.get("/candles", response_model=QuantLevelCandlesResponse)
async def get_quant_levels_candles(
    ticker: str = "SPX",
    as_of_date: Optional[str] = None
):
    """
    Fetches 5-minute intraday candlestick bars for SPX for the specified as_of_date
    (or latest available session) from Yahoo Finance (^GSPC) during regular trading hours (09:30 - 16:15 ET).
    Results are cached in memory (24h for historical dates, 30s for active date).
    """
    clean_ticker = "SPX"
    eastern = ZoneInfo("America/New_York")
    now_eastern = datetime.now(eastern)

    target_date: date
    if as_of_date and as_of_date.strip():
        try:
            target_date = datetime.strptime(as_of_date.strip(), "%Y-%m-%d").date()
        except ValueError:
            target_date = get_expected_quant_levels_date(now_eastern)
    else:
        target_date = get_expected_quant_levels_date(now_eastern)

    target_str = target_date.strftime("%Y-%m-%d")

    try:
        bars = await _get_candles_bars(target_date)
        metrics = _compute_candle_session_metrics(bars)
        return QuantLevelCandlesResponse(
            status="ok" if bars else "empty",
            ticker=clean_ticker,
            as_of_date=target_str,
            session_open=metrics["session_open"],
            session_close=metrics["session_close"],
            session_high=metrics["session_high"],
            session_low=metrics["session_low"],
            session_change_pts=metrics["session_change_pts"],
            session_change_pct=metrics["session_change_pct"],
            candles=bars,
            message=None if bars else f"No intraday session candles available for {target_str}."
        )
    except Exception as ex:
        logger.warning(f"Error fetching SPX candles for {target_str}: {ex}")
        return QuantLevelCandlesResponse(
            status="error",
            ticker=clean_ticker,
            as_of_date=target_str,
            session_open=None,
            session_close=None,
            session_high=None,
            session_low=None,
            session_change_pts=None,
            session_change_pct=None,
            candles=[],
            message=f"Failed to retrieve SPX intraday candles: {str(ex)}"
        )


@router.post("/extract-date", response_model=QuantLevelExtractDateResponse)
async def extract_quant_levels_for_date(
    target_date: str,
    current_user: str = Depends(get_current_user)
):
    """
    On-demand targeted quant levels extraction for a specific historical date.
    Auth protected (requires valid session token).
    """
    logger.info(f"User '{current_user}' requested quant levels extraction for target_date='{target_date}'.")

    # Validate target_date format YYYY-MM-DD
    try:
        dt = datetime.strptime(target_date.strip(), "%Y-%m-%d").date()
    except Exception:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid date format. Expected YYYY-MM-DD."
        )

    try:
        from common_lib.quant_levels.runner import run_target_date_extraction
        config = load_config()
        rows = run_target_date_extraction(dt, config=config)
        return QuantLevelExtractDateResponse(
            status="ok",
            target_date=target_date,
            rows_upserted=rows,
            message=f"Successfully extracted {rows} quant levels for {target_date}."
        )
    except HTTPException:
        raise
    except Exception as ex:
        logger.error(f"Targeted quant levels extraction failed for {target_date}: {ex}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Targeted date extraction failed: {str(ex)}"
        )


# ==============================================================================
# SPX QUANT LEVEL PROXIMITY ALERTS ENDPOINTS
# ==============================================================================

@router.get("/alerts/status", response_model=LevelAlertMonitorStatusResponse)
async def get_level_alerts_status():
    """
    Returns real-time diagnostics of the SPX Quant Level Proximity Alert monitor worker.
    """
    from app.engine.level_alert_monitor import level_alert_monitor
    return level_alert_monitor.get_status()


@router.get("/alerts/recent", response_model=LevelAlertsRecentResponse)
async def get_recent_level_alerts(limit: int = 50):
    """
    Returns recent SPX level proximity alerts triggered in the current session (sorted newest first).
    """
    from app.engine.level_alert_monitor import level_alert_monitor
    alerts = level_alert_monitor.get_recent_alerts(limit=limit)
    return LevelAlertsRecentResponse(
        status="success",
        count=len(alerts),
        alerts=alerts
    )


@router.post("/alerts/test", response_model=TestAlertResponse)
async def trigger_test_level_alert(
    payload: Optional[TestAlertRequest] = None,
    current_user: str = Depends(get_current_user)
):
    """
    Dispatches a synthetic test alert through NTFY and registers it in recent alerts history.
    Auth protected via session token.
    """
    from app.engine.level_alert_monitor import level_alert_monitor
    logger.info(f"User '{current_user}' triggered synthetic SPX level alert.")
    spot = payload.test_spot if payload else 6020.85
    level = payload.test_level if payload else 6020.00
    lvl_type = payload.level_type if payload else "BUY"

    alert = level_alert_monitor.trigger_test_alert(
        test_spot=spot,
        test_level=level,
        level_type=lvl_type,
        comments=payload.comments if payload else "Synthetic test alert triggered via REST API",
        level_price_range=payload.level_price_range if payload else None,
        touched_boundary=payload.touched_boundary if payload else None
    )

    return TestAlertResponse(
        status="dispatched",
        message="Test alert sent to NTFY topic 'spx_alerts' and recorded in memory.",
        alert=alert
    )

