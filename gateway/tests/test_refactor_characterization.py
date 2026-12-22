import ast
import sys
from pathlib import Path

import pytest

GATEWAY_ROOT = Path(__file__).resolve().parents[1]
if str(GATEWAY_ROOT) not in sys.path:
    sys.path.insert(0, str(GATEWAY_ROOT))


def test_refactored_files_parse_cleanly():
    targets = [
        GATEWAY_ROOT / "app" / "engine" / "models.py",
        GATEWAY_ROOT / "app" / "engine" / "service.py",
        GATEWAY_ROOT / "app" / "core" / "quant_levels_models.py",
        GATEWAY_ROOT / "app" / "routers" / "quant_levels_status.py",
    ]
    for path in targets:
        source = path.read_text(encoding="utf-8")
        ast.parse(source, filename=str(path))


def test_engine_models_schema_contract():
    pytest.importorskip("pydantic")
    from app.engine.models import (
        GexDexTickerMetrics,
        StrikeDetail,
        StrikeDistributionResponse,
    )

    detail = StrikeDetail(
        strike=6000.0,
        call_gex=100.0,
        put_gex=-50.0,
        call_dex=200.0,
        put_dex=-100.0,
        net_gex=50.0,
        net_dex=100.0,
    )
    resp = StrikeDistributionResponse(
        ticker="SPX",
        spot_price=6000.0,
        call_wall=6050.0,
        put_wall=5950.0,
        zero_gex_level=5990.0,
        gamma_centroid=6000.0,
        call_put_ratio=2.0,
        gamma_regime="Long Gamma",
        net_gex=50.0,
        net_dex=100.0,
        expirations=["2026-12-22"],
        strikes=[detail],
        updated_at="2026-12-22T00:00:00Z",
    )
    assert resp.ticker == "SPX"
    assert resp.is_fallback is False
    assert resp.is_stale is False
    assert "spot_price" in GexDexTickerMetrics.model_fields


def test_quant_levels_models_schema_contract():
    pytest.importorskip("pydantic")
    from app.core.quant_levels_models import (
        CandlestickBar,
        QuantLevelDataResponse,
        QuantLevelItem,
        QuantLevelSummary,
    )

    summary = QuantLevelSummary(
        ticker="SPX",
        total_levels=1,
        buy_levels_count=1,
        sell_levels_count=0,
    )
    item = QuantLevelItem(
        start_price=5990.0,
        price_display="5990.00",
        type="BUY",
        distance_pts=-10.0,
        distance_pct=-0.17,
        relative_position="BELOW_SPOT",
    )
    payload = QuantLevelDataResponse(
        status="ok",
        ticker="SPX",
        summary=summary,
        levels=[item],
    )
    bar = CandlestickBar(
        timestamp=1700000000,
        datetime="2026-12-22T14:30:00Z",
        open=6000.0,
        high=6010.0,
        low=5995.0,
        close=6005.0,
    )
    assert payload.summary.buy_levels_count == 1
    assert bar.volume == 0
