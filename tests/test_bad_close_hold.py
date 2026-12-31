"""A bad close (zero, negative, infinite) is one missing day, never a silent hold.

Made-up prices only, no network. Each "night" runs the real data._split on a download and tracker.evaluate on the
night before's result, as pipeline.run does.
"""
import numpy as np
import pandas as pd
import pytest

from scanner import data, tracker
from tests.test_tracker import ledger

DAYS = pd.bdate_range("2026-03-02", periods=160)
D = 40  # the signal day; the entry is D+1, the 5 day window ends on D+6
SPY = pd.Series(100.0, index=DAYS)


def day(k):
    return str(DAYS[k].date())


def stock(bad_at=(), stop_at=None, bad=0.0):
    """Flat at 100 to the signal, then 0.4% lower every session: a loss for a Bullish call against a flat SPY."""
    s = pd.Series(100.0 * 0.996 ** np.maximum(np.arange(len(DAYS)) - D, 0), index=DAYS)
    for k in bad_at:
        s.iloc[k] = bad
    if stop_at is not None:
        s.iloc[stop_at + 1:] = np.nan
    return s


def download(s, night, start=0, drop=()):
    """That night's answer for one ticker through the real _split: {ticker: closes}, {ticker: bad dates}."""
    c = s.iloc[start:night + 1].drop([DAYS[k] for k in drop]).dropna()
    raw = pd.concat({"LIVE": pd.DataFrame({"Open": c, "High": c, "Low": c, "Close": c, "Volume": 1e6})}, axis=1)
    bad, kept = {}, {}
    out = data._split(raw, ["LIVE"], bad, kept)
    if start:  # a late download this short is under _split's 30 bars; the tracker gets it as it is
        return {"LIVE": c[c > 0]}, {"LIVE": [str(d)[:10] for d in c.index[c <= 0]]} if (c <= 0).any() else {}
    return {t: d["Close"] for t, d in {**kept, **out}.items()}, bad


def nights(s, first, last, prior=None, **dl):
    led, out = ledger("Bullish", DAYS[D], ticker="LIVE"), {}
    for k in range(first, last + 1):
        hist, bad = download(s, k, **dl.get(k, {}))
        prior = tracker.evaluate(led, hist, SPY.iloc[:k + 1], prior, bad_values=bad)
        out[k] = prior.iloc[0].to_dict()
    return out


def test_split_drops_only_the_bad_day_and_keeps_it_out_of_the_scan():
    s = stock(bad_at=[D + 3])
    c = s.iloc[:D + 10]
    raw = pd.concat({"LIVE": pd.DataFrame({"Open": c, "High": c, "Low": c, "Close": c, "Volume": 1e6})}, axis=1)
    bad, kept = {}, {}
    out = data._split(raw, ["LIVE"], bad, kept)
    assert out == {}  # the scan itself still leaves the stock out, as before: no pick changes
    assert bad == {"LIVE": [day(D + 3)]}
    assert list(kept["LIVE"].index) == [d for d in c.index if d != DAYS[D + 3]]


@pytest.mark.parametrize("bad", [0.0, -1.0, float("inf")])
def test_a_bad_close_inside_the_window_holds_it_with_a_reason_then_says_it_could_not_be_graded(bad):
    got = nights(stock(bad_at=[D + 3], bad=bad), D + 1, D + 30)
    assert got[D + 5]["held_5d"] is None  # not due yet: nothing to hold
    for k in range(D + 6, D + 16):  # due on D+6, held 10 sessions
        assert got[k]["hit_5d"] is None and got[k]["ret_5d"] is None
        assert got[k]["held_5d"] == f"bad price data on {day(D + 3)}"
        assert got[k]["held_since_5d"] == day(D + 6)
        assert got[k]["ungradable_5d"] is None
    for k in range(D + 16, D + 31):
        assert got[k]["ungradable_5d"] == f"could not be graded: bad price data on {day(D + 3)}"
        assert got[k]["hit_5d"] is None and got[k]["held_5d"] is None
    assert got[D + 21]["held_20d"] == f"bad price data on {day(D + 3)}"
    assert got[D + 30]["entry_date"] == day(D + 1)


