"""Yahoo 401 "Invalid Crumb" handling in scanner.data: detect per call, refresh once per wave, retry once."""
import logging
import sys
import threading
import types

import pytest

from scanner import data

BODY = ('401 Client Error: Unauthorized for url: https://query2.finance.yahoo.com/v10/finance/quoteSummary/A '
        '{"finance":{"error":{"code":"Unauthorized","description":"Invalid Crumb"}}}')
FILLED = {"sector": "Tech", "currentPrice": 10.0}


class Raised401(Exception):
    def __init__(self):
        super().__init__("HTTP Error 401")
        self.response = types.SimpleNamespace(status_code=401, text="")


def logged_401():
    logging.getLogger("yfinance").error(BODY)
    return {}


def raised_401():
    raise Raised401()


@pytest.fixture
def env(tmp_path, monkeypatch):
    """Fake yfinance whose per-ticker answers are scripted: each entry is a dict or a callable."""
    script: dict[str, list] = {}
    asked: list[str] = []
    lock = threading.Lock()

    def ticker(t):
        class T:
            @property
            def info(self):
                with lock:
                    asked.append(t)
                    step = script[t].pop(0) if len(script[t]) > 1 else script[t][0]
                return step() if callable(step) else step
        return T()

    drops, sleeps = [], []
    monkeypatch.setitem(sys.modules, "yfinance", types.SimpleNamespace(Ticker=ticker))
    monkeypatch.setattr(data, "CACHE", tmp_path)
    monkeypatch.setattr(data, "_drop_yahoo_crumb", lambda: drops.append(1))
    monkeypatch.setattr(data, "_sleep", sleeps.append)
    monkeypatch.setattr(data, "_crumb_gen", 0)
    monkeypatch.setattr(data, "_crumb_streak", 0)
    monkeypatch.setattr(data, "_crumb_refreshes", 0)
    return types.SimpleNamespace(script=script, asked=asked, drops=drops, sleeps=sleeps)


def test_logged_401_then_success_refreshes_and_retries_once(env):
    env.script["A"] = [logged_401, FILLED]
    row = data._info("A")
    assert row["sector"] == "Tech"
    assert len(env.drops) == 1 and env.sleeps == [2] and env.asked == ["A", "A"]


def test_raised_401_then_success(env):
    env.script["A"] = [raised_401, FILLED]
    assert data._info("A")["sector"] == "Tech"
    assert len(env.drops) == 1 and env.sleeps == [2]


def test_invalid_crumb_text_in_an_exception_counts(env):
    def boom():
        raise RuntimeError("Invalid Crumb")
    env.script["A"] = [boom, FILLED]
    assert data._info("A")["sector"] == "Tech" and len(env.drops) == 1


def test_persistent_401_refreshes_once_and_returns_empty(env):
    env.script["A"] = [logged_401]
    row = data._info("A")
    assert data._empty(row)
    assert env.asked == ["A", "A"] and len(env.drops) == 1 and env.sleeps == [2]


def test_empty_answer_without_401_costs_nothing(env):
    env.script["DEAD"] = [{}]
    assert data._empty(data._info("DEAD"))
    assert env.asked == ["DEAD"] and env.drops == [] and env.sleeps == []


def test_unrelated_error_log_is_not_a_401(env):
    def other():
        logging.getLogger("yfinance").error("404 Not Found for DEAD")
        return {}
    env.script["DEAD"] = [other]
    data._info("DEAD")
    assert env.drops == [] and env.asked == ["DEAD"]


def test_a_hit_from_one_call_does_not_leak_into_the_next(env):
    env.script["A"] = [logged_401, FILLED]
    env.script["B"] = [{}]
    data._info("A")
    data._info("B")
    assert len(env.drops) == 1 and env.asked == ["A", "A", "B"]


def test_refresh_is_single_flight_per_generation(env):
    g = data._crumb_generation()
    data._refresh_crumb(g)
    data._refresh_crumb(g)  # same recorded generation: someone already refreshed
    assert len(env.drops) == 1
    assert len(env.sleeps) == 2  # the second caller still backs off before retrying


