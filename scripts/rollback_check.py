"""One night of grading with whatever scanner/tracker.py is checked out, for docs/ROLLBACK.md. Offline.

python3 -m scripts.rollback_check --night K --prior IN.json --out OUT.json
Prices are the stored proxies of scripts/audit_hold.py's migration: SPY from the scan's spark on NYSE sessions, stocks
from data/charts.json daily closes, plus K flat SPY sessions after the scan date (a night with no new price). With no
--prior the last scan's published ledger (data/latest_scan.json) is the prior.
python3 -m scripts.rollback_check --compare A.json B.json prints how many published windows of A differ in B."""
import argparse
import json
from pathlib import Path

import pandas as pd

from scanner import pipeline, tracker, watchdog

WINDOWS = ("5d", "20d", "60d")


def inputs(nights):
    scan = json.loads(Path("data/latest_scan.json").read_text())
    charts = json.loads(Path("data/charts.json").read_text())
    day, sessions = pd.Timestamp(scan["date"]), []
    while len(sessions) < len(scan["spy_spark"]):
        if watchdog.is_trading_day(day.date()):
            sessions.append(day)
        day -= pd.Timedelta(days=1)
    spy = pd.Series(scan["spy_spark"], index=sessions[::-1])
    day = sessions[0]
    for _ in range(nights):
        day += pd.Timedelta(days=1)
        while not watchdog.is_trading_day(day.date()):
            day += pd.Timedelta(days=1)
        spy.loc[day] = spy.iloc[-1]
    hist = {}
    for ticker, chart in charts.items():
        start = chart["daily_from"]
        dates = pd.Timestamp(chart["d0"]) + pd.to_timedelta(chart["x"][start:], unit="D")
        hist[ticker] = pd.Series([chart["dc"][i] for i in chart["ix"][start:]], index=dates).loc[:day]
    return hist, spy


def published(rows):
    """{(date, ticker, lens, window): (ret, alpha, hit, ungradable)} for every window graded or published as could
    not be graded."""
    out = {}
    for r in rows:
        for w in WINDOWS:
            if r.get("hit_" + w) is not None or r.get("ungradable_" + w):
                out[str(r["date"])[:10], r["ticker"], r["lens"], w] = (
                    r.get("ret_" + w), r.get("alpha_" + w), r.get("hit_" + w), r.get("ungradable_" + w))
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--night", type=int)
    ap.add_argument("--prior")
    ap.add_argument("--out")
    ap.add_argument("--compare", nargs=2)
    a = ap.parse_args()
    if a.compare:
        before, after = (published(json.loads(Path(p).read_text())) for p in a.compare)
        lost = [k for k in before if k not in after]
        changed = [k for k in before if k in after and before[k] != after[k]]
        print(f"published in A {len(before)}, in B {len(after)}, missing in B {len(lost)}, differ {len(changed)}")
        return 1 if lost or changed else 0
    if a.prior:
        prior = pd.DataFrame(json.loads(Path(a.prior).read_text()))
    else:
        prior = pipeline._last_grades()
    hist, spy = inputs(a.night)
    prior.attrs["date"] = str(spy.index[-2].date())
    ev = tracker.evaluate(tracker.load(), hist, spy, prior)
    Path(a.out).write_text(json.dumps(pipeline._clean_records(ev), default=str))
    print("night", a.night, str(spy.index[-1].date()), "published windows", len(published(json.loads(Path(a.out).read_text()))))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
