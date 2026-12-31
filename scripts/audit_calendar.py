"""Ten invented foreign paths over 80 nights inside the calendar files' range (2026-10-01 to 2027-12-31).

Run python3 -m scripts.audit_calendar. Each path feeds the real splitter and tracker with JSON round trips, one night
per NYSE session. The oracle reads data/calendars/*.csv with the csv module only (not scanner.calendars): the
entry is the first local session after the signal on which NYSE was also open, the exit the n-th local session
after it, and SPY is read on the exit day or, when NYSE was shut that day, on the last NYSE session before it.
No calendar (Shenzhen) or a window past the file's last date has no truth: any grade there is wrong.
States as in scripts/audit_hold.py: = agrees, X a published grade that differs, U could not be graded, H held,
? due without a hold, . not due."""
import csv
import json
import math
from datetime import date, timedelta
from pathlib import Path

import numpy as np
import pandas as pd

from scanner import data, tracker
from scripts import audit_hold as sim

CAL = Path(__file__).resolve().parent.parent / "data" / "calendars"
FIRST, LAST = date(2026, 10, 1), date(2027, 12, 31)
WINDOWS = (5, 20, 60)


def closed(stem):
    with (CAL / f"{stem}.csv").open(newline="") as f:
        return {date.fromisoformat(r["date"]) for r in csv.DictReader(f) if r["kind"] == "holiday"}


def sessions(stem, start, end):
    if stem is None:
        return []
    shut = closed(stem)
    out, d = [], start
    while d <= min(end, LAST):
        if d >= FIRST and d.weekday() < 5 and d not in shut:
            out.append(d)
        d += timedelta(days=1)
    return out


def walk(days, seed):
    rng = np.random.default_rng(seed)
    return pd.Series(100 * np.exp(np.cumsum(rng.normal(0, .02, len(days)))), pd.to_datetime(days))


# name: (ticker, calendar file, signal date, fault)
PATHS = {
    "tokyo_golden_week": ("A.T", "tokyo", date(2027, 4, 22), None),
    "tokyo_us_good_friday": ("B.T", "tokyo", date(2027, 3, 17), None),
    "tokyo_lost_session": ("C.T", "tokyo", date(2027, 3, 1), "drop_local"),
    "tokyo_spy_exit_late": ("D.T", "tokyo", date(2027, 3, 1), "spy_exit_late"),
    "tokyo_saturday_bar": ("E.T", "tokyo", date(2027, 3, 1), "saturday"),
    "hkex_half_day": ("F.HK", "hkex", date(2026, 12, 21), None),
    "lse_christmas": ("G.L", "lse", date(2026, 12, 21), None),
    "b3_carnival": ("H.SA", "b3", date(2027, 2, 3), "spy_interior_gap"),
    "shenzhen_no_calendar": ("I.SZ", None, date(2027, 3, 1), None),
    "tokyo_calendar_end": ("J.T", "tokyo", date(2027, 11, 15), None),
}


def build(name):
    ticker, stem, signal, fault = PATHS[name]
    us = sessions("nyse", signal - timedelta(days=30), signal + timedelta(days=200))
    local = sessions(stem, signal - timedelta(days=30), signal + timedelta(days=200)) if stem else \
        [d for d in pd.bdate_range(signal - timedelta(days=30), signal + timedelta(days=200)).date]
    if name == "tokyo_calendar_end":  # the stock keeps trading into 2028, past the file
        local = local + [d for d in pd.bdate_range("2028-01-04", "2028-06-30").date]
        us = us + [d for d in pd.bdate_range("2028-01-03", "2028-06-30").date]
    seed = sum(map(ord, name))
    return ticker, stem, signal, fault, walk(local, seed), walk(us, seed + 1)


def oracle(stem, signal, stock, spy, w):
    """The true excess at window w, or None when no calendar says which sessions count."""
    if stem is None:
        return None
    us = set(spy.index.date)
    local = sessions(stem, signal + timedelta(days=1), date(2028, 12, 31))
    entry = next(d for d in local if d in us)
    after = [d for d in local if d > entry]
    if len(after) < w:
        return None
    end = after[w - 1]
    ref = max(d for d in us if d <= end)
    return float((stock[pd.Timestamp(end)] / stock[pd.Timestamp(entry)] - 1)
                 - (spy[pd.Timestamp(ref)] / spy[pd.Timestamp(entry)] - 1)), end


