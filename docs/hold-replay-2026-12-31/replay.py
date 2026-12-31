"""Replay every stored night with one version of the grading code. Usage: replay.py CODE_ROOT REPO OUT.json

Inputs per night N (a commit that changed data/latest_scan.json): the call log data/picks.csv at N, the ledger
published by the night before (latest_scan.json at the commit before, as pipeline._last_grades reads it), and prices.
The nightly downloads are not stored, so prices are rebuilt from the newest files: the daily closes in
data/charts.json (download of 2026-12-30, the last 126 sessions with dates) and SPY from spy_spark of the newest scan
(60 closes ending 2026-12-29, dated on the NYSE calendar). Each series is cut at night N's date. Approximate inputs:
a difference between old and new code below is caused by the code, a difference from the stored file may be the data.
"""
import json, math, subprocess, sys
from datetime import date, timedelta
import pandas as pd

code, repo, dest = sys.argv[1:4]
sys.path.insert(0, code)
from scanner import tracker, watchdog  # noqa: E402

def git(*a):
    return subprocess.run(["git", "-C", repo, *a], capture_output=True, text=True, check=True).stdout

commits = git("log", "--reverse", "--format=%H", "--", "data/latest_scan.json").split()
head = json.loads(git("show", f"{commits[-1]}:data/latest_scan.json"))
charts = json.loads(git("show", f"{commits[-1]}:data/charts.json"))
closes = {}
for t, v in charts.items():
    d0, k = date.fromisoformat(v["d0"]), v["daily_from"]
    idx = [pd.Timestamp(d0 + timedelta(days=x)) for x in v["x"][k:]]
    vals = [v["dc"][i] for i in v["ix"][k:]]
    closes[t] = pd.Series(vals, index=idx, dtype=float)
days, d = [], date.fromisoformat(head["date"])
while len(days) < len(head["spy_spark"]):
    if watchdog.is_trading_day(d):
        days.append(pd.Timestamp(d))
    d -= timedelta(days=1)
spy = pd.Series(head["spy_spark"], index=sorted(days), dtype=float)

def ledger_of(scan):
    rows = scan.get("ledger") or scan.get("last_ledger") or []
    df = pd.DataFrame(rows)
    df.attrs["date"] = scan.get("date")
    return df if len(df) else None

COLS = [f"{k}_{h}" for h in tracker.HORIZONS for k in ("ret", "alpha", "hit", "held", "held_since", "ungradable")] + \
       ["entry_date", "entry_close", "ret_now"]
out, prev = [], None
for c in commits:
    scan = json.loads(git("show", f"{c}:data/latest_scan.json"))
    night = pd.Timestamp(scan["date"])
    import io
    led = pd.read_csv(io.StringIO(git("show", f"{c}:data/picks.csv")), parse_dates=["date"])
    for col in tracker.COLS:
        if col not in led:
            led[col] = None
    led["call"] = led["call"].map(tracker.normalize) if hasattr(tracker, "normalize") else led["call"]
    led["lens"] = led["lens"].fillna("mispricing"); led["entry_rule"] = led["entry_rule"].fillna("")
    led = led[tracker.COLS]
    hist = {t: s[s.index <= night] for t, s in closes.items()}
    bench = spy[spy.index <= night]
    prior = ledger_of(prev) if prev else None
    ev = tracker.evaluate(led, hist, bench, prior, incomplete=bool(scan.get("incomplete")), bad_values={})
    stored = {(str(r["date"])[:10], r["ticker"], r.get("lens") or "mispricing"): r for r in (scan.get("ledger") or [])}
    before = {(str(r["date"])[:10], r["ticker"], r.get("lens") or "mispricing"): r for r in (prior.to_dict("records") if prior is not None else [])}
    rows = []
    for r in ev.to_dict("records"):
        key = (str(r["date"])[:10], r["ticker"], r["lens"])
        clean = lambda v: None if v is None or (isinstance(v, float) and math.isnan(v)) else (bool(v) if isinstance(v, bool) else v)
        rows.append({"key": key, "new": {k: clean(r.get(k)) for k in COLS},
                     "prior": {k: clean(before.get(key, {}).get(k)) for k in COLS},
                     "stored": {k: clean(stored.get(key, {}).get(k)) for k in COLS}})
    out.append({"commit": c[:8], "date": scan["date"], "rows": rows})
    prev = scan
json.dump(out, open(dest, "w"), default=str)
print(len(out), "nights")
