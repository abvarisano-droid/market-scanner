"""Backtester end to end on made-up bars: reruns, trial log, locked period, baselines, verdict. Offline."""
import json
import random
import re

import pytest

from scanner.backtest import baselines, checks, config, engine, rules, run, sessions, trials
from scanner.backtest.bars import DataError
from scanner.backtest.made_up import made_up
from scripts import backtest_false_alarms, backtest_power

NAMES = ["AAA", "BBB", "CCC", "DDD"]
START, END = "2017-01-03", "2023-12-29"
LATE = "2025-12-31"  # four final years, enough for the 30 finished trades a slow trend rule needs


@pytest.fixture(autouse=True)
def fewer_random_rules(monkeypatch):
    monkeypatch.setattr(config, "RANDOM_COUNT", 200)


@pytest.fixture(scope="module")
def noise():
    return made_up(["SPY", *NAMES], "2015-06-01", END, seed=7)


@pytest.fixture(scope="module")
def trending():
    return {**made_up(["SPY"], "2015-06-01", LATE, seed=8), **made_up(NAMES, "2015-06-01", LATE, seed=9, regime=120)}


def coin(day, history):
    """Holds each name on a coin toss that lasts a month. Repeatable, and knows nothing."""
    return [t for t in history if random.Random(day[:7] + t).random() < 0.5]


COIN = rules.Rule("coin", "Toss a coin each month.", "None.", "It should always fail.", coin, {})
FAST = rules.Rule("above-20", "Hold a name above its 20 day average.", "Made-up trends.", "No edge over chance.",
                  rules.above_average(20), {"days": 20})


def go(rule, bars, log, **kw):
    kw = {"start": START, "end": END, "now": "2026-12-24T15:00:00Z", **kw}
    return run.backtest(rule, NAMES, load=lambda tickers, end: ({t: bars[t] for t in tickers}, "MADE-UP BARS"),
                        log_path=log, **kw)


# ---- reruns -------------------------------------------------------------------
def test_a_rerun_gives_the_same_bytes(noise, tmp_path):
    log = tmp_path / "t.csv"  # the report names its log, so both runs use the same path
    a, first = go(FAST, noise, log), log.read_bytes()
    log.unlink()
    b = go(FAST, noise, log)
    assert json.dumps(a, sort_keys=True) == json.dumps(b, sort_keys=True)
    assert run.report(a) == run.report(b)
    assert log.read_bytes() == first


def test_a_rerun_on_the_same_log_counts_again_but_the_result_is_the_same(noise, tmp_path):
    a, b = go(FAST, noise, tmp_path / "t.csv"), go(FAST, noise, tmp_path / "t.csv")
    assert a["result"] == b["result"] and a["result_sha256"] == b["result_sha256"]
    assert (a["trials"]["runs"], b["trials"]["runs"]) == (1, 2) and b["trials"]["different_ideas"] == 1


# ---- verdicts -------------------------------------------------------------------
def test_a_random_rule_is_rejected(noise, tmp_path):
    out = go(COIN, noise, tmp_path / "t.csv")
    assert out["result"]["build"]["rule"]["round_trips"] >= config.MIN_ROUND_TRIPS  # rejected on merit, not for being idle
    assert out["verdict"] == "no evidence"


def test_random_rules_are_not_let_through_more_often_than_promised(noise, tmp_path):
    passed = 0
    for i in range(12):
        toss = lambda day, h, i=i: [t for t in h if random.Random(f"{i}{day[:7]}{t}").random() < 0.5]  # noqa: E731
        out = go(rules.Rule(f"coin{i}", "x", "x", "x", toss, {"i": i}), noise, tmp_path / "t.csv")
        passed += out["verdict"] != "no evidence"
    assert passed == 0 and out["trials"]["runs"] == 12


def test_a_real_edge_in_made_up_trends_is_seen_and_needs_the_final_period_for_the_top_verdict(trending, tmp_path):
    log = tmp_path / "t.csv"
    assert go(FAST, trending, log)["verdict"] == "weak evidence"
    assert go(FAST, trending, log, open_final=True, end=LATE)["verdict"] == "passed every test here"


