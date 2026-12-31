"""Faults visitors found on the site (2026-12-31): ended Kronos ranges shown as current, the Kronos range record,
grade colors and words in the graded table, the Bearish rule, the Russell list date and could-not-be-graded counts."""
import json
import re
import shutil
import subprocess
from datetime import date, timedelta
from pathlib import Path

import pandas as pd
import pytest

from scripts import export_site as ex
from scanner import tracker
from scanner.tickerfile import file_stem

ROOT = Path(__file__).resolve().parent.parent
SITE = ROOT / "site"
node = pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")


def sessions(start, n, skip=()):
    """n weekday dates from start on, leaving out the dates in skip (holidays: no bar, not a session)."""
    out, d = [], date.fromisoformat(start)
    while len(out) < n:
        if d.weekday() < 5 and d.isoformat() not in skip:
            out.append(d.isoformat())
        d += timedelta(days=1)
    return out


def chart(days, closes):
    d0 = date.fromisoformat(days[0])
    return {"d0": days[0], "daily_from": 0, "x": [(date.fromisoformat(s) - d0).days for s in days], "c": closes,
            "asof": days[-1]}


def page(t, asof, base=100.0, mid=1.05, lo=0.95, hi=1.10):
    guess = sessions(asof, 21)[1:]  # the model's own calendar guess: weekdays, no holidays
    return {"t": t, "asof": asof, "base": base, "horizon": 20, "dates": guess, "p10": [base * lo] * 20,
            "p50": [base * mid] * 20, "p90": [base * hi] * 20}


def write_pages(tmp_path, pages):
    k = tmp_path / "kronos"
    k.mkdir()
    for p in pages:
        (k / f"{file_stem(p['t'])}.json").write_text(json.dumps(p))
    (k / "index.json").write_text(json.dumps({"pages": {p["t"]: p["asof"] for p in pages}}))
    return k


def test_a_range_ends_on_the_20th_real_session_not_the_calendar_guess(tmp_path):
    holiday = "2026-11-26"
    days = sessions("2026-11-02", 23, skip={holiday})  # 2026-11-02 plus 22 sessions, one holiday skipped
    closes = [100.0] * len(days)
    closes[20] = 103.0  # the 20th session after 2026-11-02
    k = write_pages(tmp_path, [page("AAA", "2026-11-02"), page("BBB", days[4])])
    rec = ex.kronos_record(k, {"AAA": chart(days, closes), "BBB": chart(days, closes)})
    a = rec["pages"]["AAA"]
    assert a["end"] == days[20] and a["end"] != page("AAA", "2026-11-02")["dates"][-1]
    assert a["asof"] == "2026-11-02" and a["real"] == pytest.approx(0.03) and a["mid"] == pytest.approx(0.05)
    assert a["inside"] is True
    assert "BBB" not in rec["pages"]  # 18 real sessions after its base: still running
    assert (rec["graded"], rec["inside"], rec["aim_pct"], rec["window"]) == (1, 1, 80, 20)


def test_no_return_from_a_missing_or_bad_close(tmp_path):
    days = sessions("2026-11-02", 22)
    bad = [100.0] * 22
    bad[20] = 0.0  # a bad close on the last day of the range
    k = write_pages(tmp_path, [page("AAA", days[0]), page("CCC", days[0], lo=1.04, hi=1.20)])
    rec = ex.kronos_record(k, {"AAA": chart(days, bad), "CCC": chart(days, [100.0] * 22)})
    assert rec["pages"]["AAA"]["real"] is None and rec["pages"]["AAA"]["inside"] is None
    assert rec["pages"]["CCC"]["inside"] is False  # 0% real, below a 4% floor
    assert (rec["graded"], rec["inside"]) == (1, 0)
    assert ex.kronos_record(tmp_path / "none", {}) == {"window": 20, "aim_pct": 80, "graded": 0, "inside": 0, "pages": {}}


