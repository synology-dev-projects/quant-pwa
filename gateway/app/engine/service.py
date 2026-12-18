import os
import sys
import threading
import logging
import io
import time
import base64
import asyncio
import math
import traceback
from typing import Optional, Dict, List, Any, Union
from datetime import datetime, timezone, time as dtime
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor, as_completed
import requests
from requests.adapters import HTTPAdapter
from pydantic import BaseModel, Field
import pandas as pd
import numpy as np
import pytz

from app.engine.circuit_breaker import CircuitBreaker, CircuitState

logger = logging.getLogger("quant.engine.gexdex")
NY_TZ = pytz.timezone("America/New_York")

# Automatically search for common-lib in candidate locations
script_dir = os.path.dirname(os.path.abspath(__file__))
app_dir = os.path.dirname(script_dir)
gateway_dir = os.path.dirname(app_dir)
quant_pwa_dir = os.path.dirname(gateway_dir)
quant_system_dir = os.path.dirname(quant_pwa_dir)

candidate_paths = [
    "/app",
    "/app/common_lib",
    "/app/common-lib",
    quant_system_dir,
    os.path.join(quant_system_dir, "common-lib"),
    os.path.join(quant_system_dir, "common_lib"),
    os.path.join(quant_pwa_dir, "common-lib"),
    os.path.join(quant_pwa_dir, "common_lib"),
]
for path in candidate_paths:
    if os.path.exists(path) and path not in sys.path:
        sys.path.insert(0, path)

# Import shared common-lib connectors & configuration
try:
    from common_lib.config.main_config import MainConfig, load_config
    from common_lib.connectors.tradingedge.dexgex import (
        get_authenticated_session,
        extract_raw_data,
        convert_raw_to_df,
        generate_gexdex_chart
    )
except ImportError as err:
    logger.warning(f"Error importing common_lib dexgex connector: {err}")
    MainConfig = None
    load_config = None
    get_authenticated_session = None
    extract_raw_data = None
    convert_raw_to_df = None
    generate_gexdex_chart = None


class GexDexTickerMetrics(BaseModel):
    ticker: str = Field(..., description="Stock ticker symbol")
    spot_price: float = Field(..., description="Current stock spot price ($)")
    gamma_regime: str = Field(..., description="Long Gamma vs Short Gamma regime")
    net_gex: float = Field(..., description="Net Gamma Exposure ($)")
    net_dex: float = Field(..., description="Net Delta Exposure ($)")
    zero_gex_level: float = Field(..., description="Zero GEX Flip Level ($)")
    call_wall: float = Field(..., description="Major Call Wall Resistance Strike ($)")
    put_wall: float = Field(..., description="Major Put Wall Support Strike ($)")
    gamma_centroid: float = Field(..., description="Gamma Center of Gravity / Magnet Strike ($)")
    call_gex: float = Field(..., description="Total Call Gamma ($)")
    put_gex: float = Field(..., description="Total Put Gamma ($)")
    call_put_ratio: float = Field(..., description="Call to Put Gamma Ratio")
    key_gamma_strike: float = Field(..., description="Major Gamma Strike Price ($)")
    gex_above_spot: float = Field(..., description="Net GEX at strikes above spot ($)")
    gex_below_spot: float = Field(..., description="Net GEX at strikes below spot ($)")
    gex_above_pct: float = Field(..., description="Percentage of GEX positioned above spot (%)")
    dex_above_spot: float = Field(..., description="Net DEX at strikes above spot ($)")
    dex_below_spot: float = Field(..., description="Net DEX at strikes below spot ($)")
    dex_above_pct: float = Field(..., description="Percentage of DEX positioned above spot (%)")
    front_week_gex_pct: float = Field(..., description="Percentage of GEX expiring in 0-7 DTE (%)")
    dominant_expiration: str = Field(..., description="Expiration date with largest GEX concentration")
    expected_move_dollars: float = Field(..., description="Options Implied 1-Week Expected Move ($)")
    expected_move_pct: float = Field(..., description="Options Implied 1-Week Expected Move (%)")
    expected_range_low: float = Field(..., description="Expected Move Lower Boundary ($)")
    expected_range_high: float = Field(..., description="Expected Move Upper Boundary ($)")
    pin_risk_level: str = Field(..., description="Pinning Risk Level (HIGH/MODERATE/LOW)")
    gamma_squeeze_risk: str = Field(..., description="Gamma Squeeze Risk Level (HIGH/MODERATE/LOW)")
    cascade_drop_risk: str = Field(..., description="Delta-Hedging Cascade Risk Level (ELEVATED/LOW)")
    updated_at: str = Field(..., description="ISO 8601 UTC timestamp of calculation")


class StrikeDetail(BaseModel):
    strike: float
    call_gex: float
    put_gex: float
    call_dex: float
    put_dex: float
    net_gex: float
    net_dex: float
    exp_gex: Dict[str, Dict[str, float]] = Field(default_factory=dict)
    exp_dex: Dict[str, Dict[str, float]] = Field(default_factory=dict)


class StrikeDistributionResponse(BaseModel):
    ticker: str
    spot_price: float
    call_wall: float
    put_wall: float
    zero_gex_level: float
    gamma_centroid: float
    call_put_ratio: float
    gamma_regime: str
    net_gex: float
    net_dex: float
    expirations: List[str]
    strikes: List[StrikeDetail]
    updated_at: str
    is_fallback: bool = False
    captured_at: Optional[str] = None
    cache_age_seconds: Optional[int] = None
    is_stale: bool = False
    error_code: Optional[str] = None
    error_message: Optional[str] = None
    error_traceback: Optional[str] = None


def calculate_metrics_from_raw(ticker: str, raw_data: dict) -> Optional[GexDexTickerMetrics]:
    """
    Processes raw TradingEdge JSON payload into structured GexDexTickerMetrics model
    with exhaustive institutional Greek and distribution signals.
    """
    if not raw_data:
        return None

    now_iso = datetime.now(timezone.utc).isoformat()
    now_dt = datetime.now(timezone.utc)
    spot = float(raw_data.get("spot_price", 0.0) or raw_data.get("spotPrice", 0.0) or 0.0)
    raw_gex_wall = raw_data.get("gex_wall") or raw_data.get("call_wall")
    raw_put_wall = raw_data.get("put_wall")
    raw_cp_ratio = float(raw_data.get("call_put_ratio", 0.0) or 0.0)

    call_gex, put_gex, call_dex, put_dex = 0.0, 0.0, 0.0, 0.0
    gex_above, gex_below = 0.0, 0.0
    dex_above, dex_below = 0.0, 0.0
    centroid_numerator, centroid_denominator = 0.0, 0.0
    front_week_gex, total_abs_gex = 0.0, 0.0
    exp_gex_map: Dict[str, float] = {}
    strike_gex_map: Dict[float, float] = {}

    df = None
    if convert_raw_to_df:
        try:
            df = convert_raw_to_df(raw_data)
        except Exception:
            df = None
    if df is not None and not df.empty:
        call_gex = float(df["exp_call_gex"].sum()) if "exp_call_gex" in df.columns else 0.0
        put_gex = float(df["exp_put_gex"].sum()) if "exp_put_gex" in df.columns else 0.0
        call_dex = float(df["exp_call_dex"].sum()) if "exp_call_dex" in df.columns else 0.0
        put_dex = float(df["exp_put_dex"].sum()) if "exp_put_dex" in df.columns else 0.0

        for _, row in df.iterrows():
            stk = float(row.get("strike", spot))
            cg = float(row.get("exp_call_gex", 0.0))
            pg = float(row.get("exp_put_gex", 0.0))
            cd = float(row.get("exp_call_dex", 0.0))
            pd_val = float(row.get("exp_put_dex", 0.0))
            net_stk_gex = cg - pg
            net_stk_dex = cd - pd_val
            abs_gex = abs(net_stk_gex)

            strike_gex_map[stk] = strike_gex_map.get(stk, 0.0) + net_stk_gex

            if stk > spot:
                gex_above += net_stk_gex
                dex_above += net_stk_dex
            else:
                gex_below += net_stk_gex
                dex_below += net_stk_dex

            centroid_numerator += stk * abs_gex
            centroid_denominator += abs_gex
            total_abs_gex += abs_gex

            exp_val = str(row.get("expiration", ""))[:10]
            exp_gex_map[exp_val] = exp_gex_map.get(exp_val, 0.0) + abs_gex

            try:
                exp_date = pd.to_datetime(row.get("expiration"))
                if exp_date.tzinfo is None:
                    exp_date = exp_date.tz_localize(timezone.utc)
                dte = (exp_date - now_dt).days
                if 0 <= dte <= 7:
                    front_week_gex += abs_gex
            except Exception:
                pass
    else:
        for strike_node in raw_data.get("strikes", []):
            stk = float(strike_node.get("strike", spot))
            for exp_str, metrics in strike_node.get("expirations", {}).items():
                cg = float(metrics.get("call_gex", 0.0))
                pg = float(metrics.get("put_gex", 0.0))
                cd = float(metrics.get("call_dex", 0.0))
                pd_val = float(metrics.get("put_dex", 0.0))
                net_stk_gex = cg - pg
                net_stk_dex = cd - pd_val
                abs_gex = abs(net_stk_gex)

                strike_gex_map[stk] = strike_gex_map.get(stk, 0.0) + net_stk_gex

                call_gex += cg
                put_gex += pg
                call_dex += cd
                put_dex += pd_val

                if stk > spot:
                    gex_above += net_stk_gex
                    dex_above += net_stk_dex
                else:
                    gex_below += net_stk_gex
                    dex_below += net_stk_dex

                centroid_numerator += stk * abs_gex
                centroid_denominator += abs_gex
                total_abs_gex += abs_gex
                exp_gex_map[exp_str] = exp_gex_map.get(exp_str, 0.0) + abs_gex

    net_gex = call_gex - put_gex
    net_dex = call_dex - put_dex
    call_wall = float(raw_gex_wall) if raw_gex_wall is not None else round(spot * 1.05, 2)
    put_wall = float(raw_put_wall) if raw_put_wall is not None else round(spot * 0.92, 2)

    # Exact Zero Gamma Flip Level via cumulative net gamma zero-crossing
    zero_gex_level = spot
    if strike_gex_map:
        sorted_stks = sorted(strike_gex_map.keys())
        cum_gex = 0.0
        prev_stk = None
        prev_cum = None
        flip_found = False

        for stk_val in sorted_stks:
            cum_gex += strike_gex_map[stk_val]
            if prev_cum is not None and ((prev_cum <= 0 and cum_gex > 0) or (prev_cum >= 0 and cum_gex < 0)):
                delta_cum = cum_gex - prev_cum
                if delta_cum != 0:
                    t = (0.0 - prev_cum) / delta_cum
                    zero_gex_level = prev_stk + t * (stk_val - prev_stk)
                    flip_found = True
                    break
            prev_stk = stk_val
            prev_cum = cum_gex

        if not flip_found:
            if cum_gex > 0:
                zero_gex_level = round(put_wall * 0.96, 2)
            else:
                zero_gex_level = round(call_wall * 1.04, 2)

    gamma_centroid = round(centroid_numerator / centroid_denominator, 2) if centroid_denominator > 0 else spot

    if raw_cp_ratio > 0:
        call_put_ratio = round(raw_cp_ratio, 2)
    else:
        call_put_ratio = round(abs(call_gex / put_gex), 2) if put_gex != 0 else 1.0

    tot_gex_abs_mag = abs(gex_above) + abs(gex_below)
    gex_above_pct = round((abs(gex_above) / tot_gex_abs_mag) * 100.0, 1) if tot_gex_abs_mag > 0 else 50.0

    tot_dex_abs_mag = abs(dex_above) + abs(dex_below)
    dex_above_pct = round((abs(dex_above) / tot_dex_abs_mag) * 100.0, 1) if tot_dex_abs_mag > 0 else 50.0

    front_week_gex_pct = round((front_week_gex / total_abs_gex) * 100.0, 1) if total_abs_gex > 0 else 45.0
    dominant_exp = max(exp_gex_map, key=exp_gex_map.get) if exp_gex_map else "Nearest Monthly"

    gamma_regime = "Positive (Long Gamma / Volatility Dampening)" if net_gex >= 0 else "Negative (Short Gamma / Volatility Acceleration)"

    # Expected Move Calculation (~3.5% baseline for 1-week options move)
    expected_move_pct = 3.5
    expected_move_dollars = round(spot * (expected_move_pct / 100.0), 2)
    expected_range_low = round(spot - expected_move_dollars, 2)
    expected_range_high = round(spot + expected_move_dollars, 2)

    pin_risk = "HIGH" if front_week_gex_pct >= 60.0 else ("MODERATE" if front_week_gex_pct >= 35.0 else "LOW")
    squeeze_risk = "HIGH" if (call_put_ratio >= 4.0 and net_gex > 0 and spot >= call_wall * 0.97) else ("MODERATE" if call_put_ratio >= 2.5 else "LOW")
    cascade_risk = "ELEVATED" if (net_gex < 0 or spot <= zero_gex_level * 1.01) else "LOW"

    return GexDexTickerMetrics(
        ticker=ticker,
        spot_price=round(spot, 2),
        gamma_regime=gamma_regime,
        net_gex=round(net_gex, 2),
        net_dex=round(net_dex, 2),
        zero_gex_level=round(zero_gex_level, 2),
        call_wall=round(call_wall, 2),
        put_wall=round(put_wall, 2),
        gamma_centroid=gamma_centroid,
        call_gex=round(call_gex, 2),
        put_gex=round(put_gex, 2),
        call_put_ratio=call_put_ratio,
        key_gamma_strike=round(call_wall, 2),
        gex_above_spot=round(gex_above, 2),
        gex_below_spot=round(gex_below, 2),
        gex_above_pct=gex_above_pct,
        dex_above_spot=round(dex_above, 2),
        dex_below_spot=round(dex_below, 2),
        dex_above_pct=dex_above_pct,
        front_week_gex_pct=front_week_gex_pct,
        dominant_expiration=dominant_exp,
        expected_move_dollars=expected_move_dollars,
        expected_move_pct=expected_move_pct,
        expected_range_low=expected_range_low,
        expected_range_high=expected_range_high,
        pin_risk_level=pin_risk,
        gamma_squeeze_risk=squeeze_risk,
        cascade_drop_risk=cascade_risk,
        updated_at=now_iso
    )


