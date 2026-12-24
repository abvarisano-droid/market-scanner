"""Checks on the engine and the rule that run inside every backtest, not only in the tests."""
from __future__ import annotations

from scanner.backtest import engine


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
    """Decisions must not depend on price levels, which later splits and dividends rescale (see bars.py).
    Each name is multiplied by its own power of two, which is exact, so ratios inside a name do not move."""
    scaled = {}
    for k, t in enumerate(names):
        f = (4.0, 0.125, 32.0)[k % 3]
        scaled[t] = tuple((r[0], *(x * f for x in r[1:5]), r[5]) for r in bars[t])
    for day, was, now in zip(days, decisions, engine.decide(scaled, names, days, rule), strict=True):
        if was != now:
            raise PriceLevelError(f"{day}: the decision changes when a name's whole price history is rescaled. "
                                  "Adjusted price levels hold later splits and dividends; use ratios.")
