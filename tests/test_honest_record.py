"""Every page shows only what the corrected record supports (docs/second-read-2026-12-29.md). Made-up prices.

The stored ledger in data/latest_scan.json was graded under the old rule (any excess above zero is a hit) and its
stored scorecard counts every repeat. The site data is rebuilt from the ledger's excess returns, so the cost rule and
the repeat rule hold on every page, including the weekly table and the open-call rate.
"""
import json
import re
from pathlib import Path

import pandas as pd
import pytest

from scanner import pipeline, record, tracker
from scripts import export_site, export_v5, prerender
from tests.test_tracker import ledger, scans, series

ROOT = Path(__file__).resolve().parent.parent


def made_up_scan():
    """AAA rises 1% a day against a flat SPY and is called Bullish (swing) on 10 sessions in a row: one 5 day bet run
    twice over. BBB gains 0.005% a day, called once: ahead of SPY before costs, behind it after a round trip. CCC has
    no prices at all after its signal, and this ledger was stored before such a call counted, so it has no grade."""
    st, spy, tiny = series(0.01), series(0.0), series(0.00005)
    days = st.index[-40:-30]
    led = pd.concat([ledger("Bullish", d, lens="swing") for d in days]
                    + [ledger("Bullish", days[0], ticker="BBB", lens="swing"),
                       ledger("Bullish", days[0], ticker="CCC", lens="swing"),
                       ledger("Bullish", st.index[-1], ticker="NEW", lens="swing")], ignore_index=True)
    ev = tracker.evaluate(led, {"AAA": st, "BBB": tiny}, spy)
    ev.loc[ev["ticker"] == "CCC", [c for c in ev if c.startswith(("hit_", "entry_date"))]] = None
    for h in tracker.HORIZONS:  # graded the old way, as the stored ledger still is
        m = ev[f"alpha_{h}"].notna()
        ev[f"hit_{h}"] = ev[f"hit_{h}"].astype(object)
        ev.loc[m, f"hit_{h}"] = ev.loc[m, f"alpha_{h}"] > 0
    stale = {"trading_days": 30, "by_lens": {"swing": {"calls": 13, "hit_rate_5d": 0.99, "n_5d": 999,
                                                       "avg_alpha_5d": 0.5, "open_win_rate": 0.99}}}
    scan = {"date": str(st.index[-1].date()), "scorecard": stale, "ledger": pipeline._clean_records(ev)}
    return json.loads(json.dumps(scan, default=str))


def test_regrade_applies_the_cost_rule_to_a_stored_ledger():
    led = pd.DataFrame([{"alpha_5d": 0.002, "hit_5d": True, "alpha_20d": 0.01, "hit_20d": True,
                         "alpha_60d": None, "hit_60d": None}])
    out = tracker.regrade(led)
    assert out["hit_5d"].tolist() == [False] and out["hit_20d"].tolist() == [True] and pd.isna(out["hit_60d"].iloc[0])


def test_track_json_is_rebuilt_from_the_ledger_not_the_stored_scorecard():
    w = export_site.build_track(made_up_scan(), sample=False)["by_lens"]["swing"]["windows"]["5"]
    assert w["graded"] == 3 and w["graded_calls"] == 11  # AAA day 0 and day 5, BBB; 11 graded calls in all
    assert w["hit_rate_pct"] == 66.7 and w["hits"] == 2  # BBB beat SPY by less than the round trip


def test_open_rate_uses_the_same_cost_and_repeat_rule():
    scan = made_up_scan()
    led = tracker.regrade(pd.DataFrame(scan["ledger"]))
    sc = tracker.scorecard(led, 30)
    # AAA's ten open calls are one bet (ahead), BBB is ahead of SPY by less than a round trip: 1 of 2, not 11 of 11
    assert sc["by_lens"]["swing"]["open_win_rate"] == 0.5
    assert sc["by_lens"]["swing"]["open_n"] == 2


