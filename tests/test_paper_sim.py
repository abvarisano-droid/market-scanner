"""Tests for scanner.paper.sim: entries, exits, VOID, idempotence, properties, a 15 session replay."""
import json
import random

import pytest

from scanner.paper import nyse_calendar, sim

ARM = "A"
START = 100000.0
SESS = nyse_calendar.sessions("2026-01-05", 15)
EARLY = "2026-01-02T20:00:00Z"


def open_ts(d):
    return d + "T14:30:00Z"


def cand(ticker, atr=2.0, decided=EARLY):
    return {"ticker": ticker, "decided_at": decided, "atr": atr,
            "market_cap": 1e11, "dollar_adv": 1e8}


def flat(price, sessions):
    return [(d, price, price, price, price) for d in sessions]


def run(sessions, bars, plan, rows=None, splits=(), halts=(), last=None, **kw):
    """plan: {session: [candidates]}. Steps every session up to `last`, returns all rows."""
    rows = list(rows or [])
    for d in sessions:
        if last and d > last:
            break
        new = sim.advance(ARM, d, open_ts(d), plan.get(d, []), bars, sessions, rows,
                          start_equity=START, splits=splits, halts=halts, **kw)
        rows += new
    return rows


def of(rows, event):
    return [r for r in rows if r["event"] == event]


def pay(r):
    return json.loads(r["payload"])


def one(bar_list, sessions=SESS, atr=2.0, **kw):
    """One ticker T entering at sessions[0] open of bar_list[0]; bars after bar_list are flat."""
    s = sessions
    full = [(s[i],) + tuple(b) for i, b in enumerate(bar_list)]
    last = full[-1][4]
    full += flat(last, s[len(bar_list):])
    bars = {"T": full}
    return run(s, bars, {s[0]: [cand("T", atr)]}, **kw), bars


# entry 100*1.0005 = 100.05, stop 97.05, target 106.05 in the tests below
def test_gap_open_below_stop_fills_at_open():
    rows, _ = one([(100, 101, 99.5, 100.5), (96, 97, 95, 96.5)])
    ex = of(rows, "EXIT")[0]
    assert pay(ex)["reason"] == "gap_stop"
    assert pay(ex)["exit_price"] == 96
    assert ex["date"] == SESS[1]
    assert pay(ex)["proceeds"] == pytest.approx(pay(ex)["shares"] * 96 * 0.9995)


def test_gap_open_above_target_fills_at_target_not_open():
    rows, _ = one([(100, 101, 99.5, 100.5), (108, 109, 107, 108.5)])
    p = pay(of(rows, "EXIT")[0])
    assert p["reason"] == "gap_target"
    assert p["exit_price"] == pytest.approx(106.05)


def test_stop_and_target_in_one_bar_is_stop():
    rows, _ = one([(100, 101, 99.5, 100.5), (101, 107, 96, 100)])
    p = pay(of(rows, "EXIT")[0])
    assert p["reason"] == "stop"
    assert p["exit_price"] == pytest.approx(97.05)


def test_stop_applies_on_entry_day_bar():
    rows, _ = one([(100, 101, 96, 99)])
    ex = of(rows, "EXIT")[0]
    assert ex["date"] == SESS[0]
    assert pay(ex)["reason"] == "stop"


def test_target_inside_bar_fills_at_target():
    rows, _ = one([(100, 101, 99.5, 100.5), (101, 107, 100, 106)])
    p = pay(of(rows, "EXIT")[0])
    assert p["reason"] == "target"
    assert p["exit_price"] == pytest.approx(106.05)


def test_time_exit_at_close_of_fifth_session():
    bl = [(100, 101, 99.5, 100.5)] + [(100.5, 101, 100, 100.8 + i / 10) for i in range(4)]
    rows, _ = one(bl)
    ex = of(rows, "EXIT")
    assert len(ex) == 1
    assert ex[0]["date"] == SESS[4]
    assert pay(ex[0])["reason"] == "time"
    assert pay(ex[0])["exit_price"] == pytest.approx(101.1)
    assert pay(ex[0])["forced_exit"] is False


def test_no_exit_before_fifth_session_when_calm():
    bl = [(100, 101, 99.5, 100.5)] * 4
    rows, _ = one(bl, last=SESS[3])
    assert of(rows, "EXIT") == []


