import logging
import sys
from pathlib import Path
from unittest.mock import MagicMock, patch
import pandas as pd
import pytest

GATEWAY_DIR = Path(__file__).resolve().parent.parent
FLEET_ROOT = GATEWAY_DIR.parent.parent
for p in (str(GATEWAY_DIR), str(FLEET_ROOT / "common-lib")):
    if p not in sys.path:
        sys.path.insert(0, p)

from app.engine.service import get_ibkr_strike_distribution, _IBKR_STRIKE_CACHE


def test_reproduce_cboe_403_logs_warning():
    """
    REPRODUCTION TEST 1: CBOE HTTP 403 must log at WARNING (visible in /api/diagnostics/logs),
    not DEBUG (silently dropped by INFO-level logger).
    """
    import common_lib.connectors.cboe_oi as cboe_oi

    if hasattr(cboe_oi, "_CBOE_BLOCKED_UNTIL"):
        cboe_oi._CBOE_BLOCKED_UNTIL = 0.0

    mock_resp = MagicMock()
    mock_resp.status_code = 403

    with patch("common_lib.connectors.cboe_oi.requests.get", return_value=mock_resp):
        with patch.object(cboe_oi.logger, "warning") as mock_warn:
            res = cboe_oi.fetch_cboe_delayed_data("SPY")
            assert res == {}
            assert mock_warn.called, "Expected WARNING log on CBOE HTTP 403, but logger.warning was not called"


def test_reproduce_ibkr_cockpit_fallback_when_cboe_403():
    """
    REPRODUCTION TEST 2: When CBOE returns {} (HTTP 403), get_ibkr_strike_distribution
    must fall back to IBKR Gateway (60 DTE) instead of returning IBKR_NO_CHAIN_DATA.
    """
    _IBKR_STRIKE_CACHE.clear()

    mock_payload = {
        "ticker": "SPY",
        "spot_price": 600.0,
        "call_wall": 610.0,
        "put_wall": 590.0,
        "zero_gex_level": 598.0,
        "gamma_centroid": 600.0,
        "call_put_ratio": 1.25,
        "gamma_regime": "Positive (Long Gamma / Volatility Dampening)",
        "net_gex": 1250000.0,
        "net_dex": 4500000.0,
        "expirations": ["20261218", "20270115"],
        "strikes": [
            {
                "strike": 590.0,
                "call_gex": 100000.0,
                "put_gex": -250000.0,
                "call_dex": 500000.0,
                "put_dex": -800000.0,
                "net_gex": -150000.0,
                "net_dex": -300000.0,
                "expirations": {
                    "20261218": {"call_gex": 100000.0, "put_gex": -250000.0, "call_dex": 500000.0, "put_dex": -800000.0}
                },
            },
            {
                "strike": 610.0,
                "call_gex": 1400000.0,
                "put_gex": 0.0,
                "call_dex": 4800000.0,
                "put_dex": 0.0,
                "net_gex": 1400000.0,
                "net_dex": 4800000.0,
                "expirations": {
                    "20270115": {"call_gex": 1400000.0, "put_gex": 0.0, "call_dex": 4800000.0, "put_dex": 0.0}
                },
            },
        ],
    }

    mock_ib = MagicMock()
    mock_ib.isConnected.return_value = True

    mock_ib_async = MagicMock()
    mock_ib_async.IB.return_value = mock_ib

    with patch("common_lib.connectors.cboe_oi.fetch_cboe_delayed_data", return_value={}), \
         patch.dict(sys.modules, {"ib_async": mock_ib_async}), \
         patch("common_lib.extractors.ibkr_gexdex.fetch_gex_dex_payload", return_value=(mock_payload, [])), \
         patch("app.engine.gexdex.ibkr_provider._save_ibkr_chain_cache", return_value=None):
        res = get_ibkr_strike_distribution("SPY", max_dte=60, strike_range=25, force_refresh=True)

    assert res.error_code is None, f"Expected live IBKR fallback, got {res.error_code}: {res.error_message}"
    assert len(res.strikes) == 2
    assert res.spot_price == 600.0
    assert mock_ib.disconnect.called, "IBKR connection must always be disconnected in finally block"


def test_reproduce_after_hours_db_cache_dynamic_bsm():
    """
    REPRODUCTION TEST 3: When both CBOE and IBKR Gateway return empty after hours/weekends,
    get_ibkr_strike_distribution must load persisted chain from ibkr_option_chain_cache and
    recompute Dynamic BSM at live overnight spot.
    """
    _IBKR_STRIKE_CACHE.clear()

    cached_df = pd.DataFrame([
        {"strike": 595.0, "expiration": "20270115", "option_type": "C", "open_interest": 5000.0, "iv": 0.18, "spot_close": 598.0},
        {"strike": 595.0, "expiration": "20270115", "option_type": "P", "open_interest": 4000.0, "iv": 0.19, "spot_close": 598.0},
        {"strike": 605.0, "expiration": "20270115", "option_type": "C", "open_interest": 8000.0, "iv": 0.17, "spot_close": 598.0},
    ])

    with patch("common_lib.connectors.cboe_oi.fetch_cboe_delayed_data", return_value={}), \
         patch("app.engine.gexdex.ibkr_provider._fetch_ibkr_gateway_strike_distribution", return_value=(None, "IBKR offline")), \
         patch("app.engine.gexdex.ibkr_provider._load_ibkr_chain_cache", return_value=(cached_df, 598.0)):
        res = get_ibkr_strike_distribution("SPY", max_dte=60, strike_range=25, force_refresh=True, spot_hint=602.5)

    assert res.error_code is None, f"Expected after-hours DB Dynamic BSM fallback, got {res.error_code}: {res.error_message}"
    assert res.spot_price == 602.5
    assert len(res.strikes) == 2