def test_the_committed_record_adds_up():
    """The nightly kronos job rewrites range files after the export, so the stored record is checked for its own
    sums, not against tonight's files (the computation itself is checked above)."""
    stored = json.loads((SITE / "data" / "kronos_record.json").read_text())
    P = stored["pages"].values()
    assert stored["graded"] == sum(p["inside"] is not None for p in P) and stored["inside"] == sum(p["inside"] is True for p in P)
    assert all(p["end"] > p["asof"] for p in P) and stored["aim_pct"] == 80
    assert 'kronos_record(d / "kronos", store)' in (ROOT / "scripts" / "export_site.py").read_text()


def kx(expr):
    js = f"const K=require({json.dumps(str(SITE / 'kronos.js'))});console.log(JSON.stringify({expr}))"
    return json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout)


@node
def test_an_ended_range_shows_only_its_end_and_the_real_return():
    d = {"t": "AAA", "asof": "2026-11-02", "base": 100, "horizon": 20, "p50": [105] * 20}
    rec = {"graded": 212, "inside": 150, "aim_pct": 80, "window": 20,
           "pages": {"AAA": {"asof": "2026-11-02", "end": "2026-12-01", "mid": 0.05, "real": 0.031, "inside": True}}}
    v = kx(f"K.view({json.dumps(d)}, {json.dumps(rec)})")
    assert v["ended"] is True and v["stage"] == "Model range ended 2026-12-01."
    assert "Middle path +5.0%" in v["note"] and "real +3.1%" in v["note"]
    rec["pages"]["AAA"]["real"] = None
    v = kx(f"K.view({json.dumps(d)}, {json.dumps(rec)})")
    assert v["ended"] is True and "real" not in v["note"]
    # a newer range for the same page (refreshed after the export) is current
    newer = dict(d, asof="2026-12-29")
    assert kx(f"K.view({json.dumps(newer)}, {json.dumps(rec)})")["ended"] is False
    assert kx(f"K.view({json.dumps(d)}, null)")["ended"] is False


@node
def test_the_record_line_is_plain_and_from_the_data():
    line = kx('K.recordLine({"graded": 212, "inside": 150, "aim_pct": 80, "window": 20})')
    assert "212" in line and "150" in line and "80" in line and "71%" in line
    assert kx('K.recordLine({"graded": 0, "inside": 0, "aim_pct": 80, "window": 20})').startswith("No 20-day range has ended")
    assert kx("K.recordLine(null)") == ""
    js = (SITE / "kronos.js").read_text()
    assert "kronos_record.json" in js and not re.search(r"\b212\b", js)


def test_graded_rows_carry_the_grade_and_the_repeat_mark():
    led = pd.DataFrame([
        {"ticker": "AAA", "call": "Bullish", "lens": "swing", "date": "2026-11-02", "entry_date": "2026-11-03",
         "alpha_5d": 0.001, "hit_5d": False},
        {"ticker": "AAA", "call": "Bullish", "lens": "swing", "date": "2026-11-03", "entry_date": "2026-11-04",
         "alpha_5d": 0.02, "hit_5d": True},
        {"ticker": "BBB", "call": "Bearish", "lens": "swing", "date": "2026-11-03", "entry_date": "2026-11-04",
         "alpha_5d": 0.02, "hit_5d": True},
    ])
    flags = ex.repeat_rows(led)
    assert flags == {(1, "5d")}  # the second AAA call falls inside the first one's 5 day window
    rows = [{**r, "alpha_20d": None, "hit_20d": None, "alpha_60d": None, "hit_60d": None} for r in led.to_dict("records")]
    for r in rows:
        r.update(ret_5d=0.01, ret_20d=None, ret_60d=None)
    tr = ex.build_track({"date": "2026-11-20", "ledger": rows, "scorecard": {"trading_days": 13}}, sample=True)
    g = {(x["ticker"], x["date"]): x for x in tr["graded"]}
    assert g[("AAA", "2026-11-02")]["hit"] is False and "repeat" not in g[("AAA", "2026-11-02")]
    assert g[("AAA", "2026-11-03")]["hit"] is True and g[("AAA", "2026-11-03")]["repeat"] is True
    assert g[("BBB", "2026-11-03")]["hit"] is True