def test_catch_up_equals_nightly():
    bl = [(100, 101, 99.5, 100.5), (100.5, 102, 100, 101), (101, 102, 96, 97), (97, 98, 96, 97)]
    nightly, bars = one(bl)
    entry = run(SESS, bars, {SESS[0]: [cand("T")]}, last=SESS[0])
    assert len(entry) == 1 and entry[0]["event"] == "FILL"
    caught = sim.settle(ARM, SESS[6], bars, SESS, entry)
    assert [(r["date"], r["event"], r["payload"]) for r in entry + caught] == \
        [(r["date"], r["event"], r["payload"]) for r in nightly]


def test_split_flag_voids_with_basis_returned():
    rows, bars = one([(100, 101, 99.5, 100.5), (100.5, 102, 100, 101)],
                     splits={("T", SESS[1])})
    v = of(rows, "VOID")
    assert len(v) == 1 and of(rows, "EXIT") == []
    f = pay(of(rows, "FILL")[0])
    assert pay(v[0])["cost_basis"] == pytest.approx(f["shares"] * f["entry_price"])
    assert sim.equity(rows, bars, START, ARM, SESS[-1]) == pytest.approx(START)


def test_a_large_gap_is_real_unless_a_split_or_halt_is_confirmed():
    rows, bars = one([(100, 101, 99.5, 100.5), (40, 41, 39, 40)])
    assert of(rows, "VOID") == []
    p = pay(of(rows, "EXIT")[0])
    assert p["reason"] == "gap_stop" and p["exit_price"] == 40  # the open, not the stop and not the entry price
    assert sim.equity(rows, bars, START, ARM, SESS[-1]) == pytest.approx(START + p["pnl"])
    assert p["pnl"] == pytest.approx(p["shares"] * (40 * 0.9995 - 100.05)) and p["pnl"] < -1000
    rows, _ = one([(100, 101, 99.5, 100.5), (230, 231, 229, 230)])
    assert of(rows, "VOID") == [] and pay(of(rows, "EXIT")[0])["reason"] == "gap_target"


def test_halt_voids():
    rows, _ = one([(100, 101, 99.5, 100.5), (100.5, 102, 100, 101)], halts={("T", SESS[1])})
    assert pay(of(rows, "VOID")[0])["reason"] == "halt"


def test_missing_bar_exits_at_the_last_close():
    bars = {"T": [(SESS[0], 100, 100, 100, 100), (SESS[1], 99, 99, 98, 98)]}  # then it stops trading
    rows = run(SESS, bars, {SESS[0]: [cand("T")]})
    ex = of(rows, "EXIT")
    assert len(ex) == 1 and of(rows, "VOID") == []
    assert ex[0]["date"] == SESS[2] and pay(ex[0])["reason"] == "no bar" and pay(ex[0])["exit_price"] == 98
    assert sim.equity(rows, bars, START, ARM, SESS[-1]) < START
    # a halt on the confirmed list is still refunded
    rows = run(SESS, bars, {SESS[0]: [cand("T")]}, halts={("T", SESS[2])})
    assert of(rows, "EXIT") == [] and pay(of(rows, "VOID")[0])["reason"] == "halt"


def test_missing_bar_for_as_of_session_is_retried_not_exited():
    bars = {"T": flat(100, SESS[:2])}
    rows = run(SESS, bars, {SESS[0]: [cand("T")]}, last=SESS[2])
    assert of(rows, "VOID") == [] and of(rows, "EXIT") == []
    rows = run(SESS, bars, {SESS[0]: [cand("T")]}, rows=rows, last=SESS[3])
    ex = of(rows, "EXIT")
    assert len(ex) == 1 and ex[0]["date"] == SESS[2] and pay(ex[0])["reason"] == "no bar"


