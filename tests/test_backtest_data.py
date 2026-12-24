"""Backtester data layer: the longer NYSE calendar, bar checks, splits, gaps, cache and hash. Offline."""
import json
from datetime import date, timedelta

import pytest

from scanner.backtest import bars as btbars, made_up, sessions, source
from scanner.paper import nyse_calendar


# ---- calendar ---------------------------------------------------------------
def test_rule_based_calendar_agrees_with_the_repo_table_for_every_day_it_covers():
    d = nyse_calendar.FIRST
    while d <= nyse_calendar.LAST:
        assert sessions.rule_open(d) == nyse_calendar.is_session(d), d
        d += timedelta(days=1)


@pytest.mark.parametrize("year,count", [
    # sessions per year as published in NYSE volume and holiday records
    (2010, 252), (2011, 252), (2012, 250), (2013, 252), (2015, 252), (2016, 252), (2017, 251), (2018, 251),
    (2019, 252), (2020, 253), (2021, 252), (2022, 251), (2023, 250), (2024, 252), (2025, 250)])
def test_session_counts_per_year(year, count):
    assert len(sessions.between(f"{year}-01-01", f"{year}-12-31")) == count


@pytest.mark.parametrize("day", ["2012-10-29", "2012-10-30", "2018-12-05", "2025-01-09", "2022-06-20", "2021-04-02"])
def test_known_closures(day):
    assert sessions.between(day, day) == []


def test_new_year_on_a_saturday_is_not_moved_to_friday():
    assert sessions.between("2021-12-31", "2021-12-31") == ["2021-12-31"]


def test_dates_outside_the_calendar_are_refused():
    with pytest.raises(ValueError, match="outside"):
        sessions.between("1999-12-01", "2001-01-01")


# ---- bar checks -------------------------------------------------------------
DAYS = sessions.between("2015-01-01", "2015-12-31")


def flat(days=DAYS, px=100.0):
    return [[d, px, px, px, px, 1000.0] for d in days]


def test_clean_bars_pass_and_report_no_gaps():
    rep = btbars.check({"AAA": flat()}, DAYS[-1])
    assert rep["AAA"] == {"first": DAYS[0], "last": DAYS[-1], "bars": len(DAYS), "missing": []}


def test_a_missing_day_is_reported_not_filled():
    rows = flat()
    gone = rows.pop(50)[0]
    assert btbars.check({"AAA": rows}, DAYS[-1])["AAA"]["missing"] == [gone]


def test_a_long_gap_is_refused():
    rows = flat()
    del rows[50:56]
    with pytest.raises(btbars.DataError, match="AAA.*6 sessions in a row"):
        btbars.check({"AAA": rows}, DAYS[-1])


def test_bars_that_stop_before_the_end_are_refused():
    with pytest.raises(btbars.DataError, match="AAA.*in a row"):
        btbars.check({"AAA": flat()[:-10]}, DAYS[-1])


def test_a_stated_delisting_is_accepted_and_only_when_the_bars_agree_with_it():
    rows, left = flat()[:-10], DAYS[-10]
    rep = btbars.check({"AAA": rows}, DAYS[-1], delisted={"AAA": (left, 0.5)})
    assert rep["AAA"]["last"] == DAYS[-11] and rep["AAA"]["missing"] == []
    for bad, why in (((DAYS[-11], 0.5), "closed, or after"),  # there still is a bar on that day
                     ((left, 0.0), "above zero"),
                     (("2015-12-25", 0.5), "not a session")):
        with pytest.raises(btbars.DataError, match=why):
            btbars.check({"AAA": rows}, DAYS[-1], delisted={"AAA": bad})
    with pytest.raises(btbars.DataError, match="in a row"):  # bars that stop long before the stated date
        btbars.check({"AAA": rows[:-20]}, DAYS[-1], delisted={"AAA": (left, 0.5)})


def test_a_bar_on_a_closed_day_is_refused():
    rows = flat()
    rows.insert(0, ["2015-01-01", 100.0, 100.0, 100.0, 100.0, 1.0])
    with pytest.raises(btbars.DataError, match="2015-01-01.*closed"):
        btbars.check({"AAA": rows}, DAYS[-1])


@pytest.mark.parametrize("bad,why", [
    ([0.0, 1.0, 0.0, 1.0, 5.0], "not above zero"),
    ([100.0, 99.0, 98.0, 98.5, 5.0], "outside its high and low"),
    ([100.0, 101.0, 99.0, 98.0, 5.0], "outside its high and low"),
    ([100.0, 101.0, 99.0, 100.0, -5.0], "volume"),
])
def test_bad_prices_are_refused(bad, why):
    rows = flat()
    rows[10] = [rows[10][0], *bad]
    with pytest.raises(btbars.DataError, match=why):
        btbars.check({"AAA": rows}, DAYS[-1])