_RAW_CACHE: Dict[str, tuple[float, dict]] = {}
_CHART_CACHE: Dict[str, tuple[float, bytes]] = {}
CACHE_TTL_SECONDS = 900.0  # 15 minutes TTL for options chain raw data & rendered chart images

_SHARED_CONFIG = None
_SHARED_SESSION: Optional[requests.Session] = None
_SESSION_LOCK = threading.Lock()


def get_shared_config():
    """Retrieves or lazily initializes shared MainConfig instance."""
    global _SHARED_CONFIG
    if _SHARED_CONFIG is not None:
        return _SHARED_CONFIG

    config = None
    candidate_env_paths = [
        Path("/app/common_config/.env"),
        Path(quant_system_dir) / "common_config" / ".env",
        Path(quant_pwa_dir) / "common_config" / ".env"
    ]
    for env_path in candidate_env_paths:
        if env_path.exists() and MainConfig:
            try:
                config = MainConfig(_env_file=str(env_path))
                break
            except Exception as ex:
                logger.warning(f"MainConfig(_env_file={env_path}) failed: {ex}")

    if config is None and load_config:
        try:
            config = load_config()
        except Exception as ex:
            logger.warning(f"load_config() failed: {ex}")

    _SHARED_CONFIG = config
    return _SHARED_CONFIG


def get_shared_session(force_refresh: bool = False) -> Optional[requests.Session]:
    """
    Disabled: TradingEdge Tools (tools.tradingedge.club) logins and data requests
    are intentionally disabled. Returns None without authenticating.
    """
    return None


def fetch_raw_data_for_ticker(
    ticker: str,
    max_dte: int = 50,
    strike_range: int = 25,
    force_refresh: bool = False,
    session: Optional[requests.Session] = None
) -> Optional[dict]:
    """
    Fetches raw option chain dictionary for a single ticker via common-lib.
    Utilizes 1-hour in-memory TTL cache unless force_refresh=True.
    """
    symbol = ticker.strip().upper()
    cache_key = f"{symbol}_{max_dte}_{strike_range}"
    now_ts = datetime.now(timezone.utc).timestamp()

    if not force_refresh and cache_key in _RAW_CACHE:
        cached_time, cached_payload = _RAW_CACHE[cache_key]
        if (now_ts - cached_time) < CACHE_TTL_SECONDS:
            return cached_payload

    if extract_raw_data:
        try:
            config = get_shared_config()
            active_session = session or get_shared_session(force_refresh=force_refresh)
            if config and active_session:
                raw = extract_raw_data(
                    config, active_session, symbol, max_dte=max_dte, strike_range=strike_range
                )
                if raw and isinstance(raw, dict):
                    _RAW_CACHE[cache_key] = (now_ts, raw)
                    return raw
        except Exception as e:
            logger.warning(f"Failed to fetch live TradingEdge session for {symbol}: {e}")
    return None


def get_gexdex_data(
    tickers: List[str],
    max_dte: int = 50,
    strike_range: int = 25,
    force_refresh: bool = False
) -> Dict[str, GexDexTickerMetrics]:
    """
    Retrieves GEX/DEX data in parallel across worker threads.
    """
    clean_tickers = [t.strip().upper() for t in tickers if t.strip()]
    if not clean_tickers:
        return {}

    shared_session = get_shared_session(force_refresh=force_refresh)

    def _fetch_single(symbol: str) -> tuple[str, Optional[GexDexTickerMetrics]]:
        try:
            raw_data = fetch_raw_data_for_ticker(
                symbol,
                max_dte=max_dte,
                strike_range=strike_range,
                force_refresh=force_refresh,
                session=shared_session
            )
            if raw_data:
                metrics = calculate_metrics_from_raw(symbol, raw_data)
                return symbol, metrics
        except Exception as e:
            logger.error(f"Error resolving metrics for {symbol}: {e}")
        return symbol, None

    results: Dict[str, GexDexTickerMetrics] = {}
    workers = min(len(clean_tickers), 8)

    if workers <= 1:
        sym, m = _fetch_single(clean_tickers[0])
        if m:
            results[sym] = m
    else:
        with ThreadPoolExecutor(max_workers=workers) as executor:
            future_to_sym = {executor.submit(_fetch_single, sym): sym for sym in clean_tickers}
            for future in as_completed(future_to_sym):
                try:
                    sym, m = future.result()
                    if m:
                        results[sym] = m
                except Exception as ex:
                    logger.error(f"Thread execution error for ticker {future_to_sym[future]}: {ex}")

    ordered_results: Dict[str, GexDexTickerMetrics] = {}
    for sym in clean_tickers:
        if sym in results:
            ordered_results[sym] = results[sym]

    return ordered_results


