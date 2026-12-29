"""Ways a track record or a backtest can flatter itself, each shown on a tiny made-up data set.

No pandas here, so these run anywhere. tests/test_bias_tracker.py checks the same rules through tracker.scorecard.
"""
import json
from datetime import date, timedelta

import pytest

from scanner import record
from scanner.paper import nyse_calendar, sim


def day_after(d, n):
    """Plain weekdays, enough for made-up dates."""
    x = date.fromisoformat(d)
    while n:
        x += timedelta(days=1)
        n -= x.weekday() < 5
    return x.isoformat()


def weekdays(start, n):
    out, x = [], date.fromisoformat(start)
    while len(out) < n:
        if x.weekday() < 5:
            out.append(x.isoformat())
        x += timedelta(days=1)
    return out


# ---- repeats of one bet are not new evidence --------------------------------------------------------------------
def test_a_name_called_every_day_counts_once_per_window():
    # One stock called Bullish on 28 sessions in a row (like ABAT on the swing lens in data/picks.csv) and graded
    # over 20 days. Its 20 day windows overlap, so the 28 grades are about one and a half results, not 28.
    days = weekdays("2026-11-02", 28)
    calls = [{"ticker": "ABC", "call": "Bullish", "entry_date": d} for d in days]
    kept = record.independent(calls, 20, day_after)
    assert kept == [0, 20]


def test_direction_and_ticker_are_separate_bets_and_order_does_not_matter():
    calls = [{"ticker": "ABC", "call": "Bullish", "entry_date": "2026-11-03"},
             {"ticker": "ABC", "call": "Bearish", "entry_date": "2026-11-03"},
             {"ticker": "XYZ", "call": "Bullish", "entry_date": "2026-11-03"},
             {"ticker": "ABC", "call": "Bullish", "entry_date": "2026-11-02"},
             {"ticker": "ABC", "call": "Bullish", "entry_date": "2026-11-09"}]  # 5 sessions after 11-02: free again
    assert record.independent(calls, 5, day_after) == [1, 2, 3, 4]


def test_repeated_calls_make_the_interval_look_far_too_sure():
    # Made-up record: one name called Bullish 20 days running during a single 20% run-up (20 wins), plus ten other
    # names called once each, 5 wins. Counted as 30 calls the interval sits well above a coin flip.
    calls = [{"ticker": "RUN", "call": "Bullish", "entry_date": d, "hit": True} for d in weekdays("2026-11-02", 20)]
    calls += [{"ticker": f"N{i}", "call": "Bullish", "entry_date": "2026-11-02", "hit": i < 5} for i in range(10)]
    naive = record.wilson(sum(c["hit"] for c in calls), len(calls))
    assert naive[0] > 0.6  # 25 of 30, 95% range about 66% to 93%: looks like skill
    kept = [calls[i] for i in record.independent(calls, 20, day_after)]
    lo, hi = record.wilson(sum(c["hit"] for c in kept), len(kept))
    assert len(kept) == 11 and lo < 0.5 < hi  # 6 of 11: no evidence either way


# ---- a win has to pay for the trade -----------------------------------------------------------------------------
def test_beating_spy_by_less_than_the_round_trip_cost_is_not_a_win():
    # Made-up: a Bullish call returns 1.2% while SPY returns 1.0%. Gross it beat SPY by 0.2 point, but buying and
    # selling at 15 basis points a side costs 0.3 point, so the trade lost to holding SPY.
    assert record.ROUND_TRIP_COST == pytest.approx(0.003)
    assert record.is_hit(0.012 - 0.010) is False
    assert record.is_hit(0.0031) is True
    assert record.is_hit(-0.01) is False


# ---- paper book: a crash must not be refunded -------------------------------------------------------------------
SESS = nyse_calendar.sessions("2026-01-05", 15)


def test_a_sixty_percent_gap_down_loses_money():
    bars = {"T": [(SESS[0], 100, 101, 99.5, 100.5), (SESS[1], 40, 41, 39, 40)]
            + [(d, 40, 40, 40, 40) for d in SESS[2:]]}
    rows = []
    for i, d in enumerate(SESS):
        plan = [{"ticker": "T", "decided_at": "2026-01-02T20:00:00Z", "atr": 2.0, "market_cap": 1e11,
                 "dollar_adv": 1e8}] if i == 0 else []
        rows += sim.advance("A", d, d + "T14:30:00Z", plan, bars, SESS, rows, start_equity=100000.0)
    fill = json.loads(next(r for r in rows if r["event"] == "FILL")["payload"])
    # 19 shares bought at 100.05: holding them through a gap to 40 loses about 19 * 60 = $1,140
    assert sim.equity(rows, bars, 100000.0, "A", SESS[-1]) < 100000.0 - 0.5 * fill["shares"] * fill["entry_price"]

