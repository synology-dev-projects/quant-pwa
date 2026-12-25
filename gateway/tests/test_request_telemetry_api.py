from unittest.mock import patch
from fastapi.testclient import TestClient
import pytest

from app.main import app
from app.core.auth import create_session_token
from app.engine import service
from app.engine.gexdex import ibkr_provider
from app.engine.service import StrikeDistributionResponse
from common_lib.utility.request_telemetry import get_telemetry_store

client = TestClient(app)


@pytest.fixture(autouse=True)
def reset_telemetry_and_cache():
    from common_lib.utility.request_telemetry import get_telemetry_store as _get_store
    store = _get_store()
    store.clear()
    service._IBKR_STRIKE_CACHE.clear()
    ibkr_provider._IBKR_STRIKE_CACHE.clear()
    yield
    _get_store().clear()
    service._IBKR_STRIKE_CACHE.clear()
    ibkr_provider._IBKR_STRIKE_CACHE.clear()


@pytest.fixture
def auth_header():
    token, _ = create_session_token(expires_in_hours=6)
    return {"Authorization": f"Bearer {token}"}


def test_diagnostics_telemetry_requires_auth():
    resp = client.get("/api/diagnostics/telemetry")
    assert resp.status_code == 401


def test_diagnostics_telemetry_returns_window_and_summary(auth_header):
    fake_dist = StrikeDistributionResponse(
        ticker="SPY",
        spot_price=500.0,
        call_wall=505.0,
        put_wall=495.0,
        zero_gex_level=500.0,
        gamma_centroid=500.0,
        call_put_ratio=1.1,
        gamma_regime="Positive",
        net_gex=100.0,
        net_dex=50.0,
        expirations=["2026-12-18"],
        strikes=[],
        updated_at="2026-12-12T00:00:00+00:00",
        is_fallback=False,
    )

    with (
        patch("common_lib.connectors.cboe_oi.fetch_cboe_delayed_data", return_value={}),
        patch.object(ibkr_provider, "_is_rth_options_open", return_value=False),
        patch.object(ibkr_provider, "_try_db_cache_dynamic_bsm", return_value=fake_dist),
    ):
        # 1st call: DB cache hit
        res1 = service.get_ibkr_strike_distribution("SPY", max_dte=60, strike_range=25, force_refresh=False)
        assert res1.ticker == "SPY"
        # 2nd call: in-memory cache hit
        res2 = service.get_ibkr_strike_distribution("SPY", max_dte=60, strike_range=25, force_refresh=False)
        assert res2.ticker == "SPY"

    resp = client.get("/api/diagnostics/telemetry?operation=ibkr_gexdex", headers=auth_header)
    assert resp.status_code == 200
    body = resp.json()
    assert body["window_size"] == 20
    assert body["count"] == 2
    assert body["summary"]["count"] == 2
    assert body["summary"]["sources"] == {"memory_cache": 1, "db_cache": 1}

    # Newest first: memory_cache, then db_cache
    assert body["requests"][0]["source"] == "memory_cache"
    assert "memory_cache_lookup" in body["requests"][0]["stages"]
    assert body["requests"][1]["source"] == "db_cache"
    assert "cboe_fetch" in body["requests"][1]["stages"]
    assert "db_cache_offhours" in body["requests"][1]["stages"]


def test_ibkr_gateway_path_records_telemetry(auth_header):
    fake_dist = StrikeDistributionResponse(
        ticker="QQQ",
        spot_price=480.0,
        call_wall=485.0,
        put_wall=475.0,
        zero_gex_level=480.0,
        gamma_centroid=480.0,
        call_put_ratio=1.0,
        gamma_regime="Positive",
        net_gex=80.0,
        net_dex=40.0,
        expirations=["2026-12-18"],
        strikes=[],
        updated_at="2026-12-12T00:00:00+00:00",
        is_fallback=False,
    )

    def fake_fetch(symbol, max_dte, now_iso, spot_hint=None, telemetry=None, strike_range=31):
        if telemetry is not None:
            telemetry.record_stage("ibkr_connect", 12.5)
            telemetry.record_stage("ibkr_stream_poll", 250.0)
            telemetry.set_meta("chunks_total", 4)
        return fake_dist, None

    with (
        patch("common_lib.connectors.cboe_oi.fetch_cboe_delayed_data", return_value={}),
        patch.object(ibkr_provider, "_is_rth_options_open", return_value=True),
        patch.object(ibkr_provider, "_fetch_ibkr_gateway_strike_distribution", side_effect=fake_fetch),
    ):
        res = service.get_ibkr_strike_distribution("QQQ", max_dte=60, strike_range=25, force_refresh=True)
        assert res.ticker == "QQQ"

    resp = client.get("/api/diagnostics/telemetry?operation=ibkr_gexdex&limit=1", headers=auth_header)
    assert resp.status_code == 200
    body = resp.json()
    assert body["count"] == 1
    req = body["requests"][0]
    assert req["subject"] == "QQQ"
    assert req["source"] == "ibkr_gateway"
    assert req["stages"]["ibkr_connect"] == 12.5
    assert req["stages"]["ibkr_stream_poll"] == 250.0
    assert req["metadata"]["chunks_total"] == 4


def test_rth_swr_returns_cached_chain_and_triggers_single_bg_refresh():
    import pandas as pd

    fake_dist = StrikeDistributionResponse(
        ticker="NVDA",
        spot_price=140.0,
        call_wall=145.0,
        put_wall=135.0,
        zero_gex_level=140.0,
        gamma_centroid=140.0,
        call_put_ratio=1.2,
        gamma_regime="Positive",
        net_gex=90.0,
        net_dex=45.0,
        expirations=["2026-12-18"],
        strikes=[],
        updated_at="2026-12-12T00:00:00+00:00",
        is_fallback=False,
    )
    stale_df = pd.DataFrame([
        {"expiration": "20261218", "strike": 135.0, "option_type": "P", "open_interest": 500.0, "iv": 0.45, "spot_close": 140.0, "conid": 9000},
        {"expiration": "20261218", "strike": 140.0, "option_type": "C", "open_interest": 500.0, "iv": 0.45, "spot_close": 140.0, "conid": 9001},
        {"expiration": "20261218", "strike": 145.0, "option_type": "C", "open_interest": 500.0, "iv": 0.45, "spot_close": 140.0, "conid": 9002},
    ])
    stale_df.attrs["captured_age_sec"] = 3600.0

    with (
        patch("common_lib.connectors.cboe_oi.fetch_cboe_delayed_data", return_value={}),
        patch.object(ibkr_provider, "_is_rth_options_open", return_value=True),
        patch.object(ibkr_provider, "_load_ibkr_chain_cache", return_value=(stale_df, 140.0)),
        patch.object(ibkr_provider, "_resolve_overnight_spot", return_value=141.0),
        patch.object(ibkr_provider, "_build_bsm_strike_distribution", return_value=fake_dist),
        patch.object(ibkr_provider, "_trigger_ibkr_bg_refresh", return_value=True) as mock_bg,
    ):
        res = service.get_ibkr_strike_distribution("NVDA", max_dte=60, strike_range=25, force_refresh=False)
        assert res.ticker == "NVDA"
        assert mock_bg.call_count == 1

    from common_lib.utility.request_telemetry import get_telemetry_store as _get_store
    store = _get_store()
    recent = store.list_recent("ibkr_gexdex", limit=1)
    assert recent[0]["source"] == "db_cache_swr"
    assert recent[0]["metadata"]["swr_bg_refresh"] is True