def test_one_missing_bar_does_not_close_a_stock_that_trades_again():
    bars = {"T": [b for b in flat(100, SESS) if b[0] != SESS[2]]}
    ex = of(run(SESS, bars, {SESS[0]: [cand("T")]}), "EXIT")
    assert [(r["date"], pay(r)["reason"]) for r in ex] == [(SESS[4], "time")]
    crash = {"T": flat(100, SESS[:2]) + flat(60, SESS[3:])}  # it reopens lower: that loss counts
    p = pay(of(run(SESS, crash, {SESS[0]: [cand("T")]}), "EXIT")[0])
    assert p["reason"] == "gap_stop" and p["exit_price"] == 60
    late = {"T": flat(100, SESS[:4]) + flat(60, SESS[5:])}  # no bar on the last day of the hold: out at the next open
    entry = run(SESS, late, {SESS[0]: [cand("T")]}, last=SESS[3])
    ex = sim.settle(ARM, SESS[6], late, SESS, entry)
    assert len(ex) == 1 and ex[0]["date"] == SESS[5] and pay(ex[0])["exit_price"] == 60


def test_a_stock_the_feed_dropped_completely_leaves_with_a_flag():
    full = {"T": flat(100, SESS[:2])}
    entry = run(SESS, full, {SESS[0]: [cand("T")]}, last=SESS[1])
    assert sim.settle(ARM, SESS[3], {}, SESS, entry) == []  # the feed may come back during the hold
    ex = sim.settle(ARM, SESS[6], {}, SESS, entry)
    p = pay(ex[0])
    assert len(ex) == 1 and ex[0]["date"] == SESS[4] and p["reason"] == "no price"
    assert p["unpriced"] is True and p["exit_price"] == 100 and p["pnl"] < 0  # the entry open, never a made-up price
    assert sim.open_positions(entry + ex) == []


def test_an_exit_after_a_split_sized_gap_is_flagged():
    for nxt, flagged in ((40, True), (230, True), (96, False)):
        rows, _ = one([(100, 101, 99.5, 100.5), (nxt, nxt, nxt, nxt)])
        assert pay(of(rows, "EXIT")[0]).get("split_suspected", False) is flagged, nxt
    rows, _ = one([(100, 101, 99.5, 100.5), (40, 41, 39, 40)], atr=50.0)  # a wide stop holds on; the later exit says so
    p = pay(of(rows, "EXIT")[0])
    assert p["reason"] == "time" and p["split_suspected"] is True


def test_open_far_from_prior_close_on_entry_day_is_skipped_as_split():
    for entry_open in (40, 230):
        bars = {"T": [(SESS[0], 100, 100, 100, 100)] + [(d, entry_open, entry_open, entry_open, entry_open)
                                                         for d in SESS[1:]]}
        rows = run(SESS, bars, {SESS[1]: [cand("T")]})
        assert of(rows, "FILL") == []
        assert pay(of(rows, "SKIP")[0])["reason"] == "split suspected"


def test_open_inside_ratio_band_on_entry_day_still_fills():
    bars = {"T": [(SESS[0], 100, 100, 100, 100)] + [(d, 110, 110, 110, 110) for d in SESS[1:]]}
    rows = run(SESS, bars, {SESS[1]: [cand("T")]})
    assert len(of(rows, "FILL")) == 1


def test_naive_timestamp_is_rejected():
    for bad in ("2026-01-05T09:30:00", "2026-01-05"):
        with pytest.raises(ValueError):
            sim._ts(bad)
    assert sim._ts("2026-01-05T14:30:00Z") == sim._ts("2026-01-05T09:30:00-05:00")


def test_naive_decided_at_is_rejected_by_plan_fills():
    bars = {"T": flat(100, SESS)}
    with pytest.raises(ValueError):
        run(SESS, bars, {SESS[0]: [cand("T", decided="2026-01-02T15:00:00")]}, last=SESS[0])


def test_offsets_compare_correctly_across_dst_boundary():
    # 2026-03-09 is the first Monday after US DST began (03-08): open 09:30 EDT = 13:30Z.
    ss = ["2026-03-06", "2026-03-09", "2026-03-10"]
    bars = {"T": flat(100, ss)}
    open_edt = "2026-03-09T09:30:00-04:00"

    def go(decided):
        new = sim.plan_fills(ARM, ss[1], open_edt, [cand("T", decided=decided)], bars, ss, [], START)
        return new[0]

    # 09:29 EDT is before the open and fills; the same wall clock with the old -05:00 offset
    # (09:29 EST = 14:29Z) is after the open and is refused. Plain string order would get both wrong.
    assert go("2026-03-09T09:29:00-04:00")["event"] == "FILL"
    assert pay(go("2026-03-09T09:29:00-05:00"))["reason"] == "decided after open"
    # Friday's 16:00 EST close-time decision is before Monday's open.
    assert go("2026-03-06T16:00:00-05:00")["event"] == "FILL"