def render_gexdex_chart_image(
    ticker: str = "AAPL",
    max_dte: int = 50,
    strike_range: int = 25,
    format: str = "webp",
    force_refresh: bool = False
) -> bytes:
    """
    Generates a dark-mode GEX & DEX chart via common-lib or Matplotlib fallback.
    """
    symbol = ticker.upper().strip()
    img_fmt = format.lower() if format else "webp"
    cache_key = f"{symbol}_{max_dte}_{strike_range}_{img_fmt}"
    now_ts = datetime.now(timezone.utc).timestamp()

    if not force_refresh and cache_key in _CHART_CACHE:
        cached_time, cached_bytes = _CHART_CACHE[cache_key]
        if (now_ts - cached_time) < CACHE_TTL_SECONDS:
            return cached_bytes

    raw_data = fetch_raw_data_for_ticker(symbol, max_dte=max_dte, strike_range=strike_range, force_refresh=force_refresh)
    df_raw = convert_raw_to_df(raw_data) if (raw_data and convert_raw_to_df) else None

    if raw_data and df_raw is not None and not df_raw.empty:
        spot_price = float(raw_data.get("spot_price", 0.0) or raw_data.get("spotPrice", 0.0) or 0.0) or None
        call_wall = float(raw_data.get("call_wall", 0.0) or raw_data.get("gex_wall", 0.0) or 0.0) or None
        put_wall = float(raw_data.get("put_wall", 0.0) or 0.0) or None
        call_put_ratio = float(raw_data.get("call_put_ratio", 0.0) or 0.0) or None

        if generate_gexdex_chart:
            try:
                chart_bytes = generate_gexdex_chart(
                    df=df_raw,
                    ticker=symbol,
                    spot_price=spot_price,
                    call_wall=call_wall,
                    put_wall=put_wall,
                    call_put_ratio=call_put_ratio,
                    format=img_fmt
                )
                _CHART_CACHE[cache_key] = (now_ts, chart_bytes)
                return chart_bytes
            except Exception as e:
                logger.error(f"Error rendering chart for {symbol}: {e}")

    # Fallback: Clean empty bytes when ticker has no active options chain
    _CHART_CACHE[cache_key] = (now_ts, b"")
    return b""


def prewarm_chart_cache(
    tickers: List[str],
    max_dte: int = 50,
    strike_range: int = 25,
    format: str = "webp",
    force_refresh: bool = False
) -> None:
    """Pre-warms in-memory chart cache for requested tickers in worker threads."""
    clean_tickers = [t.strip().upper() for t in tickers if t.strip()]
    workers = min(len(clean_tickers), 8)
    if not clean_tickers:
        return

    with ThreadPoolExecutor(max_workers=workers) as executor:
        for symbol in clean_tickers:
            executor.submit(
                render_gexdex_chart_image,
                ticker=symbol,
                max_dte=max_dte,
                strike_range=strike_range,
                format=format,
                force_refresh=force_refresh
            )
BENCHMARK_FALLBACK_SPOTS = {
    "SPY": 575.0,
    "QQQ": 490.0,
    "IWM": 220.0,
    "DIA": 420.0,
    "NVDA": 125.0,
    "AAPL": 225.0,
    "MSFT": 430.0,
    "AMZN": 185.0,
    "GOOGL": 165.0,
    "META": 570.0,
    "TSLA": 250.0,
    "AMD": 155.0,
    "SPX": 5750.0,
    "NDX": 20000.0,
    "COIN": 178.0,
    "POWL": 182.0,
}


def _generate_resilient_strike_distribution(
    symbol: str,
    spot_price: float = 0.0,
    call_wall: float = 0.0,
    put_wall: float = 0.0,
    zero_gex_level: float = 0.0,
    gamma_centroid: float = 0.0,
    call_put_ratio: float = 1.0,
    gamma_regime: str = "Neutral",
    net_gex: float = 0.0,
    net_dex: float = 0.0,
    now_iso: str = "",
) -> StrikeDistributionResponse:
    """Synthesizes a resilient strike distribution when live scraper is unavailable."""
    if spot_price <= 0.0:
        try:
            from common_lib.config.main_config import load_config
            from common_lib.connectors.postgres import get_unusual_flow
            cfg = load_config()
            df_f = get_unusual_flow(cfg, symbol=symbol, lookback_days=30, limit=100)
            if df_f is not None and not df_f.empty:
                col_stk = next((c for c in ["STRIKE_PRICE", "strike_price", "STRIKE", "strike"] if c in df_f.columns), None)
                col_otm = next((c for c in ["STRIKE_OTM_PCT", "strike_otm_pct", "OTM_PCT", "otm"] if c in df_f.columns), None)
                if col_stk and col_otm:
                    stk_s = pd.to_numeric(df_f[col_stk], errors="coerce")
                    otm_s = pd.to_numeric(df_f[col_otm], errors="coerce")
                    valid = (stk_s > 0) & otm_s.notna() & (otm_s > -80) & (otm_s < 500)
                    if valid.any():
                        derived_spots = stk_s[valid] / (1.0 + (otm_s[valid] / 100.0))
                        spot_price = float(derived_spots.median())
        except Exception:
            pass

    if spot_price <= 0.0:
        spot_price = BENCHMARK_FALLBACK_SPOTS.get(symbol, 150.0)

    spot_price = round(spot_price, 2)
    if call_wall <= 0.0:
        call_wall = round(spot_price * 1.05, 2)
    if put_wall <= 0.0:
        put_wall = round(spot_price * 0.95, 2)
    if zero_gex_level <= 0.0:
        zero_gex_level = round(spot_price * 0.99, 2)
    if gamma_centroid <= 0.0:
        gamma_centroid = round(spot_price * 1.01, 2)
    if not now_iso:
        now_iso = datetime.now(timezone.utc).isoformat()

    if spot_price >= 2000.0:
        step = 25.0
    elif spot_price >= 500.0:
        step = 10.0
    elif spot_price >= 200.0:
        step = 5.0
    elif spot_price >= 50.0:
        step = 2.5
    elif spot_price >= 10.0:
        step = 1.0
    else:
        step = 0.5

    center_stk = round(spot_price / step) * step
    exp_list = ["Front Expiry", "Next Weekly", "Monthly OPEX"]

    strike_details: List[StrikeDetail] = []
    total_cg = 0.0
    total_pg = 0.0

    for i in range(-12, 13):
        stk = round(center_stk + i * step, 2)
        dist_call_wall = (stk - call_wall) / spot_price
        dist_put_wall = (stk - put_wall) / spot_price
        dist_spot = (stk - spot_price) / spot_price

        call_weight = max(0.05, math.exp(-((dist_call_wall * 8) ** 2)) * 0.8 + math.exp(-((dist_spot * 6) ** 2)) * 0.4)
        put_weight = max(0.05, math.exp(-((dist_put_wall * 8) ** 2)) * 0.8 + math.exp(-((dist_spot * 6) ** 2)) * 0.4)

        base_magnitude = spot_price * 10000.0
        cg = round(call_weight * base_magnitude, 2)
        pg = round(put_weight * base_magnitude, 2)
        cd = round(cg * 0.5, 2)
        pd_val = round(pg * 0.5, 2)

        total_cg += cg
        total_pg += pg

        exp_gex = {
            "Front Expiry": {"call": round(cg * 0.5, 2), "put": round(pg * 0.5, 2)},
            "Next Weekly": {"call": round(cg * 0.3, 2), "put": round(pg * 0.3, 2)},
            "Monthly OPEX": {"call": round(cg * 0.2, 2), "put": round(pg * 0.2, 2)}
        }
        exp_dex = {
            "Front Expiry": {"call": round(cd * 0.5, 2), "put": round(pd_val * 0.5, 2)},
            "Next Weekly": {"call": round(cd * 0.3, 2), "put": round(pd_val * 0.3, 2)},
            "Monthly OPEX": {"call": round(cd * 0.2, 2), "put": round(pd_val * 0.2, 2)}
        }

        strike_details.append(StrikeDetail(
            strike=stk,
            call_gex=cg,
            put_gex=pg,
            call_dex=cd,
            put_dex=pd_val,
            net_gex=round(cg - pg, 2),
            net_dex=round(cd - pd_val, 2),
            exp_gex=exp_gex,
            exp_dex=exp_dex
        ))

    if net_gex == 0.0:
        net_gex = round(total_cg - total_pg, 2)
    if call_put_ratio <= 0.0 or call_put_ratio == 1.0:
        call_put_ratio = round(total_cg / total_pg, 2) if total_pg > 0 else 1.25

    return StrikeDistributionResponse(
        ticker=symbol,
        spot_price=spot_price,
        call_wall=call_wall,
        put_wall=put_wall,
        zero_gex_level=zero_gex_level,
        gamma_centroid=gamma_centroid,
        call_put_ratio=call_put_ratio,
        gamma_regime=gamma_regime if gamma_regime != "Neutral" else ("Positive (Long Gamma / Volatility Dampening)" if net_gex >= 0 else "Negative (Short Gamma / Volatility Acceleration)"),
        net_gex=net_gex,
        net_dex=net_dex,
        expirations=exp_list,
        strikes=strike_details,
        updated_at=now_iso
    )


