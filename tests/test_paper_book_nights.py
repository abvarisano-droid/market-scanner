"""Walk invented 30-night sequences against an independent shadow ledger. No network.

Default 20 seeds (under a minute). All 200: PAPER_BOOK_NIGHTS=200 python -m pytest tests/test_paper_book_nights.py
"""
from __future__ import annotations

import json
import os
import random
import socket
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pytest

from scanner import calendars
from scanner.paper import book, journal, nyse_calendar
from tests.paper_book_shadow import Shadow, RULES, entry_day, sessions_from

pytestmark = pytest.mark.filterwarnings("ignore::UserWarning")

N_SEEDS_DEFAULT = 20
N_SEEDS_ALL = 200


def n_seeds():
    raw = os.environ.get("PAPER_BOOK_NIGHTS", str(N_SEEDS_DEFAULT))
    try:
        n = int(raw)
    except ValueError:
        n = N_SEEDS_DEFAULT
    return max(1, min(n, N_SEEDS_ALL))


@pytest.fixture(autouse=True)
def _no_network(monkeypatch):
    def refuse(*a, **k):
        raise AssertionError("network used")
    monkeypatch.setattr(socket.socket, "connect", refuse)
    monkeypatch.setattr(socket, "getaddrinfo", refuse)


def ts(text):
    return datetime.fromisoformat(text).replace(tzinfo=timezone.utc)


def pay(r):
    return json.loads(r["payload"])


TICKERS = [
    "AAA", "BBB", "CCC", "DDD", "EEE", "FFF", "GGG", "HHH", "III", "JJJ",
    "KKK", "LLL", "MMM", "NNN", "OOO", "PPP", "QQQ", "RRR", "SSS", "TTT",
    "UUU", "VVV", "PENNY", "THIN", "7203.T", "005930.KS", "0005.HK", "VOD.L",
    "INFY.NS", "000001.SZ",
]
US_LIQUID = [t for t in TICKERS if "." not in t and t not in ("PENNY", "THIN")]
RESERVED = {"AAA", "BBB", "CCC", "DDD", "EEE", "FFF", "GGG", "UUU", "PENNY", "THIN", "7203.T", "005930.KS"}
VIEWS = ("mispricing", "swing", "short_term")
STARTS = ("2026-11-20", "2026-12-10", "2026-12-23", "2026-12-31")
FIRED_KEYS = (
    "missed_night", "after_midnight_utc", "two_runs_one_night",
    "crash_journal_marks", "no_sp500", "vanished_stock",
    "split_2_for_1", "split_10_for_1", "split_1_for_20",
    "tokyo_holiday_only", "seoul_holiday_only", "half_day",
    "both_sides", "more_calls_than_places", "last_of_20_days",
    "gap_through_stop", "gap_through_target",
)


def session_list(sfx, start, end):
    out, d = [], date.fromisoformat(start)
    last = date.fromisoformat(end)
    while d <= last:
        try:
            if calendars.covers(sfx, d) and calendars.is_session(sfx, d):
                out.append(d.isoformat())
        except ValueError:
            pass
        d += timedelta(days=1)
    return out


def make_bars(sfx, start, end, rng, px=100.0, volume=1_000_000.0):
    rows = []
    for d in session_list(sfx, start, end):
        drift = rng.uniform(-0.012, 0.012)
        o = max(0.5, px * (1 + rng.uniform(-0.004, 0.004)))
        c = max(0.5, o * (1 + drift))
        span = max(0.05, abs(c - o) + px * rng.uniform(0.004, 0.02))
        h = max(o, c) + span * rng.uniform(0.1, 0.6)
        low = min(o, c) - span * rng.uniform(0.1, 0.6)
        low = max(0.25, low)
        if h < low:
            h = low + 0.05
        rows.append((d, round(o, 4), round(h, 4), round(low, 4), round(c, 4), volume))
        px = c
    return rows, px


