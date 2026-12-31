"""Every call gets a computed mark when it was published after its own entry price was known: the publishing time
against the close of its entry session on its own exchange. The record shown counts every call, exactly as before;
the scorecard data also holds the figures without the marked calls. The call log is never changed. No network."""
import json
import os
import shutil
import subprocess
import sys

import pandas as pd
import pytest

from scanner import pipeline, tracker
from scripts import export_site, prerender, published_from_git
from tests.fixtures.synthetic import patch_engine
from tests.test_tracker import ledger, series

UTC = "UTC"


def ts(s):
    return pd.Timestamp(s, tz=UTC)


def test_entry_close_is_the_close_on_the_stocks_own_exchange_in_utc():
    assert tracker.entry_close_utc("AAPL", "2026-12-23") == ts("2026-12-23 21:00")  # 16:00 New York, winter
    assert tracker.entry_close_utc("AAPL", "2026-07-01") == ts("2026-07-01 20:00")  # summer time
    assert tracker.entry_close_utc("7203.T", "2026-12-24") == ts("2026-12-24 06:30")
    assert tracker.entry_close_utc("0700.HK", "2026-12-23") == ts("2026-12-23 08:00")
    assert tracker.entry_close_utc("0700.HK", "2026-12-24") == ts("2026-12-24 04:00")  # HKEX half day, data/calendars
    assert tracker.entry_close_utc("BP.L", "2026-07-01") == ts("2026-07-01 15:30")
    assert tracker.entry_close_utc("VALE3.SA", "2026-12-23") == ts("2026-12-23 21:00")  # 18:00 Sao Paulo, the later
    assert tracker.entry_close_utc("X.ZZ", "2026-12-23") is None  # an exchange not in the table: no mark
    assert tracker.entry_close_utc("AAPL", None) is None and tracker.entry_close_utc("AAPL", float("nan")) is None


def test_the_late_december_repeat_marks_asian_calls_and_not_us_or_london():
    """"Daily scan 2026-12-23 (#104)" reached main at 2026-12-24 11:17:40 UTC (git log). Its calls enter at the
    2026-12-24 close: Tokyo and Hong Kong had closed by then, New York and London had not."""
    rows = pd.DataFrame([{"date": "2026-12-23", "ticker": t, "lens": "swing", "run_id": "r104", "entry_date": "2026-12-24"}
                         for t in ("AAPL", "BP.L", "7203.T", "0700.HK", "NEW")])
    pub = {tracker.pub_key(r): (ts("2026-12-24 11:17:40"), tracker.MAIN_COMMIT)
           for r in rows.to_dict("records") if r["ticker"] != "NEW"}
    marks = dict(zip(rows["ticker"], tracker.mark_published_late(rows, pub)["published_late"]))
    assert marks == {"AAPL": False, "BP.L": False, "7203.T": True, "0700.HK": True, "NEW": None}  # NEW: no time known


def test_no_entry_yet_means_no_mark():
    rows = pd.DataFrame([{"date": "2026-12-29", "ticker": "AAPL", "lens": "swing", "run_id": "x", "entry_date": None}])
    pub = {tracker.pub_key(rows.iloc[0]): (ts("2026-12-31 00:00"), tracker.SCAN_RUN)}
    assert tracker.mark_published_late(rows, pub)["published_late"].tolist() == [None]


def test_run_ids_read_back_from_csv_match():
    assert tracker._rid(41572573799.0) == tracker._rid("41572573799") == tracker._rid("41572573799.0") == "41572573799"
    assert tracker._rid(None) == tracker._rid(float("nan")) == tracker._rid("") == ""
    assert tracker._rid("ab12cd") == "ab12cd"


def two_calls():
    """Two graded Bullish swing calls on different stocks: GOOD beats SPY, LATE lags it and is marked."""
    spy = series(0.0)
    led = pd.concat([ledger("Bullish", spy.index[-30], ticker=t, lens="swing") for t in ("GOOD", "LATE")],
                    ignore_index=True)
    ev = tracker.evaluate(led, {"GOOD": series(0.01), "LATE": series(-0.01)}, spy)
    ev["published_late"] = pd.Series([False, True], dtype=object)
    return ev