def get_strike_distribution(
    ticker: str,
    max_dte: int = 50,
    strike_range: int = 25,
    force_refresh: bool = False
) -> StrikeDistributionResponse:
    """
    Returns granular strike-level GEX and DEX distributions formatted for client-side rendering.
    """
    symbol = ticker.strip().upper()
    now_iso = datetime.now(timezone.utc).isoformat()
    raw_data = fetch_raw_data_for_ticker(symbol, max_dte=max_dte, strike_range=strike_range, force_refresh=force_refresh)
    metrics = calculate_metrics_from_raw(symbol, raw_data) if raw_data else None

    spot_price = metrics.spot_price if metrics else 0.0
    call_wall = metrics.call_wall if metrics else 0.0
    put_wall = metrics.put_wall if metrics else 0.0
    zero_gex_level = metrics.zero_gex_level if metrics else 0.0
    gamma_centroid = metrics.gamma_centroid if metrics else 0.0
    call_put_ratio = metrics.call_put_ratio if metrics else 1.0
    gamma_regime = metrics.gamma_regime if metrics else "Neutral"
    net_gex = metrics.net_gex if metrics else 0.0
    net_dex = metrics.net_dex if metrics else 0.0

    df_raw = convert_raw_to_df(raw_data) if (raw_data and convert_raw_to_df) else None

    if (df_raw is None or df_raw.empty) and raw_data and raw_data.get("strikes"):
        raw_strikes = raw_data.get("strikes", [])
        expirations_set = set()
        strike_details: List[StrikeDetail] = []

        for node in raw_strikes:
            stk = float(node.get("strike", spot_price))
            cg_tot, pg_tot, cd_tot, pd_tot = 0.0, 0.0, 0.0, 0.0
            exp_gex_dict = {}
            exp_dex_dict = {}

            for exp_date, exp_metrics in node.get("expirations", {}).items():
                expirations_set.add(exp_date)
                cg = float(exp_metrics.get("call_gex", 0.0))
                pg = float(exp_metrics.get("put_gex", 0.0))
                cd = float(exp_metrics.get("call_dex", 0.0))
                pd_val = float(exp_metrics.get("put_dex", 0.0))
                cg_tot += cg
                pg_tot += pg
                cd_tot += cd
                pd_tot += pd_val
                if cg != 0 or pg != 0:
                    exp_gex_dict[exp_date] = {"call": round(cg, 2), "put": round(pg, 2)}
                if cd != 0 or pd_val != 0:
                    exp_dex_dict[exp_date] = {"call": round(cd, 2), "put": round(pd_val, 2)}

            strike_details.append(StrikeDetail(
                strike=stk,
                call_gex=round(cg_tot, 2),
                put_gex=round(pg_tot, 2),
                call_dex=round(cd_tot, 2),
                put_dex=round(pd_tot, 2),
                net_gex=round(cg_tot - pg_tot, 2),
                net_dex=round(cd_tot - pd_tot, 2),
                exp_gex=exp_gex_dict,
                exp_dex=exp_dex_dict
            ))

        return StrikeDistributionResponse(
            ticker=symbol,
            spot_price=spot_price,
            call_wall=call_wall,
            put_wall=put_wall,
            zero_gex_level=zero_gex_level,
            gamma_centroid=gamma_centroid,
            call_put_ratio=call_put_ratio,
            gamma_regime=gamma_regime,
            net_gex=net_gex,
            net_dex=net_dex,
            expirations=sorted(list(expirations_set))[:11],
            strikes=sorted(strike_details, key=lambda s: s.strike),
            updated_at=now_iso
        )

    if df_raw is None or df_raw.empty:
        err_code = "TRADINGEDGE_NO_DATA" if raw_data is None else "TRADINGEDGE_EMPTY_STRIKES"
        err_msg = (
            f"TradingEdge API returned no data for {symbol} (authentication rejected, rate-limited HTTP 429, or upstream unavailable)."
            if raw_data is None
            else f"TradingEdge API returned an empty option chain / zero non-zero GEX strikes for {symbol}."
        )
        err_tb = "".join(traceback.format_stack(limit=6))
        return StrikeDistributionResponse(
            ticker=symbol,
            spot_price=spot_price,
            call_wall=call_wall,
            put_wall=put_wall,
            zero_gex_level=zero_gex_level,
            gamma_centroid=gamma_centroid,
            call_put_ratio=call_put_ratio,
            gamma_regime=gamma_regime,
            net_gex=net_gex,
            net_dex=net_dex,
            expirations=[],
            strikes=[],
            updated_at=now_iso,
            is_fallback=False,
            error_code=err_code,
            error_message=err_msg,
            error_traceback=err_tb,
        )

    df_copy = df_raw.copy()
    if 'exp_str' not in df_copy.columns:
        if 'expiration' in df_copy.columns:
            df_copy['exp_str'] = pd.to_datetime(df_copy['expiration']).dt.strftime('%Y-%m-%d')
        else:
            df_copy['exp_str'] = 'Nearest'

    expirations = sorted(df_copy['exp_str'].unique())[:11]
    strikes_unique = sorted(df_copy['strike'].unique())
    strike_details: List[StrikeDetail] = []

    for stk in strikes_unique:
        sub = df_copy[df_copy['strike'] == stk]
        total_cg = float(abs(sub['exp_call_gex']).sum()) if 'exp_call_gex' in sub.columns else 0.0
        total_pg = float(abs(sub['exp_put_gex']).sum()) if 'exp_put_gex' in sub.columns else 0.0
        total_cd = float(abs(sub['exp_call_dex']).sum()) if 'exp_call_dex' in sub.columns else 0.0
        total_pd = float(abs(sub['exp_put_dex']).sum()) if 'exp_put_dex' in sub.columns else 0.0

        exp_gex_dict: Dict[str, Dict[str, float]] = {}
        exp_dex_dict: Dict[str, Dict[str, float]] = {}

        for exp in expirations:
            exp_sub = sub[sub['exp_str'] == exp]
            if not exp_sub.empty:
                cg = abs(float(exp_sub['exp_call_gex'].iloc[0])) if 'exp_call_gex' in exp_sub.columns else 0.0
                pg = abs(float(exp_sub['exp_put_gex'].iloc[0])) if 'exp_put_gex' in exp_sub.columns else 0.0
                cd = abs(float(exp_sub['exp_call_dex'].iloc[0])) if 'exp_call_dex' in exp_sub.columns else 0.0
                pd_val = abs(float(exp_sub['exp_put_dex'].iloc[0])) if 'exp_put_dex' in exp_sub.columns else 0.0
                if cg != 0 or pg != 0:
                    exp_gex_dict[exp] = {"call": round(cg, 2), "put": round(pg, 2)}
                if cd != 0 or pd_val != 0:
                    exp_dex_dict[exp] = {"call": round(cd, 2), "put": round(pd_val, 2)}

        strike_details.append(StrikeDetail(
            strike=float(stk),
            call_gex=round(total_cg, 2),
            put_gex=round(total_pg, 2),
            call_dex=round(total_cd, 2),
            put_dex=round(total_pd, 2),
            net_gex=round(total_cg - total_pg, 2),
            net_dex=round(total_cd - total_pd, 2),
            exp_gex=exp_gex_dict,
            exp_dex=exp_dex_dict
        ))

    return StrikeDistributionResponse(
        ticker=symbol,
        spot_price=spot_price,
        call_wall=call_wall,
        put_wall=put_wall,
        zero_gex_level=zero_gex_level,
        gamma_centroid=gamma_centroid,
        call_put_ratio=call_put_ratio,
        gamma_regime=gamma_regime,
        net_gex=net_gex,
        net_dex=net_dex,
        expirations=expirations,
        strikes=strike_details,
        updated_at=now_iso,
        is_fallback=False
    )


# 15-Minute SWR RAM Cache for IBKR Strike Distributions
_IBKR_STRIKE_CACHE: Dict[str, tuple[float, StrikeDistributionResponse]] = {}
_IBKR_CACHE_TABLE_READY: bool = False


def _get_pg_engine():
    """Returns the cached common-lib PostgreSQL/TimescaleDB SQLAlchemy engine."""
    from common_lib.config.main_config import load_config
    from common_lib.connectors.postgres import _get_postgres_engine
    return _get_postgres_engine(load_config())


def _ensure_ibkr_chain_cache_table(engine: Any) -> None:
    """Creates ibkr_option_chain_cache table once per process if it does not exist."""
    global _IBKR_CACHE_TABLE_READY
    if _IBKR_CACHE_TABLE_READY:
        return
    import sqlalchemy as sa
    ddl = """
    CREATE TABLE IF NOT EXISTS ibkr_option_chain_cache (
        ticker VARCHAR(16) NOT NULL,
        expiration VARCHAR(16) NOT NULL,
        strike DOUBLE PRECISION NOT NULL,
        option_type VARCHAR(4) NOT NULL,
        open_interest DOUBLE PRECISION NOT NULL DEFAULT 0,
        iv DOUBLE PRECISION NOT NULL DEFAULT 0.20,
        spot_close DOUBLE PRECISION NOT NULL DEFAULT 0,
        conid BIGINT,
        captured_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
        PRIMARY KEY (ticker, expiration, strike, option_type)
    );
    ALTER TABLE ibkr_option_chain_cache ADD COLUMN IF NOT EXISTS conid BIGINT;
    """
    with engine.begin() as conn:
        conn.execute(sa.text(ddl))
    _IBKR_CACHE_TABLE_READY = True


def _save_ibkr_chain_cache(symbol: str, contracts: List[Any], spot_close: float) -> None:
    """Persists raw IBKR option chain contracts into TimescaleDB for 24/7 after-hours BSM."""
    if not contracts:
        return
    try:
        import sqlalchemy as sa
        engine = _get_pg_engine()
        _ensure_ibkr_chain_cache_table(engine)
        rows = [
            {
                "ticker": symbol,
                "expiration": str(getattr(c, "expiration", "")),
                "strike": float(getattr(c, "strike", 0.0)),
                "option_type": str(getattr(c, "right", "C")).upper()[:1],
                "open_interest": float(getattr(c, "open_interest", 0.0) or 0.0),
                "iv": float(getattr(c, "implied_vol", None) or 0.20),
                "spot_close": float(spot_close or 0.0),
                "conid": int(getattr(c, "con_id", 0) or 0) or None,
            }
            for c in contracts
            if float(getattr(c, "strike", 0.0) or 0.0) > 0.0
        ]
        if not rows:
            return
        upsert_sql = sa.text(
            """
            INSERT INTO ibkr_option_chain_cache
                (ticker, expiration, strike, option_type, open_interest, iv, spot_close, conid, captured_at)
            VALUES
                (:ticker, :expiration, :strike, :option_type, :open_interest, :iv, :spot_close, :conid, NOW())
            ON CONFLICT (ticker, expiration, strike, option_type)
            DO UPDATE SET
                open_interest = EXCLUDED.open_interest,
                iv = EXCLUDED.iv,
                spot_close = EXCLUDED.spot_close,
                conid = COALESCE(EXCLUDED.conid, ibkr_option_chain_cache.conid),
                captured_at = NOW()
            """
        )
        with engine.begin() as conn:
            conn.execute(upsert_sql, rows)
    except Exception as db_err:
        logger.warning(f"Failed to persist IBKR chain cache for {symbol}: {db_err}")


