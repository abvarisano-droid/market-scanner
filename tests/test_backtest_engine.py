"""Backtester engine: what a rule can see, when it fills, what it pays, and the look-ahead checks."""
import math
import random

import pytest

from scanner.backtest import baselines, checks, engine, metrics, sessions
from scanner.backtest.made_up import made_up

DAYS = sessions.between("2015-01-02", "2015-01-08")  # Fri, Mon, Tue, Wed, Thu


def bar(day, o, c):
    return [day, float(o), float(max(o, c)), float(min(o, c)), float(c), 1000.0]


def two_names():
    aaa = [bar(d, o, c) for d, o, c in zip(DAYS, (100, 100, 110, 90, 95), (100, 110, 99, 95, 95))]
    bbb = [bar(d, 50, 50) for d in DAYS]
    return {"AAA": aaa, "BBB": bbb}


def run(bars, names, days, rule):
    bars = engine.freeze(bars)
    return engine.execute(engine.Market(bars, names, days), engine.decide(bars, names, days, rule))


def hold_aaa_until_the_third_close(day, history):
    return ["AAA"] if day < DAYS[2] else []


# ---- fills, costs, drawdown by hand -------------------------------------------
def test_hand_computed_fills_costs_and_drawdown():
    """$100,000, two names, so one slot is $50,000. Decide Friday, buy Monday's open 100 at 100.15 (15 bps):
    50,000 / 100.15 = 499.251123 shares. Decide Tuesday to leave, sell Wednesday's open 90 at 89.865."""
    r = run(two_names(), ["AAA", "BBB"], DAYS, hold_aaa_until_the_third_close)
    buy, sell = r.trades
    assert (buy["side"], buy["decided"], buy["filled"]) == ("buy", "2015-01-02", "2015-01-05")
    assert buy["price"] == pytest.approx(100.15) and buy["shares"] == pytest.approx(499.251123, abs=1e-6)
    assert (sell["side"], sell["decided"], sell["filled"]) == ("sell", "2015-01-06", "2015-01-07")
    assert sell["price"] == pytest.approx(89.865)
    assert r.equity == pytest.approx([100000, 104917.6236, 99425.8612, 94865.2022, 94865.2022], abs=1e-3)
    m = metrics.summary(r)
    assert m["costs_paid"] == pytest.approx(74.8877 + 67.3989, abs=1e-3)
    assert m["worst_drawdown"] == pytest.approx(-0.0958125, abs=1e-6)
    assert m["total_return"] == pytest.approx(-0.05134798, abs=1e-7)
    assert (m["trades"], m["round_trips"]) == (2, 1)
    assert m["days_in_market"] == pytest.approx(2 / 4)  # held at the close of 2 of the 4 days it could be


def test_twice_the_cost_doubles_the_gap_to_the_open_on_both_sides():
    bars, names = engine.freeze(two_names()), ["AAA", "BBB"]
    targets = engine.decide(bars, names, DAYS, hold_aaa_until_the_third_close)
    r = engine.execute(engine.Market(bars, names, DAYS), targets, cost_multiple=2)
    assert [t["price"] for t in r.trades] == pytest.approx([100.30, 90 * 0.997])


def test_the_engine_agrees_with_a_separate_pandas_version_of_the_same_rule():
    """One name, hold above its 20 day average, written a second time as column arithmetic: the day it is bought
    earns close / (open + cost), a held day close / last close, the day it is sold (open - cost) / last close."""
    import pandas as pd
    from scanner.backtest import rules
    days = sessions.between("2015-01-02", "2018-12-31")
    bars = made_up(["A"], days[0], days[-1], seed=5)
    r = run(bars, ["A"], days, rules.above_average(20))

    df = pd.DataFrame(bars["A"], columns=["day", "open", "high", "low", "close", "volume"])
    signal = df.close > df.close.rolling(20).mean()
    now = signal.shift(1, fill_value=False)     # in the market today when yesterday's close said so
    before = now.shift(1, fill_value=False)
    last = df.close.shift(1)
    growth = pd.Series(1.0, index=df.index)
    growth[now & before] = df.close / last
    growth[now & ~before] = df.close / (df.open * 1.0015)
    growth[~now & before] = df.open * 0.9985 / last
    assert r.equity == pytest.approx(list(100000 * growth.cumprod()), rel=1e-9)
    assert len(r.trades) == int((now != before).sum()) > 50


