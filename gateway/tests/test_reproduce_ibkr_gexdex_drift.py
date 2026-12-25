"""
Reproduction tests for IBKR GEX/DEX stale/off-center cache serving and 25-strike window truncation.
Zero production DB writes; all IBKR Gateway and DB cache calls are mocked.
"""
import inspect
from unittest.mock import patch
import pandas as pd

from app.engine import service
from app.engine.gexdex import ibkr_provider


def _make_cached_chain_df(strikes, spot_close, expiration="20270115", iv=0.45):
    rows = []
    for k in strikes:
        for opt_type in ("C", "P"):
            rows.append({
                "expiration": expiration,
                "strike": float(k),
                "option_type": opt_type,
                "open_interest": 1000.0,
                "iv": iv,
                "spot_close": float(spot_close),
            })
    df = pd.DataFrame(rows)
    df.attrs["captured_age_sec"] = 3600.0
    return df


def _fake_gateway_response(symbol, spot):
    return service.StrikeDistributionResponse(
        ticker=symbol,
        spot_price=spot,
        call_wall=spot,
        put_wall=spot - 5.0,
        zero_gex_level=spot - 1.0,
        gamma_centroid=spot,
        call_put_ratio=1.5,
        gamma_regime="Positive (Long Gamma / Volatility Dampening)",
        net_gex=1000000.0,
        net_dex=500000.0,
        expirations=["20270115"],
        strikes=[
            service.StrikeDetail(
                strike=spot,
                call_gex=500000.0,
                put_gex=-200000.0,
                call_dex=300000.0,
                put_dex=-200000.0,
                net_gex=300000.0,
                net_dex=100000.0,
            )
        ],
        updated_at="2026-12-18T21:00:00+00:00",
        is_fallback=False,
    )


def test_offcenter_stale_db_cache_bypasses_to_gateway_offhours():
    """
    Reproduces NVDA/ANT bug: cached strikes $108-$140 (spot_close=127.53) evaluated
    at live spot_hint=141.22 (above max cached strike) MUST NOT serve the stale DB cache.
    """
    service._IBKR_STRIKE_CACHE.clear()
    stale_strikes = list(range(108, 141))  # max strike 140 < spot_hint 141.22
    stale_df = _make_cached_chain_df(stale_strikes, spot_close=127.53)
    fresh_resp = _fake_gateway_response("NVDA", 141.22)

    with (
        patch("common_lib.connectors.cboe_oi.fetch_cboe_delayed_data", return_value={}),
        patch.object(ibkr_provider, "_is_rth_options_open", return_value=False),
        patch.object(ibkr_provider, "_load_ibkr_chain_cache", return_value=(stale_df, 127.53)),
        patch.object(ibkr_provider, "_resolve_overnight_spot", return_value=141.22),
        patch.object(ibkr_provider, "_fetch_ibkr_gateway_strike_distribution", return_value=(fresh_resp, None)) as mock_gw,
    ):
        result = service.get_ibkr_strike_distribution("NVDA", max_dte=60, force_refresh=False, spot_hint=141.22)

    assert mock_gw.called, "Expected off-center stale DB cache to bypass to live IBKR Gateway!"
    assert result.call_wall == 141.22


def test_offcenter_stale_db_cache_bypasses_to_gateway_rth():
    """
    Same off-center check during RTH SWR path: must not serve stale off-center cache.
    """
    service._IBKR_STRIKE_CACHE.clear()
    stale_strikes = list(range(111, 136))  # max strike 135 < spot_hint 155.07 (ANT)
    stale_df = _make_cached_chain_df(stale_strikes, spot_close=123.49)
    fresh_resp = _fake_gateway_response("ANT", 155.07)

    with (
        patch("common_lib.connectors.cboe_oi.fetch_cboe_delayed_data", return_value={}),
        patch.object(ibkr_provider, "_is_rth_options_open", return_value=True),
        patch.object(ibkr_provider, "_load_ibkr_chain_cache", return_value=(stale_df, 123.49)),
        patch.object(ibkr_provider, "_resolve_overnight_spot", return_value=155.07),
        patch.object(ibkr_provider, "_fetch_ibkr_gateway_strike_distribution", return_value=(fresh_resp, None)) as mock_gw,
    ):
        result = service.get_ibkr_strike_distribution("ANT", max_dte=60, force_refresh=False, spot_hint=155.07)

    assert mock_gw.called, "Expected RTH SWR to bypass off-center stale DB cache!"
    assert result.spot_price == 155.07


def test_centered_db_cache_is_still_served_without_gateway_hit():
    """
    Valid, centered cache (spot_close=140.50, spot_hint=141.22, strikes $126-$156)
    MUST stay on the <50ms DB cache fast path.
    """
    service._IBKR_STRIKE_CACHE.clear()
    centered_strikes = list(range(126, 157))
    centered_df = _make_cached_chain_df(centered_strikes, spot_close=140.50)

    with (
        patch("common_lib.connectors.cboe_oi.fetch_cboe_delayed_data", return_value={}),
        patch.object(ibkr_provider, "_is_rth_options_open", return_value=False),
        patch.object(ibkr_provider, "_load_ibkr_chain_cache", return_value=(centered_df, 140.50)),
        patch.object(ibkr_provider, "_resolve_overnight_spot", return_value=141.22),
        patch.object(ibkr_provider, "_fetch_ibkr_gateway_strike_distribution") as mock_gw,
    ):
        result = service.get_ibkr_strike_distribution("NVDA", max_dte=60, force_refresh=False, spot_hint=141.22)

    assert not mock_gw.called, "Valid centered cache should be served from DB without hitting IBKR Gateway."
    assert len(result.strikes) > 0


