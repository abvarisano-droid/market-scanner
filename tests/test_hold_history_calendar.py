from datetime import date

from scripts.audit_hold_history import windows


def test_history_detects_market_wide_gap_without_borrowing_holiday():
    entry = date(2026, 12, 23)
    end = date(2027, 1, 4)
    rows = [dict(i=0, ticker="X.KS", entry=entry), dict(i=1, ticker="X.SZ", entry=entry)]
    # All charts lack December 29. A peer has an impossible December 31 close.
    dates = {entry, date(2026, 12, 24), date(2026, 12, 28), date(2026, 12, 30), end}
    bars = {"X.KS": dates, "Y.KS": dates | {date(2026, 12, 31)}, "X.SZ": dates | {date(2026, 12, 31)}}
    assert list(windows(rows, bars, end)) == [(0, "5d", end, True, True)]
