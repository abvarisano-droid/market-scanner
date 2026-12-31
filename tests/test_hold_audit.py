"""Adversarial nightly sequences. No files written or real downloads."""
import pandas as pd
import pytest

from scanner import tracker
from tests.test_tracker import ledger

DAYS = pd.bdate_range("2026-03-02", periods=30)
SPY = pd.Series(100., DAYS)
CALL = ledger("Bullish", DAYS[0])
PRICE = SPY.copy()
PRICE.iloc[2:7] = 90.
PRICE.iloc[7:] = 120.


def night(n, prior=None, prices=PRICE, spy=SPY, rejected=()):
    hist = {} if prices is None else {"AAA": prices.drop(DAYS[list(rejected)]).loc[:DAYS[n]]}
    return tracker.evaluate(CALL, hist, spy.loc[:DAYS[n]], prior,
                            bad_values={"AAA": [str(DAYS[j].date()) for j in rejected]})


@pytest.mark.parametrize("cut", [False, True])
def test_spy_entry_must_match_stored_stock_entry(cut):
    spy = SPY.copy()
    spy.iloc[1] = 80.  # SPY +25%, stock -10%
    first = night(1, spy=spy)
    short = spy.iloc[2:] if cut else spy.drop(DAYS[1])
    held = night(6, first, spy=short)
    assert held.hit_5d.item() is None
    assert "SPY" in held.held_5d.item()
    assert night(7, held, spy=spy).alpha_5d.item() == pytest.approx(-.35)


@pytest.mark.parametrize("bad_day", [1, 3])
def test_omitting_a_rejected_date_is_not_repair(bad_day):
    bad = night(bad_day, rejected=[bad_day])
    omitted = night(7, bad, PRICE.drop(DAYS[bad_day]))
    assert omitted.hit_5d.item() is None
    assert str(DAYS[bad_day].date()) in omitted.held_5d.item()
    repaired = night(8, omitted)
    assert repaired.entry_date.item() == "2026-03-03"
    assert repaired.ret_5d.item() == pytest.approx(-.1)


def test_refusals_do_not_restart_hold_or_grade_from_after_window():
    prior = night(6, night(1), PRICE.drop(DAYS[1]))
    for n in range(7, 17):
        prior = night(n, prior, None)
        assert prior.held_since_5d.item() == "2026-03-10"
        assert prior.hit_5d.item() is None
    assert prior.ungradable_5d.item()
    assert night(17, prior).ungradable_5d.item()


def test_interrupted_hold_recovers_on_last_night():
    prior = night(6, night(1), PRICE.drop(DAYS[1]))
    short = night(12, prior, PRICE.iloc[:5])
    assert short.held_since_5d.item() == "2026-03-10"
    assert night(16, short).ret_5d.item() == pytest.approx(-.1)


def test_stopped_stock_also_needs_spy_on_stored_entry():
    prior = night(3)
    for n in range(14, 17):
        prior = night(n, prior, None, spy=SPY.drop(DAYS[1]))
    assert prior.hit_5d.item() is None
    assert "SPY" in prior.held_5d.item()


def test_rejected_close_survives_one_refusal():
    prior = night(3, rejected=[3])
    prior = night(4, prior, None)
    held = night(7, prior, PRICE.drop(DAYS[3]))
    assert held.hit_5d.item() is None and held.held_5d.item()


@pytest.mark.parametrize("repair_age", [9, 10, 11])
def test_deadline_is_after_ten_elapsed_sessions(repair_age):
    prior = None
    for n in range(1, 19):
        prior = night(n, prior, rejected=[3] if 3 <= n < 6 + repair_age else [])
        if n == 6:
            prior = night(n, prior, rejected=[3])  # same session
            assert prior.held_since_5d.item() == "2026-03-10"
    if repair_age <= 10:
        assert prior.ret_5d.item() == pytest.approx(-.1)
        assert prior.ungradable_5d.item() is None
    else:
        assert prior.ungradable_5d.item() and prior.hit_5d.item() is None


def test_joint_entry_and_late_publication():
    days = pd.to_datetime(["2026-11-25", "2026-11-26", "2026-11-27", "2026-11-30"])
    prices = pd.Series([99., 100., 101., 102.], days)
    spy = prices.drop(days[1])  # Thanksgiving
    call = ledger("Bullish", days[0])
    first = tracker.evaluate(call, {"AAA": prices.iloc[:1]}, spy.iloc[:1])
    assert first.entry_date.item() is None
    second = tracker.evaluate(call, {"AAA": prices}, spy, first)
    assert second.entry_date.item() == "2026-11-27" and second.entry_close.item() == 101
    key = tracker.pub_key(second.iloc[0])
    pub = {key: (pd.Timestamp("2026-11-27 21:01Z"), "scan_run")}
    assert tracker.mark_published_late(second, pub).published_late.item()
    held = tracker.evaluate(call, {"AAA": prices.drop(days[2])}, spy, first)  # a US stock lacks a US session
    assert held.entry_date.item() is None
    foreign = ledger("Bullish", days[0], ticker="AAA.T")  # Tokyo was open on Nov 27 (data/calendars/tokyo.csv)
    first = tracker.evaluate(foreign, {"AAA.T": prices.iloc[:1]}, spy.iloc[:1])
    assert tracker.evaluate(foreign, {"AAA.T": prices.drop(days[2])}, spy, first).entry_date.item() is None
    tdays = pd.to_datetime(["2026-11-20", "2026-11-23", "2026-11-24"])  # Tokyo shut on Nov 23, NYSE open
    foreign = ledger("Bullish", tdays[0], ticker="AAA.T")
    tspy, tprices = pd.Series(100., tdays), pd.Series([99., 100.], tdays.drop(tdays[1]))
    first = tracker.evaluate(foreign, {"AAA.T": tprices.iloc[:1]}, tspy.iloc[:1])
    assert tracker.evaluate(foreign, {"AAA.T": tprices}, tspy, first).entry_date.item() == "2026-11-24"


def test_first_published_price_wins_over_vendor_correction():
    mistake = PRICE.copy()
    mistake.iloc[6] = 110
    published = night(6, prices=mistake)
    assert night(7, published).ret_5d.item() == pytest.approx(.1)
    assert night(7).ret_5d.item() == pytest.approx(-.1)