def ans(expr):
    js = f"const A=require({json.dumps(str(SITE / 'answer.js'))});console.log(JSON.stringify({expr}))"
    return json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout)


@node
def test_the_grade_cell_follows_the_grade_not_the_sign():
    miss = ans('A.gradeCell({"excess": 0.001, "hit": false}, 0.3)')
    assert miss["cls"] == "neg" and miss["text"].startswith("Miss") and "+0.1%" in miss["text"]
    assert ans('A.gradeCell({"excess": 0.001}, 0.3)')["cls"] == "neg"  # rows exported before the grade field: same rule
    hit = ans('A.gradeCell({"excess": -0.0125, "hit": true}, 0.3)')
    assert hit["cls"] == "pos" and hit["text"].startswith("Hit")
    rep = ans('A.gradeCell({"excess": 0.02, "hit": true, "repeat": true}, 0.3)')
    assert "Repeat, not counted" in rep["text"]
    assert ans('A.gradeCell({"excess": null, "hit": false}, 0.3)') == {"cls": "neg", "text": "Miss, no price"}
    js = (SITE / "app.js").read_text()
    assert "ANSWER.gradeCell(" in js and '(g.excess != null && g.excess >= 0 ? "pos" : "neg")' not in js


@node
def test_the_grading_sentence_covers_bearish_calls():
    assert ans("A.bearishRule(0.3)") == "Bearish calls hit when they do worse than the index by more than 0.3 points."
    js = (SITE / "app.js").read_text()
    weekly = js[js.index("Weekly hit rate"):js.index('id="weekly"')]
    assert "ANSWER.bearishRule(" in weekly


@node
def test_the_russell_list_date_stands_beside_the_scan_date():
    L = {"asof": "2026-12-29", "universe_fallbacks": [{"name": "Russell 2000", "asof": "2026-10-29", "source": "cache"}],
         "funnel": {"mispricing": {"universe": 2577}, "by_index": {"a": 1}}}
    assert ans(f"A.listDate({json.dumps(L)})") == "Russell 2000 list of 2026-10-29"
    assert ans(f"A.listDate({json.dumps(dict(L, russell_asof='2026-12-26', universe_fallbacks=[]))})") == "Russell 2000 list of 2026-12-26"
    assert ans('A.listDate({"asof": "2026-12-29"})') == ""
    assert "Russell 2000 list of 2026-10-29" in ans(f"A.provenance({json.dumps(L)}, 'mispricing')")
    js = (SITE / "app.js").read_text()
    badge = js[js.index("function showBadge"):js.index("function answerHeader")]
    assert "ANSWER.listDate(" in badge


@node
def test_cards_per_view_show_what_could_not_be_graded():
    w = {"5": {"ungradable": 2}, "20": {"ungradable": 0}, "60": {"ungradable": 1}}
    assert ans(f"A.ungradable({json.dumps(w)})") == "3 could not be graded (2 at 5 days, 1 at 60 days)"
    assert ans('A.ungradable({"5": {"ungradable": 0}})') == ""
    assert ans('A.ungradable({"5": {"ungradable": 1}})') == "1 could not be graded (1 at 5 days)"
    js = (SITE / "app.js").read_text()
    assert "ANSWER.ungradable(L.windows)" in js[js.index("function stat(k)"):js.index("var rows = T.graded")]


def test_export_carries_the_russell_list_date():
    assert ex.russell_asof({"universe_fallbacks": [{"name": "Russell 2000", "asof": "2026-10-29"}]}) == "2026-10-29"
