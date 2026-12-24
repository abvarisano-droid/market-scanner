"""What a rule has to beat, on the same days, costs and engine.

Random rules are the rule's own decisions with their days moved: the calendar is turned like a wheel, cut into
pieces of about a quarter and the pieces change places. All names move together, so names the rule leaves on the same
day are still left on the same day. That matters because stocks fall together: shuffled one by one, the random
rules would spread their risk better than the rule can, and luck would look two to four times rarer than it is.
A random rule holds each name for exactly as many days as the real one. Its number of spells can differ a
little, where pieces meet.
"""
from __future__ import annotations

import random

from scanner.backtest import config, engine, metrics


def hold_all(bars, names, days, cost_multiple=1, delisted=None):
    """Every name in its slot from the first open after it has a bar, never sold."""
    return engine.execute(engine.Market(bars, names, days, delisted), [tuple(names)] * len(days), cost_multiple=cost_multiple)


def shuffled(market: engine.Market, targets, rng: random.Random) -> list:
    n = len(market.days) - 1  # the last decision never fills
    turn = rng.randrange(1, n)
    days = [*range(turn, n), *range(turn)]
    cuts = [0, *sorted(rng.sample(range(1, n), max(5, n // config.RANDOM_PIECE) - 1)), n]
    pieces = [days[a:b] for a, b in zip(cuts, cuts[1:])]
    rng.shuffle(pieces)
    days = [d for p in pieces for d in p]  # on day i a random rule does what the rule did on days[i]
    rows = [[] for _ in range(n)]
    for t in market.names:
        first, last = market.first[t], market.last[t]
        # A name that starts late or is delisted only trades decisions from its own days. Where the shared
        # order asks for another day, it takes, in order, those of its own that landed outside them.
        spare = iter([d for d in days[:first] + days[last:] if first <= d < last])
        for i in range(first, last):
            if t in targets[days[i] if first <= days[i] < last else next(spare)]:
                rows[i].append(t)
    return [tuple(x) for x in rows] + [()]


def against_random(market: engine.Market, targets, rule_sharpe) -> dict:
    """Where the rule's Sharpe falls among the random rules. A tie counts against the rule."""
    rng = random.Random(config.RANDOM_SEED)
    got = []
    for _ in range(config.RANDOM_COUNT):
        run = engine.execute(market, shuffled(market, targets, rng))
        got.append(metrics.sharpe_stats(metrics.daily_returns(run.equity))["yearly"])
    n = len(got)
    beaten = 0 if rule_sharpe is None else sum(s is None or s < rule_sharpe - 1e-12 for s in got)
    known = sorted(s for s in got if s is not None)
    at = lambda q: known[round(q * (len(known) - 1))] if known else None  # noqa: E731
    return {"count": n, "share_beaten": beaten / n, "chance": (1 + n - beaten) / (1 + n),
            "sharpe_5th": at(0.05), "sharpe_middle": at(0.5), "sharpe_95th": at(0.95)}
