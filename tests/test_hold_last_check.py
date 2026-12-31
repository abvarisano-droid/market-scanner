"""Independent feed faults on the audit's clean path, with the original oracle."""
import pandas as pd
import pytest

from scanner import data, tracker
from scripts import audit_hold as sim
from tests.test_tracker import ledger


def replay(case):
    days = sim.DATES[sim.D:]
    ticker = "AAA.T" if case == "local_gap" else "AAA"
    call = ledger("Bullish", days[0], ticker=ticker)
    prior = None
    for night in range(1, 81):
        s = sim.download("clean", night)["clean"]
        spy = pd.Series(100., s.index)
        raw, bad, frames = {}, {}, {}
        if case == "joint_weekend" and night >= 5:
            saturday = days[4] + pd.Timedelta(days=1)
            s.loc[saturday], spy.loc[saturday] = 900., 100.
        elif case == "local_gap":
            raw["PEER.T"] = s
            s = s.drop(days[3], errors="ignore")
        elif case == "spy_exit" and 7 <= night <= 15:
            spy = spy.drop(days[6])
        elif case == "repair_split" and night >= 16:
            s *= .1
        if case in ("spy_exit", "repair_split") and 6 <= night < (7 if case == "spy_exit" else 16):
            s = s.drop(days[6])
        if case == "clock_gap":
            s = s.drop(days[3], errors="ignore")
            if night >= 9:
                spy = spy.drop(days[8])
        raw[ticker] = s
        for t, series in raw.items():
            frames.update(data._split(series.sort_index().to_frame("Close"), [t], bad, frames))
        result = tracker.evaluate(call, {t: f.Close for t, f in frames.items()}, spy.sort_index(), prior, bad_values=bad)
        rows = sim.saved(result)
        prior = pd.DataFrame(rows)
        prior.attrs["date"] = str(days[night].date())
        yield rows[0]


@pytest.mark.parametrize("case", ["joint_weekend", "local_gap", "spy_exit", "repair_split"])
def test_calendar_and_repair(case):
    for n, row in enumerate(replay(case), 1):
        for w in (5, 20, 60):
            want = sim.oracle("clean", n, w)
            if want is None:
                assert row[f"hit_{w}d"] is None
            elif case == "local_gap" or (w == 5 and case in ("spy_exit", "repair_split") and n < 16):
                assert row[f"hit_{w}d"] is None
                assert row[f"held_{w}d"] if n < w + 11 else row[f"ungradable_{w}d"]
            else:
                assert row[f"alpha_{w}d"] == pytest.approx(want), (case, n, w)
                assert row[f"hit_{w}d"] == (want > .003)


def test_missing_spy_history_cannot_extend_a_hold():
    rows = list(replay("clock_gap"))
    assert rows[14]["held_5d"]
    assert rows[15]["ungradable_5d"]
    assert all(r["ungradable_5d"] and r["hit_5d"] is None for r in rows[15:])
