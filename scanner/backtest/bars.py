"""Daily bars for the backtester: check, cut, hash. Where they come from is source.py's business.

Shape: {ticker: [[date, open, high, low, close, volume], ...]}, the same as scanner.paper.bars_fetch.

The one way splits and dividends are handled: bars must ALREADY be adjusted for both, as the repo's
Yahoo download is (auto_adjust). Nothing here adjusts a price. A split that was not adjusted looks like
a crash or a jump overnight, so an open outside 0.45 to 2.2 times the previous close (the paper
simulator's limits) is refused until someone confirms with --real-jump that the move was real.
A 3 for 2 split is inside those limits and would not be caught.

Adjusted prices are rescaled by every later split and dividend, so the price LEVEL of an old bar holds
information from the future. Only ratios of prices are safe, and scanner.backtest.checks tests for that.
"""
from __future__ import annotations

import hashlib
import json
from datetime import date, timedelta

from scanner.backtest import config, sessions
from scanner.paper import bars_fetch
from scanner.paper.sim import RATIO_HI, RATIO_LO

TINY = 1e-6  # adjusted prices carry rounding noise, so highs and lows get this much slack


class DataError(ValueError):
    pass


def _check_row(ticker, row):
    day, o, h, lo, c, v = row
    if min(o, h, lo, c) <= 0:
        raise DataError(f"{ticker} {day}: a price is not above zero")
    if max(o, c, lo) > h * (1 + TINY) or min(o, c) < lo * (1 - TINY):
        raise DataError(f"{ticker} {day}: open or close is outside its high and low")
    if v < 0:
        raise DataError(f"{ticker} {day}: volume is below zero")


def _last_session(ticker, end, delisted) -> str:
    """The last day this name has to have bars for: the end, or the session before it was delisted."""
    if ticker not in delisted:
        return end
    left, price = delisted[ticker]
    if not 0 < price < float("inf"):
        raise DataError(f"{ticker}: the last price {price} is not above zero (for a share that ended worthless, state a very small one)")
    if left > end or not sessions.between(left, left):
        raise DataError(f"{ticker}: the delisting date {left} is not a session up to {end}")
    return (date.fromisoformat(left) - timedelta(days=1)).isoformat()


def check(bars: dict, end: str, real_jumps=frozenset(), delisted=None) -> dict:
    """Raise on bars that cannot be trusted. Returns {ticker: {first, last, bars, missing}}.

    A few missing sessions are allowed and listed, never filled in: the name cannot trade that day and
    is valued at its last close. A long run of them, or bars that stop early, is refused, because a
    holding would sit at a stale price and a delisting loss would never show. A name that really left is
    kept by stating ``delisted``, {ticker: (first session without it, dollars a share its holders got)}.
    """
    bars_fetch.validate_bars(bars)
    report = {}
    for ticker in sorted(bars):
        rows = bars[ticker]
        have = {r[0] for r in rows}
        stop = _last_session(ticker, end, delisted or {})
        expected = sessions.between(rows[0][0], stop)
        closed = sorted(have - set(expected))
        if closed:
            raise DataError(f"{ticker} {closed[0]}: a bar on a day the NYSE was closed, or after {stop}")
        missing, run = [], 0
        for d in expected:
            run = 0 if d in have else run + 1
            if run:
                missing.append(d)
            if run > config.MAX_MISSING_RUN:
                raise DataError(f"{ticker}: no bars for {run} sessions in a row up to {d}. If it was delisted, state "
                                f"when and at what price with --delisted {ticker}:DATE:PRICE")
        prev = None
        for r in rows:
            _check_row(ticker, r)
            if prev and not RATIO_LO <= r[1] / prev[4] <= RATIO_HI and (ticker, r[0]) not in real_jumps:
                raise DataError(
                    f"{ticker} {r[0]}: opened at {r[1] / prev[4]:.2f} times the last close, which looks like a "
                    f"split that was not adjusted. If the move was real, pass --real-jump {ticker}:{r[0]}. "
                    "Do not drop the name to get past this, that would hide a crash.")
            prev = r
        report[ticker] = {"first": rows[0][0], "last": rows[-1][0], "bars": len(rows), "missing": missing}
    return report


def sha256(bars: dict) -> str:
    text = json.dumps({t: [list(r) for r in bars[t]] for t in sorted(bars)}, separators=(",", ":"))
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def cut(bars: dict, start: str, end: str) -> dict:
    """The bars dated start to end, both included. A name with none left is dropped."""
    out = {t: [r for r in rows if start <= r[0] <= end] for t, rows in bars.items()}
    return {t: rows for t, rows in out.items() if rows}