def test_no_leverage_cash_never_goes_below_zero_and_all_names_fit():
    bars = made_up(["A", "B", "C"], "2015-01-02", "2015-12-31", seed=3)
    days = sessions.between("2015-01-02", "2015-12-31")
    flip = lambda day, h: [t for t in "ABC" if (hash_day(day) + ord(t)) % 3]  # noqa: E731
    r = run(bars, ["A", "B", "C"], days, flip)
    assert min(r.cash) >= 0 and len(r.trades) > 50
    assert all(0 <= x <= 1 + 1e-9 for x in r.invested)


def hash_day(day):
    return sum(int(x) for x in day if x.isdigit())


# ---- missing day and split day ------------------------------------------------
def test_a_missing_day_means_no_trade_and_last_close_value():
    bars = two_names()
    del bars["AAA"][3]  # Wednesday, the day the sale was due
    r = run(bars, ["AAA", "BBB"], DAYS, hold_aaa_until_the_third_close)
    assert r.equity[3] == r.equity[2]
    assert r.trades[-1]["filled"] == "2015-01-08" and r.trades[-1]["decided"] == "2015-01-07"


def test_a_delisting_loss_shows_in_equity_and_the_money_comes_back_as_cash():
    """AAA is held (499.251123 shares), last closes at 99 on Tuesday and leaves on Wednesday at $10 a share:
    50,000 in cash + 4,992.51 = 54,992.51. The rule goes on asking for it and gets nothing."""
    bars = engine.freeze(two_names())
    bars["AAA"] = bars["AAA"][:3]
    names = ["AAA", "BBB"]
    market = engine.Market(bars, names, DAYS, delisted={"AAA": ("2015-01-07", 10.0)})
    r = engine.execute(market, engine.decide(bars, names, DAYS, lambda day, h: ["AAA"]))
    assert r.equity == pytest.approx([100000, 104917.6236, 99425.8612, 54992.5112, 54992.5112], abs=1e-3)
    assert r.cash[-1] == r.equity[-1] and r.invested[-1] == 0
    assert [(t["side"], t["filled"], t["price"]) for t in r.trades][1:] == [("delisted", "2015-01-07", 10.0)]
    assert metrics.summary(r)["round_trips"] == 1


def test_random_rules_do_not_spend_decisions_on_a_name_that_has_left():
    days = sessions.between("2015-01-02", "2015-12-31")
    bars = engine.freeze(made_up(["A", "B"], days[0], days[-1], seed=1))
    bars["A"] = bars["A"][:100]
    market = engine.Market(bars, ["A", "B"], days, delisted={"A": (days[100], 50.0)})
    targets = [("A", "B") if i % 40 < 20 else () for i in range(len(days))]
    twin = baselines.shuffled(market, targets, random.Random(3))
    live = 99  # the decision of the last day with a bar cannot fill any more
    assert sum("A" in x for x in twin[:live]) == sum("A" in x for x in targets[:live])
    assert not any("A" in x for x in twin[live:])


def test_an_adjusted_split_makes_no_profit_or_loss():
    """A 4 for 1 split, adjusted by the source, is a flat line: only the cost of buying is lost."""
    raw = [bar(d, 400, 400) for d in DAYS[:3]] + [bar(d, 100, 100) for d in DAYS[3:]]
    adjusted = [[r[0], *[x / 4 for x in r[1:5]], r[5]] for r in raw[:3]] + raw[3:]
    r = run({"AAA": adjusted}, ["AAA"], DAYS, lambda day, h: ["AAA"])
    assert r.equity[1:] == pytest.approx([100000 / 1.0015] * 4)


