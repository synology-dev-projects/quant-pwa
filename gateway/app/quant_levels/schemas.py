from typing import List, Optional
from pydantic import BaseModel


class QuantLevelStatusResponse(BaseModel):
    status: str
    is_fresh: bool
    latest_record_date: Optional[str] = None
    latest_date: Optional[str] = None
    expected_date: str
    total_records: int
    expected_day_records: int
    message: str


class QuantLevelSyncResponse(BaseModel):
    status: str
    message: str
    rows_upserted: Optional[int] = None


class QuantLevelExtractDateResponse(BaseModel):
    status: str
    target_date: str
    rows_upserted: int
    message: str


class QuantLevelItem(BaseModel):
    start_price: float
    end_price: Optional[float] = None
    price_display: str
    type: str  # "BUY", "SELL", or "PIVOT"
    comments: Optional[str] = None
    web_link: Optional[str] = None
    distance_pts: float
    distance_pct: float
    relative_position: str  # "ABOVE_SPOT", "BELOW_SPOT", or "AT_SPOT"
    is_immediate_support: bool = False
    is_immediate_resistance: bool = False
    prob_close_above: Optional[float] = None
    prob_close_below: Optional[float] = None
    raw_iv_prob_above: Optional[float] = None


class MacroItem(BaseModel):
    symbol: str
    label: str
    price: float
    change: float = 0.0
    change_pct: float = 0.0
    regime_tag: str
    sentiment: str  # "BULLISH", "BEARISH", "NEUTRAL"
    updated_at: Optional[str] = None


class MacroCorrelationContext(BaseModel):
    vix: Optional[MacroItem] = None
    us10y: Optional[MacroItem] = None
    composite_regime: str
    spx_reaction: str  # "BULLISH_SUPPORTIVE", "BEARISH_PRESSURE", "NEUTRAL_CONSOLIDATION"
    reaction_label: str  # "RISK-ON TAILWINDS", "VOL SPIKE / CAUTION", "RATE PRESSURE", etc.


class GammaConvictionItem(BaseModel):
    spot_price: float
    zero_gex_level: float
    net_gex: float
    flip_distance_pts: float
    regime_type: str  # "POSITIVE_GAMMA", "NEGATIVE_GAMMA", "NEUTRAL"
    regime_label: str  # "VOL DAMPENED / MEAN REVERTING", "VOL ACCELERATION / EXPANSION", etc.
    call_wall: Optional[float] = None
    put_wall: Optional[float] = None
    call_put_ratio: Optional[float] = None


class MarketInternalsItem(BaseModel):
    rsp_change_pct: float = 0.0
    spy_change_pct: float = 0.0
    breadth_spread: float = 0.0  # rsp_change_pct - spy_change_pct
    nya_change_pct: float = 0.0
    breadth_regime: str  # "BROAD_PARTICIPATION", "MEGA_CAP_DIVERGENCE", "BROAD_SELLING", "NEUTRAL"
    breadth_label: str


class NetDeltaFlowItem(BaseModel):
    call_premium: float = 0.0
    put_premium: float = 0.0
    net_delta_flow: float = 0.0
    net_delta_bias: str  # "BULLISH_FLOW", "BEARISH_FLOW", "NEUTRAL"
    aggressor_sweep_pct: float = 0.0
    whale_count: int = 0
    flow_label: str


class VolTermStructureItem(BaseModel):
    vix_price: float = 0.0
    vix9d_price: float = 0.0
    ratio: float = 0.0  # vix9d_price / vix_price
    term_regime: str  # "CONTANGO", "BACKWARDATION", "NEUTRAL"
    term_label: str  # "CONTANGO (STABLE TREND)", "BACKWARDATION (LIQUIDATION PANIC)", etc.


class MoveConvictionContext(BaseModel):
    gamma: GammaConvictionItem
    internals: MarketInternalsItem
    flow: NetDeltaFlowItem
    term_structure: VolTermStructureItem
    composite_score: int  # 0 to 100
    verdict_badge: str
    verdict_explanation: str


class QuantLevelSummary(BaseModel):
    ticker: str
    as_of_date: Optional[str] = None
    spot_price: Optional[float] = None
    spot_type: str = "LIVE"
    spot_label: str = "SPX Live Spot"
    immediate_resistance: Optional[float] = None
    immediate_support: Optional[float] = None
    channel_width: Optional[float] = None
    total_levels: int
    buy_levels_count: int
    sell_levels_count: int


class ShadowComparisonSummary(BaseModel):
    te_count: int = 0
    model_count: int = 0
    mae_pts: Optional[float] = None
    match_5pt_pct: float = 0.0
    match_10pt_pct: float = 0.0
    iv_annual: Optional[float] = None
    net_gex_z: Optional[float] = None
    model_levels: List[QuantLevelItem] = []


class QuantLevelDataResponse(BaseModel):
    status: str
    ticker: str
    source: str = "te"
    as_of_date: Optional[str] = None
    available_dates: List[str] = []
    spot_price: Optional[float] = None
    spot_type: str = "LIVE"
    spot_label: str = "SPX Live Spot"
    summary: QuantLevelSummary
    levels: List[QuantLevelItem] = []
    macro_context: Optional[MacroCorrelationContext] = None
    conviction_context: Optional[MoveConvictionContext] = None
    shadow_comparison: Optional[ShadowComparisonSummary] = None
    message: Optional[str] = None


class CandlestickBar(BaseModel):
    timestamp: int
    datetime: str
    open: float
    high: float
    low: float
    close: float
    volume: Optional[int] = 0


class QuantLevelCandlesResponse(BaseModel):
    status: str
    ticker: str
    as_of_date: str
    session_open: Optional[float] = None
    session_close: Optional[float] = None
    session_high: Optional[float] = None
    session_low: Optional[float] = None
    session_change_pts: Optional[float] = None
    session_change_pct: Optional[float] = None
    candles: List[CandlestickBar] = []
    message: Optional[str] = None


class LevelAlertItem(BaseModel):
    id: str
    ticker: str
    level_price: float
    level_type: str  # "BUY" or "SELL"
    current_spot: float
    distance_pts: float
    comments: Optional[str] = None
    timestamp: str
    session_date: Optional[str] = None
    level_price_range: Optional[str] = None
    touched_boundary: Optional[float] = None


class LevelAlertPendingCooldown(BaseModel):
    level_price: float
    level_type: str = "ALERT"
    cooldown_remaining_sec: int
    triggered_at: str


class LevelAlertMonitorStatusResponse(BaseModel):
    active: bool
    is_market_hours: bool
    market_session: str
    last_check_timestamp: Optional[str] = None
    last_spot_price: Optional[float] = None
    monitored_levels_count: int = 0
    active_cooldowns_count: int = 0
    pending_cooldowns: List[LevelAlertPendingCooldown] = []


class LevelAlertsRecentResponse(BaseModel):
    status: str = "success"
    count: int = 0
    alerts: List[LevelAlertItem] = []


class TestAlertRequest(BaseModel):
    test_spot: float = 6020.85
    test_level: float = 6020.00
    level_type: str = "BUY"
    comments: Optional[str] = "Synthetic test alert triggered via REST API"
    level_price_range: Optional[str] = None
    touched_boundary: Optional[float] = None


class TestAlertResponse(BaseModel):
    status: str
    message: str
    alert: LevelAlertItem