def test_a_bad_close_before_the_signal_is_only_a_missing_day():
    control, got = nights(stock(), D + 1, D + 25), nights(stock(bad_at=[D - 20]), D + 1, D + 25)
    for k in range(D + 1, D + 26):
        for key in ("entry_date", "ret_5d", "alpha_5d", "hit_5d", "ret_20d", "hit_20d", "ret_now"):
            assert got[k][key] == control[k][key], (k, key)
        assert got[k]["held_5d"] is None and got[k]["held_20d"] is None
    assert got[D + 6]["hit_5d"] is False and got[D + 21]["hit_20d"] is False


def test_a_bad_close_after_the_5_day_window_holds_only_the_longer_windows():
    control, got = nights(stock(), D + 1, D + 21), nights(stock(bad_at=[D + 9]), D + 1, D + 21)
    assert got[D + 6]["hit_5d"] is False
    assert got[D + 21]["ret_5d"] == control[D + 21]["ret_5d"] and got[D + 21]["held_5d"] is None
    assert got[D + 21]["hit_20d"] is None and got[D + 21]["held_20d"] == f"bad price data on {day(D + 9)}"


def test_a_bad_close_in_one_nights_download_only_holds_that_night():
    s, control = stock(), nights(stock(), D + 1, D + 8)
    led, prior, got = ledger("Bullish", DAYS[D], ticker="LIVE"), None, {}
    for k in range(D + 1, D + 9):
        hist, bad = download(stock(bad_at=[D + 4]) if k == D + 6 else s, k)
        prior = tracker.evaluate(led, hist, SPY.iloc[:k + 1], prior, bad_values=bad)
        got[k] = prior.iloc[0].to_dict()
    assert got[D + 6]["hit_5d"] is None and got[D + 6]["held_5d"] == f"bad price data on {day(D + 4)}"
    assert got[D + 7]["held_5d"] is None
    assert got[D + 7]["ret_5d"] == control[D + 7]["ret_5d"] and got[D + 7]["hit_5d"] is False


def test_the_bad_day_is_the_entry_before_it_was_ever_stored():
    got = nights(stock(bad_at=[D + 1]), D + 2, D + 18)
    assert got[D + 2]["entry_date"] is None  # never the next close instead
    assert got[D + 6]["held_5d"] == f"bad price data on {day(D + 1)}" and got[D + 6]["hit_5d"] is None
    assert got[D + 16]["ungradable_5d"] == f"could not be graded: bad price data on {day(D + 1)}"


def test_the_entry_is_stored_once_and_a_later_download_cannot_move_it():
    first = nights(stock(), D + 1, D + 3)[D + 3]
    assert first["entry_date"] == day(D + 1) and first["entry_close"] == pytest.approx(99.6)
    prior = pd.DataFrame([first])
    led = ledger("Bullish", DAYS[D], ticker="LIVE")
    # starts after the entry, or lacks the entry close
    for kw in ({"start": D + 2}, {"drop": [D + 1]}):
        p = prior
        for k in range(D + 4, D + 8):
            hist, bad = download(stock(), k, **kw)
            p = tracker.evaluate(led, hist, SPY.iloc[:k + 1], p, bad_values=bad)
            r = p.iloc[0]
            assert r["entry_date"] == day(D + 1) and r["entry_close"] == pytest.approx(99.6)
            assert r["hit_5d"] is None or pd.isna(r["hit_5d"])
        assert r["held_5d"] == f"the download lacks the entry close of {day(D + 1)}"


def test_an_old_row_without_a_stored_entry_is_held_not_guessed():
    old = {**ledger("Bullish", DAYS[D], ticker="LIVE").iloc[0].to_dict(), "hit_5d": None, "entry_date": None}
    hist, bad = download(stock(), D + 8, start=D + 3)  # the download starts after the signal
    r = tracker.evaluate(ledger("Bullish", DAYS[D], ticker="LIVE"), hist, SPY.iloc[:D + 9], pd.DataFrame([old]),
                         bad_values=bad).iloc[0]
    assert r["entry_date"] is None and r["hit_5d"] is None
    assert r["held_5d"] == f"the download lacks the entry close of {day(D + 1)}"


