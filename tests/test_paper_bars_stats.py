from datetime import date, timedelta

import pytest
from hypothesis import given, settings, strategies as st

from scanner.paper import bars_stats as bs, config


def _d(i):
    return (date(2026, 1, 5) + timedelta(days=i)).isoformat()


def flat_bars(n, half=1.0, close=10.0, vol=1_000_000):
    return [(_d(i), close, close + half, close - half, close, vol) for i in range(n)]


def true_ranges(bars):
    out, prev = [], None
    for _, _, h, l, c, *_ in bars:
        out.append(h - l if prev is None else max(h - l, abs(h - prev), abs(l - prev)))
        prev = c
    return out


def test_unsorted_or_duplicate_dates_give_none():
    ok = flat_bars(30)
    swapped = ok[:10] + [ok[11], ok[10]] + ok[12:]
    dup = ok[:10] + [ok[10]] + ok[10:]
    for bad in (swapped, dup):
        assert bs.wilder_atr(bad) is None
        assert bs.dollar_adv(bad) is None
    assert bs.wilder_atr(ok) is not None and bs.dollar_adv(ok) is not None


def test_disorder_after_as_of_is_ignored():
    ok = flat_bars(30)
    bad_tail = ok[:20] + [ok[21], ok[20]] + ok[22:]
    assert bs.wilder_atr(bad_tail, as_of=ok[19][0]) == bs.wilder_atr(ok, as_of=ok[19][0])
    assert bs.dollar_adv(bad_tail, as_of=ok[19][0]) == bs.dollar_adv(ok, as_of=ok[19][0])


# ---- wilder_atr: hand computed ----

def test_atr_seed_is_the_mean_of_the_first_fourteen_true_ranges():
    assert bs.wilder_atr(flat_bars(14 + 1)) == pytest.approx(2.0)
    assert bs.wilder_atr(flat_bars(14)) is None  # 14 bars is one short


def test_atr_hand_computed_gap_bar_then_smoothing():
    bars = flat_bars(14)  # 14 true ranges of 2, seed ATR 2
    # bar 15 gaps up: prev close 10, high 16, low 15 -> TR = max(1, 6, 5) = 6
    bars.append((_d(14), 15.0, 16.0, 15.0, 15.5, 1_000_000))
    atr15 = (2.0 * 13 + 6.0) / 14
    assert bs.wilder_atr(bars) == pytest.approx(atr15)
    assert atr15 == pytest.approx(32 / 14)
    # bar 16: prev close 15.5, high 15, low 14 -> TR = max(1, 0.5, 1.5) = 1.5
    bars.append((_d(15), 15.0, 15.0, 14.0, 14.5, 1_000_000))
    assert bs.wilder_atr(bars) == pytest.approx((atr15 * 13 + 1.5) / 14)


def test_first_true_range_has_no_previous_close():
    bars = [("2026-01-05", 10, 20, 10, 15)] + [(_d(i), 15, 16, 14, 15) for i in range(1, 14)]
    # TR0 = 10 (h-l), then 13 TRs of 2 -> seed (10 + 26) / 14, plus one more bar
    bars.append((_d(14), 15, 16, 14, 15))
    seed = (10 + 13 * 2) / 14
    assert bs.wilder_atr(bars) == pytest.approx((seed * 13 + 2) / 14)


def test_atr_accepts_bars_without_volume_and_lists():
    bars = [list(b[:5]) for b in flat_bars(20)]
    assert bs.wilder_atr(bars) == pytest.approx(2.0)


def test_atr_none_for_bad_bars():
    assert bs.wilder_atr([]) is None
    assert bs.wilder_atr(None) is None
    bad = flat_bars(20)
    bad[5] = (bad[5][0], 10.0, float("nan"), 9.0, 10.0, 1)
    assert bs.wilder_atr(bad) is None
    bad[5] = (bad[5][0], 10.0, 9.0, 11.0, 10.0, 1)  # high below low
    assert bs.wilder_atr(bad) is None
    bad[5] = (bad[5][0], 10.0, 11.0, 9.0, None, 1)
    assert bs.wilder_atr(bad) is None


def test_atr_as_of_ignores_later_bars():
    bars = flat_bars(30)
    bars[-1] = (bars[-1][0], 10, 50, 1, 10, 1)  # a wild last bar
    assert bs.wilder_atr(bars, as_of=bars[-2][0]) == pytest.approx(2.0)
    assert bs.wilder_atr(bars, as_of=_d(13)) is None  # only 14 bars up to as_of
    assert bs.wilder_atr(bars, as_of=_d(14)) == pytest.approx(2.0)


