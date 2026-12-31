"""Windows count the sessions of the stock's own exchange from data/calendars (2026-10-01 to 2027-12-31).

SPY is read on the same dates. Rule for a day only one of the two markets was open: the SPY close of the last NYSE
session on or before that day, which must be in the download (never a later close). No calendar: held and named."""
from datetime import date

import pandas as pd
import pytest

from scanner import calendars, tracker, watchdog
from tests.test_tracker import ledger


def series(pairs):
    return pd.Series([v for _, v in pairs], pd.to_datetime([d for d, _ in pairs]))


def us_days(start, end, value=100.):
    days = [d for d in pd.bdate_range(start, end) if watchdog.is_trading_day(d.date())]
    return pd.Series(value, pd.DatetimeIndex(days))


# The audit's example (docs/hold-last-check.md), moved into the calendar's range: Bullish on A.T, signal Monday
# 2027-03-01. Entry 03-02 at 100, the fifth Tokyo session after it is 03-09 at 90: a 10% loss.
WEEK = ["2027-03-01", "2027-03-02", "2027-03-03", "2027-03-04", "2027-03-05", "2027-03-08", "2027-03-09", "2027-03-10"]
CLOSES = [99., 100., 105., 105., 105., 105., 90., 120.]


def tokyo(drop=()):
    return series([(d, c) for d, c in zip(WEEK, CLOSES) if d not in drop])


def test_a_lost_foreign_session_is_held_not_a_20pct_gain():
    call = ledger("Bullish", "2027-03-01", ticker="A.T")
    out = tracker.evaluate(call, {"A.T": tokyo(drop=["2027-03-04"])}, us_days("2027-02-22", "2027-03-10"))
    assert out.hit_5d.item() is None and out.alpha_5d.item() is None
    assert "2027-03-04" in out.held_5d.item()


def test_full_series_grades_the_loss():
    call = ledger("Bullish", "2027-03-01", ticker="A.T")
    out = tracker.evaluate(call, {"A.T": tokyo()}, us_days("2027-02-22", "2027-03-10"))
    assert out.entry_date.item() == "2027-03-02"
    assert out.alpha_5d.item() == pytest.approx(-.10) and out.hit_5d.item() is False


def test_missing_spy_exit_on_a_us_session_is_held():
    call = ledger("Bullish", "2027-03-01", ticker="A.T")
    spy = us_days("2027-02-22", "2027-03-10")
    spy.loc["2027-03-09"] = 80.  # with this bar the excess is +10%
    full = tracker.evaluate(call, {"A.T": tokyo()}, spy)
    assert full.alpha_5d.item() == pytest.approx(.10)
    cut = tracker.evaluate(call, {"A.T": tokyo()}, spy.drop(pd.Timestamp("2027-03-09")))
    assert cut.alpha_5d.item() is None and cut.hit_5d.item() is None
    assert "SPY" in cut.held_5d.item() and "2027-03-09" in cut.held_5d.item()


def test_us_holiday_exit_uses_the_last_spy_close_before_it():
    # Tokyo open on Good Friday 2027-03-26, NYSE shut. Tokyo shut 2027-03-22, NYSE open.
    days = [d for d in pd.bdate_range("2027-03-17", "2027-03-31") if calendars.is_session("T", d.date())]
    assert pd.Timestamp("2027-03-22") not in days and pd.Timestamp("2027-03-26") in days
    stock = pd.Series(range(100, 100 + len(days)), pd.DatetimeIndex(days), dtype=float)
    spy = us_days("2027-03-10", "2027-03-31")
    spy.loc["2027-03-25"] = 110.
    spy.loc["2027-03-26"] = 999.  # a stray SPY row on a NYSE holiday is never used
    spy = spy.sort_index()
    call = ledger("Bullish", "2027-03-17", ticker="A.T")
    out = tracker.evaluate(call, {"A.T": stock}, spy)
    assert out.entry_date.item() == "2027-03-18"
    # five Tokyo sessions after 03-18: 03-19, 03-23, 03-24, 03-25, 03-26
    ret = stock.loc["2027-03-26"] / stock.loc["2027-03-18"] - 1
    assert out.ret_5d.item() == pytest.approx(ret)
    assert out.alpha_5d.item() == pytest.approx(ret - (110. / 100. - 1))


def test_a_us_holiday_spy_close_must_be_in_the_download():
    days = [d for d in pd.bdate_range("2027-03-17", "2027-03-31") if calendars.is_session("T", d.date())]
    stock = pd.Series(100., pd.DatetimeIndex(days))
    spy = us_days("2027-03-10", "2027-03-31").drop(pd.Timestamp("2027-03-25"))
    out = tracker.evaluate(ledger("Bullish", "2027-03-17", ticker="A.T"), {"A.T": stock}, spy)
    assert out.hit_5d.item() is None and "2027-03-25" in out.held_5d.item()


def test_a_saturday_bar_is_not_a_session():
    stock, spy = tokyo(), us_days("2027-02-22", "2027-03-10")
    stock.loc["2027-03-06"], spy.loc["2027-03-06"] = 900., 100.
    out = tracker.evaluate(ledger("Bullish", "2027-03-01", ticker="A.T"), {"A.T": stock.sort_index()},
                           spy.sort_index())
    assert out.alpha_5d.item() == pytest.approx(-.10)


def test_an_exchange_without_a_calendar_is_held_and_named():
    stock = pd.Series(100., us_days("2027-03-01", "2027-03-31").index)
    stock.iloc[-1] = 200.
    out = tracker.evaluate(ledger("Bullish", "2027-03-01", ticker="000001.SZ"), {"000001.SZ": stock},
                           us_days("2027-02-22", "2027-03-31"))
    assert out.hit_5d.item() is None and out.hit_20d.item() is None
    assert "Shenzhen" in out.held_5d.item()