def test_a_published_grade_stands_when_the_download_is_shorter_or_gappy():
    got = nights(stock(), D + 1, D + 6)
    pub = got[D + 6]
    assert pub["hit_5d"] is False
    led = ledger("Bullish", DAYS[D], ticker="LIVE")
    for kw in ({"drop": [D + 3]}, {"start": D + 4}):
        hist, bad = download(stock(), D + 7, **kw)
        r = tracker.evaluate(led, hist, SPY.iloc[:D + 8], pd.DataFrame([pub]), bad_values=bad).iloc[0]
        assert (r["ret_5d"], r["alpha_5d"], r["hit_5d"]) == (pub["ret_5d"], pub["alpha_5d"], pub["hit_5d"])
    hist, bad = download(stock(), D + 5)  # ends before the window end
    r = tracker.evaluate(led, hist, SPY.iloc[:D + 8], pd.DataFrame([pub]), bad_values=bad).iloc[0]
    assert (r["ret_5d"], r["alpha_5d"], r["hit_5d"]) == (pub["ret_5d"], pub["alpha_5d"], pub["hit_5d"])


def test_could_not_be_graded_stays_published_when_the_bad_close_is_fixed():
    got = nights(stock(bad_at=[D + 3]), D + 1, D + 16)
    hist, bad = download(stock(), D + 17)
    r = tracker.evaluate(ledger("Bullish", DAYS[D], ticker="LIVE"), hist, SPY.iloc[:D + 18], pd.DataFrame([got[D + 16]]),
                         bad_values=bad).iloc[0]
    assert r["ungradable_5d"] == f"could not be graded: bad price data on {day(D + 3)}" and r["hit_5d"] is None


def test_could_not_be_graded_is_its_own_number_in_the_scorecard():
    r = nights(stock(bad_at=[D + 3]), D + 1, D + 16)[D + 16]
    win = {**r, "ticker": "WIN", "ungradable_5d": None, "held_5d": None, "ret_5d": 0.05, "alpha_5d": 0.05, "hit_5d": True}
    sc = tracker.scorecard(pd.DataFrame([r, win]))
    assert sc["ungradable_5d"] == 1 and sc["n_5d"] == 1 and sc["hit_rate_5d"] == 1.0
    assert sc["by_lens"]["mispricing"]["ungradable_5d"] == 1 and sc["total_picks"] == 2


def test_a_stopped_stock_with_an_old_bad_close_is_graded_like_one_without():
    control = nights(stock(stop_at=D + 8), D + 15, D + 30)
    got = nights(stock(bad_at=[D - 30], stop_at=D + 8), D + 15, D + 30)
    for k in range(D + 15, D + 31):
        for key in ("entry_date", "hit_5d", "ret_5d", "hit_20d", "ret_20d"):
            assert got[k][key] == control[k][key], (k, key)
    assert got[D + 30]["hit_20d"] is None and got[D + 30]["held_20d"]  # its closes stop: held, never flat


def test_a_stock_gone_with_only_bad_closes_left_is_held_never_taken_for_stopped():
    led = ledger("Bullish", DAYS[D], ticker="LIVE")
    hist, bad = download(stock(), D + 12)
    prior = tracker.evaluate(led, hist, SPY.iloc[:D + 13], None, bad_values=bad)
    assert prior["hit_5d"].tolist() == [False] and prior["hit_20d"].tolist() == [None]
    counts, hits = [], []
    for k in range(D + 32, D + 35):  # Yahoo sends a few stale bars, one of them 0: nothing usable
        prior = tracker.evaluate(led, {}, SPY.iloc[:k + 1], prior, bad_values={"LIVE": [day(D + 2)]})
        counts.append(int(prior.iloc[0]["silent_scans"])); hits.append(prior.iloc[0]["hit_20d"])
    assert counts == [1, 2, 3]
    assert hits == [None] * 3 and prior.iloc[0]["held_20d"] and prior["hit_5d"].tolist() == [False]


def test_the_site_lists_every_held_window_and_counts_all_three_windows():
    from scripts import export_site
    r = nights(stock(bad_at=[D + 9]), D + 1, D + 21)[D + 21]  # 5 day graded, 20 day held
    assert r["hit_5d"] is False and r["held_20d"]
    row = {k: (None if isinstance(v, float) and pd.isna(v) else v) for k, v in r.items()}
    row["date"] = day(D)
    late = {**row, "ticker": "LATE", "held_20d": None, "held_since_20d": None}  # 20 day window overdue, nothing held
    scan = {"date": day(D + 30), "ledger": [row, late], "scorecard": {"trading_days": 30}}
    assert export_site.overdue_ungraded(scan) == 2  # both are past their 20 day window without a grade
    track = export_site.build_track(scan, sample=True)
    assert {(h["ticker"], h["window"], h["reason"], h["since"]) for h in track["held"]} == \
        {("LIVE", 20, f"bad price data on {day(D + 9)}", day(D + 21))}
