import json, sys
from datetime import date, timedelta
sys.path.insert(0, sys.argv[1])
from scanner.watchdog import is_trading_day
d = json.load(open(f"{sys.argv[1]}/data/latest_scan.json")); L, asof = d["ledger"], d["date"]
def after(x, n):
    x = date.fromisoformat(x)
    while n:
        x += timedelta(days=1); n -= is_trading_day(x)
    return x.isoformat()
for h, w in (("5d", 5), ("20d", 20)):
    due = [r for r in L if (r["entry_date"] or after(r["date"][:10], 1)) and after((r["entry_date"] or after(r["date"][:10], 1)), w) <= asof]
    miss = [r for r in due if r[f"hit_{h}"] is None]
    print(h, "due by calendar:", len(due), "graded:", len(due) - len(miss), "due but ungraded:", len(miss))
    by = {}
    for r in miss: by.setdefault(r["ticker"], []).append(r)
    for t, rs in sorted(by.items(), key=lambda kv: -len(kv[1]))[:15]:
        print("  ", t, rs[0]["index"], len(rs), "calls", sorted({r["lens"] + ":" + r["call"] for r in rs}),
              "entry", rs[0]["entry_date"], "ret_now", None if rs[0]["ret_now"] is None else round(rs[0]["ret_now"], 3))
print("no entry at all:", sum(r["entry_date"] is None for r in L))
