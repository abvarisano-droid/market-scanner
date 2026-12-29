"""The backtester's minimum trade count, on made-up bars."""

from scanner.backtest import engine, metrics, run, sessions


# ---- backtester: one decision is not thirty trades --------------------------------------------------------------
def test_thirty_names_sold_on_one_day_are_not_thirty_independent_trades():
    days = sessions.between("2015-01-02", "2016-03-31")
    names = [f"N{i:02d}" for i in range(30)]
    bars = {t: [[d, 100.0, 100.0, 100.0, 100.0, 1e6] for d in days] for t in names}
    # Made-up: hold all thirty names for 150 sessions, then sell them all at once. One decision, one exit day.
    targets = [tuple(names)] * 150 + [()] * (len(days) - 150)
    period = {"rule": metrics.summary(engine.execute(engine.Market(engine.freeze(bars), names, days), targets))}
    assert period["rule"]["round_trips"] == 30 and period["rule"]["exit_days"] == 1
    assert run._few(period) == ["only 1 day(s) with a finished trade, 30 are needed (names that leave on the "
                                "same day are one decision)"]