def test_calls_past_their_window_with_no_grade_are_counted():
    scan = made_up_scan()
    assert export_site.build_track(scan, sample=False)["ungraded_overdue"] == 1  # CCC; NEW is not due yet
    assert export_site.overdue_ungraded(scan) == 1


def test_weekly_flags_follow_the_main_record():
    scan = made_up_scan()
    led = export_v5._ledger(scan)
    pages = export_v5.stock_pages(tracker.regrade(led), {})
    five = [g for g in pages["AAA"]["graded"] if g["window"] == 5]
    assert sum(g["counted"] for g in five) == 2 and all(g["hit"] for g in five)
    bbb = next(g for g in pages["BBB"]["graded"] if g["window"] == 5)
    assert bbb["counted"] is True and bbb["hit"] is False and bbb["excess"] > 0
    card = export_v5.report_card(led, 30)["lenses"]["swing"]["windows"]["5"]
    assert card["graded"] == 3 and card["graded_calls"] == 11 and card["hit_rate_pct"] == 66.7


def test_today_block_is_short_shows_every_view_and_says_it_is_too_early():
    def view(hits, graded, rate):
        return {"windows": {"20": {"hits": hits, "graded": graded, "hit_rate_pct": rate, "graded_calls": 325,
                                   "ci_low_pct": 44.1, "ci_high_pct": 61.1, "avg_excess_pct": 1.56}}}
    track = {"calls_logged": 2212, "ungraded_overdue": 10, "note": "A long note.",
             "by_lens": {"mispricing": view(32, 65, 49.2), "swing": view(68, 129, 52.7), "short_term": view(134, 258, 51.9)}}
    html = prerender.track_snapshot(track)
    # All three views, never only the best one.
    for line in ("Mispricing calls, 20 trading days: 32 of 65 beat the S&amp;P 500 after costs, 49.2%.",
                 "Swing calls, 20 trading days: 68 of 129 beat the S&amp;P 500 after costs, 52.7%.",
                 "Short-term calls, 20 trading days: 134 of 258 beat the S&amp;P 500 after costs, 51.9%."):
        assert line in html, line
    assert 'Too early to tell skill from luck. <a href="#/track">How we count</a>' in html
    # The details stand on the track page.
    for word in ("range", "average excess", "stopped trading", "A long note", "hit rate over", "graded calls"):
        assert word not in html, word


def test_today_block_says_nothing_without_a_hit_count():
    track = {"by_lens": {"swing": {"windows": {"20": {"graded": 129, "hit_rate_pct": 52.7}}}}}
    assert prerender.track_snapshot(track) == ""


def test_no_page_promises_more_than_the_record():
    head = (ROOT / "site" / "index.html").read_text().split("<!--prerender:start-->")[0]
    app = (ROOT / "site" / "app.js").read_text()
    v5 = (ROOT / "site" / "v5.js").read_text()
    readme = (ROOT / "README.md").read_text()
    gone = {"head": ["most mispriced", "grades its own calls"],
            "app": ["in public", "misses included", "Calls ignore trading costs", "wins by beating the index",
                    '" graded" :', "is beating the S&amp;P 500 over the window. For a Bearish call it is lagging it."],
            "v5": ["Graded count is calls with a finished window", "Hit rate is the share that beat"],
            "readme": ["grades its own calls in public", "as its windows close, in public", "Until then a call is pending."]}
    for name, text in (("head", head), ("app", app), ("v5", v5), ("readme", readme)):
        for phrase in gone[name]:
            assert phrase not in text, (name, phrase)
    assert "separate bets" in app and "move together" in app and "too early to tell skill from luck" in app
    assert "valuation score that compares them with sector peers" in head
    assert "stop trading" in readme and "move together" in readme


def test_no_record_number_is_typed_into_a_page():
    # The only figures in the Today block come from track.json; the scripts and pages carry none of the record.
    for f in ("site/app.js", "site/v5.js", "scripts/prerender.py"):
        text = (ROOT / f).read_text()
        for n in ("52.7", "61.8", "129 ", "325 ", "+1.56", "+3.82"):
            assert n not in text, (f, n)
    assert re.search(r"0\.3 point", (ROOT / "site" / "app.js").read_text()) is None  # the cost comes from the data


