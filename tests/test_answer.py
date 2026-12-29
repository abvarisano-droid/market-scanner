"""Answer-first header and stale badge text: site/answer.js run through Node (unslop pass)."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

SITE = Path(__file__).resolve().parent.parent / "site"
pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")

LATEST = {
    "asof": "2026-12-18",
    "funnel": {"mispricing": {"universe": 2577, "scored": 2365, "picks": 18, "passed_checks": 2393}},
    "horizons": {"mispricing": {"counts": {"Bullish": 40, "Bearish": 25}}},
    "indexes": [{"name": "S&P 500", "chg_1d": 0.0146, "chg_1m": -0.003}],
}


def run(expr):
    js = f"const A=require({json.dumps(str(SITE / 'answer.js'))});console.log(JSON.stringify({expr}))"
    return json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout)


def test_badge_fresh_and_stale_say_the_age_in_words():
    fresh = run('A.badge("2026-12-18","2026-12-18")')
    assert fresh["stale"] is False and "2026-12-18" in fresh["text"] and "0 days old" in fresh["text"]
    old = run('A.badge("2026-12-10","2026-12-18")')
    assert old["stale"] is True and old["text"].startswith("Stale") and "8 days old" in old["text"]
    one = run('A.badge("2026-12-17","2026-12-18")')
    assert "1 day old" in one["text"] and "1 days" not in one["text"]
    assert run('A.badge("garbage","2026-12-18")')["text"].startswith("No scan date")


def test_long_weekend_is_not_stale_but_still_shows_age():
    b = run('A.badge("2026-12-14","2026-12-18")')
    assert b["stale"] is False and "4 days old" in b["text"]


def test_answer_sentence_states_what_the_scan_found_and_when():
    s = run(f"A.sentence({json.dumps(LATEST)}, 'mispricing')")
    assert "2026-12-18" in s and "18" in s and "2,577" in s and "mispricing" in s.lower()


def test_metrics_are_five_to_seven_and_each_has_a_comparison():
    m = run(f"A.metrics({json.dumps(LATEST)}, 'mispricing', null)")
    assert 5 <= len(m) <= 7
    assert all(x["label"] and x["value"] and x["compare"] for x in m)
    assert any("no prior" in x["compare"] for x in m)  # no invented prior-scan numbers
    sp = next(x for x in m if x["label"].startswith("S&P 500"))
    assert sp["value"] == "+1.5%" and sp["compare"] == "today, -0.3% over 1 month"  # a day is never compared with a month


def test_prior_scan_counts_used_only_when_given():
    prior = {"date": "2026-12-17", "new": 3, "flipped": 1}
    m = run(f"A.metrics({json.dumps(LATEST)}, 'mispricing', {json.dumps(prior)})")
    picks = next(x for x in m if x["label"] == "Picks")
    assert picks["compare"] == "3 new vs 2026-12-17"  # picks only, no flipped count that mixes in other lenses


def test_none_scored_reads_none_scored_not_no_prior():
    empty = {**LATEST, "funnel": {"mispricing": {"universe": 10, "scored": 0, "picks": 0, "passed_checks": 0}},
             "horizons": {"mispricing": {"counts": {"Bullish": 0, "Bearish": 0}}}}
    m = run(f"A.metrics({json.dumps(empty)}, 'mispricing', null)")
    for label in ("Bullish", "Bearish"):
        assert next(x for x in m if x["label"] == label)["compare"] == "none scored"


def test_weekly_groups_calls_by_monday_and_only_grades_five_days():
    one = {"date": "2026-11-06", "lens": "swing", "call": "Bearish"}
    two = {**one, "date": "2026-11-02", "call": "Bullish"}
    three = {**one, "date": "2026-11-09"}
    flags = {"hit": True, "counted": True}
    stock = {"history": [one, two, three], "graded": [
        {**one, "window": 5, "excess": 0.04, **flags}, {**one, "window": 20, "excess": 0.05, **flags},
        {**two, "window": 5, "excess": -0.01, "hit": False, "counted": True}]}
    result = run(f'A.weekly({json.dumps({"ABC": stock})},"2026-12-01",3)')
    assert result == [
        {"monday": "2026-11-09", "calls": 1, "graded": 0, "bets": 0, "hits": 0},
        {"monday": "2026-11-02", "calls": 2, "graded": 2, "bets": 2, "hits": 1}]


def test_weekly_zero_gap_is_a_miss_and_rejects_missing_or_duplicate_calls():
    call = {"date": "2026-11-06", "lens": "swing", "call": "Bearish"}
    stock = {"history": [call], "graded": [{**call, "window": 5, "excess": 0, "hit": False, "counted": True}]}
    week = run(f'A.weekly({json.dumps({"X": stock})},"2026-11-30",1)')[0]
    assert week["bets"] == 1 and week["hits"] == 0  # a zero gap does not pay for the round trip
    for n, grades in [(2, stock["graded"]), (1, stock["graded"] * 2)]:
        data = json.dumps({"X": {**stock, "graded": grades}})
        with pytest.raises(subprocess.CalledProcessError):
            run(f'A.weekly({data},"2026-11-30",{n})')
