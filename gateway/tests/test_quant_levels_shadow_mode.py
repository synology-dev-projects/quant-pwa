import sys
from pathlib import Path

# Allow running offline in a local worktree without live common-lib mount
_parents = Path(__file__).resolve().parents
if len(_parents) > 4:
    COMMON_WT = _parents[4] / "common-lib" / "FEAT-004"
    if COMMON_WT.exists() and str(COMMON_WT) not in sys.path:
        sys.path.insert(0, str(COMMON_WT))


def test_model_service_builds_levels_and_shadow_comparison():
    from app.quant_levels.model_service import build_proprietary_level_items, build_shadow_comparison
    from app.quant_levels.schemas import QuantLevelItem

    gex_data = {
        "strikes": [
            {"strike": 5950, "call_gex": 100, "put_gex": -900, "net_gex": -800, "call_oi": 1000, "put_oi": 16000},
            {"strike": 6000, "call_gex": 300, "put_gex": -300, "net_gex": 0, "call_oi": 4000, "put_oi": 4000},
            {"strike": 6050, "call_gex": 1400, "put_gex": -100, "net_gex": 1300, "call_oi": 20000, "put_oi": 1200},
        ]
    }
    quotes = {"^VIX": {"price": 16.0}, "RSP": {"change_percent": 0.6}, "SPY": {"change_percent": 0.2}}

    model_items, meta = build_proprietary_level_items(6000.0, gex_data, quotes)
    assert len(model_items) >= 3
    assert all(it.prob_close_above is not None for it in model_items)
    assert all(it.prob_close_below is not None for it in model_items)
    assert any(it.is_immediate_resistance for it in model_items)
    assert any(it.is_immediate_support for it in model_items)

    te_items = [
        QuantLevelItem(
            start_price=6052.0, end_price=None, price_display="6,052.00", type="SELL",
            distance_pts=52.0, distance_pct=0.87, relative_position="ABOVE_SPOT",
        ),
        QuantLevelItem(
            start_price=5948.0, end_price=None, price_display="5,948.00", type="BUY",
            distance_pts=-52.0, distance_pct=-0.87, relative_position="BELOW_SPOT",
        ),
    ]
    shadow = build_shadow_comparison(te_items, model_items, meta)
    assert shadow.te_count == 2
    assert shadow.model_count == len(model_items)
    assert shadow.mae_pts is not None and shadow.mae_pts <= 5.0
    assert shadow.match_5pt_pct == 100.0