def feed(name, night, stock, spy, signal):
    """(stock closes, SPY closes) as the download would give them on this night."""
    _, _, _, fault, _, _ = build(name)
    s, b = stock[stock.index <= night].copy(), spy[spy.index <= night].copy()
    local = list(stock.index[stock.index > pd.Timestamp(signal)])
    if fault == "drop_local":  # one Tokyo session never arrives (no other listing can fill it)
        s = s.drop(local[3], errors="ignore")
    elif fault == "spy_exit_late":  # SPY's 5 day exit close is missing for 5 nights, then arrives
        exit5 = local[5]
        if night <= exit5 + pd.Timedelta(days=7):
            b = b.drop(exit5, errors="ignore")
    elif fault == "saturday":  # a stray Saturday bar at a wild price on both
        sat = local[2] + pd.Timedelta(days=(5 - local[2].weekday()) % 7)
        if night >= sat:
            s.loc[sat], b.loc[sat] = 900., 1.
            s, b = s.sort_index(), b.sort_index()
    elif fault == "spy_interior_gap":  # SPY lacks an interior session every night: not needed for grading
        b = b.drop(b.index[(b.index > pd.Timestamp(signal))][:3][-1:], errors="ignore")
    return s, b


def run():
    table = {}
    for name in PATHS:
        ticker, stem, signal, fault, stock, spy = build(name)
        led = pd.DataFrame([dict(date=pd.Timestamp(signal), ticker=ticker, call="Bullish", lens="mispricing",
                                 entry_rule="next_close", entry=100., index="x")])
        truth = {w: oracle(stem, signal, stock, spy, w) for w in WINDOWS}
        nights = [d for d in spy.index if d > pd.Timestamp(signal)][:80]
        prior, states, wrong, waiting, stopped = None, {w: [] for w in WINDOWS}, 0, 0, 0
        for night in nights:
            s, b = feed(name, night, stock, spy, signal)
            if night not in b.index:  # no SPY bar for tonight: the scan stops and writes nothing (StaleSession)
                stopped += 1
                continue
            bad, frames = {}, {}
            frames.update(data._split(s.to_frame("Close"), [ticker], bad, frames))
            ev = tracker.evaluate(led, {t: f.Close for t, f in frames.items()}, b, prior, bad_values=bad)
            rows = json.loads(json.dumps(sim.saved(ev), default=str))
            prior = pd.DataFrame(rows)
            prior.attrs["date"] = str(night.date())
            r = rows[0]
            for w in WINDOWS:
                t = truth[w]
                due = t is not None and night.date() >= t[1]
                graded = r.get(f"alpha_{w}d") is not None
                if graded and (t is None or not math.isclose(r[f"alpha_{w}d"], t[0], abs_tol=1e-9)):
                    st = "X"
                elif graded:
                    st = "="
                elif r.get(f"ungradable_{w}d"):
                    st = "U"
                elif r.get(f"held_{w}d"):
                    st = "H"
                elif due:
                    st = "?"
                else:
                    st = "."
                states[w].append(st)
                wrong += st == "X"
                waiting += st == "?"
        last = {w: states[w][-1] for w in WINDOWS}
        reason = next((r.get(f"held_{w}d") or r.get(f"ungradable_{w}d") for w in WINDOWS
                       if r.get(f"held_{w}d") or r.get(f"ungradable_{w}d")), "")
        table[name] = dict(final="".join(last[w] for w in WINDOWS), wrong=wrong, waiting=waiting, stopped=stopped,
                           reason=reason)
    return table


def half_day_marks():
    """A call published at 05:00 UTC on 2026-12-24 enters at that day's close: late for HKEX (12:00 local, 04:00
    UTC), not for London (12:30 local and UTC) or New York (13:00 local, 18:00 UTC)."""
    at = pd.Timestamp("2026-12-24 05:00Z")
    return {t: bool(at > tracker.entry_close_utc(t, "2026-12-24")) for t in ("F.HK", "G.L", "AAPL")}


if __name__ == "__main__":
    print("case, final 5/20/60, wrong window-nights, due without hold, stopped nights, last reason")
    for name, r in run().items():
        print(name, r["final"], r["wrong"], r["waiting"], r["stopped"], r["reason"])
    print("published 05:00 UTC on 2026-12-24 marked late:", half_day_marks())
