"""Tests for FastAPI /api/sectors router."""

from datetime import date, timedelta
from unittest.mock import AsyncMock, patch

import pandas as pd
import sqlalchemy as sa
from fastapi.testclient import TestClient

from app.core.auth import get_current_user
from app.main import app
from app.routers import sectors
from common_lib.sector_rotation import run_sector_rotation_sync


def _seed_sqlite_engine(days: int = 35) -> sa.Engine:
    engine = sa.create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=sa.pool.StaticPool,
    )
    start = date(2026, 11, 1)
    rows = []
    for i in range(days):
        d = start + timedelta(days=i)
        rows.append(
            {
                "symbol": "SPY",
                "trade_date": d,
                "open": 580 + i * 0.2,
                "high": 581 + i * 0.2,
                "low": 579 + i * 0.2,
                "close": 580 + i * 0.2,
                "adj_close": 580 + i * 0.2,
                "volume": 1000000,
                "source": "yahoo",
            }
        )
        rows.append(
            {
                "symbol": "XLK",
                "trade_date": d,
                "open": 230 + i * 0.6,
                "high": 231 + i * 0.6,
                "low": 229 + i * 0.6,
                "close": 230 + i * 0.6,
                "adj_close": 230 + i * 0.6,
                "volume": 1500000,
                "source": "yahoo",
            }
        )
        rows.append(
            {
                "symbol": "XLE",
                "trade_date": d,
                "open": 90 - i * 0.1,
                "high": 91 - i * 0.1,
                "low": 89 - i * 0.1,
                "close": 90 - i * 0.1,
                "adj_close": 90 - i * 0.1,
                "volume": 800000,
                "source": "yahoo",
            }
        )
    df = pd.DataFrame(rows)
    run_sector_rotation_sync(engine=engine, backfill=True, fetcher=lambda **_: (df.copy(), []))
    return engine


def test_sectors_overview_empty_db():
    empty_engine = sa.create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=sa.pool.StaticPool,
    )
    sectors.set_custom_engine(empty_engine)
    try:
        client = TestClient(app)
        resp = client.get("/api/sectors/overview?rrg_window=1w&perf_window=3m&live=false")
        assert resp.status_code == 200
        body = resp.json()
        assert body["status"] == "empty"
        assert len(body["sectors"]) == 11
        assert body["rrg"]["items"] == []
        assert body["momentum"] == []
    finally:
        sectors.set_custom_engine(None)


def test_sectors_overview_with_data_and_live_overlay():
    engine = _seed_sqlite_engine(35)
    sectors.set_custom_engine(engine)
    try:
        client = TestClient(app)
        with patch.object(
            sectors,
            "get_batch_quotes",
            new=AsyncMock(return_value={"XLK": {"price": 299.99}}),
        ):
            resp = client.get("/api/sectors/overview?rrg_window=2w&perf_window=1m&live=true")
        assert resp.status_code == 200
        body = resp.json()
        assert body["status"] == "ok"
        assert body["benchmark"] == "SPY"
        assert body["rrg"]["window"] == "2w"
        assert body["performance"]["window"] == "1m"

        symbols = {item["symbol"]: item for item in body["rrg"]["items"]}
        assert "XLK" in symbols and "XLE" in symbols
        assert len(symbols["XLK"]["trail"]) == 11

        mom = {row["symbol"]: row for row in body["momentum"]}
        assert mom["XLK"]["price"] == 299.99
        assert mom["XLK"]["is_live"] is True
        assert mom["XLE"]["is_live"] is False
    finally:
        sectors.set_custom_engine(None)


def test_sectors_overview_invalid_windows():
    sectors.set_custom_engine(sa.create_engine("sqlite:///:memory:"))
    try:
        client = TestClient(app)
        assert client.get("/api/sectors/overview?rrg_window=9y").status_code == 400
        assert client.get("/api/sectors/overview?perf_window=9y").status_code == 400
    finally:
        sectors.set_custom_engine(None)


def test_sectors_sync_requires_auth_and_runs_with_cooldown():
    engine = _seed_sqlite_engine(10)
    sectors.set_custom_engine(engine)
    sectors._LAST_SYNC_TS = 0.0
    client = TestClient(app)
    try:
        # Unauthenticated must fail closed
        assert client.post("/api/sectors/sync").status_code == 401

        app.dependency_overrides[get_current_user] = lambda: "test-user"
        with patch.object(
            sectors,
            "run_sector_rotation_sync",
            return_value={"status": "ok", "ohlcv_rows_upserted": 12, "rrg_rows_upserted": 11},
        ):
            r1 = client.post("/api/sectors/sync")
            assert r1.status_code == 200
            assert r1.json()["status"] == "ok"

            # Immediate retry hits cooldown
            r2 = client.post("/api/sectors/sync")
            assert r2.status_code == 429
    finally:
        app.dependency_overrides.pop(get_current_user, None)
        sectors._LAST_SYNC_TS = 0.0
        sectors.set_custom_engine(None)


def test_enforce_two_sentences_caps_output():
    raw = "First sentence here. Second sentence here! Third sentence should be dropped. Fourth too."
    assert sectors._enforce_two_sentences(raw) == "First sentence here. Second sentence here!"


def test_sectors_summary_deterministic_fallback_and_cache():
    engine = _seed_sqlite_engine(35)
    sectors.set_custom_engine(engine)
    sectors.clear_summary_cache()
    try:
        client = TestClient(app)
        with patch.object(sectors, "_generate_gemini_summary", return_value=None):
            r1 = client.get("/api/sectors/summary?rrg_window=1w&perf_window=3m")
            assert r1.status_code == 200
            b1 = r1.json()
            assert b1["status"] == "ok"
            assert b1["source"] == "deterministic"
            assert b1["cached"] is False
            assert b1["summary"]
            # Must be <= 2 sentences
            assert len([s for s in b1["summary"].split(". ") if s.strip()]) <= 2

            # Second call hits 5-minute TTL cache
            r2 = client.get("/api/sectors/summary?rrg_window=1w&perf_window=3m")
            assert r2.status_code == 200
            assert r2.json()["cached"] is True
    finally:
        sectors.clear_summary_cache()
        sectors.set_custom_engine(None)


def test_sectors_summary_empty_db():
    empty_engine = sa.create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=sa.pool.StaticPool,
    )
    sectors.set_custom_engine(empty_engine)
    sectors.clear_summary_cache()
    try:
        client = TestClient(app)
        resp = client.get("/api/sectors/summary?rrg_window=1w&perf_window=3m")
        assert resp.status_code == 200
        assert resp.json()["status"] == "empty"
    finally:
        sectors.clear_summary_cache()
        sectors.set_custom_engine(None)
