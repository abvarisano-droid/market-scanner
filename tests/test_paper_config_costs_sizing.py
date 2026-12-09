"""Tests for scanner.paper config, costs and sizing (property style with fixed seeds)."""
import random

import pytest

from scanner.paper import config
from scanner.paper.costs import apply_cost, cost_bps, is_liquid
from scanner.paper.sizing import equal_weight_notional, quarter_kelly_fraction

SEED = 20261209
CASES = 300


def test_config_values():
    assert config.SESSIONS == 60
    assert config.MAX_NEW_PER_SESSION == 10
    assert config.WEIGHT == 0.02
    assert config.MAX_HOLD == 5
    assert config.STOP_ATR == 1.5
    assert config.TARGET_ATR == 3.0
    assert config.START_EQUITY == 100000.0
    assert config.GROSS_CAP == 1.0
    assert config.COST_BPS_LIQUID == 5.0
    assert config.COST_BPS_OTHER == 15.0
    assert config.LIQUID_MIN_MARKET_CAP == 1e10
    assert config.LIQUID_MIN_DOLLAR_ADV == 2e7
    assert config.JOURNAL_PATH == "data/paper/journal.csv"
    assert config.EVENTS == (
        "GENESIS", "DECISION", "SKIP", "FILL", "EXIT",
        "VOID", "VERSION", "LESSON", "INTERVENTION",
    )


def test_liquid_when_both_thresholds_met_exactly():
    assert is_liquid(1e10, 2e7) is True


def test_not_liquid_when_market_cap_just_below_threshold():
    assert is_liquid(1e10 - 1, 2e7) is False


def test_not_liquid_when_dollar_adv_just_below_threshold():
    assert is_liquid(1e10, 2e7 - 1) is False


def test_not_liquid_when_either_value_is_none():
    assert is_liquid(None, 5e7) is False
    assert is_liquid(5e10, None) is False
    assert is_liquid(None, None) is False


def test_cost_bps_liquid_and_other():
    assert cost_bps(1e10, 2e7) == 5.0
    assert cost_bps(1e9, 1e6) == 15.0
    assert cost_bps(None, None) == 15.0


def test_buy_costs_raise_price_and_sell_costs_lower_price():
    assert apply_cost(100.0, "buy", 5.0) == pytest.approx(100.05)
    assert apply_cost(100.0, "sell", 5.0) == pytest.approx(99.95)


def test_round_trip_always_loses_money_for_trader():
    rng = random.Random(SEED)
    for _ in range(CASES):
        price = rng.uniform(0.5, 1000.0)
        bps = rng.choice([5.0, 15.0, rng.uniform(0.0, 50.0)])
        bought = apply_cost(price, "buy", bps)
        sold = apply_cost(bought, "sell", bps)
        assert bought >= price
        assert sold <= price


def test_kelly_zero_when_no_edge():
    # With b = 2, edge is p*2 - (1-p) <= 0 for p <= 1/3.
    assert quarter_kelly_fraction(0.0) == 0.0
    assert quarter_kelly_fraction(1 / 3) == pytest.approx(0.0, abs=1e-12)
    assert quarter_kelly_fraction(0.2) == 0.0


def test_kelly_positive_with_edge():
    assert quarter_kelly_fraction(0.5) == pytest.approx(0.0625)


def test_kelly_monotonic_in_p_and_never_negative_or_above_cap():
    rng = random.Random(SEED)
    cap = 0.02 * 5
    values = [(p, quarter_kelly_fraction(p)) for p in (rng.random() for _ in range(CASES))]
    values.sort()
    for p, f in values:
        assert 0.0 <= f <= cap
    for (_, lo), (_, hi) in zip(values, values[1:]):
        assert lo <= hi


def test_kelly_clipped_at_cap_for_certain_win():
    assert quarter_kelly_fraction(1.0) == pytest.approx(0.1)


def test_equal_weight_is_two_percent_of_equity():
    rng = random.Random(SEED)
    for _ in range(CASES):
        equity = rng.uniform(1.0, 1e7)
        assert equal_weight_notional(equity) == pytest.approx(equity * 0.02)
    assert equal_weight_notional(100000.0) == pytest.approx(2000.0)
