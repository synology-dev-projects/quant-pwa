"""
gateway/app/engine/ibkr_cache_warmer.py - Daily 3:50 PM ET Watchlist IBKR Cache Warmer
Snapshots RTH IBKR modelGreeks.impliedVol and OCC Open Interest into TimescaleDB
(ibkr_option_chain_cache) once per trading day before the 4:00 PM ET close so
after-hours and weekend Cockpit queries stay fresh (<50ms) even if the app was never opened.
"""

import asyncio
import logging
import os
import socket
from datetime import date, datetime, time as dtime
from typing import List, Optional
import pytz

logger = logging.getLogger("quant.engine.ibkr_warmer")
NY_TZ = pytz.timezone("America/New_York")

CORE_WARM_TICKERS = ("SPY", "QQQ", "SPX", "NVDA")
WARM_WINDOW_START = dtime(15, 50)
WARM_WINDOW_END = dtime(15, 58)
WATCHDOG_FAILURE_THRESHOLD = 5  # 5 consecutive 60s failures -> alert


IBKR_WIRE_PROBE = b"API\x00\x00\x00\x00\x09v100..176"


def _probe_ibkr_port(host: str, port: int, timeout: float = 2.0) -> bool:
    """Returns True if IBKR Gateway accepts connections and replies to the v100 wire handshake."""
    try:
        with socket.create_connection((host, int(port)), timeout=timeout) as sock:
            sock.settimeout(min(timeout, 1.5))
            sock.sendall(IBKR_WIRE_PROBE)
            data = sock.recv(64)
            return bool(data)
    except OSError:
        return False


def _send_watchdog_ntfy(title: str, message: str, priority: int = 4, tags: str = "warning") -> bool:
    """Dispatches a deduplicated ntfy alert using common_lib if configured."""
    try:
        from common_lib.config.main_config import load_config
        from common_lib.connectors.alerts import resolve_ntfy_endpoint
        from common_lib.connectors.nfty import send_ntfy_notification
        cfg = load_config()
        endpoint = resolve_ntfy_endpoint(cfg)
        topic = os.getenv("NTFY_TOPIC") or getattr(getattr(cfg, "alerts", None), "ntfy_topic", None) or "quant_alerts"
        if not endpoint:
            logger.debug("[IBKRWatchdog] ntfy endpoint not configured; skipping push alert.")
            return False
        send_ntfy_notification(endpoint=endpoint, topic=topic, title=title, message=message, priority=priority, tags=tags)
        return True
    except Exception as exc:
        logger.warning(f"[IBKRWatchdog] Failed sending ntfy alert: {exc}")
        return False


def _get_watchlist_and_core_tickers() -> List[str]:
    """Loads distinct tickers from quant_watchlist_tickers merged with core ETFs."""
    tickers = list(CORE_WARM_TICKERS)
    seen = set(tickers)
    try:
        import sqlalchemy as sa
        from app.engine.service import _get_pg_engine
        engine = _get_pg_engine()
        with engine.connect() as conn:
            rows = conn.execute(sa.text("SELECT DISTINCT ticker FROM quant_watchlist_tickers")).fetchall()
        for row in rows:
            sym = str(row[0]).strip().upper().replace("$", "")
            if sym and sym not in seen:
                seen.add(sym)
                tickers.append(sym)
    except Exception as exc:
        logger.warning(f"[IBKRWarmer] Could not read watchlist tickers (using core defaults): {exc}")
    return tickers