class World:
    def __init__(self, rng, genesis_day):
        self.rng = rng
        self.gone = set()
        self.scale = {}
        self.bars = {"SPY": make_bars("", "2026-10-01", "2027-03-15", random.Random(rng.randint(0, 10**9)), 500.0, 8e7)[0]}
        self.px = {}
        for t in TICKERS:
            sfx = calendars.suffix(t)
            if sfx not in book.OPENS and t != "000001.SZ":
                continue
            vol = 50_000.0 if t == "THIN" else 1_000_000.0
            px0 = 4.2 if t == "PENNY" else rng.uniform(20, 180)
            rows, px = make_bars(sfx or "", "2026-10-01", "2027-03-15", random.Random(rng.randint(0, 10**9)), px0, vol)
            self.bars[t] = rows
            self.px[t] = px

    def fetch(self, tickers, through_date):
        out = {}
        for t in tickers:
            if t in self.gone or t not in self.bars:
                continue
            fac = self.scale.get(t, 1.0)
            rows = []
            for b in self.bars[t]:
                if b[0] > through_date:
                    break
                ohlc = tuple(round(x * fac, 6) for x in b[1:5])
                vol = b[5] if len(b) > 5 else 0.0
                rows.append((b[0], *ohlc, vol))
            if rows:
                out[t] = rows
        return out


def pick(day, ticker, call="Bullish", lens="swing", score=None, confidence=None, run_id=""):
    if score is None and confidence is None:
        score = 80.0 if call == "Bullish" else 20.0
    return {"date": day, "ticker": ticker, "call": call, "lens": lens, "score": score,
            "confidence": confidence, "run_id": run_id}


def _call(day, ticker, call, lens, strength):
    if lens == "mispricing":
        return pick(day, ticker, call, lens, confidence=strength)
    if call == "Bearish":
        return pick(day, ticker, call, lens, score=100.0 - strength)
    return pick(day, ticker, call, lens, score=strength)


def scan_before(scan_days, holiday):
    prior = [d for d in scan_days if d < holiday]
    return prior[-1] if prior else (scan_days[0] if scan_days else None)


def build_picks(rng, scan_days, force):
    picks = []
    pool = [t for t in US_LIQUID if t not in RESERVED]
    tokyo_scan = scan_before(scan_days, "2026-11-23") or scan_before(scan_days, "2026-12-31") or scan_before(scan_days, "2027-01-11")
    seoul_scan = scan_before(scan_days, "2026-12-31")
    last = scan_days[-1] if scan_days else None
    first = scan_days[0] if scan_days else None
    for i, d in enumerate(scan_days):
        day_picks = []
        if d == first:
            early = [
                ("AAA", "Bullish", "mispricing", 99.0),
                ("BBB", "Bullish", "swing", 99.0),
                ("CCC", "Bullish", "short_term", 99.0),
                ("DDD", "Bullish", "mispricing", 98.0),
                ("EEE", "Bullish", "swing", 98.0),
                ("FFF", "Bullish", "short_term", 98.0),
            ]
            for t, call, lens, s in early:
                day_picks.append(_call(d, t, call, lens, s))
        if force.get("tokyo") and d == tokyo_scan:
            day_picks.append(_call(d, "7203.T", "Bullish", "mispricing", 97.0))
        if force.get("seoul") and d == seoul_scan:
            day_picks.append(_call(d, "005930.KS", "Bullish", "swing", 97.0))
        if force.get("both_sides") and i % 3 == 0:
            day_picks.append(_call(d, "GGG", "Bullish", "swing", 90.0))
            day_picks.append(_call(d, "GGG", "Bearish", "short_term", 90.0))
        if force.get("last_day") and d == last:
            day_picks.append(_call(d, "UUU", "Bullish", "short_term", 99.0))
        extras = 12 if force.get("more_calls") else rng.randint(2, 6)
        chosen = rng.sample(pool, k=min(extras, len(pool)))
        for j, t in enumerate(chosen):
            lens = VIEWS[j % 3]
            call = "Bearish" if rng.random() < 0.2 else "Bullish"
            day_picks.append(_call(d, t, call, lens, rng.uniform(70, 96)))
        day_picks.append(_call(d, "PENNY", "Bearish", "swing", 80.0))
        day_picks.append(_call(d, "THIN", "Bearish", "short_term", 80.0))
        if rng.random() < 0.2:
            day_picks.append(pick(d, "000001.SZ", "Bullish", "swing", score=99.0))
        picks.extend(day_picks)
    return picks


