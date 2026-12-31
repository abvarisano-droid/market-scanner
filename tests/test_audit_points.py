"""The open points of docs/hold-audit.md, each from the audit's own simulator (scripts/audit_hold.py).

A grade is computed only from the stored entry date and a window whose sessions are all there, counted by the
market calendar. When in doubt the window is held and says so; it never takes another day or another price."""
import json
import math
import shutil
import subprocess
from pathlib import Path

import pandas as pd
import pytest

from scanner import data, tracker
from scripts import audit_hold as sim
from scripts import export_site, export_v5

ROOT = Path(__file__).resolve().parent.parent


def nights(case, last=80, spy_drop=(), frames_for=None):
    """Run one simulator case night by night through the real splitter and tracker, with JSON round trips.
    Returns [(night, row)] and every (night, window) whose published grade differs from the simulator's oracle."""
    led = pd.DataFrame([dict(date=sim.DATES[sim.D], ticker=case, call="Bullish", lens="mispricing",
                             entry_rule="next_close", entry=100., index="x")])
    prior, out, wrong = None, [], []
    for n in range(1, last + 1):
        bad, frames = {}, {}
        for t, s in (frames_for or sim.download)(case, n).items():
            frames.update(data._split(s.to_frame("Close"), [t], bad, frames))
        spy = pd.Series(100., sim.DATES[:sim.D + n + 1]).drop([sim.DATES[d] for d in spy_drop], errors="ignore")
        rows = sim.saved(tracker.evaluate(led, {t: f.Close for t, f in frames.items()}, spy, prior, bad_values=bad))
        prior = pd.DataFrame(rows)
        prior.attrs["date"] = str(spy.index[-1].date())
        row = rows[0]
        out.append((n, row))
        for w in (5, 20, 60):
            want, got = sim.oracle(case, n, w), row[f"alpha_{w}d"]
            if row[f"hit_{w}d"] is not None and (got is None or want is None or not math.isclose(got, want, abs_tol=1e-10)):
                wrong.append((n, w, got, want))
    return out, wrong


# 1. A short download or a renamed ticker: never the +5% of a stale close for a -10% loss.
@pytest.mark.parametrize("case", ["cut_tail", "cut_head", "renamed", "refused"])
def test_short_or_renamed_series_never_grades_a_wrong_sign(case):
    rows, wrong = nights(case)
    assert wrong == []
    last = rows[-1][1]
    for w in (5, 20, 60):  # held, then said so: never silently waiting, never a win
        assert last[f"ungradable_{w}d"] and last[f"hit_{w}d"] is None


def test_a_series_that_ends_is_held_not_graded_flat():
    """The stock and a cut download look the same: both stop. Neither is graded on prices that are not there."""
    for case in ("stopped", "gone"):
        rows, wrong = nights(case, 20)
        assert wrong == []
        assert rows[5][1]["held_5d"] and rows[5][1]["hit_5d"] is None, case


# 2. A missing (NaN) close: the window is counted by the market calendar, not by the stock's rows.
def test_nan_close_does_not_shift_the_window():
    rows, wrong = nights("nan")
    assert wrong == []
    n6 = rows[5][1]
    assert n6["hit_5d"] is None and "2026-03-05" in n6["held_5d"]


# 3. A bad close on a day the market was closed does not block the entry on the next day.
def test_bad_close_on_a_market_holiday_is_ignored():
    def feed(case, n):
        s = sim.download("clean", n)["clean"]
        return {case: s.where(s.index != sim.DATES[sim.D + 1], 0.)}
    rows, wrong = nights("clean", 8, spy_drop=[sim.D + 1], frames_for=feed)  # SPY closed on DATES[D + 1]
    first = rows[1][1]
    assert first["entry_date"] == str(sim.DATES[sim.D + 2].date())
    assert rows[7][1]["held_5d"] is None and rows[7][1]["alpha_5d"] == pytest.approx(120 / 105 - 1)


# 4. A corrected short download arrives in time and holds the whole window: it grades.
def test_short_repair_that_holds_the_window_grades():
    rows, wrong = nights("short_repair", 21)
    assert wrong == []
    assert rows[14][1]["alpha_5d"] == pytest.approx(-.1)
    assert rows[20][1]["alpha_20d"] == pytest.approx(.2)


def test_short_download_reaches_grading_but_not_the_scan():
    s = pd.Series(100., sim.DATES[:25]).to_frame("Close")
    bad, cleaned = {}, {}
    assert data._split(s, ["AAA"], bad, cleaned) == {}
    assert len(cleaned["AAA"]) == 25


# 5. Wherever a hit rate stands, the number not graded stands beside it, and the rate if they were all misses.
def _pair():
    led = pd.DataFrame([dict(date=sim.DATES[sim.D], ticker=t, call="Bullish", lens="mispricing",
                             entry_rule="next_close", entry=100., index="x") for t in ("bad", "win")])
    prior = None
    for n in range(1, 30):
        bad, frames = {}, {}
        for case in ("bad", "win"):
            for t, s in sim.download(case, n).items():
                frames.update(data._split(s.to_frame("Close"), [t], bad, frames))
        spy = pd.Series(100., sim.DATES[:sim.D + n + 1])
        prior = pd.DataFrame(sim.saved(tracker.evaluate(led, {t: f.Close for t, f in frames.items()}, spy, prior,
                                                        bad_values=bad)))
        prior.attrs["date"] = str(spy.index[-1].date())
    return prior