def test_a_rule_that_reads_tomorrow_from_outside_its_bars_is_flagged_as_too_good(noise, tmp_path):
    """No check can see this cheat, so the flag and the reader are all there is."""
    rises = {t: {a[0]: b[4] > a[4] for a, b in zip(noise[t], noise[t][1:])} for t in NAMES}
    peek = rules.Rule("peek", "x", "x", "x", lambda day, h: [t for t in h if rises[t].get(day)], {})
    out = go(peek, noise, tmp_path / "t.csv")
    assert out["result"]["build"]["rule"]["sharpe"] > 10
    text = run.report(out)
    assert "look for a mistake" in "".join(text.splitlines(keepends=True)[4:8])  # right under the verdict
    honest = run.report(go(FAST, noise, tmp_path / "u.csv"))
    assert "look for a mistake" not in honest
    for t in (text, honest):
        assert "cannot see data a rule gets from anywhere else" in t and "a person has to read the rule" in t


def test_the_allowance_for_luck_never_adds_up_to_more_than_5_percent():
    """However many ideas are tried. By hand: 0.05 / (1 x 2) = 2.5% for the first look, 0.05 / (3 x 4) for the third."""
    assert run.allowance(1) == pytest.approx(0.025) and run.allowance(3) == pytest.approx(0.05 / 12)
    assert 0.049 < sum(run.allowance(k) for k in range(1, 1000)) <= 0.05


def test_a_final_period_with_few_finished_trades_is_weak_evidence_at_most(trending, tmp_path):
    """The same rule and bars that pass with four final years, cut to two of them."""
    out = go(FAST, trending, tmp_path / "t.csv", open_final=True, end=END)
    assert out["verdict"] == "weak evidence"
    assert out["reasons"][-1] == "Final period: only 20 finished trades, 30 are needed"


def test_the_report_calls_the_deflated_sharpe_a_confidence_level_and_says_what_it_can_miss(noise, tmp_path):
    text = run.report(go(FAST, noise, tmp_path / "t.csv"))
    assert "confidence level" in text and "The chance that the true" not in text
    assert "can miss a small real edge" in text and "Measured on made-up bars" in text


def test_the_verdict_words_are_the_only_ones():
    assert run.VERDICTS == ("no evidence", "weak evidence", "passed every test here")


# ---- baselines --------------------------------------------------------------------
def test_random_rules_trade_as_often_and_stay_in_as_long_as_the_rule(noise):
    days = sessions.between(START, "2019-12-31")
    bars = engine.freeze({t: noise[t] for t in NAMES})
    market = engine.Market(bars, NAMES, days)
    targets = engine.decide(bars, NAMES, days, coin)
    twin = baselines.shuffled(market, targets, random.Random(1))
    assert twin != targets
    for t in NAMES:
        on, on2 = [t in x for x in targets[:-1]], [t in x for x in twin[:-1]]
        assert sum(on) == sum(on2)
        starts = lambda s: sum(b and not a for a, b in zip([False] + s, s))  # noqa: E731
        assert abs(starts(on) - starts(on2)) <= 12  # 3 years make 12 pieces, so 11 places where they meet, and the turn


def test_luck_passes_the_random_test_about_as_often_as_it_says_when_names_move_together(monkeypatch):
    """200 rules that toss a coin to hold all of 20 names or none. With 19 random rules a pass at 5 percent means
    beating every one of them, so 10 passes are expected; luck gives 3 to 18 about 99 times in 100. Seeds are fixed.
    The full measure is scripts/backtest_false_alarms.py."""
    monkeypatch.setattr(config, "RANDOM_COUNT", 19)
    got = backtest_false_alarms.chances(200, 20, "2016-01-04", "2017-03-31")
    assert 3 <= sum(c <= 0.05 for c in got) <= 18


