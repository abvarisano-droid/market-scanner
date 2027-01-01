"""Pick ledger + scorecard: were the calls right?

Every Bullish/Bearish call (from the mispricing score or the short-term and swing
technical rules, called a "lens") is logged with the signal date. Grading rules:

* Entry is the first close after the signal date on a day when both the stock and
  the benchmark (SPY) closed (no trading at the signal's own close).
* Windows are 5, 20 and 60 sessions of the stock's market counted from that entry close (SPY's sessions for a US
  listing), never the rows a stock happens to have. A window is graded only when the entry close, the exit close and
  every close between are there; rows on days the market was closed are ignored.
* A Bullish call wins by beating SPY over the window, a Bearish call by lagging it, in both cases by more
  than a round trip's cost (record.ROUND_TRIP_COST). The excess returns themselves are before costs.
* Hit rates count each bet once: a repeat call on the same ticker and direction whose entry falls inside the
  window of one already counted is left out of n, the hit rate and the average (record.independent).
* A due window that lacks a close (a bad or missing price, a short download, a stock that stopped trading or changed
  its ticker) is held for at most HOLD_SESSIONS sessions and then published as could not be graded. It is never
  graded at another day's close. Its count stands beside every hit rate, with the rate if all of them were misses.
* A published grade stays as published, even if the price source later corrects a price.
* The open-call rate (open_win_rate, calls marked to the latest close) uses the same two rules, with the
  longest window for repeats, since an open mark runs past every shorter window.
* Under 60 trading days of history the whole record is "still noise".
* A call published after its own entry close is marked `published_late` (mark_published_late). The record shown
  counts every call; the scorecard also holds the same figures without the marked calls (`without_published_late`).
* data/picks.csv is append-only and hash-chained (see calllog.py).
* Rows logged before this rule existed (entry_rule blank) keep the old same-day
  entry so history is not rewritten. Old BUY/SELL/WATCH values load as
  Bullish/Bearish/Neutral.
"""
from __future__ import annotations

from datetime import date, timedelta
from functools import lru_cache
from pathlib import Path

import pandas as pd

from . import calendars as exchanges, calllog, record, watchdog
from .labels import BEARISH, BULLISH, normalize, sign

LEDGER = Path(__file__).resolve().parent.parent / "data" / "picks.csv"
COLS = ["date", "ticker", "index", "call", "confidence", "entry", "bench_entry", "mispricing", "thesis",
        "source", "lens", "score", "entry_rule", "run_id"]
HORIZONS = {"5d": 5, "20d": 20, "60d": 60}
LENSES = ("mispricing", "short_term", "swing")
MIN_DAYS = 60  # "still noise" until the log covers 60 trading days (the longest grading window)
NEXT_CLOSE = "next_close"
HOLD_SESSIONS = 10  # sessions a due window may be held for a price problem before it is published as could not be graded
UNGRADABLE = "could not be graded: "
DI, TI, LI, RI = (COLS.index(c) for c in ("date", "ticker", "lens", "run_id"))


def load() -> pd.DataFrame:
    if not LEDGER.exists():
        return pd.DataFrame(columns=COLS)
    led = pd.read_csv(LEDGER, parse_dates=["date"])
    for c in COLS:
        if c not in led:
            led[c] = None
    led["call"] = led["call"].map(normalize)
    led["lens"] = led["lens"].fillna("mispricing")
    led["entry_rule"] = led["entry_rule"].fillna("")
    return led[COLS]


def log_picks(picks: list[dict], bench_price: float, today=None, run_id: str | None = None) -> pd.DataFrame:
    """Append calls. One row per (date, ticker, lens).

    Rows are never replaced by a later run: only a rewrite inside the same run (same run_id) may replace its own rows.
    A call that an earlier run already logged for that date is kept as it was and the new copy is dropped."""
    today = pd.Timestamp(today or date.today()).normalize()
    rows = []
    for p in picks:
        call = normalize(p["call"])
        if call not in (BULLISH, BEARISH):
            continue
        rows.append({"date": today, "ticker": p["ticker"], "index": p.get("index"), "call": call,
                     "confidence": p.get("confidence"), "entry": p.get("price"), "bench_entry": bench_price,
                     "mispricing": p.get("mispricing"), "thesis": (p.get("thesis") or "")[:500],
                     "source": p.get("source"), "lens": p.get("lens", "mispricing"), "score": p.get("score"),
                     "entry_rule": NEXT_CLOSE, "run_id": run_id})
    new = pd.DataFrame(rows, columns=COLS)
    # Append-only and hash-chained (scanner/calllog.py): earlier rows are kept as their raw CSV text so their chain
    # values never change. Nothing may be logged for a date earlier than the newest logged date.
    old_rows = calllog.read_raw(LEDGER, COLS) if LEDGER.exists() else []
    day = today.strftime("%Y-%m-%d")
    if old_rows and day < max(r[DI] for r in old_rows):
        raise ValueError(f"cannot log calls for {day}: the log already holds later dates (it is append-only)")
    new_rows = calllog.read_raw(new.to_csv(index=False), COLS) if not new.empty else []
    key = {(r[TI], r[LI]) for r in new_rows}
    rid = str(run_id) if run_id else None
    # same-run rewrite only: a later run (or a row with no run_id) is never replaced
    old_rows = [r for r in old_rows
                if not (rid and r[DI] == day and (r[TI], r[LI] or "mispricing") in key and r[RI] == rid)]
    kept = {(r[TI], r[LI] or "mispricing") for r in old_rows if r[DI] == day}
    new_rows = [r for r in new_rows if (r[TI], r[LI]) not in kept]  # earlier runs win
    calllog.write_sealed(LEDGER, old_rows + new_rows, COLS)
    return load()


