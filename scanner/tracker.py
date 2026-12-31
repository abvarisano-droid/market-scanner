"""Pick ledger + scorecard: were the calls right?

Every Bullish/Bearish call (from the mispricing score or the short-term and swing
technical rules, called a "lens") is logged with the signal date. Grading rules:

* Entry is the first close after the signal date on a day when both the stock and
  the benchmark (SPY) closed (no trading at the signal's own close).
* Windows are 5, 20 and 60 trading days counted from that entry close.
* A Bullish call wins by beating SPY over the window, a Bearish call by lagging it, in both cases by more
  than a round trip's cost (record.ROUND_TRIP_COST). The excess returns themselves are before costs.
* Hit rates count each bet once: a repeat call on the same ticker and direction whose entry falls inside the
  window of one already counted is left out of n, the hit rate and the average (record.independent).
* A stock that stops trading is graded at its last real close, then flat, against SPY to the end of the window. Only
  when no close after the signal is known does the call count as a miss, with no return (_grade_stopped). One night
  without a price never means stopped: a stock the price source does not answer for keeps its grades and gets no new
  one until STOPPED_SCANS complete scans in a row had no price for it.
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

from . import calllog, record, watchdog
from .labels import BEARISH, BULLISH, normalize, sign

LEDGER = Path(__file__).resolve().parent.parent / "data" / "picks.csv"
COLS = ["date", "ticker", "index", "call", "confidence", "entry", "bench_entry", "mispricing", "thesis",
        "source", "lens", "score", "entry_rule", "run_id"]
HORIZONS = {"5d": 5, "20d": 20, "60d": 60}
LENSES = ("mispricing", "short_term", "swing")
MIN_DAYS = 60  # "still noise" until the log covers 60 trading days (the longest grading window)
NEXT_CLOSE = "next_close"
SILENT = 10  # sessions without a close before a stock counts as stopped (the longest exchange holidays are shorter)
STOPPED_SCANS = 3  # complete scans in a row with no price at all before a stock counts as stopped, on top of SILENT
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


def _align(bench: pd.Series, index: pd.Index) -> pd.Series:
    """Benchmark closes on the stock's own dates (last known close carried forward), so position n means the same
    calendar day for both. Dates before the benchmark's first bar are dropped."""
    return bench.reindex(bench.index.union(index)).ffill().reindex(index).dropna()


