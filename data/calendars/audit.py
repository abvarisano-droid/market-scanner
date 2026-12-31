"""Read-only audit of the 2026-12-29 scan. Run with Python from any directory."""
import csv
import json
from collections import Counter
from datetime import date, timedelta
from pathlib import Path

HERE = Path(__file__).resolve().parent
MARKET = {
    "TO": "tsx", "SA": "b3", "L": "lse", "DE": "xetra", "PA": "paris",
    "AS": "amsterdam", "MC": "madrid", "MI": "milan", "HE": "helsinki",
    "T": "tokyo", "HK": "hkex", "SS": "shanghai", "NS": "nse", "AX": "asx", "KS": "krx", "KQ": "krx",
}


def market(ticker):
    return MARKET[ticker.rsplit(".", 1)[1]] if "." in ticker else "us"


def sessions():
    first = date(2026, 10, 1)
    days = (first + timedelta(days=i) for i in range((date(2028, 1, 1) - first).days))
    weekdays = {d.isoformat() for d in days if d.weekday() < 5}
    calendars, early = {}, {}
    for path in HERE.glob("*.csv"):
        with path.open(encoding="utf-8", newline="") as f:
            rows = {r["date"]: r["kind"] for r in csv.DictReader(f)}
        calendars[path.stem] = weekdays - {d for d in rows if rows[d] == "holiday"}
        early[path.stem] = {d for d in rows if rows[d] == "early_close"}
    calendars["us"], early["us"] = calendars["nyse"], early["nyse"]
    # NSE circular CMTR76941. Weekend sessions stay outside the weekday CSVs.
    calendars["nse"].add("2026-11-08")
    return calendars, early


def audit():
    scan = json.loads((HERE.parent / "latest_scan.json").read_bytes())
    if scan["date"] != "2026-12-29":
        raise ValueError("Use the 2026-12-29 snapshot for this historical comparison")
    charts = json.loads((HERE.parent / "charts.json").read_bytes())
    for rows in (scan["table"], scan["ledger"], scan["table"] + scan["ledger"]):
        print(Counter(map(market, {r["ticker"] for r in rows})))
    calendars, early = sessions()
    us = calendars["us"]
    counts = Counter()
    for row in scan["ledger"]:
        ticker, start = row["ticker"], row["entry_date"]
        venue = market(ticker)
        if start in early.get(venue, set()):
            counts[0, f"early entry {start} {venue}"] += 1
        for n in (5, 20, 60):
            if row[f"hit_{n}d"] is None:
                continue
            counts[n, "graded"] += 1
            if venue not in calendars:
                counts[n, "no calendar"] += 1
                continue
            local = calendars[venue]
            dates = sorted(d for d in local if d > start)[:n]
            end = dates[-1]
            us_only = any(start < d <= end for d in us - local)
            local_only = any(start < d <= end for d in local - us)
            different = us_only or local_only
            short = any(start <= d <= end for d in early[venue])
            counts[n, "US open, local closed"] += us_only
            counts[n, "local open, US closed"] += local_only
            counts[n, "US session mismatch"] += different
            counts[n, "different end"] += end != sorted(d for d in us if d > start)[n - 1]
            counts[n, "early close"] += short
            counts[n, "foreign early close"] += short and venue != "us"
            counts[n, "early entry"] += start in early[venue]
            counts[n, "either"] += short or different
            chart = charts.get(ticker)
            if not chart:
                counts[n, "no chart"] += 1
                continue
            base = date.fromisoformat(chart["d0"])
            bars = [(base + timedelta(days=x)).isoformat()
                    for x in chart["x"][chart["daily_from"]:]]
            observed = [d for d in bars if start < d <= scan["date"]][:n]
            if len(observed) < n or start not in bars:
                counts[n, "incomplete bars"] += 1
            elif observed != dates:
                counts[n, "bar difference"] += 1
                print(ticker, start, n, sorted(set(observed) ^ set(dates)))
            else:
                counts[n, "bars agree"] += 1
    for key, value in sorted(counts.items()):
        print(*key, value)


if __name__ == "__main__":
    audit()
