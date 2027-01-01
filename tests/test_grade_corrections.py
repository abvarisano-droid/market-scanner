"""The public corrections list (data/grade_corrections.csv): a published grade is never rewritten; a wrong one is
listed with its reason and date, and hit rates count the right grade."""
import json
import subprocess
from pathlib import Path

import pandas as pd
import pytest

from scanner import tracker
from scripts import export_site as ex

ROOT = Path(__file__).resolve().parents[1]
HEAD = ",".join(tracker.CORRECTION_COLS)
ROW = "2026-11-03,AAA,swing,5d,2026-11-04,-0.031,0.0108,0.0016,Wrong window,stored bars,2026-12-31"


def use(tmp_path, monkeypatch, *rows):
    monkeypatch.setattr(tracker, "LEDGER", tmp_path / "picks.csv")
    (tmp_path / "grade_corrections.csv").write_text("\n".join([HEAD, *rows]) + "\n")


def ledger(alpha=-0.031):
    return pd.DataFrame([{"date": "2026-11-03 00:00:00", "ticker": "AAA", "lens": "swing", "call": "Bullish",
                          "entry_date": "2026-11-05", "ret_5d": 0.0019, "alpha_5d": alpha, "hit_5d": False}])


def test_hit_rates_count_the_right_grade_and_the_published_row_stays(tmp_path, monkeypatch):
    use(tmp_path, monkeypatch, ROW)
    led = ledger()
    out = tracker.regrade(led)
    assert (out["alpha_5d"][0], out["ret_5d"][0], bool(out["hit_5d"][0]), out["was_5d"][0]) == (0.0108, 0.0016, True, -0.031)
    assert tracker.scorecard(out)["hit_rate_5d"] == 1.0
    assert led["alpha_5d"][0] == -0.031 and not led["hit_5d"][0] and "was_5d" not in led


def test_a_row_that_names_another_published_value_changes_nothing(tmp_path, monkeypatch):
    use(tmp_path, monkeypatch, ROW)
    out = tracker.regrade(ledger(alpha=-0.02))
    assert out["alpha_5d"][0] == -0.02 and not out["hit_5d"][0]


@pytest.mark.parametrize("bad", [
    ROW.replace("Wrong window", ""), ROW.replace("stored bars", ""), ROW.replace(",2026-12-31", ","),
    ROW.replace(",5d,", ",7d,"), ROW.replace("2026-11-04", "soon"), ROW.replace("2026-11-04", "2026-11-03"), ROW.replace("0.0108", "much"), ROW.replace("0.0108", "-0.031"),
    ROW + "\n" + ROW,
])
def test_a_row_that_does_not_check_out_is_refused(tmp_path, monkeypatch, bad):
    use(tmp_path, monkeypatch, bad)
    with pytest.raises(ValueError):
        tracker.load_corrections()


def test_the_two_pcrx_grades_are_corrected_and_the_sealed_rows_are_not():
    scan = json.loads((ROOT / "data" / "latest_scan.json").read_text())
    block = ex.build_track(scan, sample=False)["corrections"]
    got = {(c["date"], c["old_excess_pct"], c["old_hit"], c["new_excess_pct"], c["new_hit"]) for c in block}
    assert got == {("2026-11-03", -3.1, False, 1.08, True), ("2026-11-05", 2.3, True, -2.51, False)}
    assert all(c["reason"] and c["approved_on"] == "2026-12-31" for c in block)
    sealed = {r["date"][:10]: round(r["alpha_5d"], 4) for r in scan["ledger"]
              if r["ticker"] == "PCRX" and r["lens"] == "swing" and r["date"][:10] in ("2026-11-03", "2026-11-05")}
    assert sealed == {"2026-11-03": -0.031, "2026-11-05": 0.023}


def test_the_committed_site_shows_the_two_pcrx_corrections_and_counts_them():
    """The Track record page and stock pages read the exported JSON, not build_track at request time."""
    tr = json.loads((ROOT / "site" / "data" / "track.json").read_text())
    got = {(c["date"], c["old_hit"], c["new_hit"]) for c in tr["corrections"]}
    assert got == {("2026-11-03", False, True), ("2026-11-05", True, False)}
    unchecked = {(g["ticker"], g["date"], g["lens"], g["window"]) for g in tr["late_unchecked"]}
    assert unchecked >= {("PCRX", "2026-11-03", "swing", 20), ("KPTI", "2026-11-04", "short_term", 5),
                         ("KPTI", "2026-11-04", "short_term", 20), ("PCRX", "2026-11-05", "swing", 20),
                         ("PCRX", "2026-11-10", "swing", 5)}
    v5 = json.loads((ROOT / "site" / "data" / "v5.json").read_text())
    rows = {g["date"]: g for g in v5["stocks"]["PCRX"]["graded"] if g["window"] == 5}
    assert rows["2026-11-03"]["corrected"] is True and rows["2026-11-03"]["hit"] is True
    assert rows["2026-11-03"]["excess"] == pytest.approx(0.0108, abs=5e-5)
    assert rows["2026-11-05"]["corrected"] is True and rows["2026-11-05"]["hit"] is False
    assert rows["2026-11-05"]["counted"] is False  # right entry 2026-11-06 is inside the 5 day window from 2026-11-03