def test_same_session_exit_does_not_fund_same_session_open_fill():
    # A fills at S0 open (60% weight) and stops out at S1 close-of-day; B wants 60% at S1 open.
    # At S1 open A is still held, so there is no cash for B and gross would exceed the cap.
    a = [(SESS[0], 100, 101, 99.5, 100.5), (SESS[1], 100, 101, 96, 99)] + flat(99, SESS[2:])
    b = flat(100, SESS)
    bars = {"A": a, "B": b}
    plan = {SESS[0]: [cand("A")], SESS[1]: [cand("B")]}
    rows = run(SESS, bars, plan, weight=0.6)
    ex = [r for r in of(rows, "EXIT") if r["ticker"] == "A"][0]
    assert ex["date"] == SESS[1]
    sk = [r for r in of(rows, "SKIP") if r["ticker"] == "B"]
    assert len(sk) == 1 and pay(sk[0])["reason"] == "insufficient cash"
    assert [r for r in of(rows, "FILL") if r["ticker"] == "B"] == []


def test_exit_dated_at_session_still_counts_in_open_gross_and_cash():
    a = [(SESS[0], 100, 101, 99.5, 100.5), (SESS[1], 100, 101, 96, 99)] + flat(99, SESS[2:])
    bars = {"A": a, "B": flat(100, SESS)}
    rows = run(SESS, bars, {SESS[0]: [cand("A")]}, last=SESS[1])
    assert any(r["event"] == "EXIT" and r["date"] == SESS[1] for r in rows)
    # Rerun planning for S1 with the S1 EXIT already in the journal must still see A as held.
    fa = pay(of(rows, "FILL")[0])
    new = sim.plan_fills(ARM, SESS[1], open_ts(SESS[1]), [cand("B")], bars, SESS, rows, START, weight=0.1)
    f = pay(new[0])
    assert new[0]["event"] == "FILL"
    assert f["gross_after"] == pytest.approx(fa["shares"] * fa["entry_price"] + f["shares"] * f["entry_price"])
    cash = START - fa["shares"] * fa["entry_price"]
    assert f["equity_at_fill"] == pytest.approx(cash + fa["shares"] * 100.5)


def test_decided_after_open_is_refused():
    bars = {"T": flat(100, SESS)}
    for decided in (SESS[0] + "T14:30:00Z", SESS[0] + "T15:00:00Z"):
        rows = run(SESS, bars, {SESS[0]: [cand("T", decided=decided)]})
        assert of(rows, "FILL") == []
        sk = of(rows, "SKIP")[0]
        assert pay(sk)["reason"] == "decided after open"


def test_decided_just_before_open_fills():
    bars = {"T": flat(100, SESS)}
    rows = run(SESS, bars, {SESS[0]: [cand("T", decided=SESS[0] + "T14:29:59Z")]})
    assert len(of(rows, "FILL")) == 1


def test_shares_floored_and_size_is_two_percent():
    bars = {"T": flat(100, SESS)}
    f = pay(of(run(SESS, bars, {SESS[0]: [cand("T")]}), "FILL")[0])
    assert f["shares"] == 19  # floor(2000 / 100.05)
    assert f["entry_price"] == pytest.approx(100.05)
    assert f["stop"] == pytest.approx(97.05)
    assert f["target"] == pytest.approx(106.05)


def test_less_than_one_share_is_skipped():
    bars = {"T": flat(5000, SESS)}
    rows = run(SESS, bars, {SESS[0]: [cand("T")]})
    assert pay(of(rows, "SKIP")[0])["reason"] == "shares below one"


def test_max_ten_new_per_session():
    names = [f"T{i}" for i in range(12)]
    bars = {n: flat(100, SESS) for n in names}
    rows = run(SESS, bars, {SESS[0]: [cand(n) for n in names]}, last=SESS[0])
    assert len(of(rows, "FILL")) == 10
    assert [pay(r)["reason"] for r in of(rows, "SKIP")] == ["max new per session"] * 2