def test_out_of_order_bars_are_refused():
    rows = flat()
    rows[3], rows[4] = rows[4], rows[3]
    with pytest.raises(ValueError, match="ascending"):
        btbars.check({"AAA": rows}, DAYS[-1])


def test_an_unadjusted_split_is_refused_and_can_only_pass_as_a_stated_real_move():
    rows = flat()
    for r in rows[100:]:
        r[1:5] = [25.0] * 4
    with pytest.raises(btbars.DataError, match=f"AAA {rows[100][0]}.*split"):
        btbars.check({"AAA": rows}, DAYS[-1])
    btbars.check({"AAA": rows}, DAYS[-1], real_jumps={("AAA", rows[100][0])})


# ---- hash, file and cache ---------------------------------------------------
def test_hash_changes_with_one_price_and_not_with_ticker_order():
    a, b = flat(), flat(px=50.0)
    h = btbars.sha256({"A": a, "B": b})
    assert h == btbars.sha256({"B": b, "A": a})
    a[7][4] = 100.01
    assert h != btbars.sha256({"A": a, "B": b})


def fake_fetch(calls):
    def fetch(tickers, as_of, period):
        calls.append((tuple(tickers), as_of, period))
        return {t: flat() for t in tickers if t != "GONE"}
    return fetch


def test_nothing_is_downloaded_unless_yahoo_is_asked_for(tmp_path):
    calls = []
    with pytest.raises(btbars.DataError, match="--bars"):
        source.load(["SPY"], "2015-12-31", cache_dir=tmp_path, fetch=fake_fetch(calls), today="2016-01-05")
    assert calls == []


def test_yahoo_is_asked_once_and_the_cache_is_read_after_that(tmp_path):
    calls = []
    kw = dict(cache_dir=tmp_path, fetch=fake_fetch(calls), today="2016-01-05")
    first = source.load(["SPY", "AAA"], "2015-12-31", yahoo=True, **kw)
    again = source.load(["AAA", "SPY"], "2015-12-31", **kw)
    assert first == again and calls == [(("AAA", "SPY"), "2015-12-31", "max")]
    assert "Yahoo" in first[1] and "2016-01-05" in first[1]


def test_load_refuses_a_day_that_is_not_over_and_names_with_no_bars(tmp_path):
    kw = dict(cache_dir=tmp_path, fetch=fake_fetch([]), yahoo=True)
    with pytest.raises(btbars.DataError, match="before today"):
        source.load(["SPY"], "2015-12-31", today="2015-12-31", **kw)
    with pytest.raises(btbars.DataError, match="no bars for GONE"):
        source.load(["SPY", "GONE"], "2015-12-31", today="2016-01-05", **kw)


def test_load_from_a_file_with_or_without_a_source_note(tmp_path):
    p, bars = tmp_path / "b.json", {"SPY": flat(), "AAA": flat(), "ZZZ": flat()}
    p.write_text(json.dumps(bars))
    got, note = source.load(["SPY", "AAA"], "2015-12-31", path=p)
    assert set(got) == {"SPY", "AAA"} and note == "file b.json"
    p.write_text(json.dumps({"source": "another vendor", "bars": bars}))
    assert source.load(["SPY"], "2015-12-31", path=p) == ({"SPY": flat()}, "another vendor")


def test_made_up_bars_are_the_same_every_time_and_say_what_they_are(tmp_path):
    names = tmp_path / "n.txt"
    names.write_text("FAKE1\nFAKE2\n")
    args = ["--names", str(names), "--from", "2015-01-02", "--to", "2015-12-31", "--out"]
    for f in ("a.json", "b.json"):
        assert made_up.main([*args, str(tmp_path / f)]) == 0
    assert (tmp_path / "a.json").read_bytes() == (tmp_path / "b.json").read_bytes()
    bars, note = source.load(["SPY", "FAKE1", "FAKE2"], "2015-12-31", path=tmp_path / "a.json")
    assert note.startswith("MADE-UP BARS") and btbars.check(bars, "2015-12-31")


def test_cached_bars_and_saved_results_are_git_ignored():
    from scanner.backtest import config
    assert source.CACHE.relative_to(config.ROOT).as_posix().startswith("data/cache/")
    assert config.OUT_DIR.startswith("data/cache/")  # results list fill prices, which belong to the data source
    assert "data/cache/" in (config.ROOT / ".gitignore").read_text().splitlines()
