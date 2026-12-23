"""Backward-compatible re-export shim for the GEX/DEX engine package."""

from app.engine.gexdex.chain_cache import (  # noqa: F401
    IBKR_RTH_MAX_CACHE_AGE_SEC,
    IBKR_WEEKDAY_OFFHOURS_MAX_AGE_SEC,
    IBKR_WEEKEND_MAX_AGE_SEC,
    _IBKR_CACHE_TABLE_READY,
    _attach_freshness,
    _compute_cache_freshness,
    _ensure_ibkr_chain_cache_table,
    _get_pg_engine,
    _is_ibkr_chain_cache_valid,
    _is_rth_options_open,
    _load_ibkr_chain_cache,
    _resolve_overnight_spot,
    _save_ibkr_chain_cache,
)
from app.engine.gexdex.facade import (  # noqa: F401
    GEXDEX_CACHE_TTL,
    _GEXDEX_MEMORY_CACHE,
    GexDexService,
    _get_cache_key,
    gexdex_service,
)
from app.engine.gexdex.ibkr_provider import (  # noqa: F401
    _IBKR_BG_REFRESH_IN_FLIGHT,
    _IBKR_BG_REFRESH_LOCK,
    _IBKR_STRIKE_CACHE,
    _build_bsm_strike_distribution,
    _fetch_ibkr_gateway_strike_distribution,
    _payload_dict_to_strike_response,
    _trigger_ibkr_bg_refresh,
    _try_db_cache_dynamic_bsm,
    get_ibkr_strike_distribution,
)
from app.engine.gexdex.schemas import (  # noqa: F401
    GexDexTickerMetrics,
    StrikeDetail,
    StrikeDistributionResponse,
)
from app.engine.gexdex.tradingedge_provider import (  # noqa: F401
    BENCHMARK_FALLBACK_SPOTS,
    CACHE_TTL_SECONDS,
    _CHART_CACHE,
    _RAW_CACHE,
    _SESSION_LOCK,
    _SHARED_CONFIG,
    _SHARED_SESSION,
    _generate_resilient_strike_distribution,
    calculate_metrics_from_raw,
    fetch_raw_data_for_ticker,
    get_gexdex_data,
    get_shared_config,
    get_shared_session,
    get_strike_distribution,
    prewarm_chart_cache,
    render_gexdex_chart_image,
)