# ---- look-ahead -----------------------------------------------------------------
NAMES = ["A", "B", "C"]
YEAR = sessions.between("2015-01-02", "2015-12-31")


def peek(day, history):
    """Cheats: holds a name only if a bar after today shows it closing higher."""
    out = []
    for t, rows in history.items():
        later = [b for b in rows if b[0] > day]
        now = [b for b in rows if b[0] <= day]
        if later and now and later[0][4] > now[-1][4]:
            out.append(t)
    return out


def test_a_rule_that_peeks_at_tomorrow_finds_nothing_there():
    bars = made_up(NAMES, "2015-01-02", "2015-12-31", seed=1)
    seen = []

    def spy_on_dates(day, history):
        seen.append(all(rows[-1][0] == day for rows in history.values()))
        return peek(day, history)

    r = run(bars, NAMES, YEAR, spy_on_dates)
    assert r.trades == [] and all(seen) and len(seen) == len(YEAR)


def test_history_is_a_copy_a_rule_cannot_change():
    def vandal(day, history):
        history["A"][-1][4] = 1.0
        return []
    with pytest.raises(TypeError):
        run(made_up(NAMES, "2015-01-02", "2015-12-31", seed=1), NAMES, YEAR, vandal)


def test_a_leaky_engine_is_caught(monkeypatch):
    bars = engine.freeze(made_up(NAMES, "2015-01-02", "2015-12-31", seed=1))
    honest = engine.decide(bars, NAMES, YEAR, peek)
    checks.no_look_ahead(bars, NAMES, YEAR, peek, honest)

    monkeypatch.setattr(engine, "visible", lambda rows, n: rows[:n + 1])  # one bar too many
    leaked = engine.decide(bars, NAMES, YEAR, peek)
    r = engine.execute(engine.Market(bars, NAMES, YEAR), leaked)
    assert metrics.summary(r)["sharpe"] > 3  # the leak looks wonderful
    with pytest.raises(checks.LookAheadError, match="2015-01-02|2015-01-05"):
        checks.no_look_ahead(bars, NAMES, YEAR, peek, leaked)


def test_a_rule_that_answers_differently_the_second_time_is_caught():
    bars = engine.freeze(made_up(NAMES, "2015-01-02", "2015-12-31", seed=1))
    n = iter(range(10**6))
    moody = lambda day, h: ["A"] if next(n) % 5 == 0 else []  # noqa: E731
    with pytest.raises(checks.LookAheadError):
        checks.no_look_ahead(bars, NAMES, YEAR, moody, engine.decide(bars, NAMES, YEAR, moody))


def test_a_rule_on_price_level_is_caught_because_adjusted_levels_hold_the_future():
    bars = engine.freeze(made_up(NAMES, "2015-01-02", "2015-12-31", seed=1))
    cheap = lambda day, h: [t for t, rows in h.items() if rows[-1][4] < 100]  # noqa: E731
    with pytest.raises(checks.PriceLevelError):
        checks.no_price_level(bars, NAMES, YEAR, cheap, engine.decide(bars, NAMES, YEAR, cheap))


