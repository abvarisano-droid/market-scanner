"""tracker.scorecard counts each bet once and only counts wins that pay for the trade (made-up prices)."""
import pandas as pd
import pytest

from scanner import tracker
from tests.test_tracker import ledger, scans, series


def test_repeat_calls_on_one_name_count_once_per_window():
    # AAA rises 1% a day against a flat SPY and is called Bullish on 10 sessions in a row: one 5 day bet run
    # twice over, not ten wins. BBB is called once and falls.
    st, spy, down = series(0.01), series(0.0), series(-0.01)
    days = st.index[-40:-30]
    led = pd.concat([ledger("Bullish", d) for d in days] + [ledger("Bullish", days[0], ticker="BBB")], ignore_index=True)
    sc = tracker.scorecard(tracker.evaluate(led, {"AAA": st, "BBB": down}, spy), 30)
    assert sc["n_all_5d"] == 11
    assert sc["n_5d"] == 3 and sc["hit_rate_5d"] == pytest.approx(0.667)  # AAA on day 0 and day 5, BBB


def test_a_win_smaller_than_the_round_trip_cost_is_a_loss():
    # AAA gains 0.02% a day: 0.1% over 5 days beats a flat SPY before costs but not after 0.3% of round-trip cost.
    st, spy = series(0.0002), series(0.0)
    ev = tracker.evaluate(ledger("Bullish", st.index[-30]), {"AAA": st}, spy)
    assert 0 < ev["alpha_5d"].iloc[0] < 0.003
    assert not ev["hit_5d"].iloc[0]


def test_a_call_on_a_stock_that_stops_trading_stays_in_the_record():
    st, spy = series(0.01), series(0.0)
    gone = st.iloc[-30:-27] * 0.1  # signal, entry and one more close, at a tenth of the price, then no more bars
    ev = tracker.evaluate(ledger("Bullish", gone.index[0]), {"AAA": gone}, spy)
    assert pd.isna(ev["hit_5d"].iloc[0]) and ev["held_5d"].iloc[0] == f"the download lacks the close of {spy.index[-27].date()}"


SPY = series(0.0)
DAYS = SPY.index[-40:]


def closes(*prices):
    """Real closes on the first days after the signal day DAYS[0], then nothing: the stock stopped trading."""
    return pd.Series(prices, index=DAYS[:len(prices)], dtype=float)


def grade(call, history, spy=SPY, prior=None, led=None):
    led = ledger(call, DAYS[0], lens="swing") if led is None else led
    return scans(led, history, spy, prior).iloc[0]


def nightly(call, history, spy=SPY, led=None):
    """One scan per session from the signal to the last day, each reading the one before."""
    led = ledger(call, DAYS[0], lens="swing") if led is None else led
    prior = None
    for d in spy.index[spy.index >= DAYS[0]]:
        prior = tracker.evaluate(led, {t: s.loc[:d] for t, s in history.items()}, spy.loc[:d], prior)
    return prior


def test_a_stock_that_stopped_is_held_then_could_not_be_graded_never_flat():
    # Bought at 100, last close 40 two days later, then no more bars. SPY gains 10% on the day the 5 day window ends.
    # A stopped stock and a download cut short look the same, so neither is graded on closes that are not there.
    spy = SPY.copy()
    spy.loc[DAYS[6]:] *= 1.1
    r = nightly("Bullish", {"AAA": closes(99, 100, 60, 40)}, spy).iloc[0]
    for h in ("5d", "20d"):
        assert pd.isna(r[f"hit_{h}"]) and pd.isna(r[f"ret_{h}"])
        assert r[f"ungradable_{h}"] == tracker.UNGRADABLE + f"the download lacks the close of {DAYS[4].date()}"
    assert pd.isna(r["hit_60d"]) and pd.isna(r["ungradable_60d"])  # the 60 day window is still open
    # the open mark compares both at the stock's last real close, never its old close with SPY's latest
    assert r["ret_now"] == pytest.approx(-0.6) and r["alpha_now"] == pytest.approx(-0.6)


