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

from app.engine.gexdex.ibkr_provider import get_ibkr_strike_distribution
from app.engine.gexdex.tradingedge_provider import (
    calculate_metrics_from_raw,
    fetch_raw_data_for_ticker,
    get_gexdex_data,
    get_shared_config,
    get_shared_session,
    get_strike_distribution,
    prewarm_chart_cache,
    render_gexdex_chart_image,
)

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