def _naive(s: pd.Series) -> pd.Series:
    s = s.dropna()
    if getattr(s.index, "tz", None) is not None:
        s = s.copy()
        s.index = s.index.tz_localize(None)
    return s


@lru_cache(maxsize=8192)
def local_day_after(suffix: str, d: str, n: int) -> str:
    """The n-th session of the stock's own exchange after d (data/calendars). A day the exchange's file does not
    cover, or an exchange with no file, is counted on the NYSE calendar."""
    day = date.fromisoformat(d)
    while n > 0:
        day += timedelta(days=1)
        if (exchanges.is_session(suffix, day) if exchanges.covers(suffix, day) else watchdog.is_trading_day(day)):
            n -= 1
    return day.isoformat()


def _spy_day(day: pd.Timestamp) -> pd.Timestamp:
    """The SPY close that stands for a stock's close on `day`: that day's when NYSE was open, else the last NYSE
    session before it. Never a later close. The caller holds the window when this close is not in the download."""
    d = day.date()
    while not watchdog.is_trading_day(d):
        d -= timedelta(days=1)
    return pd.Timestamp(d)


@lru_cache(maxsize=2048)
def trading_day_after(d: str, n: int) -> str:
    """Expected NYSE dates only. Actual grades use observed closes."""
    day = date.fromisoformat(d)
    while n > 0:
        day += timedelta(days=1)
        if watchdog.is_trading_day(day):
            n -= 1
    return day.isoformat()


def expected_entry(row) -> str:
    """Use the observed joint entry when available, otherwise the logged convention."""
    if pd.notna(row.get("entry_date")):
        return str(row["entry_date"])[:10]
    signal = str(row["date"])[:10]
    return trading_day_after(signal, 1) if row.get("entry_rule") == NEXT_CLOSE else signal


def expected_evaluation(row, n: int) -> str | None:
    """Estimate a joint entry and local exit only where the foreign calendar is known."""
    suffix = exchanges.suffix(row.get("ticker") or "")
    entry = expected_entry(row)
    if not suffix:
        return trading_day_after(entry, n)
    if not exchanges.covers(suffix, date.fromisoformat(entry)):
        return None
    if row.get("entry_rule") == NEXT_CLOSE and pd.isna(row.get("entry_date")):
        while not exchanges.is_session(suffix, date.fromisoformat(entry)):
            entry = trading_day_after(entry, 1)
            if not exchanges.covers(suffix, date.fromisoformat(entry)):
                return None
    end = local_day_after(suffix, entry, n)
    return end if exchanges.covers(suffix, date.fromisoformat(end)) else None


def _calendar(ticker: str, bench: pd.Series) -> pd.DatetimeIndex:
    """The sessions of the stock's own market. US listings count NYSE sessions. Outside file coverage
    preserve historical observed weekdays as well. Elsewhere: the sessions of
    the exchange's file in data/calendars, inside the dates the file covers and up to SPY's last bar. Other listings
    and the stock's own rows never add or remove a session. No file: no sessions (the caller holds and names it)."""
    suffix = exchanges.suffix(ticker)
    if not suffix:
        if not len(bench):
            return bench.index
        first = min(bench.index[0], pd.Timestamp(exchanges.span("")[0]))
        days = pd.bdate_range(first, bench.index[-1])
        return days[[watchdog.is_trading_day(d.date()) or (not exchanges.covers("", d.date()) and d in bench.index)
                     for d in days]]
    span = exchanges.span(suffix)
    if span is None or not len(bench):
        return pd.DatetimeIndex([])
    days = pd.bdate_range(span[0], min(span[1], bench.index[-1].date()))
    return pd.DatetimeIndex([d for d in days if exchanges.is_session(suffix, d.date())])


