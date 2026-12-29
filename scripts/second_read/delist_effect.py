"""Rough effect of grading the three due-but-ungraded calls. Their price history is not in the repo, so the
'last known close' is the last signal close logged in data/picks.csv (an approximation, labelled as such)."""
import csv, json, sys
from datetime import date, timedelta
repo = sys.argv[1]; sys.path.insert(0, repo)
from scanner.watchdog import is_trading_day
from scanner import record
d = json.load(open(f"{repo}/data/latest_scan.json")); L, asof = d["ledger"], d["date"]
sess, x = [], date.fromisoformat(asof)
while len(sess) < 60:
    if is_trading_day(x): sess.append(x.isoformat())
    x -= timedelta(days=1)
spy = dict(zip(sorted(sess), d["spy_spark"]))
def after(s, n):
    x = date.fromisoformat(s)
    while n:
        x += timedelta(days=1); n -= is_trading_day(x)
    return x.isoformat()
picks = [r for r in csv.DictReader(open(f"{repo}/data/picks.csv"))]
closes = {}
for r in picks: closes.setdefault(r["ticker"], {})[r["date"][:10]] = float(r["entry"])
for t in ("PCRX", "KPTI", "LVWR"):
    rows = [r for r in L if r["ticker"] == t]
    c = closes[t]; last_day = max(c)
    for r in rows:
        sig = r["date"][:10]; e_day = after(sig, 1); g_day = after(e_day, 20)
        e = c.get(e_day)  # entry close = next session's logged close if that day was logged
        if e is None:
            print(t, r["lens"], r["call"], sig, "entry close", e_day, "not in picks.csv: cannot estimate"); continue
        px = c[max(k for k in c if k <= g_day)]
        sret = px / e - 1; bret = spy[g_day] / spy[e_day] - 1
        sg = 1 if r["call"] == "Bullish" else -1; ex = sg * (sret - bret)
        print(t, r["lens"], r["call"], sig, f"entry {e_day} {e:.4g} last known {px:.4g} ({last_day}) stock {100*sret:+.1f}% SPY {100*bret:+.1f}% excess {100*ex:+.1f}pt hit {record.is_hit(ex)}")