def pubs_for(picks, at="T22:00:00"):
    return {(p["date"], p["ticker"], p["lens"], p["run_id"]): ts(p["date"] + at) for p in picks}


def book_snap(rows, bars, now, marks):
    today = now.date().isoformat()
    seen = {t: [b for b in v if b[0] < today] for t, v in bars.items()}
    every = book.positions(rows)
    filled = [p for p in every if p.get("FILL") and not p.get("VOID")]
    opened, closed = [], []
    for p in filled:
        if p.get("EXIT"):
            closed.append({
                "ticker": p["ticker"], "entry_session": p["entry_session"], "exit_session": p["exit_session"],
                "exit_price": p["exit_price"], "reason": p["reason"], "pnl": p["pnl"],
                "split_suspected": bool(p.get("split_suspected")),
                "history_unclear": bool(p.get("history_unclear")),
            })
        else:
            opened.append({
                "ticker": p["ticker"], "entry_session": p["entry_session"], "side": p["side"],
                "entry_price": p["entry_price"], "stop": p["stop"], "target": p["target"],
                "notional": p["notional"],
            })
    through = (now.date() - timedelta(days=1)).isoformat()
    eq = book.equity(filled, seen, through, book.latest_marks(marks))
    cash = RULES["start_equity"] + sum(c["pnl"] for c in closed) - sum(o["notional"] for o in opened)
    pending = sorted((p["ticker"], p["entry_session"]) for p in every if not (p.get("FILL") or p.get("VOID")))
    return {"equity": eq, "cash": cash, "open": sorted(opened, key=lambda x: (x["entry_session"], x["ticker"])),
            "closed": sorted(closed, key=lambda x: (x["exit_session"], x["ticker"], x["entry_session"])),
            "pending": pending,
            "voids": sorted((p["ticker"], p["entry_session"], p.get("reason", "").split(" (")[0])
                            for p in every if p.get("VOID"))}


def shadow_snap(sh, bars, now):
    today = now.date().isoformat()
    seen = {t: [b for b in v if b[0] < today] for t, v in bars.items()}
    through = (now.date() - timedelta(days=1)).isoformat()
    opened = [{
        "ticker": p["ticker"], "entry_session": p["entry_session"], "side": p["side"],
        "entry_price": p["entry_price"], "stop": p["stop"], "target": p["target"],
        "notional": p["notional"],
    } for p in sh.open]
    closed = [{
        "ticker": t["ticker"], "entry_session": t["entry_session"], "exit_session": t["exit_session"],
        "exit_price": t["exit_price"], "reason": t["reason"], "pnl": t["pnl"],
        "split_suspected": bool(t.get("split_suspected")),
        "history_unclear": bool(t.get("history_unclear")),
    } for t in sh.closed]
    return {
        "equity": sh.equity(seen, through),
        "cash": sh.cash(),
        "open": sorted(opened, key=lambda x: (x["entry_session"], x["ticker"])),
        "closed": sorted(closed, key=lambda x: (x["exit_session"], x["ticker"], x["entry_session"])),
        "pending": sorted((p["ticker"], p["entry_session"]) for p in sh.pending),
        "voids": sorted((p["ticker"], p["entry_session"], p.get("reason", "").split(" (")[0]) for p in sh.voided),
    }


def close_enough(a, b, tol=1e-4):
    if isinstance(a, float) or isinstance(b, float):
        return abs(float(a) - float(b)) <= tol * max(1.0, abs(float(a)), abs(float(b)))
    return a == b