def _uncovered(suffix: str, start: pd.Timestamp, bench: pd.Series) -> str | None:
    """Why a foreign call starting after `start` cannot be counted in its exchange's sessions, or None."""
    if not suffix:
        return None
    span = exchanges.span(suffix)
    if span is None:
        return f"no trading calendar for {exchanges.name(suffix)} (.{suffix})"
    if start.date() < span[0]:
        return f"no {exchanges.name(suffix)} calendar before {span[0]}"
    return None


def _silent_scans(led: pd.DataFrame, out: dict, hist: dict, bench: pd.Series, prior: pd.DataFrame | None,
                  incomplete: bool = False) -> None:
    """`silent_scans` counts, per row, the complete scans in a row without a price: a price resets it to 0; an
    incomplete scan (pipeline.MAX_REFUSED_SHARE) or a second run for the date of `prior` leaves it as it was. It only
    informs: a stock without a price is held like any other missing close (evaluate), never graded at an old close.
    A `late_entry` mark a past scan published stays."""
    old = _prior_rows(prior)
    again = prior is not None and prior.attrs.get("date") == str(bench.index[-1])[:10]  # set by pipeline._last_grades
    for i, r in enumerate(led.to_dict("records")):
        p = old.get((str(r["date"])[:10], r["ticker"], r.get("lens"))) or {}
        if _known(p.get("late_entry")) and p["late_entry"]:
            out["late_entry"][i] = True
        s = hist.get(r["ticker"])
        if s is None or len(s) == 0:
            count = p.get("silent_scans")  # absent in ledgers from before the count existed
            out["silent_scans"][i] = int(count) if _known(count) else 0
            if not incomplete and not again:
                out["silent_scans"][i] += 1


def _known(v) -> bool:
    return v is not None and not isinstance(v, (list, dict)) and pd.notna(v)


def _prior_rows(prior: pd.DataFrame | None) -> dict:
    """The last scan's rows by (signal date, ticker, lens)."""
    return {(str(p["date"])[:10], p["ticker"], p["lens"]): p for p in (prior.to_dict("records") if prior is not None else [])}


