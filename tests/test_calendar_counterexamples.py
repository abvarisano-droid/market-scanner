"""Hand-counted 2027 windows. Every extra stock close is a trap at +30% instead of -10%."""
import json
from datetime import date, datetime, timezone

import pandas as pd
import pytest

from scanner import tracker, watchdog
from tests.test_tracker import ledger


def day(md):
    return pd.Timestamp("2027-" + md)


def feed(ticker, signal, entry, end):
    # Include weekends and closed days in both downloads on purpose.
    days = pd.date_range(day(signal), day(end) + pd.Timedelta(days=5))
    stock = pd.Series(130., days)
    stock.loc[day(entry)] = 100.
    stock.loc[day(end)] = 90.
    spy = pd.Series(100., days)
    return ledger("Bullish", day(signal), ticker=ticker), {ticker: stock}, spy


@pytest.mark.parametrize("ticker,signal,entry,end,ref", [
    ("X.TO", "06-30", "07-02", "07-09", "07-09"),  # Canada Day at entry
    ("X.L", "08-27", "08-31", "09-07", "09-07"),  # UK bank holiday, then US Labor Day
    ("X.L", "07-02", "07-06", "07-13", "07-13"),  # NYSE shut July 5
    ("X.HK", "06-23", "06-24", "07-02", "07-02"),  # July 1 displaces exit
    ("X.L", "06-25", "06-28", "07-05", "07-02"),  # US holiday exit
    ("X.TO", "06-24", "06-25", "07-05", "07-02"),  # July 1 missing and July 5 open
    ("X.HK", "05-05", "05-06", "05-14", "05-14"),  # shut day before exit
    ("X.AX", "08-27", "08-30", "09-06", "09-03"),  # Labor Day
    ("X.T", "01-08", "01-12", "01-19", "01-19"),  # Jan 11 local, Jan 18 US
    ("X.HK", "02-04", "02-05", "02-16", "02-16"),  # half day then two local holidays
    ("X.NS", "10-21", "10-22", "10-29", "10-29"),  # special Friday, Saturday also supplied
    ("X.SS", "09-30", "10-08", "10-15", "10-15"),  # five stray holiday prices
    ("X.AX", "04-01", "04-02", "04-09", "04-09"),  # Sydney clocks back
    ("X.L", "10-28", "10-29", "11-05", "11-05"),  # London changes before New York
    ("X", "11-24", "11-26", "12-03", "12-03"),  # stray Thanksgiving entry
    ("X", "01-08", "01-11", "01-19", "01-19"),  # stray MLK exit
])
def test_closed_day_traps(ticker, signal, entry, end, ref):
    call, stocks, spy = feed(ticker, signal, entry, end)
    spy.loc[day(ref):] = 60.  # a later benchmark would turn the loss into a win
    spy.loc[day(ref)] = 105.
    row = tracker.evaluate(call, stocks, spy).iloc[0]
    assert row.entry_date == str(day(entry).date())
    assert row.ret_5d == pytest.approx(-.10)
    assert row.alpha_5d == pytest.approx(-.15)
    assert not row.hit_5d


@pytest.mark.parametrize("ticker,missing", [
    ("X.PA", "entry"), ("X.TO", "clipped"), ("X", "clipped"),
    ("X.HK", "exit"), ("X.T", "prior"), ("X.AX", "holiday"),
])
def test_missing_benchmark(ticker, missing):
    # Paris, Tokyo, Sydney and HK trade on US Labor Day. Toronto and NYSE do not.
    local = ticker not in ("X", "X.TO")
    end = "09-06" if local else "09-07"
    call, stocks, spy = feed(ticker, "08-27", "08-30", end)
    spy = spy[spy.index.day_of_week < 5].drop(day("09-06"))
    if missing == "exit":
        call, stocks, spy = feed(ticker, "08-30", "08-31", "09-07")
        spy = spy[spy.index.day_of_week < 5].drop(day("09-06"))
    cut = {"entry": "08-30", "clipped": "08-30", "exit": "09-07", "prior": "09-03"}
    if missing == "holiday":
        assert tracker.evaluate(call, stocks, spy).alpha_5d.item() == pytest.approx(-.10)
        return
    gap = day(cut[missing])
    if missing in ("entry", "clipped"):
        stocks[ticker].loc[day("08-31")] = 80.  # shifting entry would manufacture a win
    short = spy[spy.index > gap] if missing == "clipped" else spy.drop(gap)
    held = tracker.evaluate(call, stocks, short)
    assert held.hit_5d.item() is None
    assert "SPY" in held.held_5d.item() and str(gap.date()) in held.held_5d.item()
    assert tracker.evaluate(call, stocks, spy, held).alpha_5d.item() == pytest.approx(-.10)