def test_a_late_price_is_not_a_stopped_stock():
    # Nine sessions without a bar can be a long foreign holiday: wait.
    st = pd.Series(100.0, index=DAYS[:-9][-4:])
    assert pd.isna(tracker.evaluate(ledger("Bullish", st.index[0]), {"AAA": st}, SPY)["hit_5d"].iloc[0])


def test_no_close_at_all_is_held_never_a_miss_or_a_made_up_return():
    for history in ({}, {"AAA": closes(99)}):  # nothing at all, or nothing after the signal
        r = grade("Bearish", history)
        assert pd.isna(r["hit_5d"]) and pd.isna(r["hit_20d"]) and pd.isna(r["hit_60d"])
        assert r["held_5d"] and r["held_20d"] and pd.isna(r["held_60d"])
        assert pd.isna(r["ret_5d"]) and pd.isna(r["alpha_5d"]) and pd.isna(r["ret_now"])
    led = pd.concat([ledger("Bullish", DAYS[0], ticker="GONE"), ledger("Bullish", DAYS[0], ticker="UP")], ignore_index=True)
    ev = nightly("Bullish", {"UP": series(0.01)}, led=led)
    for sc in (tracker.scorecard(ev), tracker.scorecard(tracker.regrade(ev))):
        assert sc["n_5d"] == 1 and sc["hit_rate_5d"] == 1 and sc["ungradable_5d"] == 1
        assert sc["hit_rate_if_misses_5d"] == 0.5
        assert sc["avg_alpha_5d"] == pytest.approx(ev["alpha_5d"].iloc[1], abs=1e-4)
    assert "avg_alpha_5d" not in tracker.scorecard(ev[ev["ticker"] == "GONE"])


def test_a_grade_survives_when_the_price_source_forgets_the_stock():
    # Yahoo drops the whole history of a delisted name. The last scan saw it at 40, down 60%, with a finished 5 day grade.
    old = tracker.evaluate(ledger("Bullish", DAYS[0], lens="swing"), {"AAA": closes(99, 100, 90, 90, 90, 90, 80, 40)}, SPY[:DAYS[7]])
    assert old["ret_5d"].iloc[0] == pytest.approx(-0.2) and pd.isna(old["hit_20d"].iloc[0])
    for _ in range(4):  # scans without a price: the 5 day grade stands, the 20 day window is held, never graded flat
        old = tracker.evaluate(ledger("Bullish", DAYS[0], lens="swing"), {}, SPY, old)
        r = old.iloc[0]
        assert r["ret_5d"] == pytest.approx(-0.2) and r["hit_5d"] == 0
        assert pd.isna(r["hit_20d"]) and r["held_20d"] == "no price for the stock in tonight's download"
        assert r["ret_now"] == pytest.approx(-0.6) and r["entry_date"] == str(DAYS[1].date())


def test_the_closes_in_the_call_log_never_stand_in_for_a_download():
    # Never any history, but the log holds the close of each signal day: those are another night's prices.
    led = pd.concat([ledger("Bearish", d, entry=p) for d, p in ((DAYS[0], 11.0), (DAYS[1], 10.0), (DAYS[7], 4.0))],
                    ignore_index=True)
    ev = scans(led, {}, SPY)
    for h in ("5d", "20d"):
        assert ev[f"hit_{h}"].isna().all() and ev[f"ret_{h}"].isna().all() and ev[f"held_{h}"].notna().all()
    assert ev["entry_date"].isna().all() and ev["late_entry"].isna().all()
    marked = ev.copy()
    marked["late_entry"] = [None, True, None]  # a mark a past scan published stays
    again = tracker.evaluate(led, {}, SPY, marked)
    assert list(again["late_entry"].map(bool)) == [False, True, False]
