from typing import Dict, List, Optional
from pydantic import BaseModel, Field


class GexDexTickerMetrics(BaseModel):
    ticker: str = Field(..., description="Stock ticker symbol")
    spot_price: float = Field(..., description="Current stock spot price ($)")
    gamma_regime: str = Field(..., description="Long Gamma vs Short Gamma regime")
    net_gex: float = Field(..., description="Net Gamma Exposure ($)")
    net_dex: float = Field(..., description="Net Delta Exposure ($)")
    zero_gex_level: float = Field(..., description="Zero GEX Flip Level ($)")
    call_wall: float = Field(..., description="Major Call Wall Resistance Strike ($)")
    put_wall: float = Field(..., description="Major Put Wall Support Strike ($)")
    gamma_centroid: float = Field(..., description="Gamma Center of Gravity / Magnet Strike ($)")
    call_gex: float = Field(..., description="Total Call Gamma ($)")
    put_gex: float = Field(..., description="Total Put Gamma ($)")
    call_put_ratio: float = Field(..., description="Call to Put Gamma Ratio")
    key_gamma_strike: float = Field(..., description="Major Gamma Strike Price ($)")
    gex_above_spot: float = Field(..., description="Net GEX at strikes above spot ($)")
    gex_below_spot: float = Field(..., description="Net GEX at strikes below spot ($)")
    gex_above_pct: float = Field(..., description="Percentage of GEX positioned above spot (%)")
    dex_above_spot: float = Field(..., description="Net DEX at strikes above spot ($)")
    dex_below_spot: float = Field(..., description="Net DEX at strikes below spot ($)")
    dex_above_pct: float = Field(..., description="Percentage of DEX positioned above spot (%)")
    front_week_gex_pct: float = Field(..., description="Percentage of GEX expiring in 0-7 DTE (%)")
    dominant_expiration: str = Field(..., description="Expiration date with largest GEX concentration")
    expected_move_dollars: float = Field(..., description="Options Implied 1-Week Expected Move ($)")
    expected_move_pct: float = Field(..., description="Options Implied 1-Week Expected Move (%)")
    expected_range_low: float = Field(..., description="Expected Move Lower Boundary ($)")
    expected_range_high: float = Field(..., description="Expected Move Upper Boundary ($)")
    pin_risk_level: str = Field(..., description="Pinning Risk Level (HIGH/MODERATE/LOW)")
    gamma_squeeze_risk: str = Field(..., description="Gamma Squeeze Risk Level (HIGH/MODERATE/LOW)")
    cascade_drop_risk: str = Field(..., description="Delta-Hedging Cascade Risk Level (ELEVATED/LOW)")
    updated_at: str = Field(..., description="ISO 8601 UTC timestamp of calculation")


class StrikeDetail(BaseModel):
    strike: float
    call_gex: float
    put_gex: float
    call_dex: float
    put_dex: float
    net_gex: float
    net_dex: float
    exp_gex: Dict[str, Dict[str, float]] = Field(default_factory=dict)
    exp_dex: Dict[str, Dict[str, float]] = Field(default_factory=dict)


class StrikeDistributionResponse(BaseModel):
    ticker: str
    spot_price: float
    call_wall: float
    put_wall: float
    zero_gex_level: float
    gamma_centroid: float
    call_put_ratio: float
    gamma_regime: str
    net_gex: float
    net_dex: float
    expirations: List[str]
    strikes: List[StrikeDetail]
    updated_at: str
    is_fallback: bool = False
    captured_at: Optional[str] = None
    cache_age_seconds: Optional[int] = None
    is_stale: bool = False
    error_code: Optional[str] = None
    error_message: Optional[str] = None
    error_traceback: Optional[str] = None
