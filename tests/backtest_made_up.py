"""Made-up daily bars for the backtester tests. A seeded random walk, no network."""
import random

from scanner.backtest import sessions


def made_up(names, start, end, seed=0, drift=0.0, vol=0.01, regime=0):
    """regime=0: independent noise. regime=N: each name also drifts 0.6% a day up or down for spells of about N
    sessions, which a simple trend rule can follow (used to show the tester can say something other than no)."""
    out = {}
    for k, name in enumerate(names):
        rng, px, sign, rows = random.Random(seed * 1000 + k), 100.0, 1, []
        for d in sessions.between(start, end):
            if regime and rng.random() < 1 / regime:
                sign = -sign
            o = px * (1 + rng.gauss(0, vol / 4))
            c = o * (1 + drift + (0.006 * sign if regime else 0) + rng.gauss(0, vol))
            rows.append([d, o, max(o, c) * 1.001, min(o, c) * 0.999, c, 1e6])
            px = c
        out[name] = rows
    return out