def diff_snaps(a, b):
    notes = []
    for key in ("cash", "equity"):
        if not close_enough(a[key], b[key]):
            notes.append(f"{key} book={a[key]!r} shadow={b[key]!r}")
    for key in ("open", "closed", "pending", "voids"):
        if a[key] != b[key]:
            if key in ("open", "closed") and len(a[key]) == len(b[key]):
                mismatch = False
                for x, y in zip(a[key], b[key]):
                    if x.keys() != y.keys():
                        mismatch = True
                        break
                    for k in x:
                        if not close_enough(x[k], y[k]):
                            mismatch = True
                            break
                if not mismatch:
                    continue
            notes.append(f"{key} book={a[key]!r} shadow={b[key]!r}")
    return notes


def nights_for(genesis, rng, force):
    start = ts(genesis + "T23:00:00")
    days = []
    d = start.date()
    while len(days) < 40:
        days.append(d)
        d += timedelta(days=1)
    out = []
    missed_at = 7 if force.get("missed") else None
    midnight_at = 11 if force.get("midnight") else None
    double_at = 5 if force.get("double") else None
    unique = 0
    for i, day in enumerate(days):
        if missed_at is not None and i == missed_at:
            continue
        if midnight_at is not None and i == midnight_at:
            out.append(datetime(day.year, day.month, day.day, 3, 47, tzinfo=timezone.utc))
        else:
            out.append(datetime(day.year, day.month, day.day, 23, 0, tzinfo=timezone.utc))
        unique += 1
        if double_at is not None and i == double_at:
            out.append(out[-1])
        if unique >= 30:
            break
    return out


def nth_session(ticker, start, n):
    sfx = calendars.suffix(ticker)
    i = 0
    for d in sessions_from(sfx, date.fromisoformat(start)):
        i += 1
        if i == n:
            return d.isoformat()
    return None


def plant_gap(world, ticker, session, up=False):
    if ticker not in world.bars or session is None:
        return False
    for i, b in enumerate(world.bars[ticker]):
        if b[0] == session:
            if up:
                world.bars[ticker][i] = (b[0], b[4] * 1.25, b[4] * 1.30, b[4] * 1.20, b[4] * 1.22, b[5])
            else:
                world.bars[ticker][i] = (b[0], b[4] * 0.70, b[4] * 0.72, b[4] * 0.65, b[4] * 0.68, b[5])
            return True
    return False


def holiday_only(sfx, window_start, window_end):
    """Dates in the window that are holidays on sfx while NYSE is a session."""
    out, d = [], date.fromisoformat(window_start)
    last = date.fromisoformat(window_end)
    while d <= last:
        try:
            foreign_closed = calendars.covers(sfx, d) and not calendars.is_session(sfx, d) and d.weekday() < 5
            us_open = calendars.covers("", d) and calendars.is_session("", d)
            if foreign_closed and us_open:
                out.append(d.isoformat())
        except ValueError:
            pass
        d += timedelta(days=1)
    return out


def delayed_by_holiday(ticker, scan, entry, holidays):
    if not scan or not entry or not holidays:
        return False
    return any(scan < h <= entry for h in holidays)


def force_for(seed):
    genesis = STARTS[seed % len(STARTS)]
    return {
        "missed": seed % 2 == 0,
        "midnight": seed % 3 == 0,
        "double": seed % 5 == 0,
        "crash": seed % 7 == 0,
        "no_spy": seed % 11 == 0,
        "vanish": seed % 13 == 0,
        "split2": seed % 4 == 1,
        "split10": seed % 6 == 1,
        "split20": seed % 8 == 1,
        "tokyo": True,
        "seoul": True,
        "half": genesis <= "2026-12-24",
        "both_sides": seed % 2 == 1,
        "more_calls": True,
        "last_day": True,
        "gap": seed % 3 == 1,
        "gap_target": seed % 3 == 2,
    }, genesis


