"""Made-up closes, with an independent list of exchange holidays."""
import pandas as pd
import pytest

from scanner import tracker
from scripts import export_site, export_v5
from tests.test_tracker import ledger

SIGNAL = "2026-06-17"
DAYS = pd.bdate_range(SIGNAL, "2026-09-16").difference(
    pd.to_datetime(["2026-06-19", "2026-07-03", "2026-09-07"]))
CLOSE = pd.Series(range(99, 99 + len(DAYS)), index=DAYS)
SPY = pd.Series(200., index=DAYS)
ENDS = {"5": "2026-06-26", "20": "2026-07-20", "60": "2026-09-15"}


def test_holiday_windows():
    assert export_site.first_grades(SIGNAL) == ENDS
    for n, end in ENDS.items():
        for offset, rule in [(0, "next_close"), (-1, "")]:
            call = ledger("BUY", SIGNAL, rule, entry=99, bench_entry=200)
            last = DAYS.get_loc(end) + offset
            before = tracker.evaluate(call, {"AAA": CLOSE.iloc[:last]}, SPY.iloc[:last])  # the scan of the day before
            assert pd.isna(before.at[0, f"hit_{n}d"])
            at = tracker.evaluate(call, {"AAA": CLOSE.iloc[:last + 1]}, SPY)
            assert at.at[0, f"ret_{n}d"] == pytest.approx(CLOSE.iloc[last] / (100 + offset) - 1)


def test_neutral_does_not_change_closed_or_open_results():
    calls = pd.concat([ledger(c, SIGNAL) for c in ("Bullish", "Bearish", "Neutral", "WATCH")], ignore_index=True)
    ev = tracker.evaluate(calls, {"AAA": CLOSE}, SPY)
    assert ev.iloc[2:].filter(regex="^(hit|alpha|ret)_").isna().all().all()
    card = tracker.scorecard(ev)
    assert card["open_win_rate"] == .5
    for h in tracker.HORIZONS:
        assert card[f"n_{h}"] == 2 and card[f"hit_rate_{h}"] == .5


@pytest.mark.parametrize("keep_signal", [True, False])
def test_first_joint_close_when_spy_misses_a_session(keep_signal):
    spy = SPY.iloc[:8].drop(DAYS[1]).copy()
    if not keep_signal:
        spy = spy.iloc[1:]
    spy.loc[DAYS[2]] = 160
    call = ledger("Bullish", SIGNAL)
    ev = tracker.evaluate(call, {"AAA": CLOSE.iloc[:8]}, spy)
    assert ev.at[0, "ret_5d"] == pytest.approx(106 / 101 - 1)
    assert ev.at[0, "alpha_5d"] == pytest.approx(106 / 101 - 200 / 160)
    assert pd.isna(tracker.evaluate(call, {"AAA": CLOSE.iloc[:8]}, SPY.iloc[:1]).at[0, "hit_5d"])


def test_opposing_grades_by_hand():
    calls = pd.concat([ledger("Bullish", SIGNAL, lens="short_term"),
                       ledger("Bearish", SIGNAL, lens="swing")], ignore_index=True)
    spy = SPY.copy()
    spy.loc[DAYS[6]] = 204
    spy.loc[DAYS[21]] = 250
    ev = tracker.evaluate(calls, {"AAA": CLOSE}, spy)
    # Short: (105/100 - 1) - (204/200 - 1) = 5% - 2% = +3 points.
    # Swing: -(120/100 - 1 - (250/200 - 1)) = -(20% - 25%) = +5 points.
    assert ev.at[0, "alpha_5d"] == pytest.approx(.03)
    assert ev.at[1, "alpha_20d"] == pytest.approx(.05)
    assert list(ev.hit_5d) == [True, False] and list(ev.hit_20d) == [False, True]


def test_next_evaluation_follows_actual_entry_and_advances():
    for count, expected in [(1, "2026-06-26"), (3, "2026-06-29"), (8, "2026-07-21"),
                            (23, "2026-09-16"), (63, None)]:
        spy = SPY.iloc[:count].drop(DAYS[1], errors="ignore")  # both series end on the scan date
        ev = tracker.evaluate(ledger("Bullish", SIGNAL), {"AAA": CLOSE.iloc[:count]}, spy)
        scan = {"date": str(DAYS[count - 1].date()), "ledger": ev.to_dict("records")}
        item = export_v5.build_v5(scan, {})["stocks"]["AAA"]["history"][0]
        assert item.get("next_evaluation") == expected
    old = ledger("SELL", SIGNAL, rule="", entry=99, bench_entry=200)
    ev = tracker.evaluate(old, {"AAA": CLOSE.iloc[:2]}, SPY)
    page = export_v5.build_v5({"date": "2026-06-18", "ledger": ev.to_dict("records")}, {})
    assert page["stocks"]["AAA"]["history"][0]["next_evaluation"] == "2026-06-25"


