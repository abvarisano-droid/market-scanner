import json, sys
sys.path.insert(0, sys.argv[1])
from scanner.paper import nyse_calendar, sim
S = nyse_calendar.sessions("2026-01-05", 15)
def run(gap_open, missing_after=None):
    bars = {"T": [(S[0], 100, 101, 99.5, 100.5), (S[1], gap_open, gap_open + 1, gap_open - 1, gap_open)]
            + [(d, gap_open, gap_open, gap_open, gap_open) for d in S[2:]]}
    if missing_after is not None:
        bars = {"T": [(S[0], 100, 101, 99.5, 100.5)] + [(d, 99, 100, 98.5, 99) for d in S[1:missing_after]]}
    rows = []
    for i, d in enumerate(S):
        plan = [{"ticker": "T", "decided_at": "2026-01-02T20:00:00Z", "atr": 2.0, "market_cap": 1e11,
                 "dollar_adv": 1e8}] if i == 0 else []
        rows += sim.advance("A", d, d + "T14:30:00Z", plan, bars, S, rows, start_equity=100000.0)
    ev = [(r["event"], json.loads(r["payload"]).get("reason"), json.loads(r["payload"]).get("pnl")) for r in rows]
    return ev, round(sim.equity(rows, bars, 100000.0, "A", S[-1]), 2)
for g in (40, 46, 90):
    print("open", g, *run(g))
print("stops trading after 3 sessions", *run(0, missing_after=3))
print("--- option A simulated in-process (ratio check off, confirmed splits only):")
sim.RATIO_LO, sim.RATIO_HI = 0.0, float("inf")
print("open 40", *run(40))
sim.RATIO_LO, sim.RATIO_HI = 0.45, 2.2
print("--- today, an unadjusted 2-for-1 split in the feed (open 50.25):", *run(50.25))
