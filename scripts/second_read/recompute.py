"""Second reader: recompute the track record from data/latest_scan.json without pandas.
Written independently of scanner/record.py; only watchdog.is_trading_day is reused for the NYSE calendar."""
import json, math, sys
from datetime import date, timedelta
from collections import defaultdict

repo = sys.argv[1]
sys.path.insert(0, repo)
from scanner.watchdog import is_trading_day  # stdlib only module
from scanner import record                   # the patched code, for the "claimed" column

L = json.load(open(f"{repo}/data/latest_scan.json"))["ledger"]
H = {"5d": 5, "20d": 20, "60d": 60}

def wilson(k, n, z=1.96):
    if n == 0: return (float("nan"),) * 2
    p = k / n; d = 1 + z*z/n; c = (p + z*z/(2*n)) / d
    h = z * math.sqrt(p*(1-p)/n + z*z/(4*n*n)) / d
    return max(0, c-h), min(1, c+h)

def cp(k, n, a=0.05):
    """Clopper-Pearson exact interval by bisection on the binomial tail."""
    def cdf(k, n, p):
        if p <= 0: return 1.0
        if p >= 1: return 0.0 if k < n else 1.0
        lg = lambda i: math.lgamma(n+1)-math.lgamma(i+1)-math.lgamma(n-i+1)+i*math.log(p)+(n-i)*math.log(1-p)
        return sum(math.exp(lg(i)) for i in range(k+1))
    def solve(f):
        lo, hi = 0.0, 1.0
        for _ in range(60):
            m = (lo+hi)/2
            if f(m): lo = m
            else: hi = m
        return (lo+hi)/2
    lo = 0.0 if k == 0 else solve(lambda p: 1 - cdf(k-1, n, p) < a/2)
    hi = 1.0 if k == n else solve(lambda p: cdf(k, n, p) > a/2)
    return lo, hi

def nyse_after(d, n):
    x = date.fromisoformat(d)
    while n > 0:
        x += timedelta(days=1)
        if is_trading_day(x): n -= 1
    return x.isoformat()

def mine_dedup(rows, w):
    """My own version: per (ticker, direction), walk entries in date order; a call counts if its entry is on or
    after the grading close of the last counted call (entry + w sessions)."""
    by = defaultdict(list)
    for r in rows: by[(r["ticker"], r["call"])].append(r)
    out = []
    for k, rs in by.items():
        rs.sort(key=lambda r: r["entry_date"])
        free = None
        for r in rs:
            if free is None or r["entry_date"] >= free:
                out.append(r); free = nyse_after(r["entry_date"], w)
    return out

def mine_dedup_any_lens_dir(rows, w):
    """Stricter variant: same ticker, any direction (a Bullish and a Bearish call on one name the same day are not
    two independent outcomes either: they are one outcome read twice with opposite signs)."""
    by = defaultdict(list)
    for r in rows: by[r["ticker"]].append(r)
    out = []
    for rs in by.values():
        rs.sort(key=lambda r: r["entry_date"]); free = None
        for r in rs:
            if free is None or r["entry_date"] >= free:
                out.append(r); free = nyse_after(r["entry_date"], w)
    return out

def line(label, hits, n, alpha):
    lo, hi = wilson(hits, n); a, b = cp(hits, n)
    return f"{label:<30} {hits:>4}/{n:<4} {100*hits/n:5.1f}%  W {100*lo:4.1f}-{100*hi:4.1f}  CP {100*a:4.1f}-{100*b:4.1f}  avg {100*alpha:+.2f}pt"

for lens in ("all", "mispricing", "short_term", "swing"):
    for h, w in H.items():
        rows = [r for r in L if (lens == "all" or r["lens"] == lens) and r[f"hit_{h}"] is not None]
        if not rows: continue
        print(f"== {lens} {h}  (graded rows {len(rows)})")
        old = sum(r[f"hit_{h}"] for r in rows)
        print(line("old: all, alpha>0", old, len(rows), sum(r[f"alpha_{h}"] for r in rows)/len(rows)))
        keep = record.independent([{k: r[k] for k in ("ticker", "call", "entry_date")} for r in rows], w,
                                  nyse_after)
        cl = [rows[i] for i in keep]
        print(line("claimed: patch dedup, >0.3pt", sum(record.is_hit(r[f"alpha_{h}"]) for r in cl), len(cl),
                   sum(r[f"alpha_{h}"] for r in cl)/len(cl)))
        md = mine_dedup(rows, w)
        print(line("mine: dedup, alpha>0", sum(r[f"alpha_{h}"] > 0 for r in md), len(md),
                   sum(r[f"alpha_{h}"] for r in md)/len(md)))
        print(line("mine: dedup, alpha>0.3pt", sum(r[f"alpha_{h}"] > 0.003 for r in md), len(md),
                   sum(r[f"alpha_{h}"] for r in md)/len(md)))
        print(line("mine: all rows, >0.3pt", sum(r[f"alpha_{h}"] > 0.003 for r in rows), len(rows),
                   sum(r[f"alpha_{h}"] for r in rows)/len(rows)))
        mt = mine_dedup_any_lens_dir(rows, w)
        print(line("mine: dedup ticker any dir", sum(r[f"alpha_{h}"] > 0.003 for r in mt), len(mt),
                   sum(r[f"alpha_{h}"] for r in mt)/len(mt)))
        same = sorted(id(r) for r in cl) == sorted(id(r) for r in md)
        days = sorted({r["entry_date"] for r in md})
        print(f"   patch set == my set: {same}; distinct entry days in deduped set: {len(days)}; tickers: {len({r['ticker'] for r in md})}")
