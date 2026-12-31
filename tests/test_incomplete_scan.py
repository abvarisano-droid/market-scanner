"""A scan the price source mostly refused is marked incomplete, says so, and never grades calls as misses for it.

Made-up prices only, no network: yfinance.download is replaced by a fake.
"""
import json

import pandas as pd
import pytest

from scanner import data, pipeline
from tests.fixtures.synthetic import fake_prices, patch_engine
from tests.test_tracker import ledger, scans, series

def pin_clock(m, days_ago):
    """Run just after the close of the session `days_ago` sessions before the fake data's last bar: a scan stops when
    the closed session has no bar (pipeline.StaleSession), so a night simulated by cutting bars pins the clock to it."""
    from datetime import timezone
    from scanner import universe
    day = fake_prices([universe.BENCHMARK])[universe.BENCHMARK].index[-1 - days_ago]
    m.setattr(pipeline, "_now", lambda: day.replace(hour=21, minute=40).tz_localize(timezone.utc).to_pydatetime())


FIXTURES = pipeline.ROOT / "tests" / "fixtures"  # frozen: the nightly job rewrites data/ and site/data/ before it runs the tests


def old_scan():
    """The 2026-12-28 scan, from before price counts existed, cut to a few tickers."""
    return json.loads((FIXTURES / "scan_before_price_counts.json").read_text())


def old_summary():
    from scripts import export_site
    return export_site.build_summary(export_site.build_latest(old_scan(), sample=False))


def yahoo_refusing(refuse, fail_batches=()):
    """A stand-in for yf.download: tickers in `refuse` come back as all-NaN columns (what yfinance does when Yahoo
    rate-limits a symbol), a batch whose first ticker is in `fail_batches` raises."""
    calls = []

    def download(chunk, **k):
        calls.append(list(chunk))
        if chunk[0] in fail_batches:
            raise RuntimeError("Too Many Requests")
        frames = {}
        for t, df in fake_prices(chunk).items():
            frames[t] = df * float("nan") if t in refuse else df
        return pd.concat(frames, axis=1)
    return download, calls


# ---- step 1: the fetch code counts requested, delivered and refused tickers ----
def test_prices_counts_requested_delivered_and_refused(monkeypatch):
    import yfinance
    tickers = [f"T{i:02d}" for i in range(10)]
    download, _ = yahoo_refusing(refuse={"T01", "T02"}, fail_batches={"T08"})
    monkeypatch.setattr(yfinance, "download", download)
    got = data.prices(tickers + ["T00"], chunk_size=4)  # a repeated ticker is asked for once
    assert set(got) == {"T00", "T03", "T04", "T05", "T06", "T07"}
    assert got.fetch == {"requested": 10, "delivered": 6, "refused": 4, "failed_batches": 1, "skipped": 0}


def test_prices_counts_tickers_skipped_after_the_budget(monkeypatch):
    import yfinance
    download, _ = yahoo_refusing(refuse=set())
    monkeypatch.setattr(yfinance, "download", download)
    got = data.prices([f"T{i:02d}" for i in range(6)], chunk_size=2, budget=-1)
    assert got.fetch == {"requested": 6, "delivered": 0, "refused": 6, "failed_batches": 0, "skipped": 6}


def test_the_scan_writes_the_price_counts(tmp_path, monkeypatch):
    patch_engine(monkeypatch, tmp_path)
    res = pipeline.run(indexes=["Dow Jones"], live_constituents=False)
    p = res["fetch"]["prices"]
    assert p["requested"] == p["delivered"] > 30 and p["refused"] == 0
    assert json.loads(pipeline.LATEST.read_text())["fetch"]["prices"] == p


# ---- step 2: above a threshold the scan is marked incomplete ----
def refusing_source(monkeypatch, n_refused):
    """The engine's fake prices with the first n_refused Dow names refused (the benchmark and index levels still come)."""
    from scanner import universe
    gone = set(universe.FALLBACK["Dow Jones"][:n_refused])
    real = data.prices
    monkeypatch.setattr(data, "prices", lambda tickers, **k: {t: df for t, df in real(tickers, **k).items() if t not in gone})


def test_past_scans_stay_under_the_threshold():
    """The threshold is chosen from past scans: (universe, with prices) in data/health_log.csv, 2026-10-30 to 12-28,
    the first scan, the first full one and the worst (2026-12-23, 12-24 and 12-28)."""
    worst = max(1 - got / asked for asked, got in ((641, 640), (2563, 2553), (2577, 2544)))
    assert 0.01 < worst < 0.02  # 1.3%
    assert worst * 3 < pipeline.MAX_REFUSED_SHARE <= 0.05