def test_random_rules_move_all_names_on_the_same_day_and_keep_a_late_name_in_its_own_days(noise):
    days = sessions.between(START, "2019-12-31")
    late = days[200]
    bars = engine.freeze({**{t: noise[t] for t in NAMES}, "DDD": [r for r in noise["DDD"] if r[0] >= late]})
    market = engine.Market(bars, NAMES, days)
    all_in = engine.decide(bars, NAMES, days, lambda day, h: list(h) if day[5:7] in ("01", "02", "06") else [])
    twin = baselines.shuffled(market, all_in, random.Random(1))
    assert twin != all_in
    assert all(len({t in x for t in NAMES[:3]}) == 1 for x in twin)
    held = lambda rows: sum("DDD" in x for x in rows[:-1])  # noqa: E731
    assert held(twin) == held(all_in) and not any("DDD" in x for x in twin[:200])


def test_a_rule_that_never_trades_beats_no_random_rule(noise, tmp_path):
    idle = rules.Rule("idle", "x", "x", "x", lambda day, h: [], {})
    out = go(idle, noise, tmp_path / "t.csv")
    assert out["result"]["build"]["random"]["share_beaten"] == 0 and out["verdict"] == "no evidence"


def test_baselines_pay_the_same_costs(noise, tmp_path):
    b = go(FAST, noise, tmp_path / "t.csv")["result"]["build"]
    assert b["spy"]["trades"] == 1 and b["equal_weight"]["trades"] == len(NAMES)
    # $100,000 all in at 15 bps: 100,000 - 100,000 / 1.0015
    assert b["spy"]["costs_paid"] == pytest.approx(149.7753, abs=1e-3)


def test_a_delisted_name_stays_in_the_test_and_its_loss_hits_the_rule_and_the_baseline(noise, tmp_path):
    left = "2018-06-01"
    bars = {**noise, "AAA": [r for r in noise["AAA"] if r[0] < left]}
    always = rules.Rule("always", "x", "x", "x", lambda day, h: list(h), {})
    with pytest.raises(DataError, match="AAA.*in a row"):
        go(always, bars, tmp_path / "t.csv")
    cheap, fair = (go(always, bars, tmp_path / f"{px}.csv", delisted={"AAA": (left, px)}) for px in (0.01, bars["AAA"][-1][4]))
    for side in ("rule", "equal_weight"):
        assert cheap["result"]["build"][side]["total_return"] < fair["result"]["build"][side]["total_return"] - 0.1
    assert "AAA left on 2018-06-01 at $0.01" in run.report(cheap)
    # a delisting inside the locked period is not used, nor told, before that period is opened
    later = go(always, noise, tmp_path / "l.csv", delisted={"AAA": ("2023-06-01", 0.01)})
    assert later["data"]["delisted"] == {} and later["result"] == go(always, noise, tmp_path / "m.csv")["result"]
    with pytest.raises(ValueError, match="ZZZ"):
        go(always, noise, tmp_path / "n.csv", delisted={"ZZZ": (left, 1.0)})


# ---- locked final period ------------------------------------------------------------
def test_the_final_period_is_locked_and_every_opening_is_counted(noise, tmp_path, monkeypatch):
    monkeypatch.setattr(config, "RANDOM_COUNT", 400)  # enough to open on the log's third run: 1/401 is under 0.05/12
    log = tmp_path / "t.csv"
    shut = go(FAST, noise, log)
    assert shut["result"]["final"] is None and shut["final_period"]["times_opened"] == 0
    assert shut["data"]["last_bar_used"] < config.FINAL_START
    assert "LOCKED" in run.report(shut)
    first = go(FAST, noise, log, open_final=True)
    second = go(COIN, noise, log, open_final=True)
    assert first["result"]["final"]["from"] >= config.FINAL_START
    assert [first["final_period"]["times_opened"], second["final_period"]["times_opened"]] == [1, 2]
    assert sum(r["event"] == "FINAL_OPEN" for r in trials.read(log)) == 2


def test_a_second_opening_for_the_same_rule_is_refused(noise, tmp_path):
    log = tmp_path / "t.csv"
    go(FAST, noise, log, open_final=True)
    before = log.read_bytes()
    with pytest.raises(trials.TrialLogError, match="above-20.*T0001"):
        go(FAST, noise, log, open_final=True, start="2018-01-02")  # other dates do not buy a second look
    assert log.read_bytes() == before
    assert go(FAST, noise, log)["trials"]["runs"] == 2  # the build period can still be run, and counts