def test_threaded_wave_of_401s_refreshes_once(env):
    tickers = [f"T{i}" for i in range(4)]
    gate = threading.Barrier(4)

    def first():
        try:
            gate.wait(timeout=2)  # let the first four calls overlap, all on the same generation
        except threading.BrokenBarrierError:
            pass
        return logged_401()

    for t in tickers:
        env.script[t] = [first, FILLED]
    df = data.fundamentals(tickers, workers=4, retry_rounds=(), sleep=lambda s: None)
    assert df.attrs["fetch"]["failed"] == 0
    # one refresh for the wave, plus the one session-start drop from fundamentals()
    assert len(env.drops) == 2 and df.attrs["fetch"]["crumb_refreshes"] == 1


def test_backoff_doubles_caps_and_resets_on_success(env):
    for _ in range(6):
        data._refresh_crumb(data._crumb_generation())
    assert env.sleeps == [2, 4, 8, 16, 30, 30]
    env.script["A"] = [FILLED]
    data._info("A")  # a non-empty answer resets the streak
    data._refresh_crumb(data._crumb_generation())
    assert env.sleeps[-1] == 2


def test_fundamentals_drops_crumb_once_before_any_info_call(env, monkeypatch):
    events = []
    monkeypatch.setattr(data, "_drop_yahoo_crumb", lambda: events.append("drop"))
    monkeypatch.setattr(data, "_info", lambda t: events.append(("info", t)) or {**{k: None for k in data.FUNDAMENTAL_FIELDS}, "sector": "X"})
    data.fundamentals(["A", "B"], workers=1, retry_rounds=(), sleep=lambda s: None)
    assert events == ["drop", ("info", "A"), ("info", "B")]


def test_fundamentals_counts_crumb_refreshes(env):
    env.script["A"] = [logged_401, FILLED]
    env.script["B"] = [FILLED]
    df = data.fundamentals(["A", "B"], workers=1, retry_rounds=(), sleep=lambda s: None)
    assert df.attrs["fetch"] == {"requested": 2, "ok": 2, "recovered": 0, "failed": 0, "skipped": 0,
                                  "stale": 0, "crumb_refreshes": 1}


def test_handler_is_attached_once_and_not_leaked(env):
    env.script["A"] = [FILLED]
    for _ in range(3):
        data._info("A")
    mine = [h for h in logging.getLogger("yfinance").handlers if isinstance(h, data._CrumbLogHandler)]
    assert len(mine) == 1


EMPTY = {k: None for k in data.FUNDAMENTAL_FIELDS}


def test_retry_round_stops_asking_once_the_budget_runs_out(monkeypatch):
    now = [0.0]
    monkeypatch.setattr(data, "_clock", lambda: now[0])
    monkeypatch.setattr(data, "_drop_yahoo_crumb", lambda: None)
    asked = []

    def fake_info(t):
        asked.append(t)
        if asked.count(t) > 1:  # only retry asks cost time in this scenario
            now[0] += 4
        return dict(EMPTY)

    monkeypatch.setattr(data, "_info", fake_info)
    names = ["A", "B", "C", "D", "E"]
    df = data.fundamentals(names, workers=1, retry_rounds=((0, 1),), sleep=lambda s: None, budget=10)
    # deadline 10: A ends at 4, B at 8, C at 12; D and E are not asked
    assert asked == names + ["A", "B", "C"]
    assert df.attrs["fetch"]["skipped"] == 2 and df.attrs["fetch"]["failed"] == 5
    assert list(df.index) == names


def test_backoff_that_would_pass_the_deadline_is_not_slept(env, monkeypatch):
    monkeypatch.setattr(data, "_clock", lambda: 0.0)
    env.script["A"] = [logged_401, FILLED]
    df = data.fundamentals(["A"], workers=1, retry_rounds=(), sleep=lambda s: None, budget=1)
    assert env.sleeps == [] and env.asked == ["A"]  # the 2s backoff would end past the 1s deadline
    assert df.attrs["fetch"]["failed"] == 1 and df.attrs["fetch"]["skipped"] == 0


def test_nothing_is_skipped_with_plenty_of_budget(env, monkeypatch):
    monkeypatch.setattr(data, "_clock", lambda: 0.0)
    env.script["A"] = [{}, FILLED]
    env.script["B"] = [logged_401, FILLED]
    df = data.fundamentals(["A", "B"], workers=1, retry_rounds=((0, 1),), sleep=lambda s: None, budget=600)
    assert df.attrs["fetch"]["skipped"] == 0 and df.attrs["fetch"]["failed"] == 0
    assert env.sleeps == [2]


