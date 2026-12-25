import pytest
from unittest.mock import patch, AsyncMock, MagicMock
from fastapi.testclient import TestClient
import sqlalchemy as sa

from app.main import app
from app.core.auth import create_session_token
from app.core.quote_feed import get_batch_quotes, clear_quote_cache, fetch_single_quote
from app.routers.watchlists import set_custom_engine

client = TestClient(app)


@pytest.fixture
def auth_header():
    token, _ = create_session_token(expires_in_hours=6)
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture(autouse=True)
def setup_sqlite_db():
    clear_quote_cache()
    engine = sa.create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=sa.pool.StaticPool,
    )
    set_custom_engine(engine)
    yield
    set_custom_engine(None)
    clear_quote_cache()


MOCK_YAHOO_RESPONSE = {
    "chart": {
        "result": [
            {
                "meta": {
                    "symbol": "NVDA",
                    "regularMarketPrice": 218.50,
                    "previousClose": 215.00,
                    "regularMarketDayHigh": 220.00,
                    "regularMarketDayLow": 214.00,
                }
            }
        ]
    }
}


@pytest.mark.anyio
async def test_fetch_single_quote_success():
    with patch("httpx.AsyncClient.get") as mock_get:
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.json.return_value = MOCK_YAHOO_RESPONSE
        mock_get.return_value = mock_resp

        import httpx
        async with httpx.AsyncClient() as http_client:
            res = await fetch_single_quote(http_client, "NVDA")

        assert res is not None
        assert res["ticker"] == "NVDA"
        assert res["price"] == 218.50
        assert res["change"] == 3.50
        assert res["change_pct"] == 1.63
        assert res["prev_close"] == 215.00
        assert res["is_stale"] is False


@pytest.mark.anyio
async def test_get_batch_quotes_caching():
    with patch("httpx.AsyncClient.get") as mock_get:
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.json.return_value = MOCK_YAHOO_RESPONSE
        mock_get.return_value = mock_resp

        # Call 1: Fetches from upstream
        quotes1 = await get_batch_quotes(["NVDA"])
        assert "NVDA" in quotes1
        assert quotes1["NVDA"]["price"] == 218.50
        assert mock_get.call_count == 1

        # Call 2: Within 4-second TTL, must hit cache (no new network call)
        quotes2 = await get_batch_quotes(["NVDA"])
        assert "NVDA" in quotes2
        assert mock_get.call_count == 1  # Call count remains 1!


@pytest.mark.anyio
async def test_quotes_endpoint_auth_and_responses(auth_header):
    # 1. Unauthenticated request rejected with 401
    resp = client.get("/api/watchlists/wl_core_watchlist/quotes")
    assert resp.status_code == 401

    # 2. Non-existent watchlist returns 404
    resp = client.get("/api/watchlists/wl_does_not_exist/quotes", headers=auth_header)
    assert resp.status_code == 404

    # 3. Create a watchlist and add a ticker
    create_resp = client.post("/api/watchlists", json={"name": "Tech Quotes"}, headers=auth_header)
    assert create_resp.status_code == 201
    wl_id = create_resp.json()["id"]

    client.post(f"/api/watchlists/{wl_id}/tickers", json={"ticker": "NVDA"}, headers=auth_header)

    # 4. Fetch quotes with mock
    with patch("httpx.AsyncClient.get") as mock_get:
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.json.return_value = MOCK_YAHOO_RESPONSE
        mock_get.return_value = mock_resp

        resp = client.get(f"/api/watchlists/{wl_id}/quotes", headers=auth_header)
        assert resp.status_code == 200
        data = resp.json()
        assert data["watchlist_id"] == wl_id
        assert "NVDA" in data["quotes"]
        assert data["quotes"]["NVDA"]["price"] == 218.50
        assert data["quotes"]["NVDA"]["change_pct"] == 1.63


def test_extract_extended_hours_quote_sessions():
    from app.core.quote_feed import extract_extended_hours_quote

    # Fixed trading day epoch anchors (pre: 1000..2000, regular: 2000..5000, post: 5000..7000)
    meta = {
        "regularMarketPrice": 100.0,
        "previousClose": 98.0,
        "currentTradingPeriod": {
            "pre": {"start": 1000, "end": 2000},
            "regular": {"start": 2000, "end": 5000},
            "post": {"start": 5000, "end": 7000},
        },
    }
    timestamps = [1100, 1500, 2100, 4900, 5200, 5800]
    closes = [101.0, 102.5, 99.0, 100.0, 101.2, 103.0]

    # 1. Active RTH -> hidden
    rth_res = extract_extended_hours_quote(meta, timestamps, closes, now_ts=3000)
    assert rth_res["ext_session"] is None
    assert rth_res["ext_price"] is None

    # 2. Pre-Market -> PRE using latest bar strictly before regular.start
    pre_res = extract_extended_hours_quote(meta, timestamps, closes, now_ts=1600)
    assert pre_res["ext_session"] == "PRE"
    assert pre_res["ext_price"] == 102.5
    assert pre_res["ext_change"] == 2.5
    assert pre_res["ext_change_pct"] == 2.5

    # 3. After-Hours -> POST using latest bar in post window
    post_res = extract_extended_hours_quote(meta, timestamps, closes, now_ts=6000)
    assert post_res["ext_session"] == "POST"
    assert post_res["ext_price"] == 103.0
    assert post_res["ext_change"] == 3.0
    assert post_res["ext_change_pct"] == 3.0

    # 4. Overnight / Closed after post.end -> still shows latest POST close
    closed_res = extract_extended_hours_quote(meta, timestamps, closes, now_ts=9000)
    assert closed_res["ext_session"] == "POST"
    assert closed_res["ext_price"] == 103.0

    # 5. Index / no extended bars -> returns empty
    no_ext_res = extract_extended_hours_quote(meta, [2100, 4900], [99.0, 100.0], now_ts=6000)
    assert no_ext_res["ext_session"] is None
    assert no_ext_res["ext_price"] is None