def test_strike_range_default_is_31_for_plus_minus_15_parity():
    """
    Trading Edge uses +/-15 strikes (31 strikes). Both get_ibkr_strike_distribution
    and fetch_gex_dex_payload should default to 31 strikes.
    """
    sig_svc = inspect.signature(service.get_ibkr_strike_distribution)
    assert sig_svc.parameters["strike_range"].default == 31, (
        f"Expected get_ibkr_strike_distribution default strike_range=31, got {sig_svc.parameters['strike_range'].default}"
    )

    from common_lib.extractors.ibkr_gexdex import fetch_gex_dex_payload
    sig_ext = inspect.signature(fetch_gex_dex_payload)
    assert "num_strikes" in sig_ext.parameters and sig_ext.parameters["num_strikes"].default == 31, (
        "Expected fetch_gex_dex_payload to accept num_strikes defaulting to 31"
    )


def test_rth_over_1h_stale_cache_bypasses_to_gateway():
    """During RTH, a centered cache older than 3600s MUST bypass SWR and pull live from IBKR."""
    service._IBKR_STRIKE_CACHE.clear()
    centered_df = _make_cached_chain_df(list(range(126, 157)), spot_close=140.50)
    centered_df.attrs["captured_age_sec"] = 3700.0  # > 1 hour
    fresh_resp = _fake_gateway_response("NVDA", 141.22)

    with (
        patch("common_lib.connectors.cboe_oi.fetch_cboe_delayed_data", return_value={}),
        patch.object(ibkr_provider, "_is_rth_options_open", return_value=True),
        patch.object(ibkr_provider, "_load_ibkr_chain_cache", return_value=(centered_df, 140.50)),
        patch.object(ibkr_provider, "_resolve_overnight_spot", return_value=141.22),
        patch.object(ibkr_provider, "_fetch_ibkr_gateway_strike_distribution", return_value=(fresh_resp, None)) as mock_gw,
    ):
        result = service.get_ibkr_strike_distribution("NVDA", max_dte=60, force_refresh=False, spot_hint=141.22)

    assert mock_gw.called, "Expected >1h stale RTH cache to bypass directly to live IBKR Gateway."
    assert result.is_stale is False


def test_fallback_marks_is_stale_and_age_when_gateway_down():
    """When IBKR Gateway is unreachable and fallback serves a >1h old RTH cache, is_stale must be True."""
    service._IBKR_STRIKE_CACHE.clear()
    stale_df = _make_cached_chain_df(list(range(126, 157)), spot_close=140.50)
    stale_df.attrs["captured_age_sec"] = 7200.0  # 2 hours

    with (
        patch("common_lib.connectors.cboe_oi.fetch_cboe_delayed_data", return_value={}),
        patch.object(ibkr_provider, "_is_rth_options_open", return_value=True),
        patch.object(ibkr_provider, "_load_ibkr_chain_cache", return_value=(stale_df, 140.50)),
        patch.object(ibkr_provider, "_resolve_overnight_spot", return_value=141.22),
        patch.object(ibkr_provider, "_fetch_ibkr_gateway_strike_distribution", return_value=(None, "offline")),
    ):
        result = service.get_ibkr_strike_distribution("NVDA", max_dte=60, force_refresh=False, spot_hint=141.22)

    assert result.is_stale is True
    assert result.cache_age_seconds is not None and result.cache_age_seconds >= 7200


def test_ibkr_watchdog_alerts_after_5_failures_and_recovers():
    """Watchdog sends one deduplicated ntfy alert after 5 failures and one recovery ping."""
    from app.engine.ibkr_cache_warmer import IBKRCacheWarmer

    warmer = IBKRCacheWarmer()
    alerts = []

    def fake_ntfy(title, message, priority=4, tags="warning"):
        alerts.append((title, priority))
        return True

    with patch("app.engine.ibkr_cache_warmer._send_watchdog_ntfy", side_effect=fake_ntfy):
        with patch("app.engine.ibkr_cache_warmer._probe_ibkr_port", return_value=False):
            for _ in range(4):
                assert warmer.check_ibkr_health("127.0.0.1", 4001) is False
            assert len(alerts) == 0, "Should not alert before 5 consecutive failures"
            assert warmer.check_ibkr_health("127.0.0.1", 4001) is False
            assert len(alerts) == 1 and "Offline" in alerts[0][0]
            # 6th failure should be deduplicated
            assert warmer.check_ibkr_health("127.0.0.1", 4001) is False
            assert len(alerts) == 1

        with patch("app.engine.ibkr_cache_warmer._probe_ibkr_port", return_value=True):
            assert warmer.check_ibkr_health("127.0.0.1", 4001) is True
            assert len(alerts) == 2 and "Recovered" in alerts[1][0]
            # Subsequent healthy checks emit no duplicate recovery alerts
            assert warmer.check_ibkr_health("127.0.0.1", 4001) is True
            assert len(alerts) == 2