def test_a_mostly_refused_scan_is_marked_incomplete(tmp_path, monkeypatch):
    patch_engine(monkeypatch, tmp_path)
    refusing_source(monkeypatch, 20)
    res = pipeline.run(indexes=["Dow Jones"], live_constituents=False)
    p, inc = res["fetch"]["prices"], res["incomplete"]
    assert p["refused"] == 20 and inc["refused"] == 20 and inc["requested"] == p["requested"]
    assert inc["share"] == round(20 / p["requested"], 3) and inc["max_share"] == pipeline.MAX_REFUSED_SHARE
    assert json.loads(pipeline.LATEST.read_text())["incomplete"] == inc


def test_a_normal_scan_is_not_marked(tmp_path, monkeypatch):
    patch_engine(monkeypatch, tmp_path)
    refusing_source(monkeypatch, 1)  # 1 of about 47: a delisted name, under the threshold
    res = pipeline.run(indexes=["Dow Jones"], live_constituents=False)
    assert res["fetch"]["prices"]["refused"] == 1 and res["incomplete"] is None


def test_incomplete_rule_at_the_edge():
    at = {"requested": 1000, "delivered": 950, "refused": 50}
    assert pipeline.incomplete(at, "2026-12-29") is None  # exactly 5% is not above it
    over = pipeline.incomplete({"requested": 1000, "delivered": 949, "refused": 51}, "2026-12-29")
    assert over["refused"] == 51 and over["share"] == 0.051
    assert pipeline.incomplete({}, "2026-12-29") is None and pipeline.incomplete(None, "2026-12-29") is None


def test_a_price_that_arrives_in_the_second_download_is_not_refused(tmp_path, monkeypatch):
    """The scan asks again for called stocks the first download missed. All 20 come back there: nothing was refused."""
    from scanner import tracker, universe
    patch_engine(monkeypatch, tmp_path)
    late = universe.FALLBACK["Dow Jones"][:20]
    tracker.log_picks([{"ticker": t, "call": "Bullish", "price": 10.0, "lens": "swing"} for t in [*late, "GONE"]], 100.0, today="2026-08-03")
    real, calls = data.prices, []

    def first_refuses(tickers, **k):
        if list(tickers) == [universe.BENCHMARK]:  # the session check before the downloads counted here
            return real(tickers, **k)
        calls.append(list(tickers))
        return {t: df for t, df in real(tickers, **k).items() if t != "GONE" and (len(calls) > 1 or t not in late)}
    monkeypatch.setattr(data, "prices", first_refuses)
    res = pipeline.run(indexes=["Dow Jones"], live_constituents=False)
    assert set(calls[1]) == {*late, "GONE"}
    p = res["fetch"]["prices"]
    assert p["requested"] == len(set(calls[0])) + 1 and p["refused"] == 1  # GONE, asked for in the second only
    assert p["delivered"] == p["requested"] - 1 and res["incomplete"] is None


# ---- step 3: the watchdog report and the site say so in plain words ----
SENTENCE = ("The 2026-12-29 scan is incomplete: no usable prices came back for 1,900 of 2,594 tickers. "
            "A call whose stock still has no price keeps its earlier grades and gets no new one until a later scan. "
            "No new calls were logged because this scan was incomplete.")
INC = {"requested": 2594, "refused": 1900, "share": 0.732, "max_share": 0.05, "note": SENTENCE}


def test_the_note_says_what_is_missing_and_what_happens_to_the_calls():
    assert pipeline.incomplete({"requested": 2594, "delivered": 694, "refused": 1900}, "2026-12-29") == INC
    assert "came back for 1 of 12 tickers. A call" in pipeline.incomplete_note("2026-12-29", 1, 12)
    assert "came back for 1 of 1 ticker. A call" in pipeline.incomplete_note("2026-12-29", 1, 1)


def test_watchdog_report_says_the_scan_is_incomplete():
    from datetime import date, datetime, timezone
    from scanner import watchdog
    now = datetime(2026, 12, 30, 13, 7, tzinfo=timezone.utc)
    rep = watchdog.build_report([date(2026, 12, 29)], now, incomplete={"date": "2026-12-29", **INC})
    assert rep["incomplete"] == {"date": "2026-12-29", "refused": 1900, "requested": 2594, "note": SENTENCE}
    assert rep["status"] == "ok"  # a scan did run; the flag sits beside the status, it does not fail the job
    assert "incomplete" not in watchdog.build_report([date(2026, 12, 29)], now)