def test_the_scorecard_holds_both_and_the_shown_figures_count_every_call():
    ev = two_calls()
    today = tracker.scorecard(ev.drop(columns="published_late"), 30)
    sc = tracker.scorecard(ev, 30)
    shown = {k: v for k, v in sc.items() if k not in ("published_late", "without_published_late")}
    assert shown == today  # what the scorecard said before the mark, unchanged
    assert sc["published_late"] == {"marked": 1, "unknown": 0}
    clean = sc["without_published_late"]
    assert sc["by_lens"]["swing"]["n_5d"] == 2 and sc["by_lens"]["swing"]["hit_rate_5d"] == 0.5
    assert clean["total_picks"] == 1 and clean["by_lens"]["swing"]["n_5d"] == 1
    assert clean["by_lens"]["swing"]["hit_rate_5d"] == 1.0 and clean["by_lens"]["swing"]["calls"] == 1


def test_unknown_marks_stay_in_both():
    ev = two_calls()
    ev["published_late"] = pd.Series([None, None], dtype=object)
    sc = tracker.scorecard(ev, 30)
    assert sc["published_late"] == {"marked": 0, "unknown": 2}
    assert sc["without_published_late"]["by_lens"]["swing"]["n_5d"] == 2


def scan_of(ev):
    return json.loads(json.dumps({"date": str(series(0.0).index[-1].date()), "scorecard": {"trading_days": 30},
                                  "ledger": pipeline._clean_records(ev)}, default=str))


def test_the_mark_changes_no_figure_the_page_already_shows(tmp_path, monkeypatch):
    monkeypatch.setattr(tracker, "LEDGER", tmp_path / "picks.csv")  # no call log, no publishing times
    ev = two_calls()
    marked = export_site.build_track(scan_of(ev), sample=False)
    before = export_site.build_track(scan_of(ev.drop(columns="published_late")), sample=False)
    assert before["published_late"] is not None and before["published_late"]["time_unknown"] == 2  # computed, none known
    strip = lambda t: {**{k: v for k, v in t.items() if k not in ("published_late", "graded")},
                       "graded": [{k: v for k, v in g.items() if k not in ("late", "time_unknown")} for g in t["graded"]]}
    assert strip(marked) == strip(before)
    assert marked["by_lens"]["swing"]["windows"]["5"]["graded"] == 2  # the page: every call
    assert marked["published_late"]["without"]["by_lens"]["swing"]["windows"]["5"]["graded"] == 1
    summary = {"asof": "2026-12-29", "funnel": {}}
    assert prerender.build(summary, marked) == prerender.build(summary, before)


def test_a_scan_records_only_its_own_calls_and_never_touches_the_call_log(tmp_path, monkeypatch):
    patch_engine(monkeypatch, tmp_path)
    tracker.log_picks([{"ticker": "OLD", "call": "Bullish", "price": 10.0, "lens": "swing"}], 100.0, today="2026-08-03")
    monkeypatch.setattr(pipeline, "_RUN_ID", "night1")
    res = pipeline.run(indexes=["Dow Jones"], live_constituents=False)
    log_after = tracker.LEDGER.read_bytes()
    pub = pd.read_csv(tracker.published_path(), dtype=str, keep_default_na=False)
    assert set(pub["run_id"]) == {"night1"} and set(pub["date"]) == {res["date"]} and set(pub["source"]) == {"scan_run"}
    assert len(pub) == sum(str(r["date"]).startswith(res["date"]) for r in res["ledger"])
    assert pub["published_at"].iloc[0] == "2026-10-30T21:40:00Z"  # the scan's own clock (patch_engine)
    rows = {r["ticker"]: r for r in res["ledger"]}
    assert rows["OLD"]["published_late"] is None  # no time known for an older call: never stamped with tonight
    assert all(r["published_late"] in (None, False) for r in res["ledger"])  # its own calls enter after tonight
    assert "without_published_late" in res["scorecard"]
    monkeypatch.setattr(pipeline, "_RUN_ID", "night1-again")
    pipeline.run(indexes=["Dow Jones"], live_constituents=False)  # a repeat for the same date adds no time
    assert tracker.LEDGER.read_bytes() == log_after
    assert pd.read_csv(tracker.published_path(), dtype=str, keep_default_na=False).equals(pub)