def test_scorecard_states_ungradable_and_rate_if_misses():
    card = tracker.scorecard(_pair())
    assert card["hit_rate_5d"] == 1 and card["ungradable_5d"] == 1 and card["hit_rate_if_misses_5d"] == .5
    lens = card["by_lens"]["mispricing"]
    assert lens["ungradable_5d"] == 1 and lens["hit_rate_if_misses_5d"] == .5
    clean = tracker.scorecard(_pair().iloc[1:])
    assert "hit_rate_if_misses_5d" not in clean


def test_exports_carry_ungradable_and_rate_if_misses():
    scan = dict(date=str(sim.DATES[-1].date()), ledger=sim.saved(_pair()))
    track = export_site.build_track(scan, sample=True)["by_lens"]["mispricing"]["windows"]["5"]
    assert track["ungradable"] == 1 and track["hit_rate_if_misses_pct"] == 50.0
    report = export_v5.build_v5(scan, {})["report"]["lenses"]["mispricing"]["windows"]["5"]
    assert report["ungradable"] == 1 and report["hit_rate_if_misses_pct"] == 50.0


def test_cards_show_ungradable_and_rate_if_misses():
    app, v5 = ((ROOT / "site" / f).read_text() for f in ("app.js", "v5.js"))
    assert "hit_rate_if_misses_pct" in app and "hit_rate_if_misses_pct" in v5
    assert ".ungradable" in v5


# 6. A week whose last missing grade is a published could-not-be-graded window is no longer pending.
@pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")
def test_weekly_with_an_ungradable_window_is_not_pending_forever():
    scan = dict(date=str(sim.DATES[-1].date()), ledger=sim.saved(_pair()))
    stocks = export_v5.build_v5(scan, {})["stocks"]
    js = 'const a=require("./site/answer.js"); console.log(JSON.stringify(a.weekly(JSON.parse(process.argv[1]),process.argv[2],2)))'
    week, = json.loads(subprocess.check_output(["node", "-e", js, json.dumps(stocks), scan["date"]], text=True, cwd=ROOT))
    assert week["calls"] == 2 and week["graded"] == 1 and week["ungradable"] == 1
    assert week["calls"] - week["graded"] - week["ungradable"] == 0
    assert 'w.calls - w.graded - (w.ungradable || 0)' in (ROOT / "site" / "app.js").read_text()


# 7. Publication after the real close of a half day is late.
def test_half_day_close_is_the_real_close():
    assert tracker.entry_close_utc("AAA", "2026-11-27") == pd.Timestamp("2026-11-27 18:00Z")
    assert tracker.entry_close_utc("AAA", "2026-12-24") == pd.Timestamp("2026-12-24 18:00Z")
    assert tracker.entry_close_utc("AAA", "2026-11-30") == pd.Timestamp("2026-11-30 21:00Z")
    led = pd.DataFrame([dict(date="2026-11-25", ticker="AAA", lens="mispricing", run_id=None,
                             entry_date="2026-11-27")])
    pub = {tracker.pub_key(led.iloc[0]): (pd.Timestamp("2026-11-27 19:00Z"), "scan_run")}
    assert tracker.mark_published_late(led, pub).published_late.item() is True


# 8. The Track record page says that a published grade stands after a price correction.
def test_track_page_says_published_grades_stand():
    assert "A published grade stays as published, even if the price source later corrects a price." in \
        (ROOT / "site" / "app.js").read_text()


# Found by scripts/audit_hold_extra.py: a SPY download that lacks one interior session must not shift the window.
def test_a_spy_gap_does_not_shift_the_window():
    def spy_gap(n):
        spy = pd.Series(100., sim.DATES[:sim.D + n + 1])
        return spy.drop(sim.DATES[sim.D + 3]) if n == 7 else spy
    led = pd.DataFrame([dict(date=sim.DATES[sim.D], ticker="AAA", call="Bullish", lens="mispricing",
                             entry_rule="next_close", entry=100., index="x")])
    prior = None
    for n in range(1, 12):
        s = sim.download("clean", n)["clean"]
        bad = {"AAA": [str(sim.DATES[sim.D + 6].date())]} if n == 6 else {}
        if n == 6:
            s = s.drop(sim.DATES[sim.D + 6])  # the exit close is rejected on its own night
        rows = sim.saved(tracker.evaluate(led, {"AAA": s}, spy_gap(n), prior, bad_values=bad))
        prior = pd.DataFrame(rows)
        assert rows[0]["alpha_5d"] in (None, pytest.approx(-.1)), n
    assert rows[0]["alpha_5d"] == pytest.approx(-.1)