def test_a_new_name_for_the_same_rule_does_not_buy_a_second_look(noise, tmp_path):
    log = tmp_path / "t.csv"
    go(FAST, noise, log, open_final=True)
    before = log.read_bytes()
    renamed = rules.Rule("brand-new", "y", "y", "y", rules.above_average(20), {"label": "changed"})
    with pytest.raises(trials.TrialLogError, match="brand-new.*T0001"):
        go(renamed, noise, log, open_final=True)
    assert log.read_bytes() == before
    other = rules.Rule("above-50", "y", "y", "y", rules.above_average(50), {"days": 50})  # same code, another number
    assert go(other, noise, log, open_final=True)["final_period"]["times_opened"] == 2


def test_two_runs_at_once_cannot_both_open_the_final_period(noise, tmp_path):
    """The second run starts and finishes while the first one is still loading its bars."""
    log = tmp_path / "t.csv"

    def load(tickers, end):
        go(FAST, noise, log, open_final=True)
        return {t: noise[t] for t in tickers}, "MADE-UP BARS"

    with pytest.raises(trials.TrialLogError, match="already opened"):
        run.backtest(FAST, NAMES, START, END, load=load, log_path=log, open_final=True, now="2026-12-24T15:00:00Z")
    assert trials.times_opened(trials.read(log)) == 1
    assert trials.read(log)[-1]["event"] == "FAILED"


def test_a_new_log_is_called_out_because_it_forgets_earlier_openings(noise, tmp_path):
    log = tmp_path / "t.csv"
    said = "This trial log is new"
    assert said in run.report(go(FAST, noise, log))
    assert said not in run.report(go(FAST, noise, log))


def test_an_edge_that_dies_at_twice_the_cost_is_no_evidence(trending, tmp_path):
    out = go(FAST, trending, tmp_path / "t.csv")
    build = out["result"]["build"]
    assert out["verdict"] == "weak evidence"
    assert build["double_cost"]["rule"]["sharpe"] < build["rule"]["sharpe"]
    build["double_cost"]["rule"]["sharpe"] = build["double_cost"]["equal_weight"]["sharpe"]
    word, why = run.judge(out["result"], 1, out["trials"]["deflated_sharpe"], 0)
    assert word == "no evidence" and "twice the cost" in why[0]


def test_locked_days_cannot_change_a_build_result(noise, tmp_path):
    changed = {t: [r if r[0] < config.FINAL_START else [r[0], *[x * 1.5 for x in r[1:5]], r[5]] for r in rows]
               for t, rows in noise.items()}
    a, b = go(FAST, noise, tmp_path / "a.csv"), go(FAST, changed, tmp_path / "b.csv")
    assert a["result"] == b["result"] and a["data"] == b["data"]


def test_moving_the_lock_after_the_log_has_started_is_refused(noise, tmp_path, monkeypatch):
    go(FAST, noise, tmp_path / "t.csv")
    monkeypatch.setattr(config, "FINAL_START", "2023-01-01")
    with pytest.raises(trials.TrialLogError, match="2022-01-01"):
        go(FAST, noise, tmp_path / "t.csv")


# ---- trial log -------------------------------------------------------------------------
def test_the_idea_is_on_disk_before_the_data_is_loaded(noise, tmp_path):
    log, seen = tmp_path / "t.csv", []

    def load(tickers, end):
        seen.extend(r["event"] for r in trials.read(log))
        return {t: noise[t] for t in tickers}, "MADE-UP BARS"

    run.backtest(FAST, NAMES, START, END, load=load, log_path=log, now="2026-12-24T15:00:00Z")
    assert seen == ["GENESIS", "IDEA"]
    assert [r["event"] for r in trials.read(log)] == ["GENESIS", "IDEA", "RESULT"]
    idea = json.loads(trials.read(log)[1]["payload"])
    assert idea["idea"] == FAST.idea and idea["names"] == NAMES and len(idea["code_sha256"]) == 64