def test_track_uses_legacy_or_delayed_entry_for_first_dates():
    for rule, expected in [("", "2026-06-25"), ("next_close", "2026-06-29")]:
        call = ledger("BUY", SIGNAL, rule, entry=99, bench_entry=200)
        ev = tracker.evaluate(call, {"AAA": CLOSE.iloc[:3]}, SPY.drop(DAYS[1]))
        scan = {"date": "2026-06-22", "scorecard": {}, "ledger": ev.to_dict("records")}
        assert export_site.build_track(scan, True)["first_grades"]["5"] == expected


def test_reasons_keep_the_last_input_close_even_on_a_later_scan():
    from scanner import signals
    from tests.fixtures.synthetic import fake_prices

    df = fake_prices(["AAA"])["AAA"]
    df.loc[df.index[-1], "Close"] = float("nan")
    asof, close_date = (str(df.index[i].date()) for i in (-1, -2))
    table = dict(signals.technicals(df), ticker="AAA", index="Demo", mispricing=45,
                 call="Bullish", fund_date="2026-10-28", valuation_reasons=["Cheap vs peers"])
    bull = dict(ticker="AAA", label="Bullish", score=70, reasons=["Above 20-day average"])
    bear = dict(ticker="AAA", label="Bearish", score=30, reasons=["Below 200-day average"])
    rows = {"short_term": bull, "swing": bear}
    tech = {"spark": {"AAA": [10, 11]}, "scores": {k: {"AAA": r} for k, r in rows.items()},
            "horizons": {k: {"counts": {}, "top_bull": [r] if r is bull else [],
                             "top_bear": [r] if r is bear else []} for k, r in rows.items()}}
    scan = {"date": asof, "table": [table], "picks": [table], "technical": tech, "indexes": [],
            "funnel": {"dropped": {}}, "ledger": ledger("Bullish", SIGNAL).to_dict("records")}
    latest = export_site.build_latest(scan, True)
    assert latest["lookup"]["AAA"]["price_date"] == close_date
    for horizon in latest["horizons"].values():
        row, = horizon["top_bull"] + horizon["top_bear"]
        assert row["reasons"] and row["price_date"] == close_date
    page = export_v5.build_v5(scan, latest["lookup"])["stocks"]["AAA"]
    assert page["price_date"] == close_date
    assert latest["horizons"]["mispricing"]["top_bull"][0]["fund_date"] == "2026-10-28"
    assert page["current"]["mispricing"]["fund_date"] == "2026-10-28"
    assert page["current"]["short_term"]["reasons"] == bull["reasons"]
    assert page["current"]["swing"]["reasons"] == bear["reasons"]


def test_legacy_signal_does_not_need_its_bar_to_be_replayed():
    old = ledger("BUY", SIGNAL, rule="", entry=99, bench_entry=200)
    ev = tracker.evaluate(old, {"AAA": CLOSE.iloc[1:6]}, SPY.iloc[1:6])
    assert ev.at[0, "ret_5d"] == pytest.approx(104 / 99 - 1)


def test_valuation_inputs_use_cache_fetch_time_not_file_time(monkeypatch):
    import json
    from scanner import data, pipeline
    from tests.fixtures.synthetic import fake_prices, fake_fund

    monkeypatch.setattr(data, "_drop_yahoo_crumb", lambda: None)
    monkeypatch.setattr(data, "_ask", lambda t: (fake_fund([t]).iloc[0].to_dict(), False))
    tickers = ["CACHED", "NEW", "UNSTAMPED"]
    now = pd.Timestamp("2026-06-18T02:00Z").timestamp()
    monkeypatch.setattr(data.time, "time", lambda: now)
    row = fake_fund(["AAA"]).iloc[0].to_dict()
    data._cache_file("CACHED").write_text(json.dumps(dict(row, _fetched=now - 86400)))
    data._cache_file("UNSTAMPED").write_text(json.dumps(row))
    fund = data.fundamentals(tickers, workers=1, retry_rounds=())
    assert list(fund.columns) == data.FUNDAMENTAL_FIELDS
    table = pipeline.build_table(fake_prices(tickers), fund, {})
    assert table.at["CACHED", "fund_date"] == "2026-06-17"
    assert table.at["NEW", "fund_date"] == "2026-06-18"
    assert pd.isna(table.at["UNSTAMPED", "fund_date"])
