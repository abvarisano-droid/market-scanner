"""Backtester end to end on made-up bars: reruns, trial log, locked period, baselines, verdict. Offline."""
import json
import random
import re

import pytest

from scanner.backtest import baselines, checks, config, engine, rules, run, sessions, trials
from scanner.backtest.bars import DataError
from scanner.backtest.made_up import made_up

NAMES = ["AAA", "BBB", "CCC", "DDD"]
START, END = "2017-01-03", "2023-12-29"


@pytest.fixture(autouse=True)
def fewer_random_rules(monkeypatch):
    monkeypatch.setattr(config, "RANDOM_COUNT", 200)


@pytest.fixture(scope="module")
def noise():
    return made_up(["SPY", *NAMES], "2015-06-01", END, seed=7)


@pytest.fixture(scope="module")
def trending():
    return {**made_up(["SPY"], "2015-06-01", END, seed=8), **made_up(NAMES, "2015-06-01", END, seed=9, regime=120)}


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
    a, b = go(FAST, noise, tmp_path / "a.csv"), go(FAST, noise, tmp_path / "b.csv")
    assert json.dumps(a, sort_keys=True) == json.dumps(b, sort_keys=True)
    assert run.report(a) == run.report(b)
    assert (tmp_path / "a.csv").read_bytes() == (tmp_path / "b.csv").read_bytes()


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
    assert go(FAST, trending, log, open_final=True)["verdict"] == "worth a pretend-money test"


def test_the_verdict_words_are_the_only_ones():
    assert run.VERDICTS == ("no evidence", "weak evidence", "worth a pretend-money test")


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
        assert starts(on) == starts(on2)


def test_a_rule_that_never_trades_beats_no_random_rule(noise, tmp_path):
    idle = rules.Rule("idle", "x", "x", "x", lambda day, h: [], {})
    out = go(idle, noise, tmp_path / "t.csv")
    assert out["result"]["build"]["random"]["share_beaten"] == 0 and out["verdict"] == "no evidence"


def test_baselines_pay_the_same_costs(noise, tmp_path):
    b = go(FAST, noise, tmp_path / "t.csv")["result"]["build"]
    assert b["spy"]["trades"] == 1 and b["equal_weight"]["trades"] == len(NAMES)
    # $100,000 all in at 15 bps: 100,000 - 100,000 / 1.0015
    assert b["spy"]["costs_paid"] == pytest.approx(149.7753, abs=1e-3)


# ---- locked final period ------------------------------------------------------------
def test_the_final_period_is_locked_and_every_opening_is_counted(noise, tmp_path):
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
