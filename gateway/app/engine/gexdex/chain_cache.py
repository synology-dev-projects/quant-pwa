import logging
from datetime import datetime, time as dtime, timezone
from typing import Any, List, Optional

import pandas as pd
import pytz

from app.engine.gexdex.schemas import StrikeDistributionResponse

logger = logging.getLogger('quant.engine.gexdex.cache')
NY_TZ = pytz.timezone('America/New_York')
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



def _is_rth_options_open() -> bool:
    """Returns True during US Regular Trading Hours (Mon-Fri 9:30 AM - 4:00 PM ET)."""
    try:
        from app.core.temporal import get_market_status
        return bool(get_market_status().get("is_live_trading", False))
    except Exception:
        return False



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


