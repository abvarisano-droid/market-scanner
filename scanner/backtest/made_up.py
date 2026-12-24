"""Made-up daily bars, a seeded random walk, for the tests and for trying the backtester without a data source.

    python -m scanner.backtest.made_up --names data/backtest/names-made-up.txt \
        --from 2008-01-02 --to 2026-12-22 --out data/cache/backtest/made-up.json

SPY in such a file is made up too. Nothing found in these bars says anything about a real market.
"""
import argparse
import json
import random
from pathlib import Path

from scanner.backtest import config, sessions

SOURCE = "MADE-UP BARS, a random walk with no pattern in it. SPY here is made up too. Not market data."


def made_up(names, start, end, seed=0, drift=0.0, vol=0.01, regime=0, edge=0.0):
    """regime=0: independent noise. regime=N: each name also drifts 0.6% a day up or down for spells of about N
    sessions, which a simple trend rule can follow (used to show the tester can say something other than no).
    edge: a name drifts this much more a day after 20 sessions up and this much less after 20 down."""
    out = {}
    for k, name in enumerate(names):
        rng, px, sign, rows = random.Random(seed * 1000 + k), 100.0, 1, []
        for d in sessions.between(start, end):
            if regime and rng.random() < 1 / regime:
                sign = -sign
            o = px * (1 + rng.gauss(0, vol / 4))
            lean = (edge if rows[-1][4] > rows[-21][4] else -edge) if len(rows) > 20 else 0
            c = o * (1 + drift + lean + (0.006 * sign if regime else 0) + rng.gauss(0, vol))
            rows.append([d, o, max(o, c) * 1.001, min(o, c) * 0.999, c, 1e6])
            px = c
        out[name] = rows
    return out


def main(argv=None) -> int:
    from scanner.backtest.run import read_names
    ap = argparse.ArgumentParser(prog="python -m scanner.backtest.made_up", description=__doc__.split("\n")[0])
    ap.add_argument("--names", required=True)
    ap.add_argument("--from", dest="start", required=True)
    ap.add_argument("--to", dest="end", required=True)
    ap.add_argument("--out", required=True)
    a = ap.parse_args(argv)
    names = list(dict.fromkeys([config.BENCHMARK, *read_names(a.names)]))
    # 0.03% a day is about 8% a year of drift, with about 19% a year of noise
    bars = made_up(names, a.start, a.end, seed=1, drift=0.0003, vol=0.012)
    out = Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps({"source": SOURCE, "bars": bars}), encoding="utf-8")
    print(f"wrote made-up bars for {len(names)} names to {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