def test_each_log_row_carries_the_time_it_was_written(noise, tmp_path, monkeypatch):
    ticks = iter(f"2026-12-24T15:00:{s:02d}Z" for s in range(60))
    monkeypatch.setattr(run, "utc_now", lambda: next(ticks))
    go(FAST, noise, tmp_path / "t.csv", now=None)
    idea, result = trials.read(tmp_path / "t.csv")[1:]
    assert idea["written_at"] < result["written_at"]


def test_a_failed_run_counts(noise, tmp_path):
    log = tmp_path / "t.csv"

    def broken(day, history):
        raise RuntimeError("bug in the rule")

    with pytest.raises(RuntimeError):
        go(rules.Rule("broken", "x", "x", "x", broken, {}), noise, log)
    assert trials.read(log)[-1]["event"] == "FAILED"
    assert go(FAST, noise, log)["trials"]["runs"] == 2


def test_an_edit_to_the_log_is_caught_and_stops_the_next_run(noise, tmp_path):
    log = tmp_path / "t.csv"
    go(FAST, noise, log)
    go(COIN, noise, log)
    text = log.read_text()
    log.write_text(text.replace("above-20", "above-21", 1))
    with pytest.raises(trials.TrialLogError, match="row 2"):
        go(FAST, noise, log)
    lines = text.splitlines(keepends=True)
    log.write_text("".join(lines[:2] + lines[4:]))  # the first run taken out
    with pytest.raises(trials.TrialLogError, match="does not match"):
        go(FAST, noise, log)


def test_more_ideas_tried_lowers_the_deflated_sharpe(noise, tmp_path):
    log = tmp_path / "t.csv"
    first = go(FAST, noise, log)["trials"]
    for _ in range(3):
        last = go(FAST, noise, log)["trials"]
    assert first["luck_sharpe"] == 0 and last["luck_sharpe"] > 0
    assert last["deflated_sharpe"] < first["deflated_sharpe"] / 2


def test_a_leaky_engine_gets_no_result_and_the_run_still_counts(noise, tmp_path, monkeypatch):
    monkeypatch.setattr(engine, "visible", lambda rows, n: rows[:n + 1])
    with pytest.raises(checks.LookAheadError):
        go(rules.RULES["above-200-day-average"], noise, tmp_path / "t.csv")
    assert [r["event"] for r in trials.read(tmp_path / "t.csv")][-2:] == ["IDEA", "FAILED"]


# ---- report and command line -------------------------------------------------------------
def test_the_report_says_what_it_must_and_gives_no_advice(noise, tmp_path):
    text = run.report(go(FAST, noise, tmp_path / "t.csv", open_final=True))
    assert "MADE-UP BARS" in "".join(text.splitlines(keepends=True)[:4])
    for must in ("twice the cost", "Survivorship bias", "Ideas tried", "Deflated Sharpe", "random rules", "not advice", "2017", "2023"):
        assert must in text
    assert not re.search(r"\b(buy|sell|works|recommend\w*|should)\b", text, re.I)
    assert "\u2014" not in text


def test_command_line_offline(noise, tmp_path, capsys, monkeypatch):
    bars, names = tmp_path / "bars.json", tmp_path / "names.txt"
    bars.write_text(json.dumps(noise))
    names.write_text("# made up\nAAA\nBBB  # comment\n\nCCC\nDDD\nAAA\n")
    args = ["--rule", "above-200-day-average", "--names", str(names), "--from", START, "--to", END,
            "--bars", str(bars), "--log", str(tmp_path / "t.csv"), "--out", str(tmp_path / "out")]
    assert run.main(args) == 0
    shown = capsys.readouterr().out
    saved = json.loads((tmp_path / "out" / "T0001-above-200-day-average.json").read_text())
    assert saved["names"] == NAMES and saved["verdict"] in run.VERDICTS and saved["verdict"] in shown
    assert (tmp_path / "out" / "T0001-above-200-day-average.txt").read_text() in shown
    assert run.main([*args[:7], "2016-01-01", *args[8:]]) == 1  # ends before it starts: refused, still one line
    assert "2016-01-01" in capsys.readouterr().err


def test_a_name_with_no_bars_in_the_period_is_an_error_not_a_silent_drop(noise, tmp_path):
    late = {**noise, "DDD": [r for r in noise["DDD"] if r[0] >= config.FINAL_START]}
    with pytest.raises(DataError, match="DDD"):
        go(FAST, late, tmp_path / "t.csv")


