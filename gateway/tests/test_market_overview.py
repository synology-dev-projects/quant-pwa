import asyncio
import pytest
from fastapi import HTTPException

from app.core.auth import get_current_user
from app.routers.market_overview import (
    MarketCandleBar,
    compute_intraday_vwap,
    get_market_candles,
    resolve_yahoo_symbol,
    router as market_overview_router,
    _MARKET_CANDLES_CACHE,
)


def test_resolve_yahoo_symbol():
    assert resolve_yahoo_symbol("spx") == "^GSPC"
    assert resolve_yahoo_symbol("NDX") == "^NDX"
    assert resolve_yahoo_symbol("VIX") == "^VIX"
    assert resolve_yahoo_symbol("qqq") == "QQQ"


def test_compute_intraday_vwap():
    bars = [
        MarketCandleBar(timestamp=1, datetime="09:30", open=100.0, high=102.0, low=98.0, close=101.0, volume=100),
        MarketCandleBar(timestamp=2, datetime="09:35", open=101.0, high=105.0, low=100.0, close=104.0, volume=200),
        MarketCandleBar(timestamp=3, datetime="09:40", open=104.0, high=104.0, low=104.0, close=104.0, volume=0),
    ]
    out = compute_intraday_vwap(bars)
    # Bar 1 typical = (102 + 98 + 101) / 3 = 100.3333...
    assert out[0].vwap == pytest.approx(100.33, abs=0.01)
    # Bar 2 typical = (105 + 100 + 104) / 3 = 103.0; cum_pv = 100.3333*100 + 103*200 = 30633.333 / 300 = 102.11
    assert out[1].vwap == pytest.approx(102.11, abs=0.01)
    # Bar 3 has 0 volume, carries forward previous cumulative VWAP
    assert out[2].vwap == pytest.approx(102.11, abs=0.01)


def test_compute_intraday_vwap_all_zero_volume():
    bars = [
        MarketCandleBar(timestamp=1, datetime="09:30", open=15.0, high=15.5, low=14.8, close=15.2, volume=0),
    ]
    out = compute_intraday_vwap(bars)
    assert out[0].vwap is None


def test_market_router_enforces_auth_dependency():
    assert any(d.dependency is get_current_user for d in market_overview_router.dependencies)


def test_market_candles_validation_and_batch(monkeypatch):
    _MARKET_CANDLES_CACHE.clear()

    class FakeResp:
        status_code = 200

        def json(self):
            return {
                "chart": {
                    "result": [
                        {
                            "meta": {"chartPreviousClose": 500.0},
                            "timestamp": [1732285800, 1732286100],
                            "indicators": {
                                "quote": [
                                    {
                                        "open": [500.0, 502.0],
                                        "high": [503.0, 505.0],
                                        "low": [499.0, 501.0],
                                        "close": [502.0, 504.0],
                                        "volume": [1000, 2000],
                                    }
                                ]
                            },
                        }
                    ]
                }
            }

    class FakeAsyncClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def get(self, url, headers=None):
            return FakeResp()

    monkeypatch.setattr("app.routers.market_overview.httpx.AsyncClient", FakeAsyncClient)

    body = asyncio.run(get_market_candles(tickers="SPX,QQQ", timeframe="intraday"))
    assert body.status == "ok"
    assert body.timeframe == "intraday"
    assert [r.ticker for r in body.results] == ["SPX", "QQQ"]
    assert body.results[0].yahoo_symbol == "^GSPC"
    assert len(body.results[0].candles) == 2
    assert body.results[0].candles[0].vwap is not None

    with pytest.raises(HTTPException) as exc_tf:
        asyncio.run(get_market_candles(tickers="SPX", timeframe="1w"))
    assert exc_tf.value.status_code == 400

    with pytest.raises(HTTPException) as exc_sym:
        asyncio.run(get_market_candles(tickers="SPX;DROP", timeframe="daily"))
    assert exc_sym.value.status_code == 400


