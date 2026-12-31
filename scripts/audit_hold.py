"""Offline, read-only reproduction for 99127e3d and bd80fd65. Run python3 -m scripts.audit_hold."""
import importlib.util
import json
import math
from pathlib import Path
import subprocess
import tempfile
from unittest.mock import patch

import pandas as pd

from scanner import data, pipeline, tracker, watchdog
from scripts import export_site, export_v5

# Forty warm-up bars also exercise the real 30-bar delivery threshold.
DATES = pd.bdate_range("2026-01-05", periods=121)
D = 40
CASES = ("clean", "bad", "bad_then_gap", "entry_gap", "nan", "cut_tail", "cut_head",
         "split", "reverse", "dividend", "renamed", "stopped", "gone", "corrected",
         "repair9", "repair10", "repair11", "short_repair", "refused", "win", "bad_win")


def version(rev):
    """Load only the local historical tracker, without switching or writing the checkout."""
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "tracker.py"
        path.write_bytes(subprocess.check_output(["git", "show", rev + ":scanner/tracker.py"]))
        spec = importlib.util.spec_from_file_location("scanner.audit_" + rev, path)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod


def oracle(case, n, w):
    """Economic truth from invented cash flows, independent of delivered bars or scanner state.
    One joint session per night, entry on day 1, flat benchmark, long calls only.
    A stopped asset holds its day-3 value. A renamed one continues one for one.
    """
    if n < w + 1:
        return None
    if case in ("win", "bad_win"):
        end = 110
    elif case in ("gone", "stopped"):
        end = 90
    else:
        end = 90 if w == 5 else 120
    if case == "dividend":  # $2 distribution reinvested at $98
        end *= 1 + 2 / 98
    return end / 100 - 1


def download(case, n):
    s = pd.Series(100., DATES[:D + n + 1])
    s.iloc[D + 2:D + 6] = 105.
    s.iloc[D + 6:] = 90.
    s.iloc[D + 7:] = 120.
    if case in ("win", "bad_win"):
        s.iloc[D + 2:] = 110.
        if case == "bad_win" and n >= 3:
            s.iloc[D + 3] = 0.
    elif case == "stopped" or case == "gone":
        s.iloc[D + 3:] = 90.
        s = s.iloc[:D + 4] if case == "stopped" or n <= 3 else s.iloc[:0]
    elif case == "renamed" and n > 3:
        return {"NEW": s}
    elif case == "corrected" and n == 6:
        s.iloc[-1] = 110.
    elif case == "cut_tail" and n >= 5:
        s = s.iloc[:D + 5]
    elif case == "cut_head" and n >= 6:
        s = s.iloc[D + 2:]
    elif case == "entry_gap":
        if n == 1:
            s.iloc[-1] = 0.
        elif n > 1:
            s = s.drop(DATES[D + 1])
    elif case == "refused" and n >= 6:
        s = s.drop(DATES[D + 1]) if n == 6 else s.iloc[:0]
    elif case in ("split", "reverse") and n >= 4:
        s *= .1 if case == "split" else 10
    elif case == "dividend" and n >= 4:
        s.iloc[D + 2:D + 4] = 100.
        s.iloc[:D + 4] *= .98
        s.iloc[D + 4] = 98.
    elif case == "short_repair" and n >= 15:
        s = s.iloc[-25:]
    elif n >= 3:
        if case == "bad" or case == "short_repair" or (case.startswith("repair") and n < 6 + int(case[6:])):
            s.iloc[D + 3] = 0.
        elif case == "bad_then_gap":
            s.iloc[D + 3] = -1. if n == 3 else float("nan")
        elif case == "nan":
            s.iloc[D + 3] = float("nan")
    return {case: s}


def saved(ev):
    return json.loads(json.dumps(pipeline._clean_records(ev), default=str, allow_nan=False))


def compare(mod):
    led = pd.DataFrame([dict(date=DATES[D], ticker=t, call="Bullish", lens="mispricing",
                             entry_rule="next_close", entry=100., index="x") for t in CASES])
    results = {t: [] for t in CASES}
    prior = None
    for n in range(1, 81):
        bad, frames = {}, {}
        for case in CASES:
            for t, s in download(case, n).items():
                frames.update(data._split(s.to_frame("Close"), [t], bad, frames))
        spy = pd.Series(100., DATES[:D + n + 1])
        ev = mod.evaluate(led, {t: f.Close for t, f in frames.items()}, spy, prior, bad_values=bad)
        rows = saved(ev)
        prior = pd.DataFrame(rows)
        prior.attrs["date"] = str(spy.index[-1].date())
        for row in rows:
            case = row["ticker"]
            if case in ("split", "reverse", "dividend"):
                assert row["entry_close"] == 100. and row["entry_date"] == str(DATES[D + 1].date())
            states = []
            for w in (5, 20, 60):
                want = oracle(case, n, w)
                got = row[f"alpha_{w}d"]
                if want is None:
                    assert got is None
                    states.append(".")
                elif got is not None:
                    ok = math.isclose(got, want, abs_tol=1e-10) and row[f"hit_{w}d"] == (want > .003)
                    states.append("=" if ok else "X")
                elif row[f"hit_{w}d"] is False:
                    states.append("M")
                elif row[f"ungradable_{w}d"]:
                    states.append("U")
                else:
                    states.append("H" if row[f"held_{w}d"] else "?")
            results[case].append("".join(states))
    print("case, final 5/20/60, due window-nights wrong / waiting without hold / held / ungradable, final 5d alpha")
    for row in rows:
        t = row["ticker"]
        log = "".join(results[t])
        print(t, results[t][-1], *(log.count(k) for k in "X?HU"), row["alpha_5d"])
    return rows