def test_weekly_counts_each_bet_once_and_only_wins_after_costs():
    pytest.importorskip("subprocess")
    from tests.test_answer import run, shutil
    if shutil.which("node") is None:
        pytest.skip("node not installed")
    one = {"date": "2026-11-02", "lens": "swing", "call": "Bullish"}
    two, three = {**one, "date": "2026-11-03"}, {**one, "date": "2026-11-04", "call": "Bearish"}
    stock = {"history": [one, two, three], "graded": [
        {**one, "window": 5, "excess": 0.04, "hit": True, "counted": True},
        {**two, "window": 5, "excess": 0.05, "hit": True, "counted": False},  # a repeat of one: not a new bet
        {**three, "window": 5, "excess": 0.001, "hit": False, "counted": True}]}  # ahead before costs only
    assert run(f'A.weekly({json.dumps({"ABC": stock})},"2026-12-01",3)') == [
        {"monday": "2026-11-02", "calls": 3, "graded": 3, "bets": 2, "hits": 1}]
    bare = {**stock, "graded": [{k: v for k, v in g.items() if k != "hit"} for g in stock["graded"]]}
    import subprocess
    with pytest.raises(subprocess.CalledProcessError):  # without the rule flags there is no rate to show
        run(f'A.weekly({json.dumps({"ABC": bare})},"2026-12-01",3)')


def missed_scan():
    """AAA is graded, GONE never had a price. Its 5 day miss with no return was published under the rule before
    2026-12-31 (data/picks history holds such rows) and stands; today it would be held, then could not be graded."""
    st, spy = series(0.01), series(0.0)
    led = pd.concat([ledger("Bullish", st.index[-30], ticker=t, lens="swing") for t in ("AAA", "GONE")], ignore_index=True)
    scan = {"date": str(st.index[-1].date()), "scorecard": {"trading_days": 30},
            "ledger": pipeline._clean_records(scans(led, {"AAA": st}, spy))}
    gone = scan["ledger"][1]
    assert gone["hit_5d"] is None and gone["held_5d"]
    gone.update(hit_5d=False, held_5d=None, held_since_5d=None, entry_date=str(st.index[-29].date()))
    return json.loads(json.dumps(scan, default=str))


def test_a_miss_without_a_price_reaches_every_page():
    scan = missed_scan()
    track = export_site.build_track(scan, sample=True)
    w = track["by_lens"]["swing"]["windows"]["5"]
    assert (w["hits"], w["graded"], w["hit_rate_pct"]) == (1, 2, 50.0)
    # GONE's 20 day window closed 8 sessions ago and has no grade yet (a stock with no price is held): the overdue count covers the 5, 20 and 60 day windows, so it counts that call once.
    assert track["pending"] == 0 and track["ungraded_overdue"] == 1
    row = next(g for g in track["graded"] if g["ticker"] == "GONE")
    assert row["window"] == 5 and row["stock_return"] is None and row["excess"] is None
    v5 = export_v5.build_v5(scan, {})
    assert v5["report"]["lenses"]["swing"]["windows"]["5"]["graded"] == 2
    five = next(g for g in v5["stocks"]["GONE"]["graded"] if g["window"] == 5)
    assert five["excess"] is None and five["hit"] is False and five["counted"] is True
    from tests.test_answer import run, shutil
    if shutil.which("node"):  # one missing number must not take the whole weekly table down
        weeks = run(f'A.weekly({json.dumps(v5["stocks"])},"{scan["date"]}",2)')
        assert [(x["graded"], x["bets"], x["hits"]) for x in weeks] == [(2, 2, 1)]