def test_watchdog_reads_the_flag_from_the_site_summary(tmp_path, monkeypatch, capsys):
    from datetime import date
    from scanner import watchdog
    (tmp_path / "site" / "data").mkdir(parents=True)
    (tmp_path / "site" / "data" / "summary.json").write_text(json.dumps({"asof": "2026-12-29", "incomplete": INC}))
    monkeypatch.setattr(watchdog, "ROOT", tmp_path)
    monkeypatch.setattr(watchdog, "scan_dates_from_git", lambda: [date(2026, 12, 28), date(2026, 12, 29)])
    from datetime import datetime, timezone
    monkeypatch.setattr(watchdog, "_now", lambda: datetime(2026, 12, 30, 13, 7, tzinfo=timezone.utc))
    assert watchdog.main([]) == 0
    rep = json.loads((tmp_path / "site" / "data" / "watchdog.json").read_text())
    assert rep["incomplete"]["note"] == SENTENCE
    assert SENTENCE in capsys.readouterr().err


def test_export_passes_the_flag_to_the_site():
    from scripts import export_site
    scan = {**old_scan(), "incomplete": INC}
    latest = export_site.build_latest(scan, sample=False)
    assert latest["incomplete"] == INC
    assert export_site.build_summary(latest)["incomplete"] == INC


def test_prerendered_page_says_it_first_paint():
    from scripts import prerender
    summary = old_summary()
    assert SENTENCE not in prerender.build(summary, {})
    html = prerender.build({**summary, "incomplete": INC}, {})
    assert html.count(SENTENCE) == 1 and 'class="note incnote"' in html


def stale_js(expr):
    import shutil, subprocess
    if shutil.which("node") is None:
        pytest.skip("node not installed")
    js = f"const S=require({json.dumps(str(pipeline.ROOT / 'site' / 'stale.js'))});console.log(JSON.stringify({expr}))"
    return json.loads(subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout)


def test_site_shows_the_sentence_only_when_flagged():
    assert stale_js(f"S.incompleteNote({json.dumps(INC)})") == SENTENCE
    for absent in ("null", "undefined", "{}", '{"note": 5}'):
        assert stale_js(f"S.incompleteNote({absent})") == ""
    app = (pipeline.ROOT / "site" / "app.js").read_text()
    assert "STALE.incompleteNote(S.latest && S.latest.incomplete)" in app and 'class="note incnote"' in app


# ---- step 4: an incomplete scan never grades calls as misses because prices are missing ----
def gone_ledger():
    """GONE was called Bullish 40 sessions before the last bar and has no price tonight. Its logged close is the signal
    day's only, so no close after the signal is known: its due windows are held, never graded as misses or at a logged
    close (tracker.evaluate). AAA has prices and grades the same on every night."""
    spy, aaa = series(0.0), series(0.01)
    day = spy.index[-41]
    led = pd.concat([ledger("Bullish", day, ticker="GONE", entry=10.0, lens="swing"),
                     ledger("Bullish", day, ticker="AAA", lens="swing")], ignore_index=True)
    return led, {"AAA": aaa}, spy


def grades(ev, ticker="GONE"):
    from scanner import tracker
    row = ev.set_index("ticker").loc[ticker]
    return [None if pd.isna(row[f"hit_{h}"]) else bool(row[f"hit_{h}"]) for h in tracker.HORIZONS]


def test_a_long_silent_call_is_held_never_graded_as_a_miss():
    led, hist, spy = gone_ledger()
    ev = None
    for n in range(1, 5):
        ev = scans(led, hist, spy, ev, n=1)
        assert grades(ev) == [None] * 3 and ev["silent_scans"].tolist() == [n, 0], n
    row = ev.iloc[0]
    assert row["held_5d"] == row["held_20d"] == "no price for the stock in tonight's download"
    assert pd.isna(row["alpha_5d"]) and pd.isna(row["entry_date"])


def test_an_incomplete_scan_leaves_the_count_and_a_price_resets_it():
    led, hist, spy = gone_ledger()
    two = scans(led, hist, spy, n=2)
    part = scans(led, hist, spy, two, n=1, incomplete=True)
    assert part["silent_scans"].tolist() == [2, 0] and grades(part) == [None] * 3
    assert grades(scans(led, hist, spy, part, n=1)) == [None] * 3  # the third complete one: still held
    for flag in (False, True):  # a price is a price, on an incomplete night too
        back = scans(led, {**hist, "GONE": series(0.01)}, spy, two, n=1, incomplete=flag)
        assert back["silent_scans"].tolist() == [0, 0] and grades(back)[:2] == [True, True]
    assert scans(led, hist, spy, back, n=1)["silent_scans"].tolist() == [1, 0]