def evaluate(led: pd.DataFrame, history: dict[str, pd.Series], bench: pd.Series,
             prior: pd.DataFrame | None = None, incomplete: bool = False,
             bad_values: dict[str, list[str]] | None = None) -> pd.DataFrame:
    """history: {ticker: close series indexed by date}. prior: the last scan's result of this function, for stocks the
    price source no longer knows. incomplete: tonight's scan was refused too many prices, so a night without a price
    does not count in silent_scans. bad_values: {ticker: dates of rejected closes}, already left out
    of history. Returns ledger with outcome columns.

    What the last scan published stands (_freeze): its entry date and entry close, every window it graded and every
    window it published as could not be graded. A window that is due but cannot be graded tonight for a price problem
    (a bad or missing close on the entry or inside the window, a short or absent download) is
    held, with its reason in held_<h> and the first night in held_since_<h>, for at most HOLD_SESSIONS sessions; then
    ungradable_<h> says "could not be graded: <reason>". Returns are worked out on tonight's own series from the stored
    entry date, so a price adjustment (dividend, split) applies to both ends."""
    if led.empty:
        return led
    led = led.copy()
    hist = {t: _naive(s) for t, s in history.items()}
    bench = _naive(bench)
    old = _prior_rows(prior)
    bad = {t: sorted(pd.Timestamp(d) for d in v) for t, v in (bad_values or {}).items()}
    out = {f"{k}_{h}": [] for h in HORIZONS for k in ("ret", "alpha", "hit")}
    out.update({"ret_now": [], "alpha_now": [], "entry_date": [], "entry_close": []})
    blocked = {}  # {row: {window: reason}}
    rejected = [None] * len(led)
    calendars = {}
    for i, (_, r) in enumerate(led.iterrows()):
        sg = sign(r["call"])
        s = hist.get(r["ticker"])
        legacy = r.get("entry_rule") != NEXT_CLOSE
        p = old.get((str(r["date"])[:10], r["ticker"], r.get("lens"))) or {}
        if not sg:
            for k in out: out[k].append(None)
            continue
        # The market calendar decides which sessions exist; a stock's own rows on other days are ignored.
        suffix = exchanges.suffix(r["ticker"])
        cal = calendars.get(suffix)
        if cal is None:
            cal = calendars[suffix] = _calendar(r["ticker"], bench)
        span = exchanges.span(suffix) if suffix else None
        ends = (f"the {exchanges.name(suffix)} calendar ends on {span[1]}"
                if span and len(bench) and bench.index[-1].date() > span[1] else None)
        s = None if s is None else s[s.index.isin(cal)]
        # Absence is not a correction. Only an observed good close clears a rejected date.
        unresolved = set(bad.get(r["ticker"], ()))
        if isinstance(p.get("rejected_dates"), list):
            unresolved.update(pd.Timestamp(d) for d in p["rejected_dates"])
        tb = sorted(d for d in unresolved if d > r["date"] and (s is None or d not in s.index))
        rejected[i] = [str(d.date()) for d in tb] or None
        tb = [d for d in tb if d in cal]
        ed = pd.Timestamp(str(p["entry_date"])[:10]) if _known(p.get("entry_date")) else None
        if legacy:
            ed = ed if ed is not None else r["date"]
            if suffix or not watchdog.is_trading_day(ed.date()):
                reason = f"legacy same-day entry cannot be verified for {exchanges.name(suffix)}"
                blocked[i] = {h: reason for h, n in HORIZONS.items() if len(bench) and
                              local_day_after(suffix, str(ed.date()), n) <= str(bench.index[-1].date())}
                for k in out:
                    out[k].append(str(ed.date()) if k == "entry_date" else None)
                continue
        nocal = _uncovered(suffix, r["date"] if ed is None else ed, bench)
        if nocal:  # held and named, never counted on a guessed calendar
            start = r["date"] if ed is None else ed
            blocked[i] = {h: nocal for h, n in HORIZONS.items() if (bench.index > start).sum() >= n + (ed is None)}
            for k in out:
                out[k].append(p.get(k) if k in ("ret_now", "alpha_now", "entry_date", "entry_close") and _known(p.get(k))
                              else None)
            continue
        # Entry is the first session of the stock's market after the signal on which SPY also closed. Stored once,
        # never moved, never replaced by a later close.
        hold = None
        if ed is None:
            joint = cal[cal > r["date"]]
            if suffix:  # both markets open: a stray SPY row on a NYSE holiday is not an entry
                joint = joint[[watchdog.is_trading_day(d.date()) for d in joint]]
            elif not exchanges.covers("", r["date"].date()):
                # Preserve the observed joint-close convention outside calendar coverage.
                joint = joint[joint.isin(bench.index)]
            if not len(joint):
                if ends:
                    blocked[i] = {h: ends for h, n in HORIZONS.items() if (bench.index > r["date"]).sum() > n}
                for k in out: out[k].append(None)
                continue
            ed = joint[0]
            stored = False
        else:
            stored = True
        gone = s is None or len(s) == 0
        if legacy:  # US same-day prices were logged, so the signal bar need not be downloaded again.
            if gone:
                hold = "no price for the stock in tonight's download"
        elif ed not in bench.index:
            hold = f"the download lacks the SPY entry close of {ed:%Y-%m-%d}"
        elif ed not in (() if gone else s.index):
            hold = (f"bad price data on {ed:%Y-%m-%d}" if ed in tb
                    else "no price for the stock in tonight's download" if gone
                    else f"the download lacks the entry close of {ed:%Y-%m-%d}")
        sessions = cal[cal > ed]
        if hold:
            blocked[i] = {h: hold if len(sessions) >= n else ends for h, n in HORIZONS.items()
                          if len(sessions) >= n or (ends and (bench.index > ed).sum() >= n)}
            for k in out:
                out[k].append(p.get(k) if k in ("ret_now", "alpha_now", "entry_date", "entry_close") and _known(p.get(k))
                              else None)
            if not stored:
                out["entry_date"][-1] = out["entry_close"][-1] = None
            continue
        e, be = (r["entry"], r["bench_entry"]) if legacy else (s.loc[ed], bench.loc[ed])
        out["entry_date"].append(str(ed)[:10])
        out["entry_close"].append(float(p["entry_close"]) if _known(p.get("entry_close")) else float(e))
        for h, n in HORIZONS.items():
            if len(sessions) < n:  # not due, or due after the end of the exchange's calendar
                if ends and (bench.index > ed).sum() >= n:
                    blocked.setdefault(i, {})[h] = ends
                out[f"ret_{h}"].append(None); out[f"alpha_{h}"].append(None); out[f"hit_{h}"].append(None)
                continue
            end = sessions[n - 1]
            bad_day = next((d for d in tb if ed < d <= end), None)
            gap = next((d for d in sessions[:n] if d not in s.index), None)
            ref = _spy_day(end) if suffix else end  # SPY on the same date, or the last NYSE session before it
            spy_gap = None if ref in bench.index else ref
            if bad_day is not None or gap is not None or spy_gap is not None:  # every session must be there
                blocked.setdefault(i, {})[h] = (f"bad price data on {bad_day:%Y-%m-%d}" if bad_day is not None
                                                else f"the download lacks the close of {gap:%Y-%m-%d}" if gap is not None
                                                else f"the download lacks the SPY close of {spy_gap:%Y-%m-%d}")
                out[f"ret_{h}"].append(None); out[f"alpha_{h}"].append(None); out[f"hit_{h}"].append(None)
                continue
            ret, bret = s.loc[end] / e - 1, bench.loc[ref] / be - 1
            rel = sg * (ret - bret)
            out[f"ret_{h}"].append(ret); out[f"alpha_{h}"].append(rel); out[f"hit_{h}"].append(record.is_hit(rel))
        a = s[s.index > ed]
        if not len(a):  # nothing after entry to mark yet
            out["ret_now"].append(None); out["alpha_now"].append(None)
        else:
            ret = a.iloc[-1] / e - 1
            ref = _spy_day(a.index[-1]) if suffix else a.index[-1]
            out["ret_now"].append(ret)
            out["alpha_now"].append(sg * (ret - (bench.loc[ref] / be - 1)) if ref in bench.index else None)
    if any(rejected):
        out["rejected_dates"] = rejected
    if len(bench):
        out["late_entry"], out["silent_scans"] = [None] * len(led), [0] * len(led)
        _silent_scans(led, out, hist, bench, prior, incomplete)
        _freeze(led, out, old, bench, blocked)
    for k, v in out.items():
        led[k] = v
    return led