def test_rules_on_volume_level_or_on_the_digits_of_a_price_are_caught_and_ratios_are_not():
    raw = made_up(NAMES, "2015-01-02", "2015-12-31", seed=1)
    rng = random.Random(2)
    bars = engine.freeze({t: [[*r[:5], float(rng.randrange(1000, 9000))] for r in rows] for t, rows in raw.items()})
    # splits after the test multiply old volumes, so the most traded name today may be the one that split later
    busiest = lambda day, h: sorted(h, key=lambda t: -h[t][-1][5])[:1]  # noqa: E731
    digits = lambda day, h: [t for t in h if math.frexp(h[t][-1][4])[0] > 0.75]  # noqa: E731
    for cheat in (busiest, digits):
        with pytest.raises(checks.PriceLevelError):
            checks.no_price_level(bars, NAMES, YEAR, cheat, engine.decide(bars, NAMES, YEAR, cheat))

    def ratios(day, h):
        return [t for t, rows in h.items() if rows[-1][4] > sum(r[4] for r in rows[-20:]) / len(rows[-20:])
                and rows[-1][5] > sum(r[5] for r in rows[-20:]) / len(rows[-20:])]
    checks.no_price_level(bars, NAMES, YEAR, ratios, engine.decide(bars, NAMES, YEAR, ratios))


def test_a_rounding_tie_does_not_stop_an_honest_rule():
    """On one day in 251 the close sits exactly on its 3 day average, and rescaling tips it by a rounding error."""
    rows = [[*r[:5], 1000.0] for r in made_up(["A"], "2015-01-02", "2015-12-31", seed=1)["A"]]
    over = lambda p: p > (p + p + p) / 3  # noqa: E731
    px = next(p / 10 for p in range(900, 1100) if over(p / 10) != over(p / 10 * 3.7))
    for r in rows[100:103]:
        r[1:5] = [px] * 4
    bars, flips = engine.freeze({"A": rows}), []

    def above(day, h):
        last = h["A"][-3:]
        flips.append(last[-1][4] > sum(r[4] for r in last) / len(last))
        return ["A"] if flips[-1] else []

    honest = engine.decide(bars, ["A"], YEAR, above)
    checks.no_price_level(bars, ["A"], YEAR, above, honest)
    assert flips[:len(YEAR)] != flips[-len(YEAR):]  # it did tip


def test_a_rule_naming_an_unknown_ticker_is_refused():
    with pytest.raises(ValueError, match="ZZZ"):
        run(two_names(), ["AAA", "BBB"], DAYS, lambda day, h: ["ZZZ"])


# ---- statistics -----------------------------------------------------------------
def test_sharpe_by_hand():
    """Returns 1%, -1%, 2%, 0%: mean 0.005, sample deviation 0.0129099, ratio 0.387298 a day."""
    s = metrics.sharpe_stats([0.01, -0.01, 0.02, 0.0])
    assert s["daily"] == pytest.approx(0.3872983, abs=1e-6)
    assert s["yearly"] == pytest.approx(0.3872983 * math.sqrt(252), abs=1e-5)


def test_deflated_sharpe_matches_the_worked_example_in_the_paper():
    """Bailey and Lopez de Prado, The Deflated Sharpe Ratio (2014), pages 9 and 10: yearly Sharpe 2.5 on 250
    days a year, T=1250, skew -3, kurtosis 10, variance of trials 1/2 a year."""
    daily = 2.5 / math.sqrt(250)
    var = 0.5 / 250
    assert metrics.expected_max_sharpe(100, var) == pytest.approx(0.1132, abs=5e-5)
    dsr = lambda n, g3, g4: metrics.psr(daily, metrics.expected_max_sharpe(n, var), 1250, g3, g4)  # noqa: E731
    assert dsr(100, -3, 10) == pytest.approx(0.9004, abs=5e-5)
    assert dsr(46, -3, 10) == pytest.approx(0.9505, abs=5e-5)
    assert dsr(88, 0, 3) == pytest.approx(0.9505, abs=5e-5)
    # two more points, worked out separately in the second research round (method.md, 8.1)
    assert dsr(10, -3, 10) == pytest.approx(0.9939, abs=5e-5)
    assert dsr(1000, -3, 10) == pytest.approx(0.6399, abs=5e-5)


def test_one_idea_has_nothing_to_deflate():
    assert metrics.expected_max_sharpe(1, 0.002) == 0.0


def test_a_flat_line_has_no_sharpe():
    assert metrics.sharpe_stats([0.0] * 10)["daily"] is None