def walk(seed, tmp: Path):
    rng = random.Random(seed)
    force, genesis = force_for(seed)
    world = World(rng, genesis)
    now0 = ts(genesis + "T23:00:00")
    sh = Shadow()
    sh.boot(now0)
    picks = build_picks(rng, sh.scan_days, force)
    published = pubs_for(picks)
    if force.get("gap") or force.get("gap_target"):
        first = sh.scan_days[0]
        if force.get("gap") and (first, "AAA", "mispricing", "") in published:
            entry = entry_day("AAA", published[(first, "AAA", "mispricing", "")])
            plant_gap(world, "AAA", nth_session("AAA", entry, 2) if entry else None, up=False)
        if force.get("gap_target") and (first, "BBB", "swing", "") in published:
            entry = entry_day("BBB", published[(first, "BBB", "swing", "")])
            plant_gap(world, "BBB", nth_session("BBB", entry, 2) if entry else None, up=True)
    path = tmp / f"s{seed}" / "journal.csv"
    path.parent.mkdir(parents=True, exist_ok=True)
    nights = nights_for(genesis, rng, force)
    notes = []
    fired = set()
    vanished = False
    split_done = set()
    last_rows = []
    for i, now in enumerate(nights):
        if force["vanish"] and not vanished and i == 9:
            world.gone.add("CCC")
            vanished = True
        if force["split2"] and "2" not in split_done and i == 6:
            world.scale["DDD"] = 0.5
            split_done.add("2")
        if force["split10"] and "10" not in split_done and i == 7:
            world.scale["EEE"] = 0.1
            split_done.add("10")
        if force["split20"] and "20" not in split_done and i == 8:
            world.scale["FFF"] = 20.0
            split_done.add("20")
        through = (now.date() - timedelta(days=1)).isoformat()
        hide_spy = force["no_spy"] and i == 4

        def fetch(tickers, _through=through, _hide=hide_spy):
            extra = {"SPY"} if _hide else set()
            saved = set(world.gone)
            world.gone |= extra
            try:
                return world.fetch(tickers, _through)
            finally:
                world.gone = saved

        marks_path = path.with_name("marks.csv")
        m_before = marks_path.read_text(encoding="utf-8") if marks_path.exists() else ""
        book.nightly(path, picks, published, fetch, now)
        if force["crash"] and i == 8:
            if m_before:
                marks_path.write_text(m_before, encoding="utf-8")
                fired.add("crash_journal_marks")
            elif marks_path.exists():
                marks_path.unlink()
                fired.add("crash_journal_marks")
        last_rows = journal.read(path) if path.exists() else []
        bars = world.fetch(list(world.bars), through)
        if force["no_spy"] and i == 4:
            bars.pop("SPY", None)
        priced = bool(bars.get("SPY"))
        if i == 0 and not sh.sessions:
            sh.boot(now)
        marks_memory = dict(sh.last_close)
        sh.night(picks, published, bars, now, priced=priced)
        if force["crash"] and i == 8:
            sh.last_close = marks_memory
        marks = book.read_marks(marks_path) if marks_path.exists() else []
        dlt = diff_snaps(book_snap(last_rows, bars, now, marks), shadow_snap(sh, bars, now))
        if dlt:
            notes.append({"night": i, "now": now.isoformat(), "diff": dlt})
            break
    fired |= inspect_fired(force, genesis, nights, last_rows, sh, vanished)
    return notes, force, genesis, fired


