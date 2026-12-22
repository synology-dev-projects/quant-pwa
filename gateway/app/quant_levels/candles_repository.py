import logging
import time as time_module
from datetime import date, datetime, time, timedelta
from typing import Dict, List, Optional, Tuple
from zoneinfo import ZoneInfo

import httpx

from app.quant_levels.schemas import CandlestickBar

logger = logging.getLogger("quant.quant_levels.candles")

_CANDLES_CACHE: Dict[str, Tuple[float, List[CandlestickBar]]] = {}


def _compute_candle_session_metrics(bars: List[CandlestickBar]) -> Dict[str, Optional[float]]:
    if not bars:
        return {
            "session_open": None,
            "session_close": None,
            "session_high": None,
            "session_low": None,
            "session_change_pts": None,
            "session_change_pct": None,
        }
    s_open = bars[0].open
    s_close = bars[-1].close
    s_high = max(b.high for b in bars)
    s_low = min(b.low for b in bars)
    s_pts = round(s_close - s_open, 2)
    s_pct = round((s_pts / s_open) * 100, 2) if s_open else 0.0
    return {
        "session_open": s_open,
        "session_close": s_close,
        "session_high": s_high,
        "session_low": s_low,
        "session_change_pts": s_pts,
        "session_change_pct": s_pct,
    }


async def _get_candles_bars(target_date: date) -> List[CandlestickBar]:
    clean_ticker = "SPX"
    target_str = target_date.strftime("%Y-%m-%d")
    cache_key = f"{clean_ticker}_{target_str}"
    eastern = ZoneInfo("America/New_York")
    now_eastern = datetime.now(eastern)

    is_today = target_date >= now_eastern.date()
    ttl = 30.0 if is_today else 86400.0

    if cache_key in _CANDLES_CACHE:
        cached_time, cached_bars = _CANDLES_CACHE[cache_key]
        if time_module.time() - cached_time < ttl:
            return cached_bars

    dt_start = datetime(target_date.year, target_date.month, target_date.day, 9, 30, tzinfo=eastern)
    dt_end = datetime(target_date.year, target_date.month, target_date.day, 16, 15, tzinfo=eastern)
    p1 = int(dt_start.timestamp()) - 300
    p2 = int(dt_end.timestamp()) + 300
    url = f"https://query1.finance.yahoo.com/v8/finance/chart/%5EGSPC?period1={p1}&period2={p2}&interval=5m"
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
        "Accept": "application/json",
    }
    bars: List[CandlestickBar] = []
    try:
        async with httpx.AsyncClient(timeout=3.5) as client:
            resp = await client.get(url, headers=headers)
            if resp.status_code == 200:
                data = resp.json()
                results = data.get("chart", {}).get("result", [])
                if results:
                    res0 = results[0]
                    timestamps = res0.get("timestamp", [])
                    indicators = res0.get("indicators", {}).get("quote", [{}])[0]
                    opens = indicators.get("open", [])
                    highs = indicators.get("high", [])
                    lows = indicators.get("low", [])
                    closes = indicators.get("close", [])
                    volumes = indicators.get("volume", [])

                    for i, ts in enumerate(timestamps):
                        if i >= len(opens) or i >= len(highs) or i >= len(lows) or i >= len(closes):
                            break
                        o, h, l, c = opens[i], highs[i], lows[i], closes[i]
                        if o is None or h is None or l is None or c is None:
                            continue
                        bar_dt = datetime.fromtimestamp(ts, eastern)
                        if bar_dt.date() != target_date:
                            continue
                        bar_time = bar_dt.time()
                        if bar_time < time(9, 30) or bar_time > time(16, 15):
                            continue
                        vol = int(volumes[i]) if (i < len(volumes) and volumes[i] is not None) else 0
                        bars.append(
                            CandlestickBar(
                                timestamp=ts,
                                datetime=bar_dt.strftime("%H:%M"),
                                open=round(float(o), 2),
                                high=round(float(h), 2),
                                low=round(float(l), 2),
                                close=round(float(c), 2),
                                volume=vol,
                            )
                        )
    except (httpx.TimeoutException, httpx.RequestError) as ex:
        logger.warning(f"Timeout or request error fetching Yahoo Finance candles for {target_str}: {ex}")

    _CANDLES_CACHE[cache_key] = (time_module.time(), bars)
    return bars


async def _get_session_close(target_date: date) -> Optional[float]:
    try:
        bars = await _get_candles_bars(target_date)
        if bars:
            return bars[-1].close
    except Exception as ex:
        logger.warning(f"Error getting 5m candles for session close on {target_date}: {ex}")

    try:
        eastern = ZoneInfo("America/New_York")
        dt_start = datetime(target_date.year, target_date.month, target_date.day, 0, 0, tzinfo=eastern)
        dt_end = dt_start + timedelta(days=1)
        p1 = int(dt_start.timestamp()) - 3600
        p2 = int(dt_end.timestamp()) + 3600
        url = f"https://query1.finance.yahoo.com/v8/finance/chart/%5EGSPC?period1={p1}&period2={p2}&interval=1d"
        headers = {
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
            "Accept": "application/json",
        }
        async with httpx.AsyncClient(timeout=6.0) as client:
            resp = await client.get(url, headers=headers)
            if resp.status_code == 200:
                data = resp.json()
                results = data.get("chart", {}).get("result", [])
                if results:
                    closes = results[0].get("indicators", {}).get("quote", [{}])[0].get("close", [])
                    valid_closes = [c for c in closes if c is not None]
                    if valid_closes:
                        return round(float(valid_closes[-1]), 2)
    except Exception as ex:
        logger.warning(f"Fallback 1d close fetch failed for {target_date}: {ex}")

    return None