def test_market_candles_extended_hours_preserves_rth_bars(monkeypatch):
    _MARKET_CANDLES_CACHE.clear()

    # 2024-11-22 09:30 ET = 1732285800, 09:35 ET = 1732286100, 16:00 ET = 1732309200, 16:30 ET = 1732311000
    pre_ts = 1732284000   # 09:00 ET (pre-market)
    rth1_ts = 1732285800  # 09:30 ET
    rth2_ts = 1732286100  # 09:35 ET
    post_ts = 1732311000  # 16:30 ET (after-hours)

    class FakeResp:
        status_code = 200

        def json(self):
            return {
                "chart": {
                    "result": [
                        {
                            "meta": {
                                "regularMarketPrice": 504.0,
                                "chartPreviousClose": 500.0,
                                "currentTradingPeriod": {
                                    "pre": {"start": 1732266000, "end": rth1_ts},
                                    "regular": {"start": rth1_ts, "end": 1732309200},
                                    "post": {"start": 1732309200, "end": 1732323600},
                                },
                            },
                            "timestamp": [pre_ts, rth1_ts, rth2_ts, post_ts],
                            "indicators": {
                                "quote": [
                                    {
                                        "open": [499.0, 500.0, 502.0, 506.0],
                                        "high": [500.0, 503.0, 505.0, 507.0],
                                        "low": [498.5, 499.0, 501.0, 505.5],
                                        "close": [499.5, 502.0, 504.0, 506.5],
                                        "volume": [100, 1000, 2000, 300],
                                    }
                                ]
                            },
                        }
                    ]
                }
            }

    class FakeAsyncClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def get(self, url, headers=None):
            return FakeResp()

    monkeypatch.setattr("app.routers.market_overview.httpx.AsyncClient", FakeAsyncClient)
    monkeypatch.setattr("app.core.quote_feed.time.time", lambda: 1732312000.0)

    body = asyncio.run(get_market_candles(tickers="QQQ", timeframe="intraday"))
    res = body.results[0]
    # RTH-only candles preserved (no pre/post bars plotted)
    assert len(res.candles) == 2
    assert res.candles[0].datetime == "09:30"
    assert res.candles[-1].datetime == "09:35"
    # Extended-hours quote populated for header badge
    assert res.ext_session == "POST"
    assert res.ext_price == 506.5
    assert res.ext_change == 2.5
    assert res.ext_change_pct == pytest.approx(0.5, abs=0.01)


def test_market_candles_daily_enriches_extended_hours(monkeypatch):
    _MARKET_CANDLES_CACHE.clear()

    class FakeResp:
        status_code = 200

        def json(self):
            return {
                "chart": {
                    "result": [
                        {
                            "meta": {"chartPreviousClose": 500.0},
                            "timestamp": [1732200000, 1732286400],
                            "indicators": {
                                "quote": [
                                    {
                                        "open": [498.0, 501.0],
                                        "high": [502.0, 505.0],
                                        "low": [497.0, 500.0],
                                        "close": [500.0, 504.0],
                                        "volume": [10000, 12000],
                                    }
                                ]
                            },
                        }
                    ]
                }
            }

    class FakeAsyncClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def get(self, url, headers=None):
            return FakeResp()

    async def fake_batch_quotes(symbols):
        return {
            "QQQ": {
                "ext_session": "PRE",
                "ext_price": 507.25,
                "ext_change": 3.25,
                "ext_change_pct": 0.64,
            }
        }

    monkeypatch.setattr("app.routers.market_overview.httpx.AsyncClient", FakeAsyncClient)
    monkeypatch.setattr("app.routers.market_overview.get_batch_quotes", fake_batch_quotes)

    body = asyncio.run(get_market_candles(tickers="QQQ", timeframe="daily"))
    res = body.results[0]
    assert res.ext_session == "PRE"
    assert res.ext_price == 507.25
    assert res.ext_change == 3.25
    assert res.ext_change_pct == 0.64
