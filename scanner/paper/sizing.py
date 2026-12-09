"""Position sizing for the paper book.

equal_weight_notional is the primary sizing rule and the one used for the verdict.
quarter_kelly_fraction is a secondary what-if value only. It is never used to size a trade.
"""

from scanner.paper import config


def equal_weight_notional(equity):
    """Notional for one new position: WEIGHT of current equity (2% by default)."""
    return equity * config.WEIGHT


def quarter_kelly_fraction(p_win, stop_atr=config.STOP_ATR, target_atr=config.TARGET_ATR):
    """Quarter-Kelly fraction of equity, for what-if reporting only.

    b is the target/stop payoff ratio. The full Kelly fraction is (p*b - (1-p)) / b,
    scaled to 0.25 and clipped to [0, WEIGHT*5]. Never used to size a trade.
    """
    b = target_atr / stop_atr
    full = (p_win * b - (1.0 - p_win)) / b
    quarter = 0.25 * max(0.0, full)
    return min(max(quarter, 0.0), config.WEIGHT * 5)