def _grade_stopped(led: pd.DataFrame, out: dict, hist: dict, bench: pd.Series, prior: pd.DataFrame | None,
                   incomplete: bool = False, blocked: dict | None = None, entry_held: set | None = None) -> None:
    """Fill in `out` the windows that ended after a stock's last close, so a stock that stopped trading stays in the
    record. Its return runs to the last real close and is flat from there; SPY runs to the end of the window.

    The price source can forget a delisted stock altogether. Then the last close comes from the last scan's graded
    ledger (`prior`), or else from the closes in the call log itself: the first logged close after the signal is the
    entry, marked `late_entry` when it is not the next session. With no close after the signal in any of them the window is
    a miss with no return. Rows with the old same-day entry (none in the log) are left alone.

    No price tonight can also be one refused download. So `silent_scans` counts, per row, the complete scans in a row
    without a price: a price resets it to 0; an incomplete scan (pipeline.MAX_REFUSED_SHARE) or a second run for the
    date of `prior` leaves it as it was. Below STOPPED_SCANS, and on any incomplete scan, the row keeps exactly the
    grades the last scan published and gets no new one."""
    def known(v):
        return v is not None and pd.notna(v)

    rows = led.to_dict("records")
    old = {(str(p["date"])[:10], p["ticker"], p["lens"]): p for p in (prior.to_dict("records") if prior is not None else [])}
    again = prior is not None and prior.attrs.get("date") == str(bench.index[-1])[:10]  # set by pipeline._last_grades
    logged = {}
    for r in rows:
        if known(r.get("entry")):
            logged.setdefault(r["ticker"], {})[r["date"]] = float(r["entry"])
    for i, r in enumerate(rows):
        s, sg = hist.get(r["ticker"]), sign(r["call"])
        gone = s is None or len(s) == 0
        p = old.get((str(r["date"])[:10], r["ticker"], r.get("lens"))) or {}
        if gone:
            # A refusal supplies no evidence to resolve a hold. In particular ret_now
            # may be from after the window, so it cannot settle that window.
            if blocked is not None:
                for h in HORIZONS:
                    if known(p.get(f"held_{h}")):
                        blocked.setdefault(i, {}).setdefault(h, p[f"held_{h}"])
            count = p.get("silent_scans")  # absent in ledgers from before the count existed
            out["silent_scans"][i] = int(count) if known(count) else 0
            if not incomplete and not again:
                out["silent_scans"][i] += 1
        if not sg or r.get("entry_rule") != NEXT_CLOSE or not gone and (bench.index > s.index[-1]).sum() < SILENT:
            continue
        if i in (entry_held or ()):  # held for a price problem (evaluate): not taken for stopped either
            continue
        later = bench.index[bench.index > r["date"]]
        if not len(later):
            continue
        if gone and (incomplete or out["silent_scans"][i] < STOPPED_SCANS):
            _keep_published(out, i, p, known)
            continue
        carried = gone and known(p.get("ret_now"))
        start, closes, late = later[0], None, False
        if known(out["entry_date"][i]):
            start = pd.Timestamp(out["entry_date"][i])
            closes = s.loc[start:]
        elif carried:
            start = pd.Timestamp(p["entry_date"])
            late = bool(known(p.get("late_entry")) and p["late_entry"])
        elif gone and any(d in logged.get(r["ticker"], {}) for d in later):
            start = next(d for d in later if d in logged[r["ticker"]])
            closes, late = pd.Series(logged[r["ticker"]]).sort_index().loc[start:], start != later[0]

        def mark(end):
            """(return, signed excess over SPY) from the entry to the last real close on or before end."""
            ret = p["ret_now"] if carried else None if closes is None else closes.loc[:end].iloc[-1] / closes.iloc[0] - 1
            return ret, None if ret is None else sg * (ret - (bench.asof(end) / bench.asof(start) - 1))

        sessions, graded = bench.index[bench.index > start], False
        for h, n in HORIZONS.items():
            if known(out[f"hit_{h}"][i]) or h in (blocked or {}).get(i, {}):
                continue
            if carried and known(p.get(f"alpha_{h}")):
                ret, rel = p[f"ret_{h}"], p[f"alpha_{h}"]
            elif len(sessions) >= n + (SILENT if gone else 0):  # nothing at all may be one failed download: wait longer
                ret, rel = mark(sessions[n - 1])
            else:
                continue
            graded = True
            out[f"ret_{h}"][i], out[f"alpha_{h}"][i] = ret, rel
            out[f"hit_{h}"][i] = rel is not None and record.is_hit(rel)
        out["ret_now"][i], out["alpha_now"][i] = mark(bench.index[-1])
        if graded or out["ret_now"][i] is not None:
            out["entry_date"][i] = str(start)[:10]
            out["late_entry"][i] = late or None


def _keep_published(out: dict, i: int, p: dict, known) -> None:
    """Row i takes the last scan's grades as they were (hits under the current cost rule), nothing new."""
    for h in HORIZONS:
        if known(p.get(f"alpha_{h}")):
            out[f"ret_{h}"][i], out[f"alpha_{h}"][i] = p.get(f"ret_{h}"), p[f"alpha_{h}"]
            out[f"hit_{h}"][i] = record.is_hit(float(p[f"alpha_{h}"]))
        elif known(p.get(f"hit_{h}")):  # a miss with no return a complete scan already decided
            out[f"hit_{h}"][i] = bool(p[f"hit_{h}"])
    for k in ("ret_now", "alpha_now", "entry_date", "late_entry"):
        if known(p.get(k)):
            out[k][i] = p[k]


def _known(v) -> bool:
    return v is not None and not isinstance(v, (list, dict)) and pd.notna(v)


def _prior_rows(prior: pd.DataFrame | None) -> dict:
    """The last scan's rows by (signal date, ticker, lens)."""
    return {(str(p["date"])[:10], p["ticker"], p["lens"]): p for p in (prior.to_dict("records") if prior is not None else [])}


