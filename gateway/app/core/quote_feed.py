"""
gateway/app/core/quote_feed.py - Real-Time Free Spot Price & Quote Engine
Provides async batch quote retrieval with 4-second in-memory caching.
Zero external API keys or subscriptions required.
"""

import asyncio
import logging
import time
from datetime import datetime, timezone
from typing import Dict, List, Any, Optional, Tuple
import httpx
from pydantic import BaseModel, Field
from app.core.metrics import CACHE_HITS, CACHE_MISSES

logger = logging.getLogger("quant.gateway.quotes")

_QUOTE_CACHE: Dict[str, Tuple[float, Dict[str, Any]]] = {}
CACHE_TTL = 4.0


class QuoteItem(BaseModel):
    ticker: str
    price: float
    change: float = 0.0
    change_pct: float = 0.0
    prev_close: Optional[float] = None
    day_high: Optional[float] = None
    day_low: Optional[float] = None
    ext_session: Optional[str] = None
    ext_price: Optional[float] = None
    ext_change: Optional[float] = None
    ext_change_pct: Optional[float] = None
    updated_at: str
    is_stale: bool = False


class WatchlistQuotesResponse(BaseModel):
    watchlist_id: str
    updated_at: str
    quotes: Dict[str, QuoteItem] = Field(default_factory=dict)


def extract_extended_hours_quote(
    meta: Dict[str, Any],
    timestamps: List[int],
    closes: List[Any],
    now_ts: Optional[float] = None,
) -> Dict[str, Any]:
    """Extract Pre-Market ('PRE') or After-Hours ('POST') quote when outside RTH."""
    empty = {
        "ext_session": None,
        "ext_price": None,
        "ext_change": None,
        "ext_change_pct": None,
    }
    if not meta or not timestamps or not closes:
        return empty

    ctp = meta.get("currentTradingPeriod") or {}
    pre = ctp.get("pre") or {}
    regular = ctp.get("regular") or {}
    post = ctp.get("post") or {}

    reg_start = regular.get("start")
    reg_end = regular.get("end")
    pre_start = pre.get("start")
    post_end = post.get("end")

    if reg_start is None or reg_end is None:
        return empty

    ts_now = time.time() if now_ts is None else now_ts

    # Hide extended-hours badge during active Regular Trading Hours
    if reg_start <= ts_now < reg_end:
        return empty

    if pre_start is not None and pre_start <= ts_now < reg_start:
        ext_session = "PRE"
        start_bound = pre_start
        end_bound = reg_start
        end_inclusive = False
    else:
        ext_session = "POST"
        start_bound = reg_end
        end_bound = post_end
        end_inclusive = True

    ext_price_raw: Optional[float] = None
    limit = min(len(timestamps), len(closes))
    for i in range(limit - 1, -1, -1):
        ts = timestamps[i]
        c = closes[i]
        if ts is None or c is None:
            continue
        if ts < start_bound:
            break
        if end_bound is not None:
            if end_inclusive and ts > end_bound:
                continue
            if not end_inclusive and ts >= end_bound:
                continue
        ext_price_raw = float(c)
        break

    if ext_price_raw is None:
        return empty

    ref_raw = meta.get("regularMarketPrice") or meta.get("previousClose") or meta.get("chartPreviousClose")
    ref_float = float(ref_raw) if ref_raw else ext_price_raw
    ext_change = round(ext_price_raw - ref_float, 2)
    ext_change_pct = round(((ext_price_raw - ref_float) / ref_float) * 100.0, 2) if ref_float > 0 else 0.0

    return {
        "ext_session": ext_session,
        "ext_price": round(ext_price_raw, 2),
        "ext_change": ext_change,
        "ext_change_pct": ext_change_pct,
    }


def clear_quote_cache() -> None:
    global _QUOTE_CACHE
    _QUOTE_CACHE.clear()


_YAHOO_SYMBOL_MAP: Dict[str, str] = {
    "SPX": "^GSPC",
}


async def fetch_single_quote(client: httpx.AsyncClient, ticker: str) -> Optional[Dict[str, Any]]:
    clean_sym = ticker.strip().upper().replace("$", "")
    yahoo_sym = _YAHOO_SYMBOL_MAP.get(clean_sym, clean_sym)
    url = f"https://query1.finance.yahoo.com/v8/finance/chart/{yahoo_sym}?range=1d&interval=1m&includePrePost=true"
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
        "Accept": "application/json"
    }
    try:
        resp = await client.get(url, headers=headers, timeout=3.5)
        if resp.status_code != 200:
            logger.warning(f"[QuoteFeed] Failed to fetch quote for {clean_sym}: HTTP {resp.status_code}")
            return None

        data = resp.json()
        result = data.get("chart", {}).get("result", [])
        if not result:
            return None

        res0 = result[0]
        meta = res0.get("meta", {})
        timestamps = res0.get("timestamp") or []
        closes = (res0.get("indicators", {}).get("quote") or [{}])[0].get("close") or []
        price = meta.get("regularMarketPrice") or meta.get("chartPreviousClose")
        prev_close = meta.get("previousClose") or meta.get("chartPreviousClose") or price

        if price is None:
            return None

        p_float = float(price)
        prev_float = float(prev_close) if prev_close else p_float
        change = round(p_float - prev_float, 4)
        change_pct = round((change / prev_float) * 100, 2) if prev_float > 0 else 0.0

        ext_info = extract_extended_hours_quote(meta, timestamps, closes)
        now_iso = datetime.now(timezone.utc).isoformat()
        return {
            "ticker": clean_sym,
            "price": round(p_float, 2),
            "change": round(change, 2),
            "change_pct": round(change_pct, 2),
            "prev_close": round(prev_float, 2) if prev_float else None,
            "day_high": round(float(meta["regularMarketDayHigh"]), 2) if meta.get("regularMarketDayHigh") is not None else None,
            "day_low": round(float(meta["regularMarketDayLow"]), 2) if meta.get("regularMarketDayLow") is not None else None,
            **ext_info,
            "updated_at": now_iso,
            "is_stale": False
        }
    except Exception as ex:
        logger.warning(f"[QuoteFeed] Exception fetching quote for {clean_sym}: {ex}")
        return None


async def get_batch_quotes(tickers: List[str]) -> Dict[str, Dict[str, Any]]:
    clean_tickers = list(dict.fromkeys([t.strip().upper() for t in tickers if t.strip()]))
    now = time.time()
    quotes: Dict[str, Dict[str, Any]] = {}
    missing: List[str] = []

    for t in clean_tickers:
        if t in _QUOTE_CACHE:
            ts, item = _QUOTE_CACHE[t]
            if now - ts < CACHE_TTL:
                quotes[t] = item
                CACHE_HITS.labels(cache_name="quote_feed").inc()
                continue
        missing.append(t)

    if missing:
        CACHE_MISSES.labels(cache_name="quote_feed").inc(len(missing))
        async with httpx.AsyncClient(timeout=3.5) as client:
            tasks = [fetch_single_quote(client, t) for t in missing]
            results = await asyncio.gather(*tasks, return_exceptions=True)
            for t, res in zip(missing, results):
                if isinstance(res, dict) and res is not None:
                    _QUOTE_CACHE[t] = (now, res)
                    quotes[t] = res
                elif t in _QUOTE_CACHE:
                    # Serve stale fallback if network blipped
                    _, stale_item = _QUOTE_CACHE[t]
                    stale_copy = dict(stale_item)
                    stale_copy["is_stale"] = True
                    quotes[t] = stale_copy

    return quotes