def test_a_window_past_the_end_of_the_calendar_is_held():
    stock = pd.Series(100., pd.bdate_range("2027-12-20", "2028-02-15"))
    spy = pd.Series(100., pd.bdate_range("2027-12-20", "2028-02-15"))
    out = tracker.evaluate(ledger("Bullish", "2027-12-22", ticker="A.T"), {"A.T": stock}, spy)
    assert out.hit_5d.item() is False  # 12-24 to 12-30, inside the file
    assert out.hit_20d.item() is None and "2027-12-31" in out.held_20d.item()


def test_hold_clock_counts_the_exchange_sessions():
    # Golden Week: Tokyo shut 2027-04-29 and 05-03 to 05-05, NYSE open. Ten NYSE sessions after 04-26 end on 05-10,
    # ten Tokyo sessions only on 05-14.
    led = ledger("Bullish", "2027-04-16", ticker="A.T")
    tdays = pd.DatetimeIndex([d for d in pd.bdate_range("2027-04-12", "2027-05-31")
                              if calendars.is_session("T", d.date())])
    stock = pd.Series(100., tdays).drop(pd.Timestamp("2027-04-21"))  # a hole inside the 5 day window
    prior = None
    for night in pd.bdate_range("2027-04-26", "2027-05-14"):
        if not watchdog.is_trading_day(night.date()):
            continue
        spy = us_days("2027-04-12", night)
        prior = tracker.evaluate(led, {"A.T": stock.loc[:night]}, spy, prior)
        prior.attrs["date"] = str(night.date())
        if night <= pd.Timestamp("2027-05-13"):
            assert prior.held_5d.item() and prior.ungradable_5d.item() is None, night
    assert prior.ungradable_5d.item()


def test_repeat_calls_use_the_exchange_sessions():
    # entries 04-28 and 05-07: five NYSE sessions after 04-28 end 05-05, five Tokyo sessions 05-11. One bet in Tokyo.
    rows = pd.DataFrame([{"ticker": "A.T", "call": "Bullish", "entry_date": d} for d in ("2027-04-28", "2027-05-07")])
    assert len(tracker.once(rows, 5)) == 1
    us = rows.assign(ticker="AAA")
    assert len(tracker.once(us, 5)) == 2


@pytest.mark.parametrize("ticker,day,utc", [
    ("0700.HK", "2026-12-24", "2026-12-24 04:00"),   # HKEX half day, 12:00 Hong Kong
    ("BP.L", "2026-12-24", "2026-12-24 12:30"),      # London 12:30
    ("AAPL", "2026-11-27", "2026-11-27 18:00"),      # NYSE 13:00 New York
    ("7203.T", "2026-12-24", "2026-12-24 06:30"),    # a normal Tokyo day
])
def test_late_mark_uses_the_exchange_early_close(ticker, day, utc):
    assert tracker.entry_close_utc(ticker, day) == pd.Timestamp(utc, tz="UTC")


def test_an_unknown_early_close_time_gives_no_mark():
    assert tracker.entry_close_utc("MC.PA", "2026-12-24") is None


def test_us_early_closes_come_from_the_calendar_file_only():
    from scanner.paper import nyse_calendar
    assert not hasattr(nyse_calendar, "EARLY_CLOSES")
    assert watchdog.us_early_closes(2026) == {date(2026, 11, 27), date(2026, 12, 24)}
    assert watchdog.us_early_closes(2027) == {date(2027, 11, 26)}  # 2027-12-24 is a holiday, July 3 a Saturday


def test_watchdog_warns_sixty_days_before_a_calendar_ends():
    assert watchdog.calendar_warnings(date(2027, 10, 31)) == []
    warn = watchdog.calendar_warnings(date(2027, 11, 1))
    assert len(warn) == 17 and all("2027-12-31" in w for w in warn)
    rep = watchdog.build_report([date(2027, 11, 1)], pd.Timestamp("2027-11-02 12:00", tz="UTC").to_pydatetime())
    assert rep["calendars"] and rep["calendars"][0].startswith("The ")


@pytest.mark.parametrize("suffix", ["KS", "KQ"])
def test_korean_sessions_and_frozen_outcomes(suffix):
    ticker = "X." + suffix
    days = pd.bdate_range("2026-12-22", "2027-01-04")
    prices = pd.Series(100., days)
    prices.loc["2026-12-31"] = 200.
    prices.iloc[-1] = 90.
    spy = us_days(days[0], days[-1])
    call = ledger("Bullish", days[0], ticker=ticker)
    result = tracker.evaluate(call, {ticker: prices}, spy)
    assert result.entry_date.item() == "2026-12-23"
    assert result.alpha_5d.item() == pytest.approx(-.10)
    final = "could not be graded: no trading calendar for KRX"
    prior = result.assign(hit_5d=None, alpha_5d=None, ret_5d=None, ungradable_5d=final)
    frozen = tracker.evaluate(call, {ticker: prices}, spy, prior)
    assert frozen.ungradable_5d.item() == final and frozen.hit_5d.item() is None
    assert tracker.evaluate(call, {ticker: spy}, spy, result).alpha_5d.item() == pytest.approx(-.10)


@pytest.mark.parametrize("ticker", ["X.KS", "X.KQ"])
def test_korean_exam_sessions(ticker):
    assert tracker.entry_close_utc(ticker, "2026-11-19") == pd.Timestamp("2026-11-19T07:30Z")
    assert tracker.entry_close_utc(ticker, "2027-01-04") == pd.Timestamp("2027-01-04T06:30Z")
    assert calendars.is_session(ticker[-2:], date(2027, 11, 18))
    assert tracker.entry_close_utc(ticker, "2027-11-18") is None