def evaluate(led: pd.DataFrame, history: dict[str, pd.Series], bench: pd.Series,
             prior: pd.DataFrame | None = None, incomplete: bool = False,
             bad_values: dict[str, list[str]] | None = None) -> pd.DataFrame:
    """history: {ticker: close series indexed by date}. prior: the last scan's result of this function, for stocks the
    price source no longer knows. incomplete: tonight's scan was refused too many prices, so a stock missing from
    history is not taken for stopped (_grade_stopped). bad_values: {ticker: dates of rejected closes}, already left out
    of history. Returns ledger with outcome columns.

    What the last scan published stands (_freeze): its entry date and entry close, every window it graded and every
    window it published as could not be graded. A window that is due but cannot be graded tonight for a price problem
    (a bad close on the entry or inside the window, a download without the stored entry, an old row without one) is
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
    blocked, entry_held = {}, set()  # {row: {window: reason}}, rows whose entry is not known tonight
    rejected = [None] * len(led)
    for i, (_, r) in enumerate(led.iterrows()):
        sg = sign(r["call"])
        s = hist.get(r["ticker"])
        legacy = r.get("entry_rule") != NEXT_CLOSE
        p = old.get((str(r["date"])[:10], r["ticker"], r.get("lens"))) or {}
        # Absence is not a correction. Only an observed good close clears a rejected date.
        if sg and not legacy:
            unresolved = set(bad.get(r["ticker"], ()))
            if isinstance(p.get("rejected_dates"), list):
                unresolved.update(pd.Timestamp(d) for d in p["rejected_dates"])
            tb = sorted(d for d in unresolved if d > r["date"] and (s is None or d not in s.index))
            rejected[i] = [str(d.date()) for d in tb] or None
            ed = pd.Timestamp(str(p["entry_date"])[:10]) if _known(p.get("entry_date")) else None
            if ed is not None and ed not in bench.index:
                # _align may carry SPY forward after entry, never at entry itself.
                entry_held.add(i)
                blocked[i] = {h: f"the download lacks the SPY entry close of {ed:%Y-%m-%d}"
                              for h, n in HORIZONS.items() if (bench.index > ed).sum() >= n}
                for k in out:
                    out[k].append(p.get(k) if k in ("ret_now", "alpha_now") and _known(p.get(k)) else None)
                continue
        if not sg or s is None or len(s) == 0:
            for k in out: out[k].append(None)
            continue
        rb = []  # tonight's bad closes after the stored or new entry
        if legacy:  # old rule: same-day entry price as logged, windows counted from the signal date
            a = s[s.index >= r["date"]]
            b = _align(bench, a.index)
            e, be = r["entry"], r["bench_entry"]
            if len(a) == 0 or len(b) == 0:  # no bars on or after the signal date (stale or delisted): not gradable yet
                for k in out: out[k].append(None)
                continue
        else:
            # Entry requires two actual closes. Carry-forward applies only after entry. Stored once, never moved.
            sig, hold = r["date"], None
            if ed is not None:
                if ed not in s.index:
                    hold = (f"bad price data on {ed:%Y-%m-%d}" if ed in tb
                            else f"the download lacks the entry close of {ed:%Y-%m-%d}")
            else:
                common = s.index[s.index > sig].intersection(bench.index)
                early = [d for d in tb if common.empty or d <= common[0]]
                if early:  # the bad day is the entry, or comes before any other: never take the next close instead
                    hold = f"bad price data on {early[0]:%Y-%m-%d}"
                elif common.empty:
                    for k in out: out[k].append(None)
                    continue
                elif s.index[0] > sig:  # the download starts after the signal: the entry could be an earlier close
                    hold = "no stored entry"
                else:
                    ed = common[0]
            if hold:
                entry_held.add(i)
                start = ed if ed is not None else pd.Timestamp(expected_entry(r))
                blocked[i] = {h: hold for h, n in HORIZONS.items() if (bench.index > start).sum() >= n}
                for k in out:
                    out[k].append(p.get(k) if k in ("ret_now", "alpha_now", "entry_date", "entry_close") and _known(p.get(k)) else None)
                continue
            a = s.loc[ed:]
            b = _align(bench, a.index)
            e, be = a.iloc[0], b.iloc[0]
            rb = [d for d in tb if d > ed]
        entry_day = r["date"] if legacy else a.index[0]
        out["entry_date"].append(str(entry_day)[:10])
        out["entry_close"].append(None if legacy else float(p["entry_close"]) if _known(p.get("entry_close")) else float(e))
        # A legacy entry is already logged even if the replay starts the following day.
        after = a[a.index > entry_day]
        marks = sorted(set(after.index) | set(rb))  # the stock's closes with each bad day in its place
        for h, n in HORIZONS.items():
            hit_bad = next((d for d in rb if len(marks) < n or d <= marks[n - 1]), None)
            if hit_bad is not None and (bench.index > entry_day).sum() >= n:
                blocked.setdefault(i, {})[h] = f"bad price data on {hit_bad:%Y-%m-%d}"
            if hit_bad is not None or len(after) < n or after.index[n - 1] not in b.index:
                out[f"ret_{h}"].append(None); out[f"alpha_{h}"].append(None); out[f"hit_{h}"].append(None)
                continue
            ret, bret = after.iloc[n - 1] / e - 1, b.loc[after.index[n - 1]] / be - 1
            rel = sg * (ret - bret)
            out[f"ret_{h}"].append(ret); out[f"alpha_{h}"].append(rel); out[f"hit_{h}"].append(record.is_hit(rel))
        if not legacy and len(a) < 2:  # entry bar only, nothing to mark yet
            out["ret_now"].append(None); out["alpha_now"].append(None)
        else:
            ret = a.iloc[-1] / e - 1
            out["ret_now"].append(ret); out["alpha_now"].append(sg * (ret - (b.iloc[-1] / be - 1)))
    if any(rejected):
        out["rejected_dates"] = rejected
    if len(bench):
        out["late_entry"], out["silent_scans"] = [None] * len(led), [0] * len(led)
        _grade_stopped(led, out, hist, bench, prior, incomplete, blocked, entry_held)
        _freeze(led, out, old, bench, blocked)
    for k, v in out.items():
        led[k] = v
    return led


def _freeze(led: pd.DataFrame, out: dict, old: dict, bench: pd.Series, blocked: dict) -> None:
    """Choice B (docs/MISSING-CLOSE.md): what the last scan published stands, and a held window is held for at most
    HOLD_SESSIONS sessions, then published as could not be graded. Never a win, never dropped."""
    tonight = str(bench.index[-1])[:10]
    for k in [f"{c}_{h}" for h in HORIZONS for c in ("held", "held_since", "ungradable")]:
        out[k] = [None] * len(led)
    for i, r in enumerate(led.to_dict("records")):
        p = old.get((str(r["date"])[:10], r["ticker"], r.get("lens"))) or {}
        for k in ("entry_date", "entry_close"):
            if _known(p.get(k)) and r.get("entry_rule") == NEXT_CLOSE:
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
            if (bench.index > pd.Timestamp(since)).sum() >= HOLD_SESSIONS:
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
    """The rows that count as separate bets over a window of that many sessions (record.independent)."""
    if not len(df) or not {"ticker", "call", "entry_date"} <= set(df.columns):
        return df
    return df.iloc[record.independent(df[["ticker", "call", "entry_date"]].to_dict("records"), window, trading_day_after)]


def regrade(ev: pd.DataFrame) -> pd.DataFrame:
    """hit_* from alpha_* under the current rule (record.is_hit). A stored ledger graded under an older rule
    (any excess above zero) then reads the same as a fresh evaluate(). A miss with no price at all has no excess and
    stays a miss."""
    out = ev.copy()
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
        if "alpha_now" in df:
            marked = once(df[df["alpha_now"].notna()], max(HORIZONS.values()))
            if len(marked):
                a = marked["alpha_now"].astype(float)
                o["open_win_rate"] = round(float(a.map(record.is_hit).mean()), 3)
                o["open_avg_alpha"] = round(float(a.mean()), 4)
                o["open_n"] = int(len(marked))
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


# Regular session close, local time, by Yahoo ticker suffix ("" is a US listing). Early closes and closing auctions a
# few minutes past the close are not modelled. B3 (.SA) closes at 17:00 or 18:00 local depending on the season: the
# later is used, so no call is marked on the earlier guess. A suffix not listed gets no mark (None).
EXCHANGE_CLOSE = {
    "": ("America/New_York", 16, 0), "TO": ("America/Toronto", 16, 0), "SA": ("America/Sao_Paulo", 18, 0),
    "L": ("Europe/London", 16, 30), "DE": ("Europe/Berlin", 17, 30), "PA": ("Europe/Paris", 17, 30),
    "AS": ("Europe/Amsterdam", 17, 30), "MC": ("Europe/Madrid", 17, 30), "MI": ("Europe/Rome", 17, 30),
    "HE": ("Europe/Helsinki", 18, 30), "T": ("Asia/Tokyo", 15, 30), "HK": ("Asia/Hong_Kong", 16, 0),
    "SS": ("Asia/Shanghai", 15, 0), "SZ": ("Asia/Shanghai", 15, 0), "NS": ("Asia/Kolkata", 15, 30),
    "BO": ("Asia/Kolkata", 15, 30), "KS": ("Asia/Seoul", 15, 30), "AX": ("Australia/Sydney", 16, 0),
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
