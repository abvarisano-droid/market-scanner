"""Liquidity test and round-trip cost model for paper fills."""

from scanner.paper import config


def is_liquid(market_cap, dollar_adv):
    """True only when both thresholds are met (inclusive). None means not liquid."""
    if market_cap is None or dollar_adv is None:
        return False
    return (
        market_cap >= config.LIQUID_MIN_MARKET_CAP
        and dollar_adv >= config.LIQUID_MIN_DOLLAR_ADV
    )


def cost_bps(market_cap, dollar_adv):
    """Per-side cost in basis points: 5 for liquid names, 15 otherwise."""
    if is_liquid(market_cap, dollar_adv):
        return config.COST_BPS_LIQUID
    return config.COST_BPS_OTHER


def apply_cost(price, side, bps):
    """Move the fill price against the trader: buy higher, sell lower."""
    factor = bps / 10000.0
    if side == "buy":
        return price * (1.0 + factor)
    if side == "sell":
        return price * (1.0 - factor)
    raise ValueError(f"side must be 'buy' or 'sell', got {side!r}")