def _freeze(led: pd.DataFrame, out: dict, old: dict, bench: pd.Series, blocked: dict) -> None:
    """Choice B (docs/MISSING-CLOSE.md): what the last scan published stands, and a held window is held for at most
    HOLD_SESSIONS sessions, then published as could not be graded. Never a win, never dropped."""
    tonight = str(bench.index[-1])[:10]
    expired = {}
    for k in [f"{c}_{h}" for h in HORIZONS for c in ("held", "held_since", "ungradable")]:
        out[k] = [None] * len(led)
    for i, r in enumerate(led.to_dict("records")):
        p = old.get((str(r["date"])[:10], r["ticker"], r.get("lens"))) or {}
        for k in ("entry_date", "entry_close"):
            if _known(p.get(k)):
                out[k][i] = p[k]
        for h in HORIZONS:
            if _known(p.get(f"ungradable_{h}")):
                out[f"ret_{h}"][i] = out[f"alpha_{h}"][i] = out[f"hit_{h}"][i] = None
                out[f"ungradable_{h}"][i], out[f"held_since_{h}"][i] = p[f"ungradable_{h}"], p.get(f"held_since_{h}")
                continue
            if _known(p.get(f"alpha_{h}")):
                out[f"ret_{h}"][i], out[f"alpha_{h}"][i] = p.get(f"ret_{h}"), p[f"alpha_{h}"]
                out[f"hit_{h}"][i] = record.is_hit(float(p[f"alpha_{h}"]))
                continue
            if _known(p.get(f"hit_{h}")):  # a miss with no return a complete scan already decided
                out[f"ret_{h}"][i] = out[f"alpha_{h}"][i] = None
                out[f"hit_{h}"][i] = bool(p[f"hit_{h}"])
                continue
            reason = blocked.get(i, {}).get(h, p.get(f"held_{h}"))
            if not _known(reason) or _known(out[f"hit_{h}"][i]):
                continue
            since = p[f"held_since_{h}"] if _known(p.get(f"held_since_{h}")) and _known(p.get(f"held_{h}")) else tonight
            # The sessions of the stock's own exchange (data/calendars). Outside coverage use the US clock
            # including observed weekdays. A clipped benchmark must
            # not erase sessions since the first hold.
            sfx = exchanges.suffix(r["ticker"])
            if (since, sfx) not in expired:
                days = pd.bdate_range(since, tonight, inclusive="right")
                expired[since, sfx] = sum(
                    exchanges.is_session(sfx, d.date()) if exchanges.covers(sfx, d.date())
                    else d in bench.index or watchdog.is_trading_day(d.date()) for d in days) >= HOLD_SESSIONS
            if expired[since, sfx]:
                out[f"ungradable_{h}"][i] = UNGRADABLE + reason
            else:
                out[f"held_{h}"][i] = reason
            out[f"held_since_{h}"][i] = str(since)[:10]


def trading_days(led: pd.DataFrame, bench: pd.Series) -> int:
    """Trading days of calls so far: benchmark bars strictly after the first signal date (the signal day itself is not a day of results)."""
    if led.empty:
        return 0
    b = _naive(bench)
    return int((b.index > led["date"].min()).sum())