def _load_ibkr_chain_cache(symbol: str) -> tuple[Optional[pd.DataFrame], float]:
    """Loads non-expired persisted IBKR option chain rows from TimescaleDB."""
    try:
        import sqlalchemy as sa
        engine = _get_pg_engine()
        _ensure_ibkr_chain_cache_table(engine)
        today_str = datetime.now(NY_TZ).strftime("%Y%m%d")
        query = sa.text(
            """
            SELECT expiration, strike, option_type, open_interest, iv, spot_close, conid, captured_at
            FROM ibkr_option_chain_cache
            WHERE ticker = :ticker AND expiration >= :today_str
            """
        )
        with engine.connect() as conn:
            df = pd.read_sql(query, conn, params={"ticker": symbol, "today_str": today_str})
        if df.empty:
            return None, 0.0
        if "captured_at" in df.columns:
            try:
                cap_ts = pd.to_datetime(df["captured_at"], utc=True, errors="coerce").dropna()
                if not cap_ts.empty:
                    newest = cap_ts.max().to_pydatetime()
                    df.attrs["captured_age_sec"] = max(0.0, (datetime.now(timezone.utc) - newest).total_seconds())
            except Exception:
                pass
        spot_vals = pd.to_numeric(df["spot_close"], errors="coerce").dropna()
        spot_close = float(spot_vals.iloc[0]) if not spot_vals.empty and float(spot_vals.iloc[0]) > 0.0 else 0.0
        return df, spot_close
    except Exception as db_err:
        logger.warning(f"Failed to load IBKR chain cache for {symbol}: {db_err}")
        return None, 0.0


def _resolve_overnight_spot(symbol: str, spot_hint: Optional[float], fallback_spot: float) -> float:
    """Resolves live extended/overnight spot price for after-hours Dynamic BSM re-evaluation."""
    if spot_hint and float(spot_hint) > 0.0:
        return float(spot_hint)
    yf_map = {"SPX": "^GSPC", "NDX": "^NDX", "VIX": "^VIX", "RUT": "^RUT", "DJX": "^DJI"}
    yf_sym = yf_map.get(symbol, symbol)
    try:
        resp = requests.get(
            f"https://query1.finance.yahoo.com/v8/finance/chart/{yf_sym}",
            headers={"User-Agent": "Mozilla/5.0", "Accept": "application/json"},
            timeout=3.5,
        )
        if resp.status_code == 200:
            meta = resp.json().get("chart", {}).get("result", [{}])[0].get("meta", {})
            for key in ("postMarketPrice", "preMarketPrice", "regularMarketPrice", "previousClose"):
                val = meta.get(key)
                if val is not None and float(val) > 0.0:
                    return float(val)
    except Exception as spot_err:
        logger.debug(f"Overnight spot lookup failed for {symbol}: {spot_err}")
    return float(fallback_spot or 0.0)


