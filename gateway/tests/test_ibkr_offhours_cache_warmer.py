import asyncio
import sys
from datetime import datetime
from pathlib import Path
from unittest.mock import MagicMock, patch
import pandas as pd
import pytz

GATEWAY_DIR = Path(__file__).resolve().parent.parent
FLEET_ROOT = GATEWAY_DIR.parent.parent
for p in (str(GATEWAY_DIR), str(FLEET_ROOT / "common-lib")):
    if p not in sys.path:
        sys.path.insert(0, p)

from app.engine.service import get_ibkr_strike_distribution, _IBKR_STRIKE_CACHE
from app.engine.ibkr_cache_warmer import IBKRCacheWarmer

NY_TZ = pytz.timezone("America/New_York")


def _sample_cached_df():
    return pd.DataFrame([
        {"strike": 595.0, "expiration": "20270115", "option_type": "C", "open_interest": 5000.0, "iv": 0.22, "spot_close": 598.0},
        {"strike": 595.0, "expiration": "20270115", "option_type": "P", "open_interest": 4000.0, "iv": 0.23, "spot_close": 598.0},
        {"strike": 605.0, "expiration": "20270115", "option_type": "C", "open_interest": 8000.0, "iv": 0.21, "spot_close": 598.0},
    ])


def test_offhours_prefers_db_cache_over_live_ibkr():
    """Outside RTH, get_ibkr_strike_distribution must serve from DB cache without touching IBKR socket."""
    _IBKR_STRIKE_CACHE.clear()
    mock_ibkr_live = MagicMock()

    with patch("common_lib.connectors.cboe_oi.fetch_cboe_delayed_data", return_value={}), \
         patch("app.engine.gexdex.ibkr_provider._is_rth_options_open", return_value=False), \
         patch("app.engine.gexdex.ibkr_provider._load_ibkr_chain_cache", return_value=(_sample_cached_df(), 598.0)), \
         patch("app.engine.gexdex.ibkr_provider._fetch_ibkr_gateway_strike_distribution", mock_ibkr_live):
        res = get_ibkr_strike_distribution("SPY", max_dte=60, strike_range=25, force_refresh=False, spot_hint=602.0)

    assert res.error_code is None
    assert res.spot_price == 602.0
    assert len(res.strikes) == 2
    assert not mock_ibkr_live.called, "Off-hours query should serve from DB cache without calling live IBKR"


def test_rth_uses_live_ibkr_first():
    """During RTH, get_ibkr_strike_distribution must query live IBKR before DB cache."""
    _IBKR_STRIKE_CACHE.clear()
    fake_live = MagicMock(error_code=None, strikes=[MagicMock()], spot_price=600.0)

    with patch("common_lib.connectors.cboe_oi.fetch_cboe_delayed_data", return_value={}), \
         patch("app.engine.gexdex.ibkr_provider._is_rth_options_open", return_value=True), \
         patch("app.engine.gexdex.ibkr_provider._fetch_ibkr_gateway_strike_distribution", return_value=(fake_live, None)) as mock_live, \
         patch("app.engine.gexdex.ibkr_provider._load_ibkr_chain_cache", return_value=(None, None)) as mock_db:
        res = get_ibkr_strike_distribution("SPY", max_dte=60, strike_range=25, force_refresh=False)

    assert res is fake_live
    assert mock_live.called, "RTH must fetch live IBKR Gateway when DB cache is empty"
    assert mock_db.called, "RTH SWR checks DB cache before hitting live IBKR Gateway"


def test_warmer_window_and_once_per_day_guard():
    """IBKRCacheWarmer triggers only once during 15:50-15:58 ET on weekdays and warms watchlist + core tickers."""
    warmer = IBKRCacheWarmer()
    warmer.start()

    # Monday 15:52 ET -> should warm
    mon_352pm = NY_TZ.localize(datetime(2026, 12, 14, 15, 52, 0))
    # Monday 14:00 ET -> too early
    mon_2pm = NY_TZ.localize(datetime(2026, 12, 14, 14, 0, 0))
    # Saturday 15:52 ET -> weekend
    sat_352pm = NY_TZ.localize(datetime(2026, 12, 12, 15, 52, 0))

    assert warmer.should_warm_now(mon_2pm) is False
    assert warmer.should_warm_now(sat_352pm) is False
    assert warmer.should_warm_now(mon_352pm) is True

    fake_res = MagicMock(error_code=None, strikes=[MagicMock()], spot_price=100.0)
    with patch("app.engine.ibkr_cache_warmer._get_watchlist_and_core_tickers", return_value=["SPY", "GLXY"]), \
         patch("app.engine.service.get_ibkr_strike_distribution", return_value=fake_res) as mock_fetch:
        warmed = asyncio.run(warmer.warm_once(mon_352pm))

    assert warmed == 2
    assert mock_fetch.call_count == 2
    # Must not run a second time on the same trading day
    assert warmer.should_warm_now(mon_352pm) is False