def once(df: pd.DataFrame, window: int) -> pd.DataFrame:
    """The rows that count as separate bets over a window of that many sessions (record.independent), counted in the
    sessions of each stock's own exchange (local_day_after). A repeat is always the same ticker, so each exchange's
    calls are filtered on their own."""
    if not len(df) or not {"ticker", "call", "entry_date"} <= set(df.columns):
        return df
    calls = df[["ticker", "call", "entry_date"]].to_dict("records")
    own = f"entry_{window}d"  # a corrected entry date for this window alone (corrected)
    if own in df:
        for c, day in zip(calls, df[own]):
            if pd.notna(day):
                c["entry_date"] = day
    groups = {}
    for i, c in enumerate(calls):
        groups.setdefault(exchanges.suffix(str(c["ticker"])), []).append(i)
    keep = []
    for sfx, idx in groups.items():
        after = trading_day_after if not sfx else (lambda d, n, sfx=sfx: local_day_after(sfx, d, n))
        keep += [idx[j] for j in record.independent([calls[i] for i in idx], window, after)]
    return df.iloc[sorted(keep)]


# The public corrections list (2026-12-31). A published grade is sealed in the ledger (_freeze) and never rewritten. A
# wrong one gets a row in data/grade_corrections.csv (append-only, a test compares it with main); everything that reads
# grades goes through regrade, so the figures count the right grade and the page lists both.
CORRECTION_COLS = ["date", "ticker", "lens", "window", "new_entry_date", "old_excess", "new_excess", "new_return", "reason", "source",
                   "approved_on"]


def load_corrections() -> list[dict]:
    """Every row of the list, checked; [] without the file. It sits next to the call log. Raises ValueError on an empty
    cell, an unknown window, a number or date that does not parse, a new value equal to the old one, an entry date
    not after the call, or a second row for the same grade."""
    f = LEDGER.with_name("grade_corrections.csv")
    if not f.exists():
        return []
    df = pd.read_csv(f, dtype=str, keep_default_na=False)
    if list(df.columns) != CORRECTION_COLS:
        raise ValueError(f"{f.name}: columns must be {CORRECTION_COLS}")
    out, seen = [], set()
    for n, r in enumerate(df.to_dict("records"), start=2):
        where = f"{f.name} line {n}"
        if not all(v.strip() for v in r.values()):
            raise ValueError(f"{where}: every cell is needed")
        if r["window"] not in HORIZONS:
            raise ValueError(f"{where}: window {r['window']!r} is not one of {list(HORIZONS)}")
        date.fromisoformat(r["approved_on"])
        if date.fromisoformat(r["new_entry_date"]) <= date.fromisoformat(r["date"]):
            raise ValueError(f"{where}: the entry date must be after the call")
        num = {k: float(r[k]) for k in ("old_excess", "new_excess", "new_return")}
        key = (r["date"], r["ticker"], r["lens"], r["window"])
        if num["old_excess"] == num["new_excess"] or key in seen:
            raise ValueError(f"{where}: nothing to correct, or a second row for {key}")
        seen.add(key)
        out.append({**r, **num})
    return out


def corrected(ev: pd.DataFrame) -> pd.DataFrame:
    """A copy of the graded ledger with the listed corrections, for figures and pages only (never stored as the ledger).
    A row applies only while the published excess is the one it names; was_<h> keeps that published value.
    entry_<h> holds the right entry date for the once rule of that window; entry_date itself stays."""
    out = ev.copy()
    rows = {(c["date"], c["ticker"], c["lens"], c["window"]): c for c in load_corrections()}
    for i, r in zip(out.index, out.to_dict("records")):
        for h in HORIZONS:
            c = rows.get((str(r.get("date"))[:10], r.get("ticker"), r.get("lens"), h))
            a = r.get(f"alpha_{h}")
            if c is None or a is None or pd.isna(a) or abs(float(a) - c["old_excess"]) > 1e-9:
                continue
            out.loc[i, f"was_{h}"] = float(a)
            out.loc[i, f"entry_{h}"] = c["new_entry_date"]
            out.loc[i, f"ret_{h}"], out.loc[i, f"alpha_{h}"] = c["new_return"], c["new_excess"]
            out.loc[i, f"hit_{h}"] = record.is_hit(c["new_excess"])
    return out


def regrade(ev: pd.DataFrame) -> pd.DataFrame:
    """hit_* from alpha_* under the current rule (record.is_hit). A stored ledger graded under an older rule
    (any excess above zero) then reads the same as a fresh evaluate(). A miss with no price at all has no excess and
    stays a miss. Listed corrections come first (corrected)."""
    out = corrected(ev)
    for col in HORIZONS:
        a = out.get(f"alpha_{col}")
        if a is None:
            continue
        hit = out.get(f"hit_{col}", [None] * len(out))
        out[f"hit_{col}"] = [record.is_hit(float(v)) if pd.notna(v) else False if pd.notna(h) and not h else None
                             for v, h in zip(a, hit)]
    return out