def test_cash_never_negative_skips_with_reason():
    bars = {n: flat(100, SESS) for n in ("A1", "A2")}
    rows = run(SESS, bars, {SESS[0]: [cand("A1"), cand("A2")]}, last=SESS[0], weight=0.6)
    assert len(of(rows, "FILL")) == 1
    assert pay(of(rows, "SKIP")[0])["reason"] == "insufficient cash"


def test_gross_cap_skips_with_reason():
    bars = {n: flat(100, SESS) for n in ("A1", "A2")}
    rows = run(SESS, bars, {SESS[0]: [cand("A1"), cand("A2")]}, last=SESS[0], gross_cap=0.03)
    assert len(of(rows, "FILL")) == 1
    assert pay(of(rows, "SKIP")[0])["reason"] == "gross cap"


def test_forced_exit_flagged_past_session_60():
    ss = nyse_calendar.sessions("2026-01-05", 64)
    bars = {"T": flat(100, ss)}
    rows = run(ss, bars, {ss[58]: [cand("T")]})
    ex = of(rows, "EXIT")[0]
    assert ex["date"] == ss[59]
    assert pay(ex)["forced_exit"] is True
    assert of(run(ss, bars, {ss[60]: [cand("T")]}), "FILL") == []


def test_experiment_sessions_come_from_nyse_calendar():
    assert sim.experiment_sessions("2026-01-05") == nyse_calendar.sessions("2026-01-05", 60)
    assert sim.experiment_sessions("2026-01-05", 15) == SESS
    assert "2026-01-19" not in SESS


def test_time_exit_counts_sessions_across_thanksgiving_and_weekend():
    ss = sim.experiment_sessions("2026-11-24", 10)
    bars = {"T": flat(100, ss)}
    rows = run(ss, bars, {ss[0]: [cand("T")]})
    ex = of(rows, "EXIT")
    assert len(ex) == 1
    # 11-24, 11-25, 11-27, 11-30, 12-01: Thanksgiving 11-26 and the 11-28/29 weekend are not held.
    assert ex[0]["date"] == "2026-12-01"
    assert pay(ex[0])["reason"] == "time"
    assert pay(ex[0])["sessions_held"] == 5


def test_sessions_with_weekend_date_are_rejected():
    bad = SESS[:5] + ["2026-01-10"] + SESS[5:]
    bars = {"T": flat(100, SESS)}
    with pytest.raises(ValueError, match="2026-01-10"):
        sim.settle(ARM, SESS[3], bars, bad, [])
    with pytest.raises(ValueError, match="2026-01-10"):
        sim.plan_fills(ARM, SESS[0], open_ts(SESS[0]), [cand("T")], bars, bad, [], START)


def test_sessions_with_holiday_are_rejected():
    bad = SESS[:10] + ["2026-01-19"] + SESS[10:]
    bars = {"T": flat(100, SESS)}
    with pytest.raises(ValueError, match="2026-01-19"):
        sim.settle(ARM, SESS[3], bars, bad, [])
    with pytest.raises(ValueError, match="2026-01-19"):
        sim.plan_fills(ARM, SESS[0], open_ts(SESS[0]), [cand("T")], bars, bad, [], START)


def test_sessions_out_of_order_are_rejected():
    bad = [SESS[1], SESS[0]] + SESS[2:]
    bars = {"T": flat(100, SESS)}
    with pytest.raises(ValueError, match=SESS[0]):
        sim.settle(ARM, SESS[3], bars, bad, [])
    with pytest.raises(ValueError, match=SESS[0]):
        sim.plan_fills(ARM, SESS[0], open_ts(SESS[0]), [cand("T")], bars, bad, [], START)


def test_six_wide_bars_with_volume_settle_like_five_wide():
    five = [(SESS[0], 100, 101, 99.5, 100.5), (SESS[1], 100.5, 102, 100, 101),
            (SESS[2], 101, 102, 96, 97)] + flat(97, SESS[3:])
    six = [tuple(b) + (1_000_000,) for b in five]
    plan = {SESS[0]: [cand("T")]}
    r5 = run(SESS, {"T": five}, plan)
    r6 = run(SESS, {"T": six}, plan)
    assert of(r5, "EXIT") and r6 == r5
    assert sim.equity(r6, {"T": six}, START, ARM, SESS[-1]) == \
        pytest.approx(sim.equity(r5, {"T": five}, START, ARM, SESS[-1]))