def git(repo, *args, when=None):
    env = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.com", "GIT_COMMITTER_NAME": "t",
           "GIT_COMMITTER_EMAIL": "t@example.com", **({"GIT_COMMITTER_DATE": when, "GIT_AUTHOR_DATE": when} if when else {})}
    return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, check=True, env=env).stdout


def test_publishing_times_come_from_the_first_main_commit_that_holds_the_row(tmp_path):
    git(tmp_path, "init", "-q")
    (tmp_path / "data").mkdir()
    picks = tmp_path / "data" / "picks.csv"
    head = "date,ticker,lens,run_id\n"
    picks.write_text(head + "2026-12-22,AAPL,swing,41572573799\n")
    git(tmp_path, "add", "-A"); git(tmp_path, "commit", "-qm", "one", when="2026-12-22T21:59:09+00:00")
    picks.write_text(head + "2026-12-22,AAPL,swing,41572573799\n2026-12-23,7203.T,swing,\n")
    git(tmp_path, "add", "-A"); git(tmp_path, "commit", "-qm", "two", when="2026-12-24T11:17:40+00:00")
    seen = published_from_git.first_seen("HEAD", repo=tmp_path)
    assert seen[("2026-12-22", "AAPL", "swing", "41572573799")][0] == ts("2026-12-22 21:59:09")
    assert seen[("2026-12-23", "7203.T", "swing", "")][0] == ts("2026-12-24 11:17:40")


def night_ledger(tmp_path, monkeypatch):
    """Three graded Bullish swing calls with real publishing times: OK in time, LATE after its entry close, LOST with none."""
    monkeypatch.setattr(tracker, "LEDGER", tmp_path / "picks.csv")
    spy = series(0.0)
    led = pd.concat([ledger("Bullish", spy.index[-30], ticker=t, lens="swing") for t in ("OK", "LATE", "LOST")], ignore_index=True)
    ev = tracker.evaluate(led, {"OK": series(0.01), "LATE": series(-0.01), "LOST": series(0.01)}, spy)
    close = tracker.entry_close_utc("OK", ev["entry_date"].iloc[0])
    keys = {r["ticker"]: tracker.pub_key(r) for r in ev.to_dict("records")}
    tracker.save_published({keys["OK"]: (close - pd.Timedelta(hours=1), tracker.MAIN_COMMIT),
                            keys["LATE"]: (close + pd.Timedelta(hours=1), tracker.MAIN_COMMIT)})
    return ev, close


def test_the_export_says_how_many_count_and_both_rates(tmp_path, monkeypatch):
    ev, close = night_ledger(tmp_path, monkeypatch)
    t = export_site.build_track(scan_of(ev), sample=False)
    p, fmt = t["published_late"], "%Y-%m-%dT%H:%MZ"
    assert (p["marked"], p["time_unknown"], p["no_entry_yet"]) == (1, 1, 0) and p["graded_marked"]["all"]["5"] == 1
    assert p["graded_marked"]["swing"]["5"] == 1 and p["graded_marked"]["short_term"]["5"] == 0
    assert p["all_views"]["with"]["5"]["hit_rate_pct"] == 66.7 and p["all_views"]["without"]["5"]["hit_rate_pct"] == 100.0
    assert t["by_lens"]["swing"]["windows"]["5"]["hit_rate_pct"] == 66.7  # the score shown counts it
    rows = {g["ticker"]: g for g in t["graded"]}
    assert rows["LATE"]["late"] == {"published": (close + pd.Timedelta(hours=1)).strftime(fmt), "published_from": "main_commit",
                                    "entry_close": close.strftime(fmt)}
    assert rows["LOST"]["time_unknown"] is True and "late" not in rows["LOST"]
    assert "late" not in rows["OK"] and "time_unknown" not in rows["OK"]
    assert {c["ticker"] for c in p["calls"]} == {"LATE", "LOST"}


