"""Cluster-robust (by entry date) 95% range for the deduped hit rates: calls entering on one day share the market."""
import json, math, sys
from collections import defaultdict
repo = sys.argv[1]; sys.path.insert(0, repo)
from scanner import record



L = json.load(open(f"{repo}/data/latest_scan.json"))["ledger"]
from datetime import date, timedelta
from scanner.watchdog import is_trading_day
def after(d, n):
    x = date.fromisoformat(d)
    while n:
        x += timedelta(days=1); n -= is_trading_day(x)
    return x.isoformat()
for lens in ("mispricing", "short_term", "swing", "all"):
    for h, w in (("5d", 5), ("20d", 20)):
        rows = [r for r in L if (lens == "all" or r["lens"] == lens) and r[f"hit_{h}"] is not None]
        kept = [rows[i] for i in record.independent(rows, w, after)]
        y = [record.is_hit(r[f"alpha_{h}"]) for r in kept]; N = len(y); p = sum(y) / N
        cl = defaultdict(list)
        for r, v in zip(kept, y): cl[r["entry_date"]].append(v)
        C = len(cl)
        var = C / (C - 1) * sum((sum(v) - p * len(v)) ** 2 for v in cl.values()) / N ** 2
        se_iid = math.sqrt(p * (1 - p) / N); se = math.sqrt(var)
        lo, hi = record.wilson(sum(y), N)
        print(f"{lens:<10} {h:>3} {sum(y)}/{N} {100*p:.1f}%  Wilson {100*lo:.1f}-{100*hi:.1f}  "
              f"by-day clusters={C} range {100*(p-1.96*se):.1f}-{100*(p+1.96*se):.1f}  design effect {var/se_iid**2:.1f}  "
              f"effective n {N*se_iid**2/var:.0f}")