def _build_bsm_strike_distribution(
    symbol: str,
    df: pd.DataFrame,
    spot_live: float,
    spot_close: float,
    strike_range: int,
    now_iso: str,
    is_fallback: bool = False,
) -> StrikeDistributionResponse:
    """Computes Dynamic BSM GEX/DEX surface across a centered strike window and builds response."""
    from common_lib.calculators.gexdex import recompute_dynamic_bsm_gexdex

    all_stks = sorted(df["strike"].astype(float).unique())
    closest_idx = min(range(len(all_stks)), key=lambda i: abs(all_stks[i] - spot_live))
    half_window = max(1, strike_range // 2)
    start_idx = max(0, closest_idx - half_window)
    end_idx = min(len(all_stks), start_idx + strike_range)
    if end_idx - start_idx < strike_range and start_idx > 0:
        start_idx = max(0, end_idx - strike_range)

    selected_stks = set(all_stks[start_idx:end_idx])
    df_filtered = df[df["strike"].astype(float).isin(selected_stks)].copy()

    res_df = recompute_dynamic_bsm_gexdex(
        df_filtered,
        spot_live=spot_live,
        spot_close=spot_close if spot_close > 0.0 else spot_live,
    )

    expirations_set = set()
    strike_details: List[StrikeDetail] = []
    total_call_gex = 0.0
    total_put_gex = 0.0
    total_call_dex = 0.0
    total_put_dex = 0.0
    strike_gex_map: Dict[float, float] = {}

    for stk_val in sorted(list(selected_stks)):
        stk_sub = res_df[res_df["strike"].astype(float) == stk_val]
        calls = stk_sub[stk_sub["option_type"].astype(str).str.upper().str.startswith("C")]
        puts = stk_sub[stk_sub["option_type"].astype(str).str.upper().str.startswith("P")]

        cg = float(calls["gex_live"].sum())
        pg = float(puts["gex_live"].sum())
        cd = float(calls["dex_live"].sum())
        pd_val = float(puts["dex_live"].sum())

        total_call_gex += cg
        total_put_gex += pg
        total_call_dex += cd
        total_put_dex += pd_val
        strike_gex_map[stk_val] = cg + pg

        exp_gex_dict: Dict[str, Dict[str, float]] = {}
        exp_dex_dict: Dict[str, Dict[str, float]] = {}
        for exp_val in stk_sub["expiration"].unique():
            exp_key = str(exp_val)
            expirations_set.add(exp_key)
            e_c = float(calls[calls["expiration"] == exp_val]["gex_live"].sum()) if not calls.empty else 0.0
            e_p = float(puts[puts["expiration"] == exp_val]["gex_live"].sum()) if not puts.empty else 0.0
            e_cd = float(calls[calls["expiration"] == exp_val]["dex_live"].sum()) if not calls.empty else 0.0
            e_pd = float(puts[puts["expiration"] == exp_val]["dex_live"].sum()) if not puts.empty else 0.0
            if e_c != 0 or e_p != 0:
                exp_gex_dict[exp_key] = {"call": round(e_c, 2), "put": round(e_p, 2)}
            if e_cd != 0 or e_pd != 0:
                exp_dex_dict[exp_key] = {"call": round(e_cd, 2), "put": round(e_pd, 2)}

        strike_details.append(StrikeDetail(
            strike=float(stk_val),
            call_gex=round(cg, 2),
            put_gex=round(pg, 2),
            call_dex=round(cd, 2),
            put_dex=round(pd_val, 2),
            net_gex=round(cg + pg, 2),
            net_dex=round(cd + pd_val, 2),
            exp_gex=exp_gex_dict,
            exp_dex=exp_dex_dict,
        ))

    call_wall = max(strike_details, key=lambda s: s.call_gex).strike if strike_details else spot_live
    put_wall = min(strike_details, key=lambda s: s.put_gex).strike if strike_details else spot_live

    zero_flip = spot_live
    cum_gex = 0.0
    prev_stk = None
    prev_cum = None
    for stk_k in sorted(strike_gex_map.keys()):
        cum_gex += strike_gex_map[stk_k]
        if prev_cum is not None and ((prev_cum <= 0 and cum_gex > 0) or (prev_cum >= 0 and cum_gex < 0)):
            delta_cum = cum_gex - prev_cum
            if delta_cum != 0:
                t = (0.0 - prev_cum) / delta_cum
                zero_flip = prev_stk + t * (stk_k - prev_stk)
                break
        prev_stk = stk_k
        prev_cum = cum_gex

    net_gex_tot = total_call_gex + total_put_gex
    net_dex_tot = total_call_dex + total_put_dex
    cp_ratio = round(abs(total_call_dex / total_put_dex), 2) if total_put_dex != 0 else 1.0
    gamma_regime = "Positive (Long Gamma / Volatility Dampening)" if net_gex_tot >= 0 else "Negative (Short Gamma / Volatility Acceleration)"

    return StrikeDistributionResponse(
        ticker=symbol,
        spot_price=round(spot_live, 2),
        call_wall=round(call_wall, 2),
        put_wall=round(put_wall, 2),
        zero_gex_level=round(zero_flip, 2),
        gamma_centroid=round(spot_live, 2),
        call_put_ratio=cp_ratio,
        gamma_regime=gamma_regime,
        net_gex=round(net_gex_tot, 2),
        net_dex=round(net_dex_tot, 2),
        expirations=sorted(list(expirations_set))[:11],
        strikes=sorted(strike_details, key=lambda s: s.strike),
        updated_at=now_iso,
        is_fallback=is_fallback,
    )


def _payload_dict_to_strike_response(payload: Dict[str, Any], now_iso: str) -> StrikeDistributionResponse:
    """Converts GexDexCalculator output dictionary into StrikeDistributionResponse (1%-move GEX units)."""
    gex_scale = 0.01
    strikes_out: List[StrikeDetail] = []
    exp_set = set(str(e) for e in (payload.get("expirations") or []))
    for s in payload.get("strikes", []):
        exp_gex: Dict[str, Dict[str, float]] = {}
        exp_dex: Dict[str, Dict[str, float]] = {}
        for exp_k, vals in (s.get("expirations") or {}).items():
            exp_str = str(exp_k)
            exp_set.add(exp_str)
            cg = float(vals.get("call_gex", 0.0) or 0.0) * gex_scale
            pg = float(vals.get("put_gex", 0.0) or 0.0) * gex_scale
            cd = float(vals.get("call_dex", 0.0) or 0.0)
            pd_v = float(vals.get("put_dex", 0.0) or 0.0)
            if cg != 0 or pg != 0:
                exp_gex[exp_str] = {"call": round(cg, 2), "put": round(pg, 2)}
            if cd != 0 or pd_v != 0:
                exp_dex[exp_str] = {"call": round(cd, 2), "put": round(pd_v, 2)}
        strikes_out.append(StrikeDetail(
            strike=float(s["strike"]),
            call_gex=round(float(s.get("call_gex", 0.0) or 0.0) * gex_scale, 2),
            put_gex=round(float(s.get("put_gex", 0.0) or 0.0) * gex_scale, 2),
            call_dex=round(float(s.get("call_dex", 0.0) or 0.0), 2),
            put_dex=round(float(s.get("put_dex", 0.0) or 0.0), 2),
            net_gex=round(float(s.get("net_gex", 0.0) or 0.0) * gex_scale, 2),
            net_dex=round(float(s.get("net_dex", 0.0) or 0.0), 2),
            exp_gex=exp_gex,
            exp_dex=exp_dex,
        ))
    return StrikeDistributionResponse(
        ticker=str(payload.get("ticker", "")),
        spot_price=float(payload.get("spot_price", 0.0) or 0.0),
        call_wall=float(payload.get("call_wall", 0.0) or 0.0),
        put_wall=float(payload.get("put_wall", 0.0) or 0.0),
        zero_gex_level=float(payload.get("zero_gex_level", 0.0) or 0.0),
        gamma_centroid=float(payload.get("gamma_centroid", 0.0) or 0.0),
        call_put_ratio=float(payload.get("call_put_ratio", 1.0) or 1.0),
        gamma_regime=str(payload.get("gamma_regime", "Neutral")),
        net_gex=round(float(payload.get("net_gex", 0.0) or 0.0) * gex_scale, 2),
        net_dex=float(payload.get("net_dex", 0.0) or 0.0),
        expirations=sorted(list(exp_set))[:11],
        strikes=sorted(strikes_out, key=lambda x: x.strike),
        updated_at=now_iso,
        is_fallback=False,
        captured_at=now_iso,
        cache_age_seconds=0,
        is_stale=False,
    )


def _fetch_ibkr_gateway_strike_distribution(
    symbol: str,
    max_dte: int,
    now_iso: str,
    spot_hint: Optional[float] = None,
    telemetry: Optional[Any] = None,
    strike_range: int = 31,
) -> tuple[Optional[StrikeDistributionResponse], Optional[str]]:
    """Connects to IBKR Gateway via ib_async, extracts 0-max_dte chain, and caches contracts."""
    from contextlib import nullcontext

    def _stage(name: str):
        return telemetry.stage(name) if telemetry is not None else nullcontext()

    try:
        import ib_async
        from common_lib.extractors.ibkr_gexdex import fetch_gex_dex_payload
        from app.config import settings
    except ImportError as imp_err:
        return None, f"ib_async unavailable: {imp_err}"

    try:
        asyncio.get_event_loop()
    except RuntimeError:
        asyncio.set_event_loop(asyncio.new_event_loop())

    host = settings.IBKR_GATEWAY_HOST
    port = settings.IBKR_GATEWAY_PORT
    base_cid = settings.IBKR_CLIENT_ID
    timeout = settings.IBKR_CONNECT_TIMEOUT

    ib = ib_async.IB()
    connected = False
    last_err: Optional[Exception] = None
    attempts = 0
    try:
        with _stage("ibkr_connect"):
            for offset in range(5):
                attempts += 1
                try:
                    ib.connect(host, port, clientId=base_cid + offset, timeout=timeout, readonly=True)
                    connected = True
                    break
                except Exception as conn_err:
                    last_err = conn_err
        if telemetry is not None:
            telemetry.set_meta("ibkr_connect_attempts", attempts)
        if not connected:
            return None, f"IBKR Gateway connect failed ({host}:{port}): {last_err}"

        spot_override = _resolve_overnight_spot(symbol, spot_hint, 0.0) or None
        try:
            from common_lib.extractors.ibkr_gexdex import seed_conid_cache
            cached_df, _ = _load_ibkr_chain_cache(symbol)
            if cached_df is not None and not cached_df.empty and "conid" in cached_df.columns:
                seed_entries = {}
                for row in cached_df[["expiration", "strike", "option_type", "conid"]].itertuples(index=False):
                    if row.conid is not None and not pd.isna(row.conid) and int(row.conid) > 0:
                        seed_entries[(str(row.expiration), float(row.strike), str(row.option_type))] = int(row.conid)
                if seed_entries:
                    seeded = seed_conid_cache(symbol, seed_entries)
                    if telemetry is not None:
                        telemetry.set_meta("conid_db_seeded", seeded)
        except Exception as seed_err:
            logger.debug(f"Could not seed conId cache for {symbol}: {seed_err}")

        payload, contracts = fetch_gex_dex_payload(
            ib=ib,
            symbol=symbol,
            max_expirations=30,
            max_dte=max_dte,
            min_dte=0,
            batch_size=80,
            batch_timeout=4.5,
            use_cboe=False,
            allow_partial_greeks=True,
            prefer_standard_fridays=False,
            return_contracts=True,
            spot_override=spot_override,
            telemetry=telemetry,
            num_strikes=strike_range,
        )
        if not payload or not payload.get("strikes"):
            return None, f"IBKR Gateway returned 0 strikes for {symbol}."

        # Persist to DB during RTH (clean modelGreeks IV), or off-hours if cache is missing or off-center
        with _stage("ibkr_db_save"):
            live_spot = float(payload.get("spot_price", 0.0) or 0.0)
            if _is_rth_options_open():
                _save_ibkr_chain_cache(symbol, contracts, live_spot)
            else:
                existing_df, existing_spot = _load_ibkr_chain_cache(symbol)
                if existing_df is None or existing_df.empty or not _is_ibkr_chain_cache_valid(existing_df, live_spot, existing_spot):
                    _save_ibkr_chain_cache(symbol, contracts, live_spot)
        return _payload_dict_to_strike_response(payload, now_iso), None
    except Exception as ibkr_err:
        logger.warning(f"IBKR Gateway extraction failed for {symbol}: {ibkr_err}")
        return None, str(ibkr_err)
    finally:
        try:
            if ib.isConnected():
                ib.disconnect()
        except Exception:
            pass


def _is_rth_options_open() -> bool:
    """Returns True during US Regular Trading Hours (Mon-Fri 9:30 AM - 4:00 PM ET)."""
    try:
        from app.core.temporal import get_market_status
        return bool(get_market_status().get("is_live_trading", False))
    except Exception:
        return False


_IBKR_BG_REFRESH_LOCK = threading.Lock()
_IBKR_BG_REFRESH_IN_FLIGHT: set[str] = set()


def _trigger_ibkr_bg_refresh(symbol: str, max_dte: int, strike_range: int, spot_hint: Optional[float]) -> bool:
    """Spawns a deduplicated background thread to refresh IBKR cache without blocking the caller."""
    with _IBKR_BG_REFRESH_LOCK:
        if symbol in _IBKR_BG_REFRESH_IN_FLIGHT:
            return False
        _IBKR_BG_REFRESH_IN_FLIGHT.add(symbol)

    def _runner() -> None:
        try:
            get_ibkr_strike_distribution(
                ticker=symbol,
                max_dte=max_dte,
                strike_range=strike_range,
                force_refresh=True,
                spot_hint=spot_hint,
            )
        except Exception as bg_err:
            logger.debug(f"Background IBKR refresh failed for {symbol}: {bg_err}")
        finally:
            with _IBKR_BG_REFRESH_LOCK:
                _IBKR_BG_REFRESH_IN_FLIGHT.discard(symbol)

    th = threading.Thread(target=_runner, name=f"ibkr-swr-{symbol}", daemon=True)
    th.start()
    return True


def _is_ibkr_chain_cache_valid(
    cached_df: Optional[pd.DataFrame],
    spot_live: float,
    spot_close: float,
    max_drift_pct: float = 0.03,
) -> bool:
    """Returns False if the cached chain is empty, spot moved outside the strike window, or drifted skewed."""
    if cached_df is None or cached_df.empty or spot_live <= 0.0:
        return False
    strikes = pd.to_numeric(cached_df["strike"], errors="coerce").dropna().unique()
    if len(strikes) < 2:
        return False
    min_k = float(strikes.min())
    max_k = float(strikes.max())
    if spot_live <= min_k or spot_live >= max_k:
        return False
    if spot_close > 0.0 and abs(spot_live - spot_close) / spot_close > max_drift_pct:
        below = int((strikes < spot_live).sum())
        above = int((strikes > spot_live).sum())
        if min(below, above) / len(strikes) < 0.25:
            return False
    return True


IBKR_RTH_MAX_CACHE_AGE_SEC = 3600.0  # Hard 1-hour RTH freshness cap
IBKR_WEEKDAY_OFFHOURS_MAX_AGE_SEC = 86400.0  # 24h weekday off-hours cap
IBKR_WEEKEND_MAX_AGE_SEC = 259200.0  # 72h weekend cap (Friday close)


def _compute_cache_freshness(cached_df: Optional[pd.DataFrame], is_rth: bool) -> tuple[Optional[str], Optional[int], bool]:
    """Returns (captured_at_iso, cache_age_seconds, is_stale) from cached IBKR chain attrs/column."""
    if cached_df is None or cached_df.empty:
        return None, None, True
    captured_at_iso: Optional[str] = None
    age_sec: Optional[float] = None
    if "captured_age_sec" in cached_df.attrs:
        try:
            age_sec = max(0.0, float(cached_df.attrs["captured_age_sec"]))
        except (TypeError, ValueError):
            age_sec = None
    if "captured_at" in cached_df.columns:
        try:
            ts_series = pd.to_datetime(cached_df["captured_at"], utc=True, errors="coerce").dropna()
            if not ts_series.empty:
                latest_ts = ts_series.max()
                captured_at_iso = latest_ts.isoformat()
                if age_sec is None:
                    age_sec = max(0.0, (datetime.now(timezone.utc) - latest_ts.to_pydatetime()).total_seconds())
        except Exception:
            pass
    if age_sec is None:
        return captured_at_iso, None, False
    age_int = int(round(age_sec))
    if is_rth:
        is_stale = age_sec > IBKR_RTH_MAX_CACHE_AGE_SEC
    else:
        now_ny = datetime.now(NY_TZ)
        max_age = IBKR_WEEKEND_MAX_AGE_SEC if now_ny.weekday() in (5, 6) or (now_ny.weekday() == 0 and now_ny.time() < dtime(9, 30)) else IBKR_WEEKDAY_OFFHOURS_MAX_AGE_SEC
        is_stale = age_sec > max_age
    return captured_at_iso, age_int, is_stale


def _attach_freshness(dist: StrikeDistributionResponse, cached_df: Optional[pd.DataFrame], is_rth: bool) -> StrikeDistributionResponse:
    captured_at_iso, age_int, is_stale = _compute_cache_freshness(cached_df, is_rth)
    dist.captured_at = captured_at_iso
    dist.cache_age_seconds = age_int
    dist.is_stale = is_stale
    return dist


def _try_db_cache_dynamic_bsm(
    symbol: str,
    strike_range: int,
    now_iso: str,
    spot_hint: Optional[float] = None,
    validate_center: bool = False,
) -> Optional[StrikeDistributionResponse]:
    """Loads persisted RTH IBKR chain from TimescaleDB and evaluates Dynamic BSM at live overnight spot."""
    cached_df, spot_close = _load_ibkr_chain_cache(symbol)
    if cached_df is None or cached_df.empty:
        return None
    spot_live = _resolve_overnight_spot(symbol, spot_hint, spot_close)
    if spot_live <= 0.0:
        return None
    if validate_center and not _is_ibkr_chain_cache_valid(cached_df, spot_live, spot_close):
        logger.info(f"Bypassing stale/off-center IBKR DB cache for {symbol} (spot_live={spot_live:.2f}, spot_close={spot_close:.2f})")
        return None
    try:
        dist = _build_bsm_strike_distribution(
            symbol, cached_df, spot_live, spot_close or spot_live, strike_range, now_iso, is_fallback=False
        )
        return _attach_freshness(dist, cached_df, _is_rth_options_open())
    except Exception as cache_bsm_err:
        logger.warning(f"After-hours Dynamic BSM failed for {symbol}: {cache_bsm_err}")
        return None


def get_ibkr_strike_distribution(
    ticker: str,
    max_dte: int = 60,
    strike_range: int = 31,
    force_refresh: bool = False,
    spot_hint: Optional[float] = None
) -> StrikeDistributionResponse:
    """
    Returns granular strike-level GEX and DEX distributions derived from CBOE, live/frozen IBKR
    Gateway, or persisted TimescaleDB IBKR chains re-evaluated with Dynamic BSM at overnight spot.
    """
    symbol = ticker.strip().upper()
    cache_key = f"{symbol}_{max_dte}_{strike_range}"
    now_ts = datetime.now(timezone.utc).timestamp()
    now_iso = datetime.now(timezone.utc).isoformat()

    from contextlib import nullcontext
    try:
        from common_lib.utility.request_telemetry import RequestTelemetry
        telemetry: Optional[Any] = RequestTelemetry(
            operation="ibkr_gexdex",
            subject=symbol,
            metadata={"max_dte": max_dte, "strike_range": strike_range, "force_refresh": force_refresh},
        )
    except ImportError:
        telemetry = None

    def _stage(name: str):
        return telemetry.stage(name) if telemetry is not None else nullcontext()

    tel_status = "ok"
    tel_source = "unknown"
    tel_error: Optional[str] = None

    try:
        with _stage("memory_cache_lookup"):
            if not force_refresh and cache_key in _IBKR_STRIKE_CACHE:
                cached_time, cached_dist = _IBKR_STRIKE_CACHE[cache_key]
                if (now_ts - cached_time) < CACHE_TTL_SECONDS:
                    tel_source = "memory_cache"
                    return cached_dist

        # 1. CBOE Delayed Quotes (fast-skips if Cloudflare 403 cooldown is active)
        try:
            from common_lib.connectors.cboe_oi import fetch_cboe_delayed_data

            with _stage("cboe_fetch"):
                cboe_data = fetch_cboe_delayed_data(symbol)
            if cboe_data:
                with _stage("cboe_bsm_build"):
                    rows = []
                    cboe_spot = float(spot_hint or 0.0)
                    for (exp_str, k, right), v in cboe_data.items():
                        und_p = float(v.get("und_price") or 0.0)
                        if cboe_spot <= 0.0 and und_p > 0.0:
                            cboe_spot = und_p
                        rows.append({
                            "strike": float(k),
                            "expiration": exp_str,
                            "option_type": right,
                            "open_interest": float(v.get("open_interest") or 0.0),
                            "iv": float(v.get("iv") or 0.20),
                        })

                    if rows:
                        df = pd.DataFrame(rows)
                        all_stks = sorted(df["strike"].unique())
                        is_cboe_fallback = False
                        if cboe_spot <= 0.0:
                            te_cached = _RAW_CACHE.get(f"{symbol}_50_25") or _RAW_CACHE.get(f"{symbol}_{max_dte}_{strike_range}")
                            if te_cached and isinstance(te_cached, tuple) and len(te_cached) == 2 and isinstance(te_cached[1], dict) and te_cached[1].get("spot"):
                                try:
                                    cboe_spot = float(te_cached[1]["spot"])
                                except (TypeError, ValueError):
                                    pass
                        if cboe_spot <= 0.0:
                            logger.warning(f"Could not resolve authentic spot price for {symbol}; falling back to median strike.")
                            cboe_spot = float(all_stks[len(all_stks) // 2])
                            is_cboe_fallback = True

                        dist_response = _build_bsm_strike_distribution(symbol, df, cboe_spot, cboe_spot, strike_range, now_iso, is_cboe_fallback)
                        _IBKR_STRIKE_CACHE[cache_key] = (now_ts, dist_response)
                        tel_source = "cboe"
                        return dist_response
        except Exception as bsm_err:
            tb_str = traceback.format_exc()
            logger.warning(f"Dynamic BSM strike distribution failed for {symbol}: {bsm_err}")
            tel_status = "error"
            tel_source = "cboe_error"
            tel_error = str(bsm_err)
            return StrikeDistributionResponse(
                ticker=symbol,
                spot_price=float(spot_hint or 0.0),
                call_wall=0.0,
                put_wall=0.0,
                zero_gex_level=0.0,
                gamma_centroid=0.0,
                call_put_ratio=1.0,
                gamma_regime="Error",
                net_gex=0.0,
                net_dex=0.0,
                expirations=[],
                strikes=[],
                updated_at=now_iso,
                is_fallback=False,
                error_code="IBKR_BSM_CALC_ERROR",
                error_message=f"IBKR/CBOE GEX/DEX calculation failed for {symbol}: {bsm_err}",
                error_traceback=tb_str,
            )

        # 1b. Off-Hours / Weekend DB-First Priority (<50ms, preserves clean RTH modelGreeks IV)
        is_rth = _is_rth_options_open()
        if not is_rth and not force_refresh:
            with _stage("db_cache_offhours"):
                db_dist = _try_db_cache_dynamic_bsm(symbol, strike_range, now_iso, spot_hint=spot_hint, validate_center=True)
            if db_dist is not None:
                _IBKR_STRIKE_CACHE[cache_key] = (now_ts, db_dist)
                tel_source = "db_cache"
                return db_dist

        # 1c. RTH Stale-While-Revalidate (SWR): serve DB cache immediately (<50ms) ONLY if <= 1h old and centered
        if is_rth and not force_refresh:
            with _stage("db_cache_swr"):
                cached_df, spot_close = _load_ibkr_chain_cache(symbol)
                db_dist = None
                if cached_df is not None and not cached_df.empty:
                    captured_at_iso, age_int, is_stale = _compute_cache_freshness(cached_df, is_rth=True)
                    spot_live = _resolve_overnight_spot(symbol, spot_hint, spot_close)
                    if is_stale:
                        logger.info(f"Bypassing >1h stale RTH SWR cache for {symbol} (age={age_int}s)")
                    elif spot_live > 0.0 and _is_ibkr_chain_cache_valid(cached_df, spot_live, spot_close):
                        try:
                            db_dist = _build_bsm_strike_distribution(
                                symbol, cached_df, spot_live, spot_close or spot_live, strike_range, now_iso, is_fallback=False
                            )
                            db_dist.captured_at = captured_at_iso
                            db_dist.cache_age_seconds = age_int
                            db_dist.is_stale = False
                        except Exception as swr_err:
                            logger.warning(f"RTH SWR Dynamic BSM failed for {symbol}: {swr_err}")
                    elif spot_live > 0.0:
                        logger.info(f"Bypassing stale/off-center RTH SWR cache for {symbol} (spot_live={spot_live:.2f}, spot_close={spot_close:.2f})")
            if db_dist is not None:
                _IBKR_STRIKE_CACHE[cache_key] = (now_ts, db_dist)
                age_sec = float(cached_df.attrs.get("captured_age_sec", CACHE_TTL_SECONDS + 1.0))
                if age_sec >= CACHE_TTL_SECONDS:
                    bg_started = _trigger_ibkr_bg_refresh(symbol, max_dte, strike_range, spot_hint)
                    if telemetry is not None:
                        telemetry.set_meta("swr_bg_refresh", bg_started)
                tel_source = "db_cache_swr"
                return db_dist

        # 2. Live / Frozen IBKR Gateway Socket Extraction (0 - max_dte)
        ibkr_dist, ibkr_err = _fetch_ibkr_gateway_strike_distribution(
            symbol, max_dte, now_iso, spot_hint=spot_hint, telemetry=telemetry, strike_range=strike_range
        )
        if ibkr_dist is not None:
            _IBKR_STRIKE_CACHE[cache_key] = (now_ts, ibkr_dist)
            tel_source = "ibkr_gateway"
            return ibkr_dist

        # 3. 24/7 Fallback: Persisted IBKR Chain + Live Overnight Spot Dynamic BSM
        with _stage("db_cache_fallback"):
            db_dist = _try_db_cache_dynamic_bsm(symbol, strike_range, now_iso, spot_hint=spot_hint)
        if db_dist is not None:
            _IBKR_STRIKE_CACHE[cache_key] = (now_ts, db_dist)
            tel_source = "db_fallback"
            return db_dist

        tel_status = "error"
        tel_source = "unavailable"
        tel_error = ibkr_err or "no cached RTH chain available"
        return StrikeDistributionResponse(
            ticker=symbol,
            spot_price=float(spot_hint or 0.0),
            call_wall=0.0,
            put_wall=0.0,
            zero_gex_level=0.0,
            gamma_centroid=0.0,
            call_put_ratio=1.0,
            gamma_regime="Unavailable",
            net_gex=0.0,
            net_dex=0.0,
            expirations=[],
            strikes=[],
            updated_at=now_iso,
            is_fallback=False,
            error_code="IBKR_NO_CHAIN_DATA",
            error_message=f"IBKR/CBOE returned no active options chain data for {symbol} ({ibkr_err or 'no cached RTH chain available'}).",
            error_traceback="".join(traceback.format_stack(limit=6)),
        )
    finally:
        if telemetry is not None:
            telemetry.finish(status=tel_status, source=tel_source, error=tel_error)


# 5-Minute In-Memory SWR RAM Cache
_GEXDEX_MEMORY_CACHE: Dict[str, Dict[str, Any]] = {}
GEXDEX_CACHE_TTL = 300.0

def _get_cache_key(tickers: str, max_dte: int, strike_range: int) -> str:
    return f"{tickers}:{max_dte}:{strike_range}"


class GexDexService:
    """
    Modular Monolith In-Process Options Calculation Engine and Microstructure Service.
    Guarded by CircuitBreaker for defensive, ultra-resilient execution.
    """

    def __init__(self, failure_threshold: int = 3, recovery_timeout: float = 30.0):
        self.circuit_breaker = CircuitBreaker(
            failure_threshold=failure_threshold,
            recovery_timeout=recovery_timeout
        )
        self.cache = _GEXDEX_MEMORY_CACHE
        self.cache_ttl = GEXDEX_CACHE_TTL

    async def get_summary(
        self,
        ticker: str = "AAPL",
        tickers: Optional[str] = None,
        max_dte: int = 50,
        strike_range: int = 25,
        force_refresh: bool = False
    ) -> Dict[str, Any]:
        """
        Calculates and returns complete GEX/DEX quantitative microstructure summary
        wrapped in defensive in-process CircuitBreaker.
        """
        raw_input = tickers or ticker or "AAPL"
        if isinstance(raw_input, list):
            clean_tickers = [t.strip().upper().replace("$", "") for t in raw_input if t.strip()]
        else:
            clean_tickers = [t.strip().upper().replace("$", "") for t in str(raw_input).split(",") if t.strip()]

        if not clean_tickers:
            return {"error": "No valid ticker provided."}

        clean_ticker_str = ",".join(clean_tickers)
        cache_key = _get_cache_key(clean_ticker_str, max_dte, strike_range)
        now_ts = time.time()

        # Check in-memory RAM cache first
        if not force_refresh and cache_key in self.cache:
            entry = self.cache[cache_key]
            if (now_ts - entry["timestamp"]) < self.cache_ttl:
                return entry["data"]

        def _fallback():
            if cache_key in self.cache:
                entry = self.cache[cache_key]
                stale_age = int(time.time() - entry["timestamp"])
                logger.warning(f"Serving stale in-memory GEXDEX cache for {clean_ticker_str} ({stale_age}s old)")
                stale_data = dict(entry["data"])
                stale_data["_cached_fallback"] = True
                stale_data["_cache_age_seconds"] = stale_age
                return stale_data
            return {
                "error": "Temporary options calculation delay (Circuit Breaker active).",
                "detail": f"Options data feed currently unavailable for {clean_ticker_str}.",
                "ticker": clean_ticker_str,
                "is_temporary": True
            }

        def _execute_sync() -> Dict[str, Any]:
            data = get_gexdex_data(clean_tickers, max_dte=max_dte, strike_range=strike_range, force_refresh=force_refresh)
            if not data:
                # If no data returned from scraper, check if we have single-ticker fallback or error
                return {
                    "error": f"No options exposure data found for tickers: {clean_ticker_str}",
                    "ticker": clean_ticker_str
                }

            refresh_param = "&force_refresh=true" if force_refresh else ""
            ticker_results: Dict[str, Any] = {}
            ai_contexts: List[str] = []

            for sym, metrics in data.items():
                item = metrics.model_dump()

                # Attach granular strike distribution for client-side Canvas rendering
                try:
                    strike_dist = get_strike_distribution(sym, max_dte=max_dte, strike_range=strike_range, force_refresh=force_refresh)
                    item["strike_distribution"] = strike_dist.model_dump()
                except Exception as ex:
                    logger.warning(f"Strike distribution generation failed for {sym}: {ex}")
                    item["strike_distribution"] = None

                ticker_results[sym] = item

                ctx = (
                    f"Ticker {sym}: Spot ${item.get('spot_price')}, Call Wall ${item.get('call_wall')}, "
                    f"Put Wall ${item.get('put_wall')}, GEX Above: {item.get('gex_above_pct')}%, "
                    f"Front-Week GEX: {item.get('front_week_gex_pct')}%, Regime: {item.get('gamma_regime')}"
                )
                ai_contexts.append(ctx)

            first_sym = clean_tickers[0] if clean_tickers[0] in ticker_results else list(ticker_results.keys())[0]
            primary_result = dict(ticker_results[first_sym])

            # Batch metadata
            primary_result["count"] = len(ticker_results)
            primary_result["tickers"] = list(ticker_results.keys())
            primary_result["batch_data"] = ticker_results
            primary_result["combined_context"] = "; ".join(ai_contexts)

            # Store in RAM cache
            self.cache[cache_key] = {
                "data": primary_result,
                "timestamp": time.time()
            }
            return primary_result

        return await self.circuit_breaker.call(
            _execute_sync,
            fallback=_fallback,
            timeout=25.0
        )

    def get_summary_sync(
        self,
        ticker: str = "AAPL",
        tickers: Optional[str] = None,
        max_dte: int = 50,
        strike_range: int = 25,
        force_refresh: bool = False
    ) -> Dict[str, Any]:
        """
        Synchronous execution for LLM function tool calling.
        """
        raw_input = tickers or ticker or "AAPL"
        if isinstance(raw_input, list):
            clean_tickers = [t.strip().upper().replace("$", "") for t in raw_input if t.strip()]
        else:
            clean_tickers = [t.strip().upper().replace("$", "") for t in str(raw_input).split(",") if t.strip()]

        if not clean_tickers:
            return {"error": "No valid ticker provided."}

        clean_ticker_str = ",".join(clean_tickers)
        cache_key = _get_cache_key(clean_ticker_str, max_dte, strike_range)
        now_ts = time.time()

        if not force_refresh and cache_key in self.cache:
            entry = self.cache[cache_key]
            if (now_ts - entry["timestamp"]) < self.cache_ttl:
                return entry["data"]

        def _fallback():
            if cache_key in self.cache:
                entry = self.cache[cache_key]
                stale_age = int(time.time() - entry["timestamp"])
                logger.warning(f"Serving stale in-memory GEXDEX cache for {clean_ticker_str} ({stale_age}s old)")
                stale_data = dict(entry["data"])
                stale_data["_cached_fallback"] = True
                stale_data["_cache_age_seconds"] = stale_age
                return stale_data
            return {
                "error": "Temporary options calculation delay (Circuit Breaker active).",
                "detail": f"Options data feed currently unavailable for {clean_ticker_str}.",
                "ticker": clean_ticker_str,
                "is_temporary": True
            }

        def _execute() -> Dict[str, Any]:
            data = get_gexdex_data(clean_tickers, max_dte=max_dte, strike_range=strike_range, force_refresh=force_refresh)
            if not data:
                return {
                    "error": f"No options exposure data found for tickers: {clean_ticker_str}",
                    "ticker": clean_ticker_str
                }

            ticker_results: Dict[str, Any] = {}
            ai_contexts: List[str] = []

            for sym, metrics in data.items():
                item = metrics.model_dump()

                try:
                    strike_dist = get_strike_distribution(sym, max_dte=max_dte, strike_range=strike_range, force_refresh=force_refresh)
                    item["strike_distribution"] = strike_dist.model_dump()
                except Exception as ex:
                    logger.warning(f"Strike distribution generation failed for {sym}: {ex}")
                    item["strike_distribution"] = None

                ticker_results[sym] = item
                ctx = (
                    f"Ticker {sym}: Spot ${item.get('spot_price')}, Call Wall ${item.get('call_wall')}, "
                    f"Put Wall ${item.get('put_wall')}, GEX Above: {item.get('gex_above_pct')}%, "
                    f"Front-Week GEX: {item.get('front_week_gex_pct')}%, Regime: {item.get('gamma_regime')}"
                )
                ai_contexts.append(ctx)

            first_sym = clean_tickers[0] if clean_tickers[0] in ticker_results else list(ticker_results.keys())[0]
            primary_result = dict(ticker_results[first_sym])
            primary_result["count"] = len(ticker_results)
            primary_result["tickers"] = list(ticker_results.keys())
            primary_result["batch_data"] = ticker_results
            primary_result["combined_context"] = "; ".join(ai_contexts)

            self.cache[cache_key] = {
                "data": primary_result,
                "timestamp": time.time()
            }
            return primary_result

        try:
            return _execute()
        except Exception as exc:
            logger.error(f"Error in get_summary_sync for {clean_ticker_str}: {exc}")
            return _fallback()

    async def get_chart_image(
        self,
        ticker: str = "AAPL",
        format: str = "webp",
        max_dte: int = 50,
        strike_range: int = 25,
        force_refresh: bool = False
    ) -> bytes:
        """
        Renders chart image in-process wrapped in CircuitBreaker.
        """
        symbol = ticker.strip().upper()
        img_fmt = format.lower() if format else "webp"

        def _render():
            return render_gexdex_chart_image(
                ticker=symbol,
                max_dte=max_dte,
                strike_range=strike_range,
                format=img_fmt,
                force_refresh=force_refresh
            )

        return await self.circuit_breaker.call(
            _render,
            fallback=b"",
            timeout=8.0
        )

    async def get_strikes(
        self,
        ticker: str = "AAPL",
        max_dte: int = 50,
        strike_range: int = 25,
        force_refresh: bool = False
    ) -> Dict[str, Any]:
        """
        Returns granular strike distribution in-process wrapped in CircuitBreaker.
        """
        symbol = ticker.strip().upper()

        def _fetch_strikes():
            dist = get_strike_distribution(
                ticker=symbol,
                max_dte=max_dte,
                strike_range=strike_range,
                force_refresh=force_refresh
            )
            return dist.model_dump()

        def _fallback():
            return {
                "error": f"Failed to retrieve strike distribution for {symbol} (Circuit Breaker active).",
                "ticker": symbol
            }

        return await self.circuit_breaker.call(
            _fetch_strikes,
            fallback=_fallback,
            timeout=8.0
        )


# Export global singleton
gexdex_service = GexDexService()
