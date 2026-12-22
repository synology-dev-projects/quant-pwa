from typing import Any, Dict, Optional

from app.quant_levels.schemas import MacroCorrelationContext, MacroItem


def compute_macro_correlation(
    quotes: Dict[str, Dict[str, Any]], spx_price: Optional[float] = None
) -> MacroCorrelationContext:
    """
    Computes real-time cross-asset macro correlation context between SPX, VIX volatility,
    and the 10-Year Treasury Yield (^TNX).
    """
    vix_quote = quotes.get("^VIX") or quotes.get("VIX")
    vix_item: Optional[MacroItem] = None
    vix_sentiment = "NEUTRAL"
    if vix_quote and vix_quote.get("price") is not None:
        v_price = float(vix_quote["price"])
        v_change = float(vix_quote.get("change", 0.0))
        v_pct = float(vix_quote.get("change_pct", 0.0))

        if v_price < 13.5:
            regime = "EXTREME COMPRESSION"
            vix_sentiment = "BULLISH"
        elif v_price < 17.5:
            regime = "SUBDUED / FAVORABLE"
            vix_sentiment = "BULLISH" if v_change <= 0 else "NEUTRAL"
        elif v_price < 22.0:
            regime = "ELEVATED / CAUTION"
            vix_sentiment = "BEARISH" if v_change > 0 else "NEUTRAL"
        else:
            regime = "HIGH VOLATILITY"
            vix_sentiment = "BEARISH"

        if v_pct >= 5.0:
            regime += " (SPIKING)"
        elif v_pct <= -5.0:
            regime += " (CRUSHING)"

        vix_updated = (
            vix_quote.get("updated_at")
            if isinstance(vix_quote, dict)
            else getattr(vix_quote, "updated_at", None)
        )
        vix_item = MacroItem(
            symbol="^VIX",
            label="VIX",
            price=round(v_price, 2),
            change=round(v_change, 2),
            change_pct=round(v_pct, 2),
            regime_tag=regime,
            sentiment=vix_sentiment,
            updated_at=str(vix_updated) if isinstance(vix_updated, str) else None,
        )

    tnx_quote = quotes.get("^TNX") or quotes.get("TNX")
    tnx_item: Optional[MacroItem] = None
    yield_sentiment = "NEUTRAL"
    if tnx_quote and tnx_quote.get("price") is not None:
        y_val = float(tnx_quote["price"])
        y_change = float(tnx_quote.get("change", 0.0))
        y_pct = float(tnx_quote.get("change_pct", 0.0))

        if y_change > 0.05:
            regime = "YIELD SURGING / HEADWIND"
            yield_sentiment = "BEARISH"
        elif y_change < -0.05:
            regime = "YIELD EASING / TAILWIND"
            yield_sentiment = "BULLISH"
        else:
            regime = "YIELD STABLE / NEUTRAL"
            yield_sentiment = "NEUTRAL"

        tnx_updated = (
            tnx_quote.get("updated_at")
            if isinstance(tnx_quote, dict)
            else getattr(tnx_quote, "updated_at", None)
        )
        tnx_item = MacroItem(
            symbol="^TNX",
            label="10Y YIELD",
            price=round(y_val, 3),
            change=round(y_change, 3),
            change_pct=round(y_pct, 2),
            regime_tag=regime,
            sentiment=yield_sentiment,
            updated_at=str(tnx_updated) if isinstance(tnx_updated, str) else None,
        )

    if vix_sentiment == "BULLISH" and yield_sentiment in ("BULLISH", "NEUTRAL"):
        spx_reaction = "BULLISH_SUPPORTIVE"
        reaction_label = "RISK-ON TAILWINDS"
        composite = "Vol compressed & yields supportive; favorable for equity expansion"
    elif vix_sentiment == "BEARISH" and yield_sentiment == "BEARISH":
        spx_reaction = "BEARISH_PRESSURE"
        reaction_label = "CROSS-ASSET HEADWINDS"
        composite = "Vol expanding with surging yields; dual cross-asset headwind"
    elif vix_sentiment == "BEARISH":
        spx_reaction = "BEARISH_PRESSURE"
        reaction_label = "VOL SPIKE / HEDGING"
        composite = "Vol expanding; options hedging pressure capping upside"
    elif yield_sentiment == "BEARISH":
        spx_reaction = "BEARISH_PRESSURE"
        reaction_label = "RATE PRESSURE"
        composite = "Yield spike putting valuation multiple pressure on equities"
    elif yield_sentiment == "BULLISH":
        spx_reaction = "BULLISH_SUPPORTIVE"
        reaction_label = "YIELD RELAXATION"
        composite = "Easing Treasury yields providing multiple relief for equities"
    else:
        spx_reaction = "NEUTRAL_CONSOLIDATION"
        reaction_label = "BALANCED REGIME"
        composite = "Macro volatility and yields in equilibrium; range-bound flow"

    return MacroCorrelationContext(
        vix=vix_item,
        us10y=tnx_item,
        composite_regime=composite,
        spx_reaction=spx_reaction,
        reaction_label=reaction_label,
    )