def test_a_time_read_from_git_after_the_scan_replaces_the_scans_own_mark(tmp_path, monkeypatch):
    ev, close = night_ledger(tmp_path, monkeypatch)
    ev["published_late"] = pd.Series([False] * 3, dtype=object)  # what the scan stored that night
    assert export_site.build_track(scan_of(ev), sample=False)["published_late"]["marked"] == 1


def test_the_calls_built_on_older_prices_are_the_ones_the_log_shows():
    """12-22 is the only date up to 2026-12-28 whose S&P 500 close is the one of the logged day before."""
    df = pd.read_csv(pipeline.ROOT / "data" / "picks.csv", usecols=["date", "bench_entry"])
    b = df[df["date"].str[:10] <= "2026-12-28"].groupby(df["date"].str[:10])["bench_entry"].first()
    same = {d: p for p, d in zip(b.index, b.index[1:]) if b[d] == b[p]}
    assert same == tracker.OLD_PRICES


def test_calls_built_on_older_prices_are_counted_and_marked(tmp_path, monkeypatch):
    monkeypatch.setattr(tracker, "LEDGER", tmp_path / "picks.csv")
    monkeypatch.setattr(tracker, "OLD_PRICES", {str(series(0.0).index[-30].date()): "2026-01-02"})
    t = export_site.build_track(scan_of(two_calls()), sample=False)
    assert [(o["prices_of"], o["calls"], o["tickers"]) for o in t["published_late"]["old_prices"]] == [("2026-01-02", 2, ["GOOD", "LATE"])]
    assert all(g["prices_of"] == "2026-01-02" for g in t["graded"])


def test_a_shallow_clone_is_refused(tmp_path):
    """A shallow clone dates every row with its one commit: that would mark calls late that were not."""
    full, shallow = tmp_path / "full", tmp_path / "shallow"
    for part in ("scanner", "scripts"):
        shutil.copytree(pipeline.ROOT / part, full / part, ignore=shutil.ignore_patterns("__pycache__"))
    (full / "data").mkdir()
    (full / "data" / "picks.csv").write_text("date,ticker,lens,run_id\n2026-12-22,AAPL,swing,1\n")
    git(full, "init", "-q")
    for msg in ("one", "two"):
        git(full, "add", "-A"); git(full, "commit", "-qm", msg, "--allow-empty")
    subprocess.run(["git", "clone", "-q", "--depth", "1", full.as_uri(), str(shallow)], check=True)
    r = subprocess.run([sys.executable, "-B", "scripts/published_from_git.py"], cwd=shallow, capture_output=True, text=True)
    assert r.returncode == 1 and "shallow" in r.stderr, r.stdout + r.stderr
    assert not (shallow / "data" / "published.csv").exists()


def test_the_nightly_scan_dates_calls_from_main_before_the_export():
    import yaml
    scan = yaml.safe_load((pipeline.ROOT / ".github" / "workflows" / "daily-scan.yml").read_text())["jobs"]["scan"]
    checkout = scan["steps"][0]
    assert checkout["uses"].startswith("actions/checkout@")
    assert checkout["with"] == {"ref": "main", "persist-credentials": False, "fetch-depth": 0}
    runs = [s.get("run", "").strip() for s in scan["steps"]]
    at = runs.index("python scripts/published_from_git.py --ref HEAD")
    assert runs.index("python -m scanner.watchdog --accept-scan") < at < runs.index("python scripts/export_site.py")
    assert "continue-on-error" not in scan["steps"][at] and "if" not in scan["steps"][at]


def test_the_weekly_table_note_says_it_groups_by_scan_date():
    app = (pipeline.ROOT / "site" / "app.js").read_text(encoding="utf-8")
    assert "group calls by scan date" in app and "group calls by publication date" not in app
