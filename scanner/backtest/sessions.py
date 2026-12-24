"""NYSE sessions from 2000 to 2027.

The paper trader's hand-written table (scanner.paper.nyse_calendar) covers 2026 and 2027 only and stays
the authority for those years. Earlier years come from the NYSE holiday rules plus the list of one-off
closures below. The tests check the rules against the table for every day the table covers.
"""
from __future__ import annotations

from datetime import date, timedelta

from scanner.paper import nyse_calendar

FIRST = date(2000, 1, 1)
LAST = nyse_calendar.LAST

SPECIAL_CLOSURES = frozenset(date.fromisoformat(d) for d in (
    "2001-09-11", "2001-09-12", "2001-09-13", "2001-09-14",  # attacks of September 11
    "2004-06-11", "2007-01-02", "2018-12-05", "2025-01-09",  # days of mourning: Reagan, Ford, Bush, Carter
    "2012-10-29", "2012-10-30",                              # Hurricane Sandy
))


def _easter(y: int) -> date:
    """Gregorian Easter Sunday (anonymous algorithm)."""
    a, b, c = y % 19, y // 100, y % 100
    d, e = b // 4, b % 4
    g = (8 * b + 13) // 25
    h = (19 * a + b - d - g + 15) % 30
    i, k = c // 4, c % 4
    m = (32 + 2 * e + 2 * i - h - k) % 7
    n = (a + 11 * h + 22 * m) // 451
    month, day = divmod(h + m - 7 * n + 114, 31)
    return date(y, month, day + 1)


def _nth_monday(y, month, n):
    d = date(y, month, 1)
    return d + timedelta(days=(7 - d.weekday()) % 7 + 7 * (n - 1))


def _holidays(y: int) -> set:
    fixed = [date(y, 7, 4), date(y, 12, 25)] + ([date(y, 6, 19)] if y >= 2022 else [])
    out = {d - timedelta(days=1) if d.weekday() == 5 else d + timedelta(days=1) if d.weekday() == 6 else d
           for d in fixed}
    new_year = date(y, 1, 1)  # on a Saturday it is not moved to Friday, unlike the others
    out.add(new_year + timedelta(days=1) if new_year.weekday() == 6 else new_year)
    last_may = date(y, 5, 31)
    thanksgiving = date(y, 11, 1) + timedelta(days=(3 - date(y, 11, 1).weekday()) % 7 + 21)
    out |= {_nth_monday(y, 1, 3), _nth_monday(y, 2, 3), _easter(y) - timedelta(days=2),
            last_may - timedelta(days=last_may.weekday()), _nth_monday(y, 9, 1), thanksgiving}
    return out


_BY_YEAR = {y: _holidays(y) for y in range(FIRST.year, LAST.year + 1)}


def rule_open(d: date) -> bool:
    return d.weekday() < 5 and d not in _BY_YEAR[d.year] and d not in SPECIAL_CLOSURES


def between(start: str, end: str) -> list[str]:
    """Every session from start to end, both included, as ISO strings."""
    x, last = date.fromisoformat(start), date.fromisoformat(end)
    if x < FIRST or last > LAST:
        raise ValueError(f"{start} to {end} is outside the calendar, {FIRST} to {LAST}")
    out = []
    while x <= last:
        if nyse_calendar.is_session(x) if x >= nyse_calendar.FIRST else rule_open(x):
            out.append(x.isoformat())
        x += timedelta(days=1)
    return out
