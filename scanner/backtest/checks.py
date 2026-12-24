"""Checks on the engine and the rule that run inside every backtest, not only in the tests.

They judge a rule by its answers, so they cannot see where it got them. A rule that reads the future from a
file, a global or the caller's frame gives the same answer every time and passes. A person has to read the rule.
"""
from __future__ import annotations

from scanner.backtest import config, engine


class LookAheadError(RuntimeError):
    pass


class PriceLevelError(RuntimeError):
    pass


def _replay(bars, names, days, rule):
    """Ask the rule again with bars handed over one day at a time. Shares no cutting code with the engine:
    on each day the later bars have not been added yet, so they cannot leak."""
    waiting = {t: list(reversed(bars[t])) for t in names}
    so_far = {t: [] for t in names}
    for day in days:
        for t in names:
            while waiting[t] and waiting[t][-1][0] <= day:
                so_far[t].append(waiting[t].pop())
        want = set(rule(day, {t: tuple(rows) for t, rows in so_far.items() if rows}))
        yield day, tuple(t for t in names if t in want)


def no_look_ahead(bars, names, days, rule, decisions) -> None:
    """Every decision must come out the same when the future has been deleted."""
    for (day, again), was in zip(_replay(bars, names, days, rule), decisions, strict=True):
        if again != was:
            raise LookAheadError(f"{day}: the decision was {list(was)}, but {list(again)} when only bars up to that "
                                 "day exist. The engine leaked the future or the rule is not repeatable.")


def no_price_level(bars, names, days, rule, decisions) -> None:
    """Decisions must not depend on the level of prices or volumes, which later splits and dividends rescale (see
    bars.py). Each name's prices and volumes get their own factors, twice. Powers of two are exact, so nothing may
    change. They leave the digits of a price alone, so other factors follow; those round, which can tip a tie, so
    a few days may change."""
    for prices, volumes, allowed in (((4.0, 0.125, 32.0), (0.25, 32.0, 64.0), 0),
                                     ((3.7, 0.13, 29.3), (0.6, 17.0, 1.9), config.MAX_ROUNDING_DAYS * len(days))):
        scaled = {t: tuple((r[0], *(x * prices[k % 3] for x in r[1:5]), r[5] * volumes[k % 3]) for r in bars[t])
                  for k, t in enumerate(names)}
        again = engine.decide(scaled, names, days, rule)
        changed = [day for day, was, now in zip(days, decisions, again, strict=True) if was != now]
        if len(changed) > allowed:
            raise PriceLevelError(f"{changed[0]}: the decision changes when a name's whole price and volume history is "
                                  f"rescaled ({len(changed)} day(s) in all). Adjusted levels hold later splits and "
                                  "dividends; use ratios. Prices or volumes that never move can also cause this.")
