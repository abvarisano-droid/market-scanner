"""Read-only reproduction of docs/calendar-independent-audit.md with the 2026-12-29 scan.

python -m scripts.audit_calendar_boundaries
"""
from bisect import bisect_right
import csv
import json
from pathlib import Path

import numpy as np
import pandas as pd

from scanner import tracker

DATA = Path(__file__).resolve().parents[1] / "data"
FILES = {"": "nyse", "TO": "tsx", "SA": "b3", "L": "lse", "DE": "xetra", "PA": "paris",
         "AS": "amsterdam", "MC": "madrid", "MI": "milan", "HE": "helsinki", "T": "tokyo",
         "HK": "hkex", "SS": "shanghai", "NS": "nse", "AX": "asx", "KS": "krx", "KQ": "krx"}
DAYS = pd.date_range("2026-10-01", "2027-12-31")
WINDOWS = (5, 20, 60)


def sessions(stem):
    with (DATA / "calendars" / f"{stem}.csv").open(newline="") as f:
        closed = {pd.Timestamp(r["date"]) for r in csv.DictReader(f) if r["kind"] == "holiday"}
    return [d for d in DAYS if d.day_of_week < 5 and d not in closed]


def sweep(markets):
    rng = np.random.default_rng(42)
    spy = pd.Series(rng.uniform(80, 120, len(DAYS)), DAYS)
    us = markets[""]
    prices, calls, expected = {}, [], []
    for suffix, local in markets.items():
        ticker = "X." + suffix if suffix else "X"
        stock = prices[ticker] = pd.Series(rng.uniform(80, 120, len(DAYS)), DAYS)
        joint = sorted(set(local).intersection(us))
        for signal in us:
            pos = bisect_right(joint, signal)
            if pos == len(joint):
                continue
            entry = joint[pos]
            sign = 1 if len(calls) % 2 else -1
            calls.append(dict(date=signal, ticker=ticker, lens="mispricing", entry_rule="next_close",
                              call="Bullish" if sign == 1 else "Bearish"))
            want = {}
            for n in WINDOWS:
                i = bisect_right(local, entry) + n - 1
                if i < len(local):
                    end = local[i]
                    ref = us[bisect_right(us, end) - 1]
                    want[n] = sign * (stock[end] / stock[entry] - spy[ref] / spy[entry])
            expected.append((entry, want))

    actual = tracker.evaluate(pd.DataFrame(calls), prices, spy)
    counts = dict.fromkeys(WINDOWS, 0)
    for row, (entry, want) in zip(actual.to_dict("records"), expected, strict=True):
        assert row["entry_date"] == str(entry.date()), (row, entry)
        for n in WINDOWS:
            alpha, hit = row[f"alpha_{n}d"], row[f"hit_{n}d"]
            if n in want:
                assert abs(alpha - want[n]) < 1e-12 and hit == (want[n] > .003), (row, n, want)
                counts[n] += 1
            else:
                assert pd.isna(alpha) and pd.isna(hit), (row, n)
    print(len(calls), "entries matched, completed windows", counts)


def independent(pool, markets, n, use_local):
    # Count elapsed sessions between candidate entries, without projecting an exit.
    starts, kept = {}, set()
    for i, row in pool.sort_values("entry_date", kind="stable").iterrows():
        ticker = row.ticker
        suffix = ticker.rsplit(".", 1)[1] if "." in ticker else ""
        days = markets[suffix if use_local else ""]
        key = ticker, row.call
        pos = bisect_right(days, pd.Timestamp(row.entry_date))
        if key not in starts or pos - starts[key] >= n:
            kept.add(i)
            starts[key] = pos
    return kept


def repeats(markets):
    scan = json.loads((DATA / "latest_scan.json").read_text())
    if scan["date"] != "2026-12-29":
        raise ValueError("This comparison needs the 2026-12-29 ledger from 4a31f9d3")
    ledger = pd.DataFrame(scan["ledger"])
    for n in WINDOWS:
        hit = f"hit_{n}d"
        pool = ledger.dropna(subset=[hit])
        old, new = (independent(pool, markets, n, local) for local in (False, True))
        assert set(tracker.once(pool, n).index) == new
        print(n, "sessions, wins and bets before/after",
              [(int(pool.loc[sorted(ids), hit].sum()), len(ids)) for ids in (old, new)])
        for i in sorted(old ^ new):
            r = pool.loc[i]
            print("+" if i in new else "-", r.ticker, r.call, r.lens, r.date[:10], r.entry_date, r[hit])


if __name__ == "__main__":
    calendars = {s: sessions(stem) for s, stem in FILES.items()}
    repeats(calendars)
    sweep(calendars)
