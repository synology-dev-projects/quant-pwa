"""GEX/DEX Engine domain package (lazy exports so submodules stay lightweight)."""

from typing import Any

__all__ = [
    "GexDexService",
    "gexdex_service",
    "GexDexTickerMetrics",
    "StrikeDetail",
    "StrikeDistributionResponse",
    "get_ibkr_strike_distribution",
    "get_strike_distribution",
    "get_gexdex_data",
    "calculate_metrics_from_raw",
    "fetch_raw_data_for_ticker",
    "get_shared_config",
    "get_shared_session",
    "prewarm_chart_cache",
    "render_gexdex_chart_image",
]

_EXPORT_MAP = {
    "GexDexService": "app.engine.gexdex.facade",
    "gexdex_service": "app.engine.gexdex.facade",
    "GexDexTickerMetrics": "app.engine.gexdex.schemas",
    "StrikeDetail": "app.engine.gexdex.schemas",
    "StrikeDistributionResponse": "app.engine.gexdex.schemas",
    "get_ibkr_strike_distribution": "app.engine.gexdex.ibkr_provider",
    "get_strike_distribution": "app.engine.gexdex.tradingedge_provider",
    "get_gexdex_data": "app.engine.gexdex.tradingedge_provider",
    "calculate_metrics_from_raw": "app.engine.gexdex.tradingedge_provider",
    "fetch_raw_data_for_ticker": "app.engine.gexdex.tradingedge_provider",
    "get_shared_config": "app.engine.gexdex.tradingedge_provider",
    "get_shared_session": "app.engine.gexdex.tradingedge_provider",
    "prewarm_chart_cache": "app.engine.gexdex.tradingedge_provider",
    "render_gexdex_chart_image": "app.engine.gexdex.tradingedge_provider",
}


def __getattr__(name: str) -> Any:
    mod_path = _EXPORT_MAP.get(name)
    if mod_path is not None:
        import importlib

        return getattr(importlib.import_module(mod_path), name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