# ---- wilder_atr: properties ----

@st.composite
def bar_series(draw, min_n=15, max_n=60):
    n = draw(st.integers(min_n, max_n))
    close = draw(st.floats(5, 500))
    out = []
    for i in range(n):
        up = draw(st.floats(0.01, 20))
        down = draw(st.floats(0.01, 20))
        close = max(0.5, close + draw(st.floats(-5, 5)))
        out.append((_d(i), close, close + up, max(0.001, close - down), close, draw(st.integers(1, 10**7))))
    return out


@settings(max_examples=150, deadline=None)
@given(bar_series())
def test_property_atr_positive_and_within_true_range_bounds(bars):
    atr = bs.wilder_atr(bars)
    trs = true_ranges(bars)
    assert atr is not None and atr > 0
    assert min(trs) * (1 - 1e-9) <= atr <= max(trs) * (1 + 1e-9)


@settings(max_examples=100, deadline=None)
@given(bar_series(), st.integers(1, 10), st.floats(0.5, 50))
def test_property_future_bars_after_as_of_do_not_change_atr(bars, extra, hi):
    as_of = bars[-1][0]
    before = bs.wilder_atr(bars, as_of=as_of)
    more = bars + [(_d(len(bars) + i), 10, 10 + hi, 1, 10, 5) for i in range(extra)]
    assert bs.wilder_atr(more, as_of=as_of) == before


@settings(max_examples=100, deadline=None)
@given(bar_series(), st.floats(0.1, 100))
def test_property_scaling_prices_scales_atr(bars, k):
    scaled = [(b[0], *(x * k for x in b[1:5]), b[5]) for b in bars]
    assert bs.wilder_atr(scaled) == pytest.approx(bs.wilder_atr(bars) * k, rel=1e-9)


# ---- dollar_adv ----

def test_dollar_adv_is_mean_of_close_times_volume_over_last_twenty():
    bars = [(_d(i), 1, 1, 1, 1, 1) for i in range(5)] + [(_d(5 + i), 9, 11, 9, 10.0, 2_000_000) for i in range(20)]
    assert bs.dollar_adv(bars) == pytest.approx(2e7)  # the 5 early junk bars are outside the window


def test_dollar_adv_boundary_values():
    assert bs.dollar_adv(flat_bars(20, close=10.0, vol=2_000_000)) == pytest.approx(config.LIQUID_MIN_DOLLAR_ADV)
    assert bs.dollar_adv(flat_bars(19)) is None


def test_dollar_adv_none_when_volume_missing_or_bad():
    assert bs.dollar_adv([b[:5] for b in flat_bars(25)]) is None
    bars = flat_bars(25)
    bars[-3] = bars[-3][:5] + (None,)
    assert bs.dollar_adv(bars) is None
    bars[-3] = bars[-3][:5] + (float("inf"),)
    assert bs.dollar_adv(bars) is None
    assert bs.dollar_adv(None) is None


def test_dollar_adv_bad_bar_outside_the_window_is_ignored():
    bars = flat_bars(25)
    bars[0] = bars[0][:5] + (None,)
    assert bs.dollar_adv(bars) == pytest.approx(10.0 * 1_000_000)


def test_dollar_adv_as_of_ignores_later_bars():
    bars = flat_bars(30, vol=1_000_000)
    bars[-1] = bars[-1][:5] + (10**9,)
    assert bs.dollar_adv(bars, as_of=bars[-2][0]) == pytest.approx(1e7)
    assert bs.dollar_adv(bars, as_of=_d(18)) is None


@settings(max_examples=100, deadline=None)
@given(bar_series(min_n=20), st.integers(1, 5))
def test_property_future_bars_after_as_of_do_not_change_adv(bars, extra):
    as_of = bars[-1][0]
    more = bars + [(_d(len(bars) + i), 10, 11, 9, 10, 10**8) for i in range(extra)]
    assert bs.dollar_adv(more, as_of=as_of) == bs.dollar_adv(bars, as_of=as_of)


@settings(max_examples=100, deadline=None)
@given(bar_series(min_n=20))
def test_property_adv_between_min_and_max_daily_dollar_volume(bars):
    vals = [b[4] * b[5] for b in bars[-20:]]
    adv = bs.dollar_adv(bars)
    assert min(vals) * (1 - 1e-9) <= adv <= max(vals) * (1 + 1e-9)