def calls(*rows):
    """One ticker, one direction: (call date, published entry); every call graded at 5 and 20 days."""
    return pd.DataFrame([{"date": f"{d} 00:00:00", "ticker": "AAA", "lens": "swing", "call": "Bullish", "entry_date": e,
                          **{f"{k}_{h}": v for h in ("5d", "20d") for k, v in (("ret", 0.01), ("alpha", 0.02), ("hit", True))}}
                         for d, e in rows])


def fix(call, window, entry):
    return f"{call},AAA,swing,{window},{entry},0.02,-0.01,-0.005,Late start,stored bars,2026-12-31"


def test_a_corrected_entry_date_decides_the_once_rule(tmp_path, monkeypatch):
    # counted from 10-30, the 5 day window is free again on 11-06: published 11-10 is a new bet, right 11-04 is not
    led = calls(("2026-10-29", "2026-10-30"), ("2026-11-03", "2026-11-10"))
    use(tmp_path, monkeypatch)
    assert tracker.scorecard(tracker.regrade(led))["n_5d"] == 2
    use(tmp_path, monkeypatch, fix("2026-11-03", "5d", "2026-11-04"))
    sc = tracker.scorecard(tracker.regrade(led))
    assert (sc["n_5d"], sc["hit_rate_5d"]) == (1, 1.0)
    assert list(led["entry_date"]) == ["2026-10-30", "2026-11-10"]


def test_a_corrected_entry_date_counts_for_its_own_window_only(tmp_path, monkeypatch):
    # counted from 10-07, the 20 day window is free again on 11-04: the right entry 11-03 would be a repeat there
    led = calls(("2026-10-06", "2026-10-07"), ("2026-11-02", "2026-11-10"))
    use(tmp_path, monkeypatch, fix("2026-11-02", "5d", "2026-11-03"))
    assert tracker.scorecard(tracker.regrade(led))["n_20d"] == 2


def test_the_late_pcrx_call_is_a_repeat_at_five_days_once_its_entry_is_right():
    scan = json.loads((ROOT / "data" / "latest_scan.json").read_text())
    led = tracker.regrade(pd.DataFrame(scan["ledger"])).reset_index(drop=True)
    at = led.index[(led["ticker"] == "PCRX") & (led["lens"] == "swing") & led["date"].str.startswith("2026-11-05")][0]
    assert (at, "5d") in ex.repeat_rows(led)
    assert (at, "20d") in ex.repeat_rows(led)  # as published: the 20 day window keeps the stored entry


def test_the_late_grades_that_could_not_be_checked_are_named():
    scan = json.loads((ROOT / "data" / "latest_scan.json").read_text())
    got = {(g["ticker"], g["date"], g["lens"], g["window"]) for g in ex.build_track(scan, sample=False)["late_unchecked"]}
    assert got >= {("PCRX", "2026-11-03", "swing", 20), ("KPTI", "2026-11-04", "short_term", 5),
                   ("KPTI", "2026-11-04", "short_term", 20), ("PCRX", "2026-11-05", "swing", 20),
                   ("PCRX", "2026-11-10", "swing", 5)}
    assert not got & {("PCRX", "2026-11-03", "swing", 5), ("PCRX", "2026-11-05", "swing", 5)}


def test_the_page_says_which_late_grades_were_not_checked():
    app = (ROOT / "site" / "app.js").read_text()
    assert "It stands unless it is listed under Corrected grades." in app
    for text in ("T.late_unchecked", "could not be checked"):
        assert text in app, text


def test_the_list_is_append_only_against_main():
    r = subprocess.run(["git", "-C", str(ROOT), "show", "origin/main:data/grade_corrections.csv"], capture_output=True, text=True)
    if r.returncode:
        pytest.skip("the list is not on main yet")
    assert (ROOT / "data" / "grade_corrections.csv").read_text().startswith(r.stdout)


def test_the_track_record_page_shows_old_grade_right_grade_reason_and_date():
    app = (ROOT / "site" / "app.js").read_text()
    for field in ("T.corrections", "old_excess_pct", "new_excess_pct", "c.reason", "c.approved_on"):
        assert field in app, field
    assert "Hit rates use the corrected grade and entry day; a repeat call still does not count." in app
