from datetime import date, timedelta

import pytest
from hypothesis import given, settings, strategies as st

from scanner.paper import config, nyse_calendar as cal

HOLIDAYS_2026 = ["2026-01-01", "2026-01-19", "2026-02-16", "2026-04-03", "2026-05-25", "2026-06-19",
                 "2026-07-03", "2026-09-07", "2026-11-26", "2026-12-25"]
HOLIDAYS_2027 = ["2027-01-01", "2027-01-18", "2027-02-15", "2027-03-26", "2027-05-31", "2027-06-18",
                 "2027-07-05", "2027-09-06", "2027-11-25", "2027-12-24"]
EARLY = ["2026-11-27", "2026-12-24", "2027-11-26"]
FIRST, LAST = date(2026, 1, 1), date(2027, 12, 31)


def _days():
    return st.integers(0, (LAST - FIRST).days).map(lambda n: FIRST + timedelta(days=n))


def test_holidays_match_the_watchdog_calendar():
    from scanner import watchdog
    ours = {d.isoformat() for d in cal.HOLIDAYS if d.weekday() < 5}
    theirs = {d.isoformat() for y in (2026, 2027) for d in watchdog.us_market_holidays(y)}
    # an early close is a session here and a trading day there, so neither list holds it
    assert not ours & set(EARLY) and not theirs & set(EARLY)
    assert ours == theirs, (sorted(ours - theirs), sorted(theirs - ours))


@pytest.mark.parametrize("d", HOLIDAYS_2026 + HOLIDAYS_2027)
def test_listed_holidays_are_not_sessions(d):
    assert not cal.is_session(d)


@pytest.mark.parametrize("d", ["2026-01-02", "2026-07-02", "2026-12-31", "2027-12-31", "2027-12-23"])
def test_ordinary_weekdays_are_sessions(d):
    assert cal.is_session(d)


def test_weekends_are_not_sessions():
    assert not cal.is_session("2026-12-05") and not cal.is_session("2026-12-06")


def test_early_closes_are_sessions_with_a_short_day():
    for d in EARLY:
        assert cal.is_session(d) and cal.is_early_close(d)
    assert not cal.is_early_close("2026-12-08")
    assert not cal.is_early_close("2026-12-25")  # a holiday is not an early close


@pytest.mark.parametrize("d", ["2025-12-31", "2028-01-01"])
def test_dates_outside_the_table_raise(d):
    for fn in (cal.is_session, cal.is_early_close, cal.next_session):
        with pytest.raises(ValueError):
            fn(d)


def test_next_session_is_strictly_after_and_skips_weekend_and_holiday():
    assert cal.next_session("2026-12-08") == "2026-12-09"
    assert cal.next_session("2026-12-04") == "2026-12-07"      # Friday to Monday
    assert cal.next_session("2026-11-26") == "2026-11-27"      # holiday input, next day open
    assert cal.next_session("2026-12-24") == "2026-12-28"      # Christmas Friday and weekend skipped
    assert cal.next_session("2026-07-02") == "2026-07-06"      # July 3 observed holiday


def test_next_session_past_the_table_raises():
    with pytest.raises(ValueError):
        cal.next_session("2027-12-31")


def test_sessions_returns_n_consecutive_sessions_from_on_or_after_start():
    assert cal.sessions("2026-12-05", 3) == ["2026-12-07", "2026-12-08", "2026-12-09"]
    assert cal.sessions("2026-12-07", 1) == ["2026-12-07"]
    assert cal.sessions("2026-12-07", 0) == []


def test_sixty_sessions_from_december_skip_the_holidays():
    out = cal.sessions("2026-12-01", config.SESSIONS)
    assert len(out) == len(set(out)) == 60
    for hol in ("2026-12-25", "2027-01-01", "2027-01-18"):
        assert hol not in out
    assert out == sorted(out)
    assert all(cal.is_session(d) for d in out)


def test_a_five_session_hold_from_the_24th_ends_past_thanksgiving():
    assert cal.add_sessions("2026-11-24", config.MAX_HOLD) == "2026-12-02"
    assert cal.add_sessions("2026-11-24", config.MAX_HOLD) > "2026-11-26"
    assert "2026-11-26" not in cal.sessions("2026-11-24", config.MAX_HOLD + 1)


def test_add_sessions_zero_and_negative():
    assert cal.add_sessions("2026-12-08", 0) == "2026-12-08"
    assert cal.add_sessions("2026-12-09", -1) == "2026-12-08"
    assert cal.add_sessions("2026-12-28", -1) == "2026-12-24"


def test_add_sessions_from_a_non_session_zero_raises():
    with pytest.raises(ValueError):
        cal.add_sessions("2026-12-25", 0)


@settings(max_examples=200, deadline=None)
@given(_days())
def test_property_next_session_is_a_weekday_non_holiday_after_d(d):
    if d >= LAST:
        return
    n = date.fromisoformat(cal.next_session(d))
    assert n > d
    assert n.weekday() < 5
    assert cal.is_session(n)
    assert n.isoformat() not in HOLIDAYS_2026 + HOLIDAYS_2027
    # nothing skipped: every day strictly between is a non-session
    k = d + timedelta(days=1)
    while k < n:
        assert not cal.is_session(k)
        k += timedelta(days=1)


@settings(max_examples=200, deadline=None)
@given(_days(), _days())
def test_property_next_session_is_monotonic(a, b):
    if a >= LAST or b >= LAST:
        return
    lo, hi = sorted((a, b))
    assert cal.next_session(lo) <= cal.next_session(hi)


@settings(max_examples=100, deadline=None)
@given(_days(), st.integers(1, 30))
def test_property_sessions_are_all_sessions_sorted_and_distinct(d, n):
    try:
        out = cal.sessions(d, n)
    except ValueError:
        return  # ran past the table
    assert len(out) == len(set(out)) == n
    assert out == sorted(out)
    assert all(cal.is_session(x) for x in out)
    assert all(date.fromisoformat(x).weekday() < 5 for x in out)
