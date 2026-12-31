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
ROW = "2026-11-03,AAA,swing,5d,-0.031,0.0108,0.0016,Wrong window,stored bars,2026-12-31"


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
    ROW.replace(",5d,", ",7d,"), ROW.replace("0.0108", "much"), ROW.replace("0.0108", "-0.031"),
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


def test_the_list_is_append_only_against_main():
    r = subprocess.run(["git", "-C", str(ROOT), "show", "origin/main:data/grade_corrections.csv"], capture_output=True, text=True)
    if r.returncode:
        pytest.skip("the list is not on main yet")
    assert (ROOT / "data" / "grade_corrections.csv").read_text().startswith(r.stdout)


def test_the_track_record_page_shows_old_grade_right_grade_reason_and_date():
    app = (ROOT / "site" / "app.js").read_text()
    for field in ("T.corrections", "old_excess_pct", "new_excess_pct", "c.reason", "c.approved_on"):
        assert field in app, field
    assert "Hit rates count the corrected grade" in app