def test_london_coverage_ends_after_half_day():
    days = pd.bdate_range("2027-12-29", "2028-01-19")
    prices = pd.Series(100., days)
    prices.iloc[5:] = 150.
    row = tracker.evaluate(ledger("Bullish", days[0], ticker="X.L"), {"X.L": prices}, prices).iloc[0]
    assert row.hit_5d is None and "London" in row.held_5d and "2027-12-31" in row.held_5d


def test_calendar_annotations_are_grouped_and_do_not_repeat_nightly(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(watchdog, "ROOT", tmp_path)
    monkeypatch.delenv("GITHUB_OUTPUT", raising=False)
    monkeypatch.setattr(watchdog, "scan_dates_from_git", lambda: [])
    folder = tmp_path / "site" / "data"
    folder.mkdir(parents=True)
    for d, count in [(date(2027, 10, 31), 0), (date(2027, 11, 1), 1), (date(2027, 11, 2), 0),
                     (date(2027, 12, 31), 1), (date(2028, 1, 1), 0)]:
        now = datetime(d.year, d.month, d.day, 13, tzinfo=timezone.utc)
        monkeypatch.setattr(watchdog, "_now", lambda: now)
        watchdog.main([])
        report = json.loads((folder / "watchdog.json").read_text())
        assert len(report.get("calendars", [])) == (0 if d.month == 10 else 17)
        assert capsys.readouterr().err.count("::warning::") == count


def test_stored_entry_missing_spy_when_calendar_runs_out():
    days = pd.bdate_range("2027-12-29", "2028-01-19")
    prices = pd.Series(100., days)
    call = ledger("Bullish", days[0], ticker="X.L")
    first = tracker.evaluate(call, {"X.L": prices}, prices.iloc[:2])
    held = tracker.evaluate(call, {"X.L": prices}, prices.iloc[2:], first)
    assert held.entry_date.item() == "2027-12-30"
    assert held.hit_5d.item() is None
    assert held.held_5d.item()


def test_tokyo_open_mark_uses_friday_spy_on_labor_day():
    days = pd.bdate_range("2027-09-01", "2027-09-07")
    spy = pd.Series([100., 100., 100., 60., 150.], days)
    stock = pd.Series([100., 100., 100., 90.], days[:-1])
    call = ledger("Bullish", days[0], ticker="X.T")
    result = tracker.evaluate(call, {"X.T": stock}, spy)
    assert result.alpha_now.item() == pytest.approx(-.10)
    missing = tracker.evaluate(call, {"X.T": stock}, spy.drop(pd.Timestamp("2027-09-03")))
    assert missing.ret_now.item() == pytest.approx(-.10)
    assert pd.isna(missing.alpha_now.item())


@pytest.mark.parametrize("ticker,market", [("X.KQ", "KRX"), ("X.SZ", "Shenzhen")])
def test_legacy_foreign_calls_hold_with_market_and_keep_publications(ticker, market):
    days = pd.bdate_range("2026-12-22", "2027-01-29")
    prices = pd.Series(100., days)
    call = ledger("Bullish", days[0], ticker=ticker, rule="", entry=99., bench_entry=100.)
    first = tracker.evaluate(call, {ticker: prices}, prices.iloc[:10])
    assert pd.isna(first.hit_5d.item()) and market in first.held_5d.item()
    assert pd.isna(first.alpha_now.item())
    final = tracker.evaluate(call, {ticker: prices}, prices, first)
    assert market in final.ungradable_5d.item()
    prior = first.assign(hit_5d=True, alpha_5d=.1, ret_5d=.1, held_5d=None, entry_close=99.)
    frozen = tracker.evaluate(call, {ticker: prices}, prices, prior)
    assert frozen.hit_5d.item() and frozen.alpha_5d.item() == .1 and frozen.entry_close.item() == 99.


def test_legacy_us_ignores_holiday_trap_and_holds_missing_close():
    days = pd.bdate_range("2027-01-11", "2027-01-19")
    prices = pd.Series([100., 100., 100., 100., 100., 130., 90.], days)
    spy = pd.Series(100., days)
    call = ledger("Bullish", days[0], rule="", entry=100., bench_entry=100.)
    assert tracker.evaluate(call, {"AAA": prices}, spy).alpha_5d.item() == pytest.approx(-.10)
    spy = spy.drop(days[-1])
    spy.loc["2027-01-20"] = 100.
    held = tracker.evaluate(call, {"AAA": prices}, spy)
    assert pd.isna(held.hit_5d.item()) and "SPY" in held.held_5d.item()
