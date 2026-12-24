"""How often does the backtester's random test call pure luck a find? Made-up bars only, nothing is written.

    python scripts/backtest_false_alarms.py --rules 400 --names 20 --from 2016-01-04 --to 2021-12-31 --shuffles 199

The names share most of their daily noise, as stocks do, and each made-up rule holds all of them or none on
coin tosses that know nothing. So a random test at 5 percent has to be passed by about 5 percent of the rules.
The full measure takes minutes; the tests run a small one.
"""
from __future__ import annotations

import argparse
import math
import random
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from scanner.backtest import baselines, config, engine, metrics, sessions  # noqa: E402


def moving_together(names, days, rng) -> dict:
    """Bars with a shared daily move (1.0% noise) and a smaller one of their own (0.6%), drifting up 0.03% a day."""
    out, px = {t: [] for t in names}, dict.fromkeys(names, 100.0)
    for d in days:
        overnight, day_move = rng.gauss(0, 0.003), rng.gauss(0, 0.010)
        for t in names:
            o = px[t] * (1 + overnight)
            c = o * (1 + 0.0003 + day_move + rng.gauss(0, 0.006))
            out[t].append((d, o, max(o, c) * 1.001, min(o, c) * 0.999, c, 1e6))
            px[t] = c
    return out


def all_or_nothing(names, days, rng, spell) -> list:
    """Every name or none, switching on average every ``spell`` sessions."""
    on, out = rng.random() < 0.5, []
    for _ in days:
        on = on != (rng.random() < 1 / spell)
        out.append(tuple(names) if on else ())
    return out


def chances(rules: int, names: int, start: str, end: str, first_seed: int = 0, spell: int = 20) -> list[float]:
    """The random test's answer for each rule, every rule on its own bars. Uses config.RANDOM_COUNT."""
    names, days, out = [f"N{i}" for i in range(names)], sessions.between(start, end), []
    for seed in range(first_seed, first_seed + rules):
        rng = random.Random(seed)
        market = engine.Market(moving_together(names, days, rng), names, days)
        targets = all_or_nothing(names, days, rng, spell)
        mine = metrics.sharpe_stats(metrics.daily_returns(engine.execute(market, targets).equity))["yearly"]
        out.append(baselines.against_random(market, targets, mine)["chance"])
    return out


def share_with_range(hits: int, n: int) -> tuple[float, float, float]:
    """Share and its 95 percent Wilson range."""
    p, z = hits / n, 1.96
    middle, half = p + z * z / 2 / n, z * math.sqrt(p * (1 - p) / n + z * z / 4 / n / n)
    return p, (middle - half) / (1 + z * z / n), (middle + half) / (1 + z * z / n)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--rules", type=int, default=400)
    ap.add_argument("--names", type=int, default=20)
    ap.add_argument("--from", dest="start", default="2016-01-04")
    ap.add_argument("--to", dest="end", default="2021-12-31")
    ap.add_argument("--shuffles", type=int, default=199)
    ap.add_argument("--first-seed", type=int, default=0)
    ap.add_argument("--spell", type=int, default=20, help="average sessions a rule stays in or out")
    a = ap.parse_args(argv)
    config.RANDOM_COUNT = a.shuffles
    got = chances(a.rules, a.names, a.start, a.end, a.first_seed, a.spell)
    hits = sum(c <= config.ALPHA for c in got)
    p, low, high = share_with_range(hits, len(got))
    print(f"{a.names} names, spells of {a.spell}, seeds {a.first_seed} to {a.first_seed + a.rules - 1}: {hits} of {len(got)} pass the random test at "
          f"{config.ALPHA:.0%}: {p:.1%} (95% range {low:.1%} to {high:.1%})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