def scorecard(ev: pd.DataFrame, days: int | None = None) -> dict:
    out = {"total_picks": int(len(ev))}
    if days is not None:
        out["trading_days"] = int(days)
        out["status"] = "still noise" if days < MIN_DAYS else "enough days to read"
        unit = "trading day" if days == 1 else "trading days"
        out["note"] = (f"Only {days} {unit} of calls so far (need {MIN_DAYS}). Treat results as noise."
                       if days < MIN_DAYS else f"{days} {unit} of calls.")
    if ev.empty:
        return out

    def block(df):
        o = {}
        for col, window in HORIZONS.items():
            u = df.get(f"ungradable_{col}")
            if u is not None and u.notna().any():  # its own number: never in n, never a win, never dropped
                o[f"ungradable_{col}"] = int(u.notna().sum())
            h = df.get(f"hit_{col}")
            if h is None:
                continue
            graded = once(df[h.notna()], window)
            if len(graded):
                o[f"hit_rate_{col}"] = round(float(graded[f"hit_{col}"].astype(bool).mean()), 3)
                if graded[f"alpha_{col}"].notna().any():
                    o[f"avg_alpha_{col}"] = round(float(graded[f"alpha_{col}"].dropna().mean()), 4)
                o[f"n_{col}"] = int(len(graded))
                o[f"n_all_{col}"] = int(h.notna().sum())
            if f"ungradable_{col}" in o:  # the same rate if every window that could not be graded were a miss
                pool = df[h.notna() | u.notna()]
                dated = pool["entry_date"].notna() if "entry_date" in pool else pd.Series(True, pool.index)
                bets = once(pool[dated], window)  # a window with no entry date at all is one bet of its own
                hits = int((bets[f"hit_{col}"] == True).sum())  # noqa: E712
                o[f"hit_rate_if_misses_{col}"] = round(hits / (len(bets) + int((~dated).sum())), 3)
        if "alpha_now" in df:
            marked = once(df[df["alpha_now"].notna()], max(HORIZONS.values()))
            if len(marked):
                a = marked["alpha_now"].astype(float)
                o["open_win_rate"] = round(float(a.map(record.is_hit).mean()), 3)
                o["open_avg_alpha"] = round(float(a.mean()), 4)
                o["open_n"] = int(len(marked))
            cols = [c for c in df if c.startswith(("held_", "ungradable_")) and not c.startswith("held_since")]
            if cols:  # calls with a price problem and no mark at all: beside the open rate, and the rate if all missed
                held = df[df["alpha_now"].isna() & df[cols].notna().any(axis=1)]
                if len(held):
                    o["open_unmarked"] = int(len(held))
                    hits = int(marked["alpha_now"].astype(float).map(record.is_hit).sum()) if len(marked) else 0
                    o["open_win_rate_if_misses"] = round(hits / (len(marked) + len(held)), 3)
        return o

    def both(df):
        return {**block(df), "by_lens": {l: {"calls": int((df["lens"] == l).sum()), **block(df[df["lens"] == l])}
                                         for l in LENSES}}

    out.update(both(ev))
    if "published_late" in ev:  # the same figures without the calls published after their entry close
        late = ev["published_late"]
        out["published_late"] = {"marked": int((late == True).sum()), "unknown": int(late.isna().sum())}  # noqa: E712
        out["without_published_late"] = {"total_picks": int((late != True).sum()), **both(ev[late != True])}  # noqa: E712
    return out


# Regular session close, local time, by Yahoo ticker suffix ("" is a US listing). An early or special close of the exchange's own
# file in data/calendars (US ones too, the only list of them) replaces it; a close whose time the file gives as
# `unknown` gives no mark. Closing auctions a few minutes past the close are not modelled. B3 (.SA) closes at 17:00 or 18:00 local depending on the season: the
# later is used, so no call is marked on the earlier guess. A suffix not listed gets no mark (None).
EXCHANGE_CLOSE = {
    "": ("America/New_York", 16, 0), "TO": ("America/Toronto", 16, 0), "SA": ("America/Sao_Paulo", 18, 0),
    "L": ("Europe/London", 16, 30), "DE": ("Europe/Berlin", 17, 30), "PA": ("Europe/Paris", 17, 30),
    "AS": ("Europe/Amsterdam", 17, 30), "MC": ("Europe/Madrid", 17, 30), "MI": ("Europe/Rome", 17, 30),
    "HE": ("Europe/Helsinki", 18, 30), "T": ("Asia/Tokyo", 15, 30), "HK": ("Asia/Hong_Kong", 16, 0),
    "SS": ("Asia/Shanghai", 15, 0), "SZ": ("Asia/Shanghai", 15, 0), "NS": ("Asia/Kolkata", 15, 30),
    "BO": ("Asia/Kolkata", 15, 30), "KS": ("Asia/Seoul", 15, 30), "KQ": ("Asia/Seoul", 15, 30),
    "AX": ("Australia/Sydney", 16, 0),
}
# The run of 2026-12-23 19:54 UTC had no 12-22 close of SPY and of US stocks and used those of 12-21 for the 12-22 calls
# (stocks in Asia had their own). A run without the session's SPY bar now stops (pipeline.StaleSession), so no date joins.
OLD_PRICES = {"2026-12-22": "2026-12-21"}  # {signal date: date of the closes its calls were built on}
SCAN_RUN, MAIN_COMMIT = "scan_run", "main_commit"  # where a publishing time came from (published_path)
PUB_COLS = ["date", "ticker", "lens", "run_id", "published_at", "source"]


