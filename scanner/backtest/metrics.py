"""Numbers from an equity curve. The Sharpe ratio takes the cash rate as zero throughout.

Uncertainty and the deflated Sharpe ratio follow Bailey and Lopez de Prado, "The Deflated Sharpe Ratio"
(2014), equations 1 and 2, https://www.davidhbailey.com/dhbpapers/deflated-sharpe.pdf. The tests
reproduce the paper's worked example. All of it works on daily, not yearly, Sharpe ratios and treats
days as independent, which makes the ranges a little too narrow when returns are autocorrelated.
"""
from __future__ import annotations

import math
from statistics import NormalDist

from scanner.backtest import config

Z = NormalDist()
EULER = 0.5772156649015329


def _error_term(sr, skew, kurt):
    return math.sqrt(max(1e-12, 1 - skew * sr + (kurt - 1) / 4 * sr * sr))


def sharpe_stats(returns) -> dict:
    """Daily and yearly Sharpe, with skew, raw kurtosis and a 95 percent range for the yearly figure."""
    n = len(returns)
    mean = sum(returns) / n
    dev = [r - mean for r in returns]
    m2 = sum(d * d for d in dev) / n
    if n < 3 or m2 < 1e-18:
        return {"daily": None, "yearly": None, "low": None, "high": None, "skew": None, "kurtosis": None, "n": n}
    skew = sum(d ** 3 for d in dev) / n / m2 ** 1.5
    kurt = sum(d ** 4 for d in dev) / n / m2 ** 2
    sr = mean / math.sqrt(m2 * n / (n - 1))
    half = Z.inv_cdf(0.975) * _error_term(sr, skew, kurt) / math.sqrt(n - 1)
    y = math.sqrt(config.YEAR)
    return {"daily": sr, "yearly": sr * y, "low": (sr - half) * y, "high": (sr + half) * y,
            "skew": skew, "kurtosis": kurt, "n": n}


def psr(sr, threshold, n, skew, kurt) -> float:
    """Confidence level that the true Sharpe is above the threshold (equation 2): one minus the p-value of a test
    against it, not the chance that the rule has skill. All inputs are per day."""
    return Z.cdf((sr - threshold) * math.sqrt(n - 1) / _error_term(sr, skew, kurt))


def expected_max_sharpe(trials: int, variance: float) -> float:
    """The best Sharpe that luck alone would give among this many ideas with no skill (equation 1)."""
    if trials < 2:
        return 0.0
    return math.sqrt(variance) * ((1 - EULER) * Z.inv_cdf(1 - 1 / trials)
                                  + EULER * Z.inv_cdf(1 - 1 / (trials * math.e)))


def daily_returns(equity) -> list:
    return [b / a - 1 for a, b in zip(equity, equity[1:])]


def summary(run) -> dict:
    eq, rets = run.equity, daily_returns(run.equity)
    n = len(rets)
    peak, worst = eq[0], 0.0
    for e in eq:
        peak = max(peak, e)
        worst = min(worst, e / peak - 1)
    mean = sum(rets) / n
    years = n / config.YEAR
    by_year, start = {}, eq[0]
    for i, d in enumerate(run.days):
        if i + 1 == len(run.days) or run.days[i + 1][:4] != d[:4]:
            by_year[d[:4]] = eq[i] / start - 1
            start = eq[i]
    s = sharpe_stats(rets)
    return {
        "total_return": eq[-1] / eq[0] - 1,
        "yearly_return": (eq[-1] / eq[0]) ** (1 / years) - 1,
        "volatility": math.sqrt(sum((r - mean) ** 2 for r in rets) / (n - 1) * config.YEAR),
        "worst_drawdown": worst,
        "sharpe": s["yearly"], "sharpe_low": s["low"], "sharpe_high": s["high"], "sharpe_parts": s,
        # half of everything bought and sold, over average equity, per year
        "turnover": sum(t["price"] * t["shares"] for t in run.trades) / 2 / (sum(eq) / len(eq)) / years,
        "costs_paid": sum(t["cost"] for t in run.trades),
        "trades": len(run.trades),
        "round_trips": sum(t["side"] != "buy" for t in run.trades),
        "exit_days": len({t["filled"] for t in run.trades if t["side"] != "buy"}),  # names leaving together: one decision
        "days_in_market": sum(x > 0 for x in run.invested[1:]) / n,
        "average_invested": sum(run.invested[1:]) / n,
        "by_year": by_year,
    }
