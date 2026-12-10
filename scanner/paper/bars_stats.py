"""Real-bar statistics for the shortlist: Wilder ATR and 20 day dollar volume.

Pure code. A bar is a sequence (date, open, high, low, close[, volume]) with ISO dates, sorted
ascending, the same shape sim.py uses. Only bars dated on or before ``as_of`` are read, so a
later bar can never leak into a decision made on an earlier date.
"""
from __future__ import annotations

import math


def _num(v):
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v):
        return None
    return float(v)


def _upto(bars, as_of):
    if not bars:
        return []
    return [b for b in bars if as_of is None or str(b[0]) <= as_of]


def _ascending(rows):
    dates = [str(b[0]) for b in rows]
    return all(x < y for x, y in zip(dates, dates[1:]))


def wilder_atr(bars, period: int = 14, as_of: str | None = None):
    """Wilder ATR of the bars up to ``as_of``, or None.

    True range is max(h-l, |h-prev_close|, |l-prev_close|); the first bar has no previous close so
    its true range is h-l. The ATR is seeded with the simple mean of the first ``period`` true
    ranges, then atr = (prev * (period - 1) + tr) / period. None with fewer than period + 1 bars or
    any non-finite, non-positive or inverted (high below low) bar.
    """
    rows = _upto(bars, as_of)
    if len(rows) < period + 1 or not _ascending(rows):
        return None
    trs, prev = [], None
    for b in rows:
        if len(b) < 5:
            return None
        h, l, c = _num(b[2]), _num(b[3]), _num(b[4])
        if h is None or l is None or c is None or l <= 0 or h < l:
            return None
        trs.append(h - l if prev is None else max(h - l, abs(h - prev), abs(l - prev)))
        prev = c
    atr = sum(trs[:period]) / period
    for tr in trs[period:]:
        atr = (atr * (period - 1) + tr) / period
    return atr


def dollar_adv(bars, n: int = 20, as_of: str | None = None):
    """Mean of close * volume over the last ``n`` bars up to ``as_of``, or None.

    None with fewer than n bars or when any of those bars has a missing or non-finite close or volume.
    """
    rows = _upto(bars, as_of)
    if len(rows) < n or not _ascending(rows):
        return None
    vals = []
    for b in rows[-n:]:
        c = _num(b[4]) if len(b) > 4 else None
        v = _num(b[5]) if len(b) > 5 else None
        if c is None or v is None or c <= 0 or v < 0:
            return None
        vals.append(c * v)
    return sum(vals) / n