def test_rerun_adds_no_rows():
    bl = [(100, 101, 99.5, 100.5), (96, 97, 95, 96.5)]
    rows, bars = one(bl)
    again = run(SESS, bars, {SESS[0]: [cand("T")]}, rows=rows)
    assert again == rows
    assert sim.settle(ARM, SESS[-1], bars, SESS, rows) == []


def test_existing_fill_in_journal_blocks_new_fill():
    bars = {"T": flat(100, SESS)}
    rows = run(SESS, bars, {SESS[0]: [cand("T")]}, last=SESS[0])
    new = sim.advance(ARM, SESS[0], open_ts(SESS[0]), [cand("T")], bars, SESS, rows,
                      start_equity=START)
    assert new == []


# 15 session replay, all numbers by hand (5 bps costs, equity 100000, 2% = 2000 each):
# X enters S2 at open 100, ATR 2: entry 100.05, 19 sh (2000/100.05=19.99), basis 1900.95,
#   stop 97.05, target 106.05. Calm bars; time exit at close of S6 = 103.8, net 103.7481,
#   proceeds 1971.2139, pnl +70.2639.
# Y enters S2 at open 50, ATR 1: entry 50.025, 39 sh (2000/50.025=39.98), basis 1950.975,
#   target 53.025. S3 gaps open 53.5 >= target: fills at 53.025, net 52.9984875,
#   proceeds 2066.9410125, pnl +115.9660125.
# Z enters S2 at open 20, ATR 0.5: entry 20.01, 99 sh (2000/20.01=99.95), basis 1980.99,
#   stop 19.26. S2 low 19.0 <= stop: exit at 19.26, net 19.25037, proceeds 1905.78663,
#   pnl -75.20337.
# Equity at S2 close: cash 100000-1900.95-1950.975-1980.99+1905.78663 = 96072.87163,
#   marks X 19*100.5=1909.5, Y 39*50.5=1969.5 -> 99951.87163.
# Final equity = 100000 + 70.2639 + 115.9660125 - 75.20337 = 100111.0265425.
def test_fifteen_session_fixture_replay():
    s = SESS
    x = [(s[0], 100, 100, 100, 100), (s[1], 100, 101, 99.5, 100.5), (s[2], 101, 102, 100, 101.5),
         (s[3], 102, 103, 101, 102.5), (s[4], 103, 104, 102, 103), (s[5], 103, 104, 102, 103.8)]
    x += flat(103.8, s[6:])
    y = [(s[0], 50, 50, 50, 50), (s[1], 50, 51, 49.5, 50.5), (s[2], 53.5, 54, 53, 53.8)]
    y += flat(53.8, s[3:])
    z = [(s[0], 20, 20, 20, 20), (s[1], 20, 20.3, 19.0, 19.8)]
    z += flat(19.8, s[2:])
    bars = {"X": x, "Y": y, "Z": z}
    plan = {s[1]: [cand("X", 2.0), cand("Y", 1.0), cand("Z", 0.5)]}
    rows = run(s, bars, plan)
    assert [r["event"] for r in rows].count("FILL") == 3
    ex = {r["ticker"]: r for r in of(rows, "EXIT")}
    assert (ex["X"]["date"], ex["Y"]["date"], ex["Z"]["date"]) == (s[5], s[2], s[1])
    assert pay(ex["Z"])["pnl"] == pytest.approx(-75.20337)
    assert pay(ex["Y"])["pnl"] == pytest.approx(115.9660125)
    assert pay(ex["X"])["pnl"] == pytest.approx(70.2639)
    assert sim.equity(rows, bars, START, ARM, s[1]) == pytest.approx(99951.87163)
    final = sim.equity(rows, bars, START, ARM, s[-1])
    assert round(final, 2) == 100111.03
    assert final == pytest.approx(100111.0265425)