def benchmark():
    refused = 0
    with patch.object(pipeline, "_sleep"), patch.object(pipeline.log, "warning"):
        for n in range(1, 81):
            spy = pd.Series(100., DATES[:D + n + 1])
            spy.iloc[-1] = (0., -1., float("inf"), float("nan"))[n % 4]
            prices = data._split(spy.to_frame("Close"), ["SPY"], {}, {})
            with patch.object(data, "prices", return_value=prices) as fetch:
                try:
                    pipeline._wait_for_session(spy.index[-1])
                except (pipeline.BenchmarkRefused, pipeline.StaleSession):
                    refused += 1
                    assert fetch.call_count == 4
    print("bad SPY nights stopped", refused, "of 80 expected")
    assert refused == 80


def totals(rows):
    for pair in (("bad", "win"), ("clean", "win"), ("clean", "bad_win")):
        subset = [r for r in rows if r["ticker"] in pair]
        scan = dict(date=str(DATES[-1].date()), ledger=subset)
        track = export_site.build_track(scan, sample=True)
        v5 = export_v5.build_v5(scan, {})
        print(pair, track["by_lens"]["mispricing"]["windows"]["5"],
              v5["report"]["lenses"]["mispricing"]["windows"]["5"])
        js = 'const a=require("./site/answer.js"); console.log(a.weekly(JSON.parse(process.argv[1]),process.argv[2],2))'
        print(subprocess.check_output(["node", "-e", js, json.dumps(v5["stocks"]), scan["date"]], text=True))
    mixed = export_site.build_track(dict(date=str(DATES[-1].date()), ledger=rows), sample=True)
    print("all calls / graded / pending / could_not_grade / individual void windows",
          len(rows), len(mixed["graded"]), mixed["pending"], mixed["could_not_grade"], len(mixed["ungradable"]))


def migration():
    # Chart daily closes and dated spark reconstruction are proxies. Add one flat SPY close.
    scan = json.loads(Path("data/latest_scan.json").read_text())
    charts = json.loads(Path("data/charts.json").read_text())
    day = pd.Timestamp(scan["date"])
    sessions = []
    while len(sessions) < len(scan["spy_spark"]):
        if watchdog.is_trading_day(day.date()):
            sessions.append(day)
        day -= pd.Timedelta(days=1)
    spy = pd.Series(scan["spy_spark"], index=sessions[::-1])
    next_day = sessions[0] + pd.Timedelta(days=1)
    spy.loc[next_day] = spy.iloc[-1]
    hist = {}
    for ticker, chart in charts.items():
        start = chart["daily_from"]
        dates = pd.Timestamp(chart["d0"]) + pd.to_timedelta(chart["x"][start:], unit="D")
        prices = pd.Series([chart["dc"][i] for i in chart["ix"][start:]], index=dates)
        hist[ticker] = prices.loc[:next_day]
    led, prior = tracker.load(), pipeline._last_grades()
    old = version("a5c0bd24")

    def compare_rows(before, after):
        def key(r):
            return str(r["date"])[:10], r["ticker"], r["lens"]
        rows = {key(r): r for r in saved(after)}
        graded = changed = hits = moved = 0
        for r in saved(before):
            a = rows[key(r)]
            moved += r["entry_date"] is not None and r["entry_date"] != a["entry_date"]
            for w in ("5d", "20d", "60d"):
                if r["hit_" + w] is not None:
                    graded += 1
                    hits += r["hit_" + w] != a["hit_" + w]
                    changed += any(r[k + w] != a[k + w] for k in ("ret_", "alpha_", "hit_"))
        print("rows, published, changed, hit changed or lost, entry moved", len(before), graded, changed, hits, moved)

    for mod in (version("bd80fd65"), tracker):
        print(mod.__name__, "migration", scan["date"], "to", next_day.date())
        first = pd.DataFrame(saved(mod.evaluate(led, hist, spy, prior)))
        compare_rows(prior, first)
        print("entry dates, entry closes, late marks before and after",
              first.entry_date.count(), first.entry_close.count(), prior.late_entry.count(), first.late_entry.count())
        rolled = old.evaluate(led, hist, spy, first)
        print("rollback on same inputs, removed fields", sorted(set(first) - set(rolled)))
        compare_rows(first, rolled)


if __name__ == "__main__":
    benchmark()
    for module in (version("bd80fd65"), tracker):
        print(module.__name__)
        rows = compare(module)
    totals(rows)
    half = tracker.entry_close_utc("AAA", "2026-11-27")
    print("Nov 27 half day, modeled close", half, "19:00 UTC publication marked late", pd.Timestamp("2026-11-27 19:00Z") > half)
    migration()
