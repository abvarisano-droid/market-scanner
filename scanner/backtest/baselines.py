"""What a rule has to beat, on the same days, costs and engine.

Random rules are shuffles of the rule itself. For each name its spells in and out of the market keep
their lengths and swap their order. So a random rule holds each name for as many days, in as many spells,
as the real one, and differs only in WHEN. Names are shuffled separately, which spreads risk a little
better than a rule that leaves many names at once, so this comparison leans against the rule.
"""
from __future__ import annotations

import random
from itertools import groupby

from scanner.backtest import config, engine, metrics


def hold_all(bars, names, days, cost_multiple=1):
    """Every name in its slot from the first open after it has a bar, never sold."""
    return engine.execute(engine.Market(bars, names, days), [tuple(names)] * len(days), cost_multiple=cost_multiple)


def shuffled(market: engine.Market, targets, rng: random.Random) -> list:
    n = len(market.days) - 1  # the last decision never fills
    rows = [set() for _ in range(n)]
    for t in market.names:
        first = market.first[t]
        spells = [(on, len(list(g))) for on, g in groupby(t in x for x in targets[first:n])]
        lengths = {on: [k for s, k in spells if s == on] for on in (True, False)}
        for v in lengths.values():
            rng.shuffle(v)
        a, b = len(lengths[True]), len(lengths[False])
        on = a > b if a != b else rng.random() < 0.5
        i = first
        while lengths[on]:
            k = lengths[on].pop()
            if on:
                for x in rows[i:i + k]:
                    x.add(t)
            i, on = i + k, not on
    return [tuple(t for t in market.names if t in x) for x in rows] + [()]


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