def test_running_the_same_night_again_does_not_count_twice():
    led, hist, spy = gone_ledger()
    ev = None
    for _ in range(4):
        ev = scans(led, hist, spy, ev, n=1)
        ev.attrs["date"] = str(spy.index[-1])[:10]  # what pipeline._last_grades hands over: the last scan's own date
    assert ev["silent_scans"].tolist() == [1, 0] and grades(ev) == [None] * 3


def test_one_bad_night_after_a_long_gap_gives_healthy_stocks_no_new_grade(tmp_path, monkeypatch):
    """100 healthy stocks were last scanned 3 sessions after their entry. The next scan is 36 sessions later, their 5
    and 20 day windows have closed, and the source refuses exactly these 100 (3.8% of 2,600: under the limit)."""
    from scanner import tracker
    st, spy = series(0.01), series(0.0)
    day, names = spy.index[-41], [f"H{i:03d}" for i in range(100)]
    assert pipeline.incomplete({"requested": 2600, "refused": 100}, "2026-12-29") is None
    led = pd.concat([ledger("Bullish", day, ticker=t, entry=10.0, lens="swing") for t in names], ignore_index=True)
    before = tracker.evaluate(led, {t: st.iloc[:-37] for t in names}, spy.iloc[:-37])
    before = before.drop(columns="silent_scans")  # a ledger from before the count existed starts at 0
    bad = tracker.evaluate(led, {}, spy, before)
    for h in tracker.HORIZONS:
        assert bad[f"hit_{h}"].isna().all() and bad[f"alpha_{h}"].isna().all()
    assert (bad["silent_scans"] == 1).all() and list(bad["ret_now"]) == list(before["ret_now"])
    after = tracker.evaluate(led, {t: st for t in names}, spy, bad)  # the next night they are back
    assert after["hit_20d"].astype(bool).all() and (after["silent_scans"] == 0).all()


def test_an_incomplete_scan_grades_no_call_for_a_missing_price():
    from scanner import tracker
    led, hist, spy = gone_ledger()
    full, part = scans(led, hist, spy), scans(led, hist, spy, incomplete=True)
    gone = part.set_index("ticker").loc["GONE"]
    for h in tracker.HORIZONS:
        assert pd.isna(gone[f"hit_{h}"]) and pd.isna(gone[f"alpha_{h}"]) and pd.isna(gone[f"ret_{h}"])
    assert pd.isna(gone["ret_now"]) and pd.isna(gone["entry_date"])
    aaa = [c for c in part if c not in ("late_entry", "silent_scans")]
    pd.testing.assert_frame_equal(part[part.ticker == "AAA"][aaa], full[full.ticker == "AAA"][aaa], check_dtype=False)
    sc = tracker.scorecard(part, 40)["by_lens"]["swing"]
    assert sc["n_5d"] == 1 and sc["hit_rate_5d"] == 1.0  # AAA only: GONE is not counted as a miss


def test_an_incomplete_scan_keeps_grades_already_published_and_adds_none():
    """GONE was graded on 5 days by an earlier complete scan; its 20 day window closed since. A complete scan would
    grade it flat at the stored ret_now; an incomplete one keeps the 5 day grade and leaves the 20 day window open."""
    from scanner import tracker
    led, hist, spy = gone_ledger()
    prior = pd.DataFrame([{"date": str(led["date"][0])[:10], "ticker": "GONE", "lens": "swing",
                           "entry_date": str(spy.index[-40])[:10], "ret_5d": 0.05, "alpha_5d": 0.05, "hit_5d": True,
                           "ret_now": -0.3, "alpha_now": -0.3}])
    full = scans(led, hist, spy, prior).set_index("ticker").loc["GONE"]
    assert pd.isna(full["hit_20d"]) and full["held_20d"]  # never graded on a stored mark
    assert bool(full["hit_5d"]) and full["alpha_5d"] == 0.05
    prior["silent_scans"] = 3  # even for a stock already taken for stopped
    gone = tracker.evaluate(led, hist, spy, prior, incomplete=True).set_index("ticker").loc["GONE"]
    assert bool(gone["hit_5d"]) and gone["alpha_5d"] == 0.05 and gone["ret_5d"] == 0.05
    assert pd.isna(gone["hit_20d"]) and pd.isna(gone["alpha_20d"]) and pd.isna(gone["hit_60d"])
    assert gone["ret_now"] == -0.3 and gone["entry_date"] == prior["entry_date"][0]


