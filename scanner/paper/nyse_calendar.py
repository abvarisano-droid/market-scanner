"""NYSE session calendar for the paper run: a hand-written holiday table, early closes from the calendar file.

Covers 2026-01-01 to 2027-12-31. Any date outside that range raises ValueError, because the table
cannot say whether it is a session. Dates are ISO strings (a ``datetime.date`` is also accepted) and
every function returns ISO strings.

Full-day holidays follow the NYSE rules: a holiday on a Saturday is observed the Friday before, one on
a Sunday the Monday after, and Good Friday is closed. Early closes come from
data/calendars/nyse.csv (scanner.calendars), the one list of them.
"""
from __future__ import annotations

from datetime import date, timedelta

from scanner import calendars  # early closes: data/calendars/nyse.csv, the only list

FIRST = date(2026, 1, 1)
LAST = date(2027, 12, 31)

HOLIDAYS = frozenset(date.fromisoformat(d) for d in (
    "2026-01-01", "2026-01-19", "2026-02-16", "2026-04-03", "2026-05-25", "2026-06-19",
    "2026-07-03", "2026-09-07", "2026-11-26", "2026-12-25",
    "2027-01-01", "2027-01-18", "2027-02-15", "2027-03-26", "2027-05-31", "2027-06-18",
    "2027-07-05", "2027-09-06", "2027-11-25", "2027-12-24",
))


def _d(value) -> date:
    d = value if isinstance(value, date) else date.fromisoformat(value)
    if not FIRST <= d <= LAST:
        raise ValueError(f"{d.isoformat()} is outside the calendar table {FIRST} to {LAST}")
    return d


def _open(d: date) -> bool:
    return d.weekday() < 5 and d not in HOLIDAYS


def is_session(d) -> bool:
    return _open(_d(d))


def is_early_close(d) -> bool:
    d = _d(d)
    return _open(d) and calendars.early_close("", d) is not None


def next_session(d) -> str:
    """The first session strictly after d."""
    x = _d(d) + timedelta(days=1)
    while True:
        if x > LAST:
            raise ValueError(f"no session after {LAST} in the calendar table")
        if _open(x):
            return x.isoformat()
        x += timedelta(days=1)


def _prev_session(d: date) -> date:
    x = d - timedelta(days=1)
    while True:
        if x < FIRST:
            raise ValueError(f"no session before {FIRST} in the calendar table")
        if _open(x):
            return x
        x -= timedelta(days=1)


def sessions(start, n: int) -> list[str]:
    """n consecutive session dates starting at the first session on or after start."""
    x = _d(start)
    out = []
    while len(out) < n:
        if x > LAST:
            raise ValueError(f"fewer than {n} sessions from {start} before {LAST}")
        if _open(x):
            out.append(x.isoformat())
        x += timedelta(days=1)
    return out


def add_sessions(d, k: int) -> str:
    """The session k sessions after d (before d for negative k). d itself must be a session."""
    x = _d(d)
    if not _open(x):
        raise ValueError(f"{x.isoformat()} is not a session")
    for _ in range(abs(k)):
        x = date.fromisoformat(next_session(x)) if k > 0 else _prev_session(x)
    return x.isoformat()
