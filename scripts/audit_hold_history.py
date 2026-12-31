"""Read-only sensitivity check. Run python3 -m scripts.audit_hold_history from the repository root.

Charts are a separate download. Their absence cannot establish a delisting or its cause.
Use stored grades and entry dates, never rebuild a published return from chart prices.
"""
from collections import defaultdict
from datetime import date, timedelta
import json
from pathlib import Path
import subprocess

import pandas as pd

from scanner import tracker, watchdog


def chart_days(charts, cutoff):
    result = {}
    for ticker, chart in charts.items():
        start = date.fromisoformat(chart["d0"])
        dates = (start + timedelta(days=x) for x in chart["x"][chart["daily_from"]:])
        result[ticker] = {d for d in dates if d <= cutoff}
    return result


def windows(rows, bars, cutoff):
    """Match the current calendar rule using just the dates in the stored charts."""
    markets = defaultdict(set)
    day = min(r["entry"] for r in rows)
    while day <= cutoff:
        if watchdog.is_trading_day(day):
            markets[""].add(day)
        day += timedelta(days=1)
    for ticker, dates in bars.items():
        if "." in ticker:
            markets[ticker.rsplit(".", 1)[1]].update(dates)
    calendars = {suffix: sorted(days) for suffix, days in markets.items()}
    for row in rows:
        ticker, entry = row["ticker"], row["entry"]
        suffix = ticker.rsplit(".", 1)[1] if "." in ticker else ""
        sessions = [d for d in calendars.get(suffix, ()) if d > entry]
        dates = bars.get(ticker, set())
        for h, length in tracker.HORIZONS.items():
            if len(sessions) >= length:
                end = sessions[length - 1]
                yield (row["i"], h, end, entry in dates and end in dates,
                       bool(set(sessions[:length - 1]) - dates))


def rate(frame, h, omitted=(), misses=()):
    """Reapply the record's repeat filter separately to each hypothetical pool."""
    hit = "hit_" + h
    pool = frame.loc[(frame[hit].notna() | frame.index.isin(misses)) & ~frame.index.isin(omitted)].copy()
    pool.loc[pool.index.isin(misses), hit] = False
    bets = tracker.once(pool, tracker.HORIZONS[h])
    wins = int(bets[hit].sum())
    return f"{wins}/{len(bets)} ({100 * wins / len(bets):.2f}%)" if len(bets) else "n/a"


def main():
    scan = json.loads(Path("data/latest_scan.json").read_text())
    cutoff = date.fromisoformat(scan["date"])
    ledger = pd.DataFrame(scan["ledger"])
    rows = [dict(i=i, ticker=r.ticker, entry=date.fromisoformat(r.entry_date))
            for i, r in ledger.dropna(subset=["entry_date"]).iterrows()]
    latest = chart_days(json.loads(Path("data/charts.json").read_text()), cutoff)
    # Check snapshots separately for temporary holes. Keep the union only to locate last observed trades.
    seen, historical_gaps = defaultdict(set), set()
    revisions = subprocess.check_output(["git", "log", "--format=%H", "--", "data/charts.json"], text=True).split()
    for rev in revisions:
        snapshot = json.loads(subprocess.check_output(["git", "show", rev + ":data/latest_scan.json"]))
        asof = min(cutoff, date.fromisoformat(snapshot["date"]))
        bars = chart_days(json.loads(subprocess.check_output(["git", "show", rev + ":data/charts.json"])), cutoff)
        for t, dates in bars.items():
            seen[t].update(dates)
        dated = {t: {d for d in dates if d <= asof} for t, dates in bars.items()}
        gaps = defaultdict(list)
        for i, h, end, endpoints, gap in windows(rows, dated, asof):
            if endpoints and gap:
                historical_gaps.add((i, h))
                gaps[h].append((ledger.at[i, "ticker"], str(end)))
        if gaps:
            print("Interior only", asof, rev[:8], dict(gaps))
    print(scan["date"], len(ledger), "calls,", len(revisions), "chart snapshots")
    missing = set(ledger.ticker) - latest.keys()
    print("Absent now, last dated chart bars", {t: str(max(seen[t])) for t in sorted(missing) if seen[t]})
    due = list(windows(rows, latest, cutoff))
    for h in tracker.HORIZONS:
        hit = "hit_" + h
        current = [(i, end, both, gap) for i, key, end, both, gap in due if h == key]
        gaps = [i for i, _, both, gap in current if both and gap]
        print(h, len(current), "due,", ledger[hit].count(), "published,", rate(ledger, h))
        print("Interior only, latest", gaps, "ever", sum(key == h for _, key in historical_gaps))
        print("Missing endpoint despite chart", [(ledger.at[i, "ticker"], str(end)) for i, end, both, _ in current
                                                if not both and ledger.at[i, "ticker"] in latest])
        for label, ids in (
            ("Absent chart", [i for i, *_ in current if ledger.at[i, "ticker"] in missing]),
            ("Last bar before exit", [i for i, end, *_ in current
                                      if seen[ledger.at[i, "ticker"]] and max(seen[ledger.at[i, "ticker"]]) < end]),
            ("All chart gaps", [i for i, _, both, gap in current if not both or gap]),
        ):
            grades = ledger.loc[ids, hit].dropna()
            print(label, len(ids), "due,", int(grades.sum()), "hits,", len(grades) - int(grades.sum()), "misses,",
                  len(ids) - len(grades), "pending. Exclude", rate(ledger, h, omitted=ids),
                  "as misses", rate(ledger, h, misses=grades.index))
            if len(ids) > len(grades):
                print("If pending ones also expire as misses", rate(ledger, h, misses=ids))


if __name__ == "__main__":
    main()