def test_the_scan_hands_the_last_grades_to_the_tracker(tmp_path, monkeypatch):
    from tests.test_audit_1101 import patch_engine
    patch_engine(monkeypatch, tmp_path)
    real = pipeline.data.prices
    monkeypatch.setattr(pipeline.data, "prices", lambda t, **k: {x: d for x, d in real(t, **k).items() if x != "GONE"})
    tracker.log_picks([{"ticker": "GONE", "call": "Bullish", "price": 10.0, "lens": "swing"}], 100.0, today="2026-10-01")
    row = {"date": "2026-10-01", "ticker": "GONE", "lens": "swing", "entry_date": "2026-10-02", "ret_now": -0.6,
           "ret_5d": 0.5, "alpha_5d": 0.4}
    pipeline.LATEST.write_text(json.dumps({"ledger": [row]}))
    got = next(r for r in pipeline.run(indexes=["Dow Jones"], live_constituents=False)["ledger"] if r["ticker"] == "GONE")
    assert got["ret_5d"] == 0.5 and got["hit_5d"] and got["ret_now"] == -0.6


def test_the_correction_is_dated_and_quotes_the_stored_old_number():
    scan = made_up_scan()
    c = export_site.build_track(scan, sample=False)["correction"]
    old = json.loads((ROOT / "data/snapshots/2026-W53.json").read_text())["by_lens"]["swing"]["windows"]["20"]
    assert c == {"date": record.RULE_DATE, "old_hit_rate_pct": 61.8, "old_graded": 325}
    assert (old["hit_rate_pct"], old["graded"]) == (61.8, 325)
    assert re.fullmatch(r"\d{4}-\d{2}-\d{2}", record.RULE_DATE)
    assert export_site.build_track(scan, sample=True)["correction"] is None  # made-up data has no history


def test_new_snapshots_say_which_rule_they_were_counted_under(tmp_path):
    from datetime import date
    from scripts import snapshot_record
    track = export_site.build_track(made_up_scan(), sample=True)
    assert track["rule_version"] == record.RULE_VERSION == 2
    p = snapshot_record.snapshot(track, tracker.LEDGER.read_text(encoding="utf-8"), date(2027, 1, 4), tmp_path)
    assert json.loads(p.read_text())["rule_version"] == 2
    assert "rule_version" not in json.loads((ROOT / "data/snapshots/2026-W53.json").read_text())  # old ones stay as they are


def test_no_page_says_stopped_stocks_are_left_out():
    for f in ("README.md", "site/app.js", "site/v5.js", "site/index.html", "app.py"):
        text = (ROOT / f).read_text()
        for phrase in ("not graded yet (", "not graded yet;", "stay ungraded", "unless the stock stops trading", "mostly stocks that stopped"):
            assert phrase not in text, (f, phrase)
    assert "never graded at another day's close" in (ROOT / "README.md").read_text()


def test_a_late_entry_is_marked_on_every_page():
    scan = missed_scan()
    scan["ledger"][0]["late_entry"] = True
    rows = export_site.build_track(scan, sample=True)["graded"]
    assert [g.get("late_entry") for g in rows] == [True, None]
    pages = export_v5.build_v5(scan, {})["stocks"]
    assert all(g["late_entry"] is True for g in pages["AAA"]["graded"])
    assert all("late_entry" not in g for g in pages["GONE"]["graded"])


def test_a_failed_tracker_night_does_not_lose_the_last_closes(tmp_path, monkeypatch):
    from tests.test_audit_1101 import patch_engine
    patch_engine(monkeypatch, tmp_path)
    pipeline.LATEST.write_text(json.dumps({"ledger": [{"date": "2026-10-01", "ticker": "GONE", "lens": "swing", "ret_now": -0.6}]}))

    def boom(*a, **k):
        raise RuntimeError("no grades tonight")
    with monkeypatch.context() as m:
        m.setattr(tracker, "evaluate", boom)
        for _ in range(2):  # two bad nights in a row
            assert pipeline.run(indexes=["Dow Jones"], live_constituents=False)["ledger"] == []
            assert pipeline._last_grades()["ret_now"].tolist() == [-0.6]
    assert "last_ledger" not in pipeline.run(indexes=["Dow Jones"], live_constituents=False)