def inspect_fired(force, genesis, nights, rows, sh, vanished):
    fired = set()
    payloads = [(r["event"], r["ticker"], pay(r)) for r in rows]
    skips = [p for e, _, p in payloads if e == "SKIP"]
    exits = [p for e, _, p in payloads if e == "EXIT"]
    splits = [p for e, t, p in payloads if e == "SPLIT"]
    decisions = [(t, p) for e, t, p in payloads if e == "DECISION"]
    if any("night missed" in s.get("reason", "") for s in skips):
        fired.add("missed_night")
    if any(n.hour < 12 for n in nights):
        fired.add("after_midnight_utc")
    if len(nights) != len(set(nights)):
        fired.add("two_runs_one_night")
    if any(s.get("reason") == "gap: no prices" for s in skips):
        fired.add("no_sp500")
    if vanished and any(t == "CCC" for e, t, p in payloads if e == "FILL"):
        fired.add("vanished_stock")
    for p in splits:
        fac = p.get("factor")
        if fac is None:
            continue
        if abs(float(fac) - 0.5) < 0.05:
            fired.add("split_2_for_1")
        elif abs(float(fac) - 0.1) < 0.02:
            fired.add("split_10_for_1")
        elif abs(float(fac) - 20.0) < 0.5:
            fired.add("split_1_for_20")
    window_end = nights[-1].date().isoformat() if nights else genesis
    tokyo_h = holiday_only("T", genesis, window_end)
    seoul_h = holiday_only("KS", genesis, window_end)
    for t, p in decisions:
        if t == "7203.T" and delayed_by_holiday(t, p.get("scan"), p.get("entry_session"), tokyo_h):
            fired.add("tokyo_holiday_only")
        if t == "005930.KS" and delayed_by_holiday(t, p.get("scan"), p.get("entry_session"), seoul_h):
            fired.add("seoul_holiday_only")
    if sh.sessions and any(nyse_calendar.is_early_close(d) for d in sh.sessions):
        fired.add("half_day")
    if any("opposite" in s.get("reason", "") for s in skips):
        fired.add("both_sides")
    if any("not among the day's" in s.get("reason", "") for s in skips):
        fired.add("more_calls_than_places")
    last_entry = sh.sessions[-1] if sh.sessions else ""
    if any(p.get("entry_session") == last_entry for _, p in decisions):
        fired.add("last_of_20_days")
    if any(p.get("reason") == "gap_stop" for p in exits):
        fired.add("gap_through_stop")
    if any(p.get("reason") == "gap_target" for p in exits):
        fired.add("gap_through_target")
    return fired


def run_seeds(tmp: Path, seeds):
    counts = {k: 0 for k in FIRED_KEYS}
    diffs = []
    for seed in seeds:
        notes, force, genesis, fired = walk(seed, tmp)
        for k in fired:
            if k in counts:
                counts[k] += 1
        if notes:
            diffs.append((seed, genesis, notes[0], force))
    return diffs, counts


def test_random_30_night_sequences_match_independent_books(tmp_path):
    diffs, counts = run_seeds(tmp_path, range(n_seeds()))
    print(f"nights seeds={n_seeds()} diffs={len(diffs)} counts={counts}")
    missing = [k for k, v in counts.items() if v == 0]
    assert not diffs, (
        f"seed={diffs[0][0]} genesis={diffs[0][1]} night={diffs[0][2]['now']}\n"
        + "\n".join(diffs[0][2]["diff"][:8])
    )
    assert not missing, f"disturbances never happened: {missing}; counts={counts}"


def test_comparison_finds_each_of_three_planted_faults(tmp_path):
    seed = 1
    notes, _, _, _ = walk(seed, tmp_path / "baseline")
    assert notes == [], "baseline seed 1 already differs; cannot judge planted faults"

    orig_hold = book.RULES["max_hold_sessions"]
    book.RULES["max_hold_sessions"] = 4
    try:
        notes, _, _, _ = walk(seed, tmp_path / "fault_hold")
        assert notes, "hold of 4 sessions was not found"
    finally:
        book.RULES["max_hold_sessions"] = orig_hold

    orig_short = book.short_refusal
    book.short_refusal = lambda *a, **k: None
    try:
        notes, _, _, _ = walk(seed, tmp_path / "fault_short")
        assert notes, "disabled US short limits were not found"
    finally:
        book.short_refusal = orig_short

    orig_weight = book.RULES["weight"]
    book.RULES["weight"] = 0.03
    try:
        notes, _, _, _ = walk(seed, tmp_path / "fault_weight")
        assert notes, "weight 0.03 was not found"
    finally:
        book.RULES["weight"] = orig_weight

    notes, _, _, _ = walk(seed, tmp_path / "restored")
    assert notes == [], "book.py still diverges after the three faults were removed"