# property tests (stdlib random, fixed seeds)
def _random_case(seed):
    rng = random.Random(seed)
    n_s = rng.randint(12, 24)
    ss = nyse_calendar.sessions("2026-03-02", n_s)
    names = [f"S{i}" for i in range(rng.randint(3, 14))]
    bars, splits, halts = {}, set(), set()
    for n in names:
        px = rng.uniform(5, 400)
        rows = []
        for d in ss:
            gap = rng.choice([1, 1, 1, 1, rng.uniform(0.85, 1.15)])
            o = px * gap
            h = o * rng.uniform(1.0, 1.08)
            lo = o * rng.uniform(0.92, 1.0)
            c = rng.uniform(lo, h)
            if rng.random() < 0.97:
                rows.append((d, o, h, lo, c))
            px = c
            if rng.random() < 0.02:
                splits.add((n, d))
            if rng.random() < 0.02:
                halts.add((n, d))
        bars[n] = rows
    plan = {}
    for d in ss:
        k = rng.randint(0, len(names))
        picks = rng.sample(names, k)
        plan[d] = [cand(n, rng.uniform(0.2, 6.0),
                        decided=rng.choice([EARLY, d + "T14:00:00Z", d + "T14:30:00Z", d + "T16:00:00Z"]))
                   for n in picks]
    kw = {"weight": rng.choice([0.02, 0.02, 0.15, 0.4]), "gross_cap": rng.choice([1.0, 1.0, 0.3])}
    return ss, bars, plan, splits, halts, kw


@pytest.mark.parametrize("block", range(4))
def test_property_cash_gross_and_lookahead(block):
    for seed in range(block * 60, block * 60 + 60):
        ss, bars, plan, splits, halts, kw = _random_case(seed)
        rows = run(ss, bars, plan, splits=splits, halts=halts, **kw)
        closes = {t: {b[0]: b[4] for b in rs} for t, rs in bars.items()}
        for i, r in enumerate(rows):
            if r["event"] != "FILL":
                continue
            p = pay(r)
            d = r["date"]
            assert r["decided_at"] < open_ts(d), (seed, r)
            # Independent account at the open of d: only rows written before this FILL, and no
            # EXIT or VOID dated d or later (those happen after the open). Marks use closes before d.
            cash, held = START, {}
            for q in rows[:i]:
                qp = pay(q)
                key = (q["ticker"], qp.get("entry_session"))
                if q["event"] == "FILL":
                    cash -= qp["shares"] * qp["entry_price"]
                    held[key] = qp
                elif q["event"] in ("EXIT", "VOID") and q["date"] < d:
                    cash += qp["proceeds"] if q["event"] == "EXIT" else qp["cost_basis"]
                    held.pop(key)
            marks = open_cost = 0.0
            for (tk, entry), hp in held.items():
                px = hp["entry_price"]
                for day, c in sorted(closes[tk].items()):
                    if entry <= day < d:
                        px = c
                marks += hp["shares"] * px
                open_cost += hp["shares"] * hp["entry_price"]
            cost = p["shares"] * p["entry_price"]
            assert cash - cost >= -1e-6, (seed, r)
            assert p["equity_at_fill"] == pytest.approx(cash + marks), (seed, r)
            assert p["gross_after"] == pytest.approx(open_cost + cost), (seed, r)
            assert p["gross_after"] <= kw["gross_cap"] * p["equity_at_fill"] + 1e-6, (seed, r)
        cash = START
        for r in rows:
            p = pay(r)
            if r["event"] == "FILL":
                cash -= p["shares"] * p["entry_price"]
            elif r["event"] == "EXIT":
                cash += p["proceeds"]
            elif r["event"] == "VOID":
                cash += p["cost_basis"]
        assert cash >= -1e-6


@pytest.mark.parametrize("block", range(4))
def test_property_rerun_adds_zero_rows_and_one_fill_per_key(block):
    for seed in range(1000 + block * 60, 1000 + block * 60 + 60):
        ss, bars, plan, splits, halts, kw = _random_case(seed)
        rows = run(ss, bars, plan, splits=splits, halts=halts, **kw)
        again = run(ss, bars, plan, rows=rows, splits=splits, halts=halts, **kw)
        assert again == rows, seed
        keys = [(r["event"], r["ticker"], pay(r)["entry_session"]) for r in rows
                if r["event"] in ("FILL", "EXIT", "VOID")]
        assert len(keys) == len(set(keys)), seed