def test_the_scan_tells_the_tracker_it_is_incomplete(tmp_path, monkeypatch):
    from scanner import tracker, universe
    patch_engine(monkeypatch, tmp_path)
    refused = universe.FALLBACK["Dow Jones"][0]
    tracker.log_picks([{"ticker": refused, "call": "Bullish", "price": 10.0, "lens": "swing"}], 100.0, today="2026-08-03")
    refusing_source(monkeypatch, 20)
    res = pipeline.run(indexes=["Dow Jones"], live_constituents=False)
    assert res["incomplete"]
    row = next(r for r in res["ledger"] if r["ticker"] == refused and str(r["date"]).startswith("2026-08-03"))
    assert all(row[f"hit_{h}"] is None for h in tracker.HORIZONS), {h: row[f"hit_{h}"] for h in tracker.HORIZONS}
    assert row["silent_scans"] == 0


def test_the_count_is_carried_from_scan_to_scan(tmp_path, monkeypatch):
    """Whole runs on three dates: GONE never has a price and is never graded; the same date again adds nothing."""
    from scanner import tracker
    patch_engine(monkeypatch, tmp_path)
    tracker.log_picks([{"ticker": "GONE", "call": "Bullish", "price": 10.0, "lens": "swing"}], 100.0, today="2026-08-03")
    real, cut = data.prices, 0
    monkeypatch.setattr(data, "prices", lambda tickers, **k: {t: df.iloc[:len(df) - cut] for t, df in real(tickers, **k).items() if t != "GONE"})
    for cut, count, hit in ((2, 1, None), (2, 1, None), (1, 2, None), (0, 3, None)):
        pin_clock(monkeypatch, cut)
        res = pipeline.run(indexes=["Dow Jones"], live_constituents=False)
        row = next(r for r in json.loads(pipeline.LATEST.read_text())["ledger"] if r["ticker"] == "GONE")
        assert res["incomplete"] is None and (row["silent_scans"], row["hit_20d"]) == (count, hit)
    assert row["entry_date"] is None  # no close of its own: no entry, not the logged price


# ---- step 5: old scan files without the counts still work ----
def test_old_scans_have_no_counts_and_are_never_marked():
    from scanner import health
    from scripts import export_site, prerender
    oldest = old_scan()
    del oldest["fetch"], oldest["universe_fallbacks"]  # the first scans had no fetch counts at all
    for scan in (old_scan(), oldest):
        assert "incomplete" not in scan and "prices" not in (scan.get("fetch") or {})
        latest = export_site.build_latest(scan, sample=False)
        assert latest["incomplete"] is None
        summary = export_site.build_summary(latest)
        assert "incnote" not in prerender.build(summary, {})
        assert health.build(scan)["date"] == scan["date"]


def test_watchdog_reads_old_or_broken_summaries(tmp_path):
    from scanner import watchdog
    f = tmp_path / "summary.json"
    assert watchdog.latest_incomplete(f) is None  # no file
    for text in ("not json", "[]", '{"asof": "2026-12-28"}', '{"asof": "2026-12-28", "incomplete": null}'):
        f.write_text(text)
        assert watchdog.latest_incomplete(f) is None, text
    f.write_text(json.dumps(old_summary()))
    assert watchdog.latest_incomplete(f) is None


def test_a_scan_after_an_old_one_reads_its_ledger(tmp_path, monkeypatch):
    """The last grades come from a latest_scan.json written before the counts existed; the new scan adds them."""
    patch_engine(monkeypatch, tmp_path)
    old = {"date": "2026-10-29", "fetch": {"fundamentals": {"requested": 1, "ok": 1}}, "ledger": []}
    pipeline.LATEST.write_text(json.dumps(old))
    res = pipeline.run(indexes=["Dow Jones"], live_constituents=False)
    assert res["incomplete"] is None and res["fetch"]["prices"]["refused"] == 0


def test_an_incomplete_scan_keeps_the_chart_of_a_called_stock_that_was_refused(tmp_path, monkeypatch):
    """Otherwise most charts vanish, tests/test_charts.py fails (90% of called stocks need one) and nothing is published."""
    from scanner import tracker, universe
    patch_engine(monkeypatch, tmp_path)
    refused = universe.FALLBACK["Dow Jones"][0]
    open_calls = [refused, *universe.FALLBACK["Dow Jones"][20:27]]  # an incomplete night logs none of its own
    tracker.log_picks([{"ticker": t, "call": "Bullish", "price": 10.0, "lens": "swing"} for t in open_calls], 100.0,
                      today="2026-08-03")
    store = tmp_path / "data" / "charts.json"
    old = {t: {"t": t, "asof": "2026-10-29"} for t in (refused, "NEVERCALLED")}
    for n, marked in ((20, True), (1, False)):  # incomplete, then a normal night: the chart is kept either way
        with monkeypatch.context() as m:
            refusing_source(m, n)
            store.parent.mkdir(exist_ok=True)
            store.write_text(json.dumps(old))
            res = pipeline.run(indexes=["Dow Jones"], live_constituents=False)
        charts = json.loads(store.read_text())
        assert bool(res["incomplete"]) is marked and charts.get(refused) == old[refused]
        assert "NEVERCALLED" not in charts and len(charts) > 5