class IBKRCacheWarmer:
    """Background loop that warms ibkr_option_chain_cache once daily at 15:50-15:58 ET."""

    def __init__(self, poll_interval_sec: float = 60.0):
        self.poll_interval_sec = poll_interval_sec
        self._running = False
        self._last_warm_date: Optional[date] = None
        self._consecutive_ibkr_failures: int = 0
        self._ibkr_alert_sent: bool = False
        self._last_ibkr_ok: Optional[bool] = None
        self._last_ibkr_check_at: Optional[str] = None

    def get_ibkr_health_snapshot(self) -> dict:
        """Returns the last cached IBKR Gateway watchdog probe state without blocking."""
        if self._last_ibkr_ok is True:
            status = "ok"
        elif self._last_ibkr_ok is False:
            status = "offline"
        else:
            status = "unknown"
        return {
            "status": status,
            "consecutive_failures": self._consecutive_ibkr_failures,
            "last_checked_at": self._last_ibkr_check_at,
        }

    def check_ibkr_health(self, host: Optional[str] = None, port: Optional[int] = None) -> bool:
        """Probes IBKR Gateway TCP port; sends deduplicated ntfy alert on outage/recovery."""
        try:
            from app.config import settings
            gw_host = host or settings.IBKR_GATEWAY_HOST
            gw_port = int(port or settings.IBKR_GATEWAY_PORT)
        except Exception:
            gw_host = host or os.getenv("IBKR_GATEWAY_HOST", "192.168.1.68")
            gw_port = int(port or os.getenv("IBKR_GATEWAY_PORT", "4001"))

        is_up = _probe_ibkr_port(gw_host, gw_port)
        self._last_ibkr_ok = is_up
        self._last_ibkr_check_at = datetime.now(NY_TZ).isoformat()
        if is_up:
            if self._ibkr_alert_sent:
                logger.info(f"[IBKRWatchdog] IBKR Gateway recovered at {gw_host}:{gw_port}")
                _send_watchdog_ntfy(
                    title="IBKR Gateway Recovered",
                    message=f"IBKR Gateway ({gw_host}:{gw_port}) is back online. Live GEX/DEX resumed.",
                    priority=3,
                    tags="white_check_mark",
                )
            self._consecutive_ibkr_failures = 0
            self._ibkr_alert_sent = False
            return True

        self._consecutive_ibkr_failures += 1
        if self._consecutive_ibkr_failures >= WATCHDOG_FAILURE_THRESHOLD and not self._ibkr_alert_sent:
            logger.warning(f"[IBKRWatchdog] IBKR Gateway offline ({self._consecutive_ibkr_failures} checks) at {gw_host}:{gw_port}")
            _send_watchdog_ntfy(
                title="IBKR Gateway Offline",
                message=f"IBKR Gateway ({gw_host}:{gw_port}) unreachable for {self._consecutive_ibkr_failures}m. Cockpit is falling back to cached chains.",
                priority=4,
                tags="warning,rotating_light",
            )
            self._ibkr_alert_sent = True
        return False

    def start(self) -> None:
        self._running = True

    def stop(self) -> None:
        self._running = False

    def should_warm_now(self, now_ny: Optional[datetime] = None) -> bool:
        from app.core.temporal import get_market_status
        dt = now_ny or datetime.now(NY_TZ)
        if dt.tzinfo is None:
            dt = NY_TZ.localize(dt)
        else:
            dt = dt.astimezone(NY_TZ)
        if self._last_warm_date == dt.date():
            return False
        status = get_market_status(dt)
        if not status.get("is_live_trading", False):
            return False
        return WARM_WINDOW_START <= dt.time() <= WARM_WINDOW_END

    async def warm_once(self, now_ny: Optional[datetime] = None) -> int:
        from app.engine.service import get_ibkr_strike_distribution
        dt = now_ny or datetime.now(NY_TZ)
        if dt.tzinfo is None:
            dt = NY_TZ.localize(dt)
        else:
            dt = dt.astimezone(NY_TZ)
        self._last_warm_date = dt.date()

        tickers = await asyncio.to_thread(_get_watchlist_and_core_tickers)
        logger.info(f"[IBKRWarmer] Starting 3:50 PM ET pre-close IBKR cache warm for {len(tickers)} tickers: {tickers}")
        warmed = 0
        for sym in tickers:
            if not self._running:
                break
            try:
                res = await asyncio.to_thread(get_ibkr_strike_distribution, sym, 60, 25, True)
                if res and not res.error_code and res.strikes:
                    warmed += 1
                    logger.info(f"[IBKRWarmer] Cached {sym}: spot={res.spot_price}, strikes={len(res.strikes)}")
                else:
                    logger.warning(f"[IBKRWarmer] Skipped {sym}: {getattr(res, 'error_message', 'no data')}")
            except Exception as exc:
                logger.warning(f"[IBKRWarmer] Failed warming {sym}: {exc}")
        logger.info(f"[IBKRWarmer] Completed pre-close warm: {warmed}/{len(tickers)} tickers cached.")
        return warmed

    async def run_loop(self) -> None:
        logger.info("[IBKRWarmer] Daily 3:50 PM ET watchlist cache warmer + IBKR Gateway watchdog started.")
        while self._running:
            try:
                await asyncio.to_thread(self.check_ibkr_health)
                if self.should_warm_now():
                    await self.warm_once()
            except asyncio.CancelledError:
                break
            except Exception as exc:
                logger.warning(f"[IBKRWarmer] Loop error: {exc}")
            await asyncio.sleep(self.poll_interval_sec)


ibkr_cache_warmer = IBKRCacheWarmer()