def test_deadline_is_cleared_after_fundamentals(env, monkeypatch):
    monkeypatch.setattr(data, "_clock", lambda: 0.0)
    env.script["A"] = [FILLED]
    data.fundamentals(["A"], workers=1, retry_rounds=(), sleep=lambda s: None, budget=1)
    assert getattr(data._local, "deadline", None) is None
    env.script["B"] = [logged_401, FILLED]
    assert data._info("B")["sector"] == "Tech"  # direct call still backs off and retries
    assert env.sleeps == [2]


def test_deadline_is_cleared_when_fundamentals_raises(env, monkeypatch):
    monkeypatch.setattr(data, "_clock", lambda: 0.0)

    def boom():
        raise RuntimeError("boom")
    monkeypatch.setattr(data, "_drop_yahoo_crumb", boom)
    with pytest.raises(RuntimeError):
        data.fundamentals(["A"], workers=1, retry_rounds=(), sleep=lambda s: None, budget=1)
    monkeypatch.setattr(data, "_drop_yahoo_crumb", lambda: None)
    assert getattr(data._local, "deadline", None) is None
    env.script["B"] = [logged_401, FILLED]
    assert data._info("B")["sector"] == "Tech"  # direct call still backs off and retries
    assert env.sleeps == [2]


@pytest.mark.parametrize("other_session", [None, 1e9])
def test_retry_round_keeps_its_own_deadline_when_another_session_changes_shared_state(monkeypatch, other_session):
    now = [0.0]
    monkeypatch.setattr(data, "_clock", lambda: now[0])
    monkeypatch.setattr(data, "_drop_yahoo_crumb", lambda: None)
    monkeypatch.setattr(data, "_deadline", None, raising=False)  # legacy module global, if it still exists
    asked = []

    def fake_info(t):
        asked.append(t)
        if asked.count(t) > 1:
            if t == "A":  # the first retry ask of the round
                data._deadline = other_session  # another session overwrites the shared global on the first retry ask
            now[0] += 4
        return dict(EMPTY)

    monkeypatch.setattr(data, "_info", fake_info)
    names = ["A", "B", "C", "D", "E"]
    df = data.fundamentals(names, workers=1, retry_rounds=((0, 1),), sleep=lambda s: None, budget=10)
    assert asked == names + ["A", "B", "C"]
    assert df.attrs["fetch"]["skipped"] == 2 and df.attrs["fetch"]["failed"] == 5


def test_two_overlapping_fundamentals_calls_each_honor_their_own_deadline(env, monkeypatch):
    monkeypatch.setattr(data, "_clock", lambda: 0.0)
    barrier = threading.Barrier(2, timeout=10)

    def meet_then_401():
        barrier.wait()  # both calls are inside their first pass at the same moment
        return logged_401()

    env.script["SHORT"] = [meet_then_401, FILLED]
    env.script["LONG"] = [meet_then_401, FILLED]
    out, errs = {}, []

    def run(name, budget):
        try:
            out[name] = data.fundamentals([name], workers=1, retry_rounds=(), sleep=lambda s: None, budget=budget)
        except BaseException as exc:  # noqa: BLE001
            errs.append(exc)

    threads = [threading.Thread(target=run, args=("SHORT", 1)), threading.Thread(target=run, args=("LONG", 600))]
    for t in threads:
        t.start()
    for t in threads:
        t.join(20)
    assert errs == []
    assert out["SHORT"].attrs["fetch"]["failed"] == 1   # its 2s backoff would pass its 1s deadline: not slept
    assert out["LONG"].attrs["fetch"]["failed"] == 0    # plenty of budget: slept and recovered
    assert env.sleeps == [2]


def test_backoff_ignores_a_shared_deadline_set_by_other_code(env, monkeypatch):
    monkeypatch.setattr(data, "_clock", lambda: 0.0)
    monkeypatch.setattr(data, "_deadline", None, raising=False)

    def clobber_then_401():
        data._deadline = None  # some other session resets the shared global mid-call
        return logged_401()

    env.script["A"] = [clobber_then_401, FILLED]
    df = data.fundamentals(["A"], workers=1, retry_rounds=(), sleep=lambda s: None, budget=1)
    assert env.sleeps == [] and df.attrs["fetch"]["failed"] == 1  # still its own 1s deadline
    monkeypatch.setattr(data, "_crumb_streak", 0)  # the failed call above left a streak; start the backoff fresh
    env.script["B"] = [logged_401, FILLED]
    assert data._info("B")["sector"] == "Tech"  # direct call has no deadline: sleeps and retries
    assert env.sleeps == [2]