@pytest.mark.parametrize("lose_all", (False, True), ids=("one_batch", "all_batches"))
def test_a_lost_chart_download_alone_keeps_old_dated_charts_and_the_chart_check_passing(tmp_path, monkeypatch, lose_all):
    """The third download (3 year candles) is not counted by the incomplete rule. A batch lost only there, on a night
    that is otherwise normal, must not drop charts: tests/test_charts.py runs in the nightly job before it publishes."""
    from scanner import charts
    from scripts import export_v5
    from tests import test_charts
    patch_engine(monkeypatch, tmp_path)
    store, site = tmp_path / "data" / "charts.json", tmp_path / "site"
    pipeline.run(indexes=["Dow Jones"], live_constituents=False)
    # the last good charts end several days before tonight's scan
    called = sorted(charts.load(store))
    old = {t: charts.build(df.iloc[:-4], t, "USD") for t, df in fake_prices(called).items()}
    charts.save(old, store)
    lost = set(called if lose_all else called[: len(called) // 3])
    assert len(lost) > 0.1 * len(called)

    def prices(tickers, period="1y", **k):
        return {t: df for t, df in fake_prices(tickers).items() if period != charts.PERIOD or t not in lost}
    monkeypatch.setattr(data, "prices", prices)
    res = pipeline.run(indexes=["Dow Jones"], live_constituents=False)
    assert res["incomplete"] is None

    export_v5.export(res, {}, site, charts.load(store))
    monkeypatch.setattr(test_charts, "SITE", site)
    test_charts.test_committed_chart_files()
    new = charts.load(store)
    for t in lost:
        assert new[t] == old[t] and new[t]["asof"] < res["date"]  # its own date, never tonight's
    for t in set(called) - lost:
        assert new[t]["asof"] == res["date"]


# ---- an incomplete scan logs no new calls ----
def night(monkeypatch, days_ago, refused=0):
    """One whole run `days_ago` sessions before the fake data's last bar, with the first `refused` Dow names gone."""
    from scanner import universe
    gone = set(universe.FALLBACK["Dow Jones"][:refused])
    with monkeypatch.context() as m:
        m.setattr(data, "prices", lambda tickers, **k: {t: df.iloc[:len(df) - days_ago] for t, df in
                                                        fake_prices(tickers).items() if t not in gone})
        pin_clock(m, days_ago)
        return pipeline.run(indexes=["Dow Jones"], live_constituents=False)


def logged():
    from scanner import tracker
    led = tracker.load()
    return [(str(r.date)[:10], r.ticker, r.lens, float(r.entry)) for r in led.itertuples()]


def qualifying(res):
    hz = res["technical"]["horizons"].items()
    return ({(p["ticker"], "mispricing") for p in res["picks"] if p["call"] in ("Bullish", "Bearish")}
            | {(r["ticker"], h) for h, v in hz for r in v["top_bull"] + v["top_bear"] if r["label"] in ("Bullish", "Bearish")})


@pytest.mark.parametrize("bad_nights", (1, 2))
def test_incomplete_nights_log_nothing_and_the_next_complete_night_logs_once(tmp_path, monkeypatch, bad_nights):
    patch_engine(monkeypatch, tmp_path)
    for days_ago in (2, 1)[-bad_nights:]:
        res = night(monkeypatch, days_ago, refused=3)
        assert res["incomplete"] and qualifying(res) and logged() == [] and res["ledger"] == []
    for _ in range(2):  # the complete night, then a late second run for the same date
        res = night(monkeypatch, 0)
        rows = logged()
        assert res["incomplete"] is None
        assert sorted((t, lens) for _, t, lens, _ in rows) == sorted(qualifying(res))  # each once
        assert {d for d, *_ in rows} == {res["date"]}  # that scan's own date, never backdated
        closes = fake_prices([t for _, t, _, _ in rows])
        assert all(entry == pytest.approx(closes[t]["Close"].iloc[-1], abs=0.01) for _, t, _, entry in rows)
        assert res["scorecard"]["total_picks"] == len(res["ledger"]) == len(rows)


def test_an_incomplete_night_keeps_open_calls_and_adds_none(tmp_path, monkeypatch):
    patch_engine(monkeypatch, tmp_path)
    night(monkeypatch, 1)
    before = logged()
    res = night(monkeypatch, 0, refused=3)
    assert res["incomplete"] and before and logged() == before and len(res["ledger"]) == len(before)


@pytest.mark.parametrize("late_arrive", (False, True), ids=("marked_late", "cleared_late"))
def test_the_final_mark_after_the_second_download_decides_the_logging(tmp_path, monkeypatch, late_arrive):
    """The open calls' own tickers are asked for after the main download, and that can change the mark."""
    from scanner import tracker, universe
    patch_engine(monkeypatch, tmp_path)
    gone = universe.FALLBACK["Dow Jones"][:3]
    held = list(gone) if late_arrive else [f"OLD{i}" for i in range(5)]
    tracker.log_picks([{"ticker": t, "call": "Bullish", "price": 10.0, "lens": "swing"} for t in held], 100.0,
                      today="2026-08-03")
    calls = []

    def prices(tickers, period="1y", **k):
        calls.append(period)
        lost = set() if period != "2y" and late_arrive else set(gone) if late_arrive else set(held)
        return {t: df for t, df in fake_prices(tickers).items() if t not in lost}
    monkeypatch.setattr(data, "prices", prices)
    res = pipeline.run(indexes=["Dow Jones"], live_constituents=False)
    assert bool(res["incomplete"]) is not late_arrive
    assert (len(logged()) > len(held)) is late_arrive


def test_an_incomplete_scan_shows_no_new_count_beside_the_picks():
    """The last logged date is an earlier night: its new calls must not be shown as tonight's."""
    app = (pipeline.ROOT / "site" / "app.js").read_text()
    body = app[app.index("function priorCompare"):]
    assert "L.incomplete" in body[:body.index("V5.data().then")]


# ---- a kept older chart is never shown as today's ----
def test_the_range_replay_shows_an_older_charts_own_date_instead_of_today():
    import shutil, subprocess
    if shutil.which("node") is None:
        pytest.skip("node not installed")
    js = ("global.window={addEventListener(){}};global.document={addEventListener(){}};"
          f"require({json.dumps(str(pipeline.ROOT / 'site' / 'v5.js'))});window.V5.scanDate='2026-12-29';"
          "console.log(JSON.stringify(['2026-12-24','2026-12-29'].flatMap(d=>[false,true].map(n=>window.V5.lastRound(d,n)))))")
    wide, narrow, fresh, fresh_narrow = json.loads(
        subprocess.run(["node", "-e", js], capture_output=True, text=True, check=True).stdout)
    assert wide == {"pill": "FROM DEC 24, 2026 · 12-MONTH RANGE", "orb": "From here", "lead": "From Dec 24, 2026"}
    assert narrow == {**wide, "pill": "FROM DEC 24 · 12 MO"}
    assert fresh == {"pill": "TODAY · 12-MONTH RANGE", "orb": "NOW", "lead": "Today"}
    assert fresh_narrow == {**fresh, "pill": "TODAY · 12 MO"}
    v5 = (pipeline.ROOT / "site" / "v5.js").read_text()
    assert '"Today, "' not in v5 and '"Today: ' not in v5 and v5.count("lastRound(") == 3  # defined, round, verdict


def test_a_past_earnings_date_is_not_published_as_upcoming(tmp_path):
    from scripts import export_v5
    ahead = {"label": "Earnings", "date": "2026-12-30"}
    store = {t: {"t": t, "event": e} for t, e in (("OLD", {"label": "Earnings", "date": "2026-12-28"}),
                                                  ("TODAY", {"label": "Earnings", "date": "2026-12-29"}),
                                                  ("AHEAD", ahead), ("NONE", None))}
    scan = {"date": "2026-12-29", "ledger": [{"date": "2026-12-01", "ticker": t, "lens": "swing", "call": "Bullish",
                                              "index": "Dow Jones"} for t in store]}
    export_v5.export(scan, {}, tmp_path, store)
    shown = {t: json.loads((tmp_path / "data" / "charts" / f"{t}.json").read_text())["event"] for t in store}
    assert shown == {"OLD": None, "TODAY": None, "AHEAD": ahead, "NONE": None}


def test_the_report_of_an_incomplete_night_says_so_and_lists_no_calls(tmp_path, monkeypatch):
    patch_engine(monkeypatch, tmp_path)
    report = tmp_path / "reports" / "latest.md"
    for refused in (3, 0):
        res = night(monkeypatch, 0, refused=refused)
        text = report.read_text()
        listed = [x for x in text.splitlines() if x.startswith(("### ", "- **"))]
        said = "No new calls were logged because this scan was incomplete." in text
        assert said is bool(refused) and ("## Short-term technical signals" in text) is not bool(refused)
        assert qualifying(res) and bool([x for x in listed if "Bullish" in x or "Bearish" in x]) is not bool(refused)


def test_unlabelled_prices_cannot_stand_in_for_multiple_tickers(monkeypatch):
    import yfinance
    frame = fake_prices(["AAA"])["AAA"]
    monkeypatch.setattr(yfinance, "download", lambda *a, **k: frame)
    batch = data.prices(["AAA", "SPY"])
    assert batch.fetch["refused"] == 2
    assert not batch
    pd.testing.assert_frame_equal(data.prices(["AAA"])["AAA"], frame)


@pytest.mark.parametrize("bad", [None, float("nan"), 0, -1, float("inf")])
def test_unusable_closes_do_not_count_as_delivered(monkeypatch, bad):
    import yfinance
    frames = fake_prices(["AAA", "SPY"])
    if bad is None:
        del frames["AAA"]["Close"]
    elif pd.isna(bad):
        frames["AAA"]["Close"] = bad  # volume still arrived
    else:
        frames["AAA"].loc[frames["AAA"].index[-1], "Close"] = bad
    monkeypatch.setattr(yfinance, "download", lambda *a, **k: pd.concat(frames, axis=1))
    got = data.prices(["AAA", "SPY"])
    assert set(got) == {"SPY"}
    assert got.fetch["refused"] == 1


@pytest.mark.parametrize("bad,source", [(0, "main"), (-1, "late"), (float("inf"), "both")])
def test_an_old_bad_close_is_one_missing_day_beside_stopped_stock(tmp_path, monkeypatch, bad, source):
    import yfinance
    from scanner import tracker, universe

    prices = data.prices
    patch_engine(monkeypatch, tmp_path)
    monkeypatch.setattr(data, "prices", prices)
    live = universe.FALLBACK["Dow Jones"][0]
    led = tracker.log_picks([{"ticker": t, "call": "Bullish", "price": 10., "lens": "swing"}
                             for t in (live, "GONE")], 100., today="2026-08-03")
    bars = fake_prices([live, "SPY"])
    prior = tracker.evaluate(led, {live: bars[live].Close.loc[:"2026-08-17"]}, bars["SPY"].Close.loc[:"2026-08-17"])
    published = pipeline._clean_records(prior[prior.ticker == live])[0]
    assert published["hit_5d"] is not None and published["hit_20d"] is None
    pipeline.LATEST.write_text(json.dumps({"ledger": [published]}, default=str))

    def download(chunk, period, **kwargs):
        frames = fake_prices(chunk)
        if "GONE" in frames:
            frames["GONE"][:] = float("nan")
        if live in frames:
            if source in ("both", "main" if period == "2y" else "late"):
                frames[live].loc[frames[live].index[40], "Close"] = bad
            else:
                frames[live][:] = float("nan")
        return pd.concat(frames, axis=1)

    monkeypatch.setattr(yfinance, "download", download)
    nights = []
    for cut in (3, 2, 1, 0):
        pin_clock(monkeypatch, cut)
        result = pipeline.run(indexes=["Dow Jones"], live_constituents=False)
        assert result["incomplete"] is None
        nights.append({r["ticker"]: r for r in result["ledger"] if str(r["date"]).startswith("2026-08-03")})
    assert [n["GONE"]["silent_scans"] for n in nights] == [1, 2, 3, 4]
    assert [n["GONE"]["hit_20d"] for n in nights] == [None] * 4 and all(n["GONE"]["held_20d"] for n in nights)
    assert [n[live]["silent_scans"] for n in nights] == [0] * 4
    # The bad close (2025-11-03) is long before the call: it is one missing day, not a hold on the whole stock
    # (docs/MISSING-CLOSE.md choice B and tests/test_bad_close_hold.py). The published grades stand; the 20 day window,
    # due since September and never published, is graded as it would be without that day.
    clean = tracker.evaluate(led, {live: bars[live].Close}, bars["SPY"].Close)
    clean = clean[clean.ticker == live].iloc[0]
    for night in nights:
        for key in ("entry_date", "ret_5d", "alpha_5d", "hit_5d"):
            assert night[live][key] == published[key]
        assert night[live]["hit_20d"] == clean["hit_20d"] and night[live]["ret_20d"] == pytest.approx(clean["ret_20d"])
        assert night[live]["held_20d"] is None
