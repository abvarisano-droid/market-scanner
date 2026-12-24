"""How often does the backtester find a small real edge? Made-up bars only, nothing is kept.

    python scripts/backtest_power.py --tries 100

Five unrelated made-up names, 2010 to 2025. After 20 sessions up a name drifts the stated amount more a day, after
20 sessions down as much less, and the rule tested holds exactly the names that are up over 20 sessions. So the
rule is the best one there is for this edge. Each try has its own bars (seed = its number) and its own new trial
log, so it is the first idea there, and it opens the final period. A full measure takes minutes.
"""
from __future__ import annotations

import argparse
import sys
import tempfile
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from scanner.backtest import config, rules, run  # noqa: E402
from scanner.backtest.made_up import made_up  # noqa: E402

NAMES = ["N0", "N1", "N2", "N3", "N4"]
EDGES = (0.001, 0.0007, 0.0005)
BARS_FROM, START, END = "2009-06-01", "2010-01-04", "2025-12-31"


def _up(day, history):
    return [t for t, rows in history.items() if len(rows) > 20 and rows[-1][4] > rows[-21][4]]


RULE = rules.Rule("up-over-20-days", "Hold a name that is up over 20 sessions.", "The edge is planted.",
                  "No edge over chance.", _up, {})


def one(job) -> tuple:
    """(edge, seed) to (edge, seed, verdict)."""
    edge, seed = job
    bars = {**made_up([config.BENCHMARK], BARS_FROM, END, seed=seed, drift=0.0003, vol=0.012),
            **made_up(NAMES, BARS_FROM, END, seed=seed, drift=0.0003, vol=0.012, edge=edge)}
    with tempfile.TemporaryDirectory() as tmp:
        out = run.backtest(RULE, NAMES, START, END, load=lambda tickers, end: ({t: bars[t] for t in tickers}, "MADE-UP BARS"),
                           log_path=Path(tmp) / "trials.csv", open_final=True)
    return edge, seed, out["verdict"]


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--tries", type=int, default=100)
    ap.add_argument("--jobs", type=int, default=None, help="processes side by side (default: one per core)")
    a = ap.parse_args(argv)
    print(f"{len(NAMES)} names, {START} to {END}, seeds 0 to {a.tries - 1}, {config.RANDOM_COUNT} random rules", flush=True)
    got = []
    with ProcessPoolExecutor(a.jobs) as pool:
        for edge, seed, verdict in pool.map(one, [(e, s) for e in EDGES for s in range(a.tries)]):
            got.append((edge, verdict))
            print(f"edge {edge:.2%} a day, seed {seed}: {verdict}", flush=True)
    for edge in EDGES:
        mine = [v for e, v in got if e == edge]
        print(f"SUMMARY edge {edge:.2%} a day: not 'no evidence' {sum(v != run.VERDICTS[0] for v in mine)} of {len(mine)}, "
              f"'{run.VERDICTS[2]}' {mine.count(run.VERDICTS[2])} of {len(mine)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
