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

from app.engine.gexdex.schemas import (
    GexDexTickerMetrics,
    StrikeDetail,
    StrikeDistributionResponse,
)

from app.engine.gexdex.chain_cache import (
    _attach_freshness,
    _compute_cache_freshness,
    _ensure_ibkr_chain_cache_table,
    _get_pg_engine,
    _is_ibkr_chain_cache_valid,
    _is_rth_options_open,
    _load_ibkr_chain_cache,
    _resolve_overnight_spot,
    _save_ibkr_chain_cache,
)
from app.engine.gexdex.tradingedge_provider import CACHE_TTL_SECONDS

_IBKR_STRIKE_CACHE: Dict[str, tuple[float, StrikeDistributionResponse]] = {}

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