# ---- what the report must not let a reader miss ------------------------------------
CANNOT = "This run cannot pass, whatever the rule: raise RANDOM_COUNT. This says nothing about the idea."


def test_a_run_with_too_few_random_rules_says_first_that_it_cannot_pass(noise, tmp_path, monkeypatch):
    monkeypatch.setattr(config, "RANDOM_COUNT", 19)  # by hand: 1/20 is above the first look's 0.025
    text = run.report(go(COIN, noise, tmp_path / "t.csv"))
    assert CANNOT in text and text.index(CANNOT) < text.index("Verdict:")
    assert "build period after 1 look(s)" in text and "final period after" not in text


NOT_OPENED = ("Not opened: this run cannot pass, whatever the rule. Raise RANDOM_COUNT first. "
              "The final period is still unused.")


def test_a_run_that_cannot_pass_does_not_use_up_the_final_period(noise, tmp_path, monkeypatch):
    log, ends = tmp_path / "t.csv", []
    monkeypatch.setattr(config, "RANDOM_COUNT", 19)

    def load(tickers, end):
        ends.append(end)
        return {t: noise[t] for t in tickers}, "MADE-UP BARS"

    with pytest.raises(ValueError, match=re.escape(NOT_OPENED)):
        run.backtest(COIN, NAMES, START, END, load=load, log_path=log, open_final=True)
    assert ends == []  # no bars were even loaded
    assert [r["event"] for r in trials.read(log)] == ["GENESIS", "IDEA", "FAILED"]  # the try still counts as an idea
    monkeypatch.setattr(config, "RANDOM_COUNT", 200)
    assert go(COIN, noise, log, open_final=True)["final_period"] == {
        "starts": config.FINAL_START, "opened_now": True, "times_opened": 1}


def test_a_refused_opening_leaves_earlier_looks_in_the_log(noise, tmp_path, monkeypatch):
    log = tmp_path / "t.csv"
    go(COIN, noise, log, open_final=True)
    before = trials.read(log)
    monkeypatch.setattr(config, "RANDOM_COUNT", 19)
    with pytest.raises(ValueError, match="Not opened"):
        go(FAST, noise, log, open_final=True)
    after = trials.read(log)
    assert after[:len(before)] == before and trials.times_opened(after) == 1


def test_a_run_that_can_pass_does_not_say_it_cannot(noise, tmp_path, monkeypatch):
    monkeypatch.setattr(config, "RANDOM_COUNT", 39)  # by hand: 1/40 is exactly the first look's 0.025
    log = tmp_path / "t.csv"
    assert CANNOT not in run.report(go(COIN, noise, log, open_final=True))
    assert CANNOT in run.report(go(FAST, noise, log))  # the second look's limit is 1/120


def test_the_report_names_the_trial_log_and_warns_unless_it_is_the_default(noise, tmp_path, monkeypatch):
    other = run.report(go(FAST, noise, tmp_path / "other.csv"))
    assert f"Trial log: {tmp_path / 'other.csv'}," in other and "not the default trial log" in other
    monkeypatch.setattr(config, "LOG_PATH", str(tmp_path / "usual.csv"))
    usual = run.report(go(FAST, noise, tmp_path / "usual.csv"))
    assert f"Trial log: {tmp_path / 'usual.csv'}," in usual and "not the default trial log" not in usual


def test_the_report_says_how_trades_are_counted_and_what_a_new_name_does(noise, tmp_path):
    text = run.report(go(FAST, noise, tmp_path / "t.csv"))
    assert "Many names leaving on one day count as that many finished trades, though it was one decision." in text
    assert "edited and given a new name counts as a new idea" in text


def test_the_power_script_plants_an_edge_that_the_tester_can_find(noise):
    plain = made_up(["AAA"], START, END, seed=3, drift=0.0003, vol=0.012)
    assert made_up(["AAA"], START, END, seed=3, drift=0.0003, vol=0.012, edge=0.0) == plain
    assert backtest_power.one((0.002, 0))[2] != "no evidence"  # twice the largest edge the report quotes
