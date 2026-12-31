"""Audit sim: invented series, real data._split + tracker.evaluate, chained nightly like pipeline.run
(main download period 2y = 504 bars, late download for missing tickers period 1y = 252 bars)."""
import sys, numpy as np, pandas as pd
sys.path.insert(0, sys.argv[1])
from scanner import data, tracker
DAYS = pd.bdate_range("2024-01-01", periods=1400)
SPY = pd.Series(100.0, index=DAYS)
D = 700  # call date index

def stock(kind, bad_at=None, stop_at=None, bad=0.0):
    s = pd.Series(100.0 * 0.996 ** np.maximum(np.arange(len(DAYS)) - D, 0), index=DAYS)  # falls 0.4%/day after the call: a loss for Bullish
    if bad_at is not None: s.iloc[bad_at] = bad
    if stop_at is not None: s.iloc[stop_at + 1:] = np.nan
    return s

def download(series, night, bars, transient=None):
    frames = {}
    for t, s in series.items():
        c = s.iloc[max(0, night + 1 - bars):night + 1].copy()
        if transient and transient[0] == t and transient[1] == night: c.iloc[-3] = 0.0
        frames[t] = pd.DataFrame({"Open": c, "High": c, "Low": c, "Close": c, "Volume": 1e6})
    frames["SPY"] = pd.DataFrame({"Close": SPY.iloc[max(0, night + 1 - bars):night + 1], "Open": 1, "High": 1, "Low": 1, "Volume": 1})
    return pd.concat(frames, axis=1)

def night(series, n, prior, transient=None):
    bad = set(); main = data._split(download(series, n, 504, transient), list(series) + ["SPY"], bad)
    hist = {t: d["Close"] for t, d in main.items() if t != "SPY"}
    missing = [t for t in series if t not in hist]
    if missing:
        late = data._split(download({t: series[t] for t in missing}, n, 252, transient), missing + ["SPY"], bad)
        hist.update({t: d["Close"] for t, d in late.items() if t != "SPY"})
    led = pd.DataFrame([{"date": DAYS[D], "ticker": t, "index": "x", "call": "Bullish", "confidence": 1, "entry": 100.0,
                         "bench_entry": 100.0, "mispricing": 10, "thesis": "", "source": "t", "lens": "swing", "score": None,
                         "entry_rule": "next_close"} for t in series])
    ev = tracker.evaluate(led, hist, SPY.iloc[:n + 1], prior, bad_values=bad)
    ev.attrs["date"] = str(DAYS[n])[:10]
    return ev, bad

def run(name, series, start, nights=10, transient=None, until=None):
    print(f"\n== {name}")
    prior = None
    first = {}
    for k in range(start, start + (until or nights)):
        ev, bad = night(series, k, prior, transient)
        prior = ev
        for _, r in ev.iterrows():
            for h in ("5d", "20d"):
                if r[f"hit_{h}"] is not None and pd.notna(r[f"hit_{h}"]) and (r.ticker, h) not in first:
                    first[(r.ticker, h)] = (k - D, r[f"ret_{h}"], r[f"hit_{h}"])
        if k < start + nights:
            print(f" night D+{k-D} {DAYS[k].date()} bad={sorted(bad)} " + "; ".join(
                f"{r.ticker}: 5d={r.hit_5d} ret5={None if pd.isna(r.ret_5d) else round(r.ret_5d,3)} 20d={r.hit_20d} silent={r.silent_scans}"
                for _, r in ev.iterrows()))
    if until:
        print(" first grade (nights after call, ret, hit):", {k: (v[0], round(v[1],3) if v[1] is not None and pd.notna(v[1]) else None, v[2]) for k, v in first.items()},
              "never graded:", sorted({(t, h) for t in series for h in ("5d", "20d")} - set(first)))

# 1a live stock, a bad print (0) lands at D+3 and stays in Yahoo's history
run("1a LIVE, persistent bad close at D+3", {"LIVE": stock("live", bad_at=D + 3)}, D + 1)
run("1a long run (400 nights)", {"LIVE": stock("live", bad_at=D + 3)}, D + 1, until=400)
# 1b control: same stock, no bad close
run("1b LIVE, no bad close (control)", {"LIVE": stock("live")}, D + 1)
# 1c bad close only on one night's download (transient)
run("1c LIVE, bad close on night D+6 only", {"LIVE": stock("live")}, D + 1, transient=("LIVE", D + 6))
# 1d inf / negative persistent
run("1d LIVE, persistent -1 at D+3", {"LIVE": stock("live", bad_at=D + 3, bad=-1.0)}, D + 1)
# 2a stock stops at D+8, old bad close 100 sessions before the call, Yahoo keeps the old history
run("2a GONE at D+8, old bad close at D-100", {"GONE": stock("gone", bad_at=D - 100, stop_at=D + 8)}, D + 15)
run("2a long run (400 nights)", {"GONE": stock("gone", bad_at=D - 100, stop_at=D + 8)}, D + 15, until=400)
# 2b control: stops at D+8, no bad close
run("2b GONE at D+8, clean history (control)", {"GONE": stock("gone", stop_at=D + 8)}, D + 15)
# 2c stops at D+8, old bad close 300 sessions back (outside the 1y late window, inside 2y)
run("2c GONE at D+8, bad close at D-300", {"GONE": stock("gone", bad_at=D - 300, stop_at=D + 8)}, D + 15)
# 1a after the hold ends: the bad close leaves the 1y late window, and so has the true entry (D+1)
print("\n== 1a after release: entry_date by night (true entry is", DAYS[D + 1].date(), ")")
s = {"LIVE": stock("live", bad_at=D + 3)}
for n in (D + 254, D + 255, D + 256, D + 260):
    ev, bad = night(s, n, None)
    r = ev.iloc[0]
    print(f" night D+{n-D} bad={sorted(bad)} entry_date={r.entry_date} hit_5d={r.hit_5d} hit_20d={r.hit_20d}")