def entry_close_utc(ticker: str, entry_date) -> pd.Timestamp | None:
    """The close of the entry session on the stock's own exchange, in UTC, or None (no entry yet, unknown exchange).

    entry_date is the ledger's own entry: a session on which both the stock and SPY have a bar. A foreign holiday has
    no bar, so it is never an entry session and needs no calendar here; the entry is the next day both closed."""
    if entry_date is None or pd.isna(entry_date):
        return None
    suffix = ticker.rsplit(".", 1)[1] if "." in ticker else ""
    if suffix not in EXCHANGE_CLOSE:
        return None
    zone, hour, minute = EXCHANGE_CLOSE[suffix]
    day = pd.Timestamp(str(entry_date)[:10])
    override = exchanges.close_override(suffix, day.date())
    if override == "unknown":
        return None
    if override:
        hour, minute = (int(x) for x in override.split(":"))
    return day.replace(hour=hour, minute=minute).tz_localize(zone).tz_convert("UTC")


def _rid(v) -> str:
    """run_id as text: blank for none, a float read back from csv without its .0."""
    if v is None or (isinstance(v, float) and pd.isna(v)) or str(v) in ("", "nan", "None"):
        return ""
    if isinstance(v, float) and v.is_integer():
        return str(int(v))
    s = str(v)
    return s[:-2] if s.endswith(".0") and s[:-2].isdigit() else s


def pub_key(r) -> tuple:
    return (str(r["date"])[:10], r["ticker"], r.get("lens") or "mispricing", _rid(r.get("run_id")))


def published_path() -> Path:
    """Next to the call log (it follows tracker.LEDGER in tests). One row per logged call: when it was published."""
    return LEDGER.with_name("published.csv")


def load_published() -> dict:
    """{pub_key: (published_at UTC Timestamp, source)}; empty when the file does not exist."""
    f = published_path()
    if not f.exists():
        return {}
    df = pd.read_csv(f, dtype=str, keep_default_na=False)
    return {pub_key(r): (pd.Timestamp(r["published_at"]), r["source"]) for r in df.to_dict("records")}


def save_published(pub: dict) -> None:
    rows = [dict(zip(PUB_COLS, (*k, v[0].tz_convert("UTC").strftime("%Y-%m-%dT%H:%M:%SZ"), v[1])))
            for k, v in sorted(pub.items())]
    pd.DataFrame(rows, columns=PUB_COLS).to_csv(published_path(), index=False)


def record_published(led: pd.DataFrame, when) -> int:
    """Give every call with no publishing time yet `when` (the scan's own run time, source scan_run): a lower bound,
    since the scan is merged into main a little later. scripts/published_from_git.py puts the main commit's time in
    its place. Never touches data/picks.csv. Returns how many were added."""
    pub = load_published()
    when = pd.Timestamp(when).tz_convert("UTC") if pd.Timestamp(when).tzinfo else pd.Timestamp(when).tz_localize("UTC")
    new = {k: (when, SCAN_RUN) for k in map(pub_key, led.to_dict("records")) if k not in pub}
    if new:
        save_published({**pub, **new})
    return len(new)


def mark_published_late(ev: pd.DataFrame, pub: dict) -> pd.DataFrame:
    """Column published_late per call: True when it was published after the close of its own entry session on its
    own exchange (its entry price was already known), False when before, None when either time is unknown. A
    scan_run time is a lower bound, so a True from it is certain and a False can still turn True from the git time."""
    out = ev.copy()
    marks = []
    for r in out.to_dict("records"):
        close, at = entry_close_utc(r["ticker"], r.get("entry_date")), pub.get(pub_key(r))
        marks.append(None if close is None or at is None else bool(at[0] > close))
    out["published_late"] = pd.Series(marks, index=out.index, dtype=object)
    return out
