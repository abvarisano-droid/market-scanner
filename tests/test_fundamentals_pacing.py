"""Yahoo fundamentals: pacing, a cache that survives between nights, and honest stale fallback. No network.

Dec 2026: the first pass fired ~2,350 calls in ~20s; Yahoo rate-limited the crumb after ~540 and every later call
failed at once (28% coverage for weeks). See the comment above INFO_RETRY_ROUNDS in scanner/data.py.
"""
import json
import os
import threading
import time

import pytest

from scanner import data, health


def _row(**kw):
    return {**{k: None for k in data.FUNDAMENTAL_FIELDS}, "sector": "Tech", "marketCap": 1e9, **kw}


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setattr(data, "CACHE", tmp_path)
    monkeypatch.setattr(data, "_drop_yahoo_crumb", lambda: None)
    monkeypatch.setattr(data, "_sleep", lambda s: None)
    monkeypatch.setattr(data, "_crumb_gen", 0)
    monkeypatch.setattr(data, "_crumb_streak", 0)
    monkeypatch.setattr(data, "_crumb_refreshes", 0)
    return tmp_path


def _write(path, ticker, row, age_hours, stamp=True):
    body = {**row, "_fetched": time.time() - age_hours * 3600} if stamp else row
    f = path / f"info_{ticker}.json"
    f.write_text(json.dumps(body))
    if not stamp:  # old-format file: only the mtime says how old it is
        t = time.time() - age_hours * 3600
        os.utime(f, (t, t))
    return f


# ---- pacer -----------------------------------------------------------------------------------------------------
def test_pacer_spaces_call_starts_across_threads(monkeypatch):
    clock = [100.0]
    waits = []
    monkeypatch.setattr(data, "_pace_clock", lambda: clock[0])
    monkeypatch.setattr(data, "_pace_sleep", waits.append)
    monkeypatch.setattr(data, "_next_call", 0.0)
    for _ in range(4):
        data._pace(0.25)
    assert waits == [0.25, 0.5, 0.75]  # first call goes at once, each later one gets its own slot


def test_pacer_off_when_interval_is_zero(monkeypatch):
    waits = []
    monkeypatch.setattr(data, "_pace_sleep", waits.append)
    data._pace(0)
    assert waits == []


def test_fundamentals_paces_every_yahoo_call(env, monkeypatch):
    paced = []
    monkeypatch.setattr(data, "_pace", paced.append)
    monkeypatch.setattr(data, "_ask", lambda t: (data._pace(data._local.interval), (_row(), False))[1])
    data.fundamentals(["A", "B", "C"], workers=3, retry_rounds=(), sleep=lambda s: None, interval=0.3)
    assert paced == [0.3, 0.3, 0.3]
    assert getattr(data._local, "interval", 0) == 0  # not left behind on the calling thread


def test_direct_info_calls_are_not_paced(env, monkeypatch):
    seen = []
    monkeypatch.setattr(data, "_pace", seen.append)
    monkeypatch.setattr(data, "_ensure_crumb_handler", lambda: None)
    import yfinance as yf

    class T:
        def __init__(self, t):
            self.info = _row()

    monkeypatch.setattr(yf, "Ticker", T)
    data._info("A")
    assert seen == [0]


def test_real_pacing_holds_the_rate_with_many_workers(env, monkeypatch):
    starts = []
    lock = threading.Lock()

    def ask(t):
        data._pace(data._local.interval)
        with lock:
            starts.append(time.monotonic())
        return _row(), False

    monkeypatch.setattr(data, "_ask", ask)
    monkeypatch.setattr(data, "_next_call", 0.0)
    data.fundamentals([f"T{i}" for i in range(6)], workers=6, retry_rounds=(), sleep=lambda s: None, interval=0.05)
    starts.sort()
    gaps = [b - a for a, b in zip(starts, starts[1:])]
    assert min(gaps) >= 0.04  # 16 threads used to fire together; now starts are spaced


# ---- cache across nights -----------------------------------------------------------------------------------------
def test_fresh_cached_row_skips_yahoo(env, monkeypatch):
    _write(env, "A", _row(trailingPE=12), age_hours=data.FRESH_HOURS - 1)
    monkeypatch.setattr(data, "_ask", lambda t: pytest.fail("asked Yahoo for a fresh row"))
    assert data._info("A")["trailingPE"] == 12


def test_row_older_than_fresh_window_is_asked_again(env, monkeypatch):
    _write(env, "A", _row(trailingPE=12), age_hours=data.FRESH_HOURS + 1)
    monkeypatch.setattr(data, "_ask", lambda t: (_row(trailingPE=13), False))
    assert data._info("A")["trailingPE"] == 13
    stored = json.loads((env / "info_A.json").read_text())
    assert stored["trailingPE"] == 13 and time.time() - stored["_fetched"] < 60


def test_fetch_time_comes_from_the_row_not_the_file(env, monkeypatch):
    # a CI cache restore can give every file a new mtime; the stored stamp still says the row is old
    f = _write(env, "A", _row(trailingPE=12), age_hours=data.FRESH_HOURS + 5)
    os.utime(f, None)
    monkeypatch.setattr(data, "_ask", lambda t: (_row(trailingPE=13), False))
    assert data._info("A")["trailingPE"] == 13


def test_old_format_file_uses_mtime(env, monkeypatch):
    _write(env, "A", _row(trailingPE=12), age_hours=1, stamp=False)
    monkeypatch.setattr(data, "_ask", lambda t: pytest.fail("asked Yahoo for a fresh row"))
    assert data._info("A")["trailingPE"] == 12


def test_stamp_never_leaks_into_the_table(env, monkeypatch):
    _write(env, "A", _row(), age_hours=1)
    monkeypatch.setattr(data, "_ask", lambda t: pytest.fail("asked Yahoo"))
    df = data.fundamentals(["A"], workers=1, retry_rounds=(), sleep=lambda s: None)
    assert "_fetched" not in df.columns and list(df.columns) == data.FUNDAMENTAL_FIELDS


def test_corrupt_cache_file_is_ignored(env, monkeypatch):
    (env / "info_A.json").write_text("{not json")
    monkeypatch.setattr(data, "_ask", lambda t: (_row(trailingPE=9), False))
    assert data._info("A")["trailingPE"] == 9


# ---- stale fallback --------------------------------------------------------------------------------------------
def test_stale_row_stands_in_when_yahoo_will_not_answer(env, monkeypatch):
    _write(env, "OLD", _row(trailingPE=11), age_hours=5 * 24)            # inside STALE_DAYS
    _write(env, "ANCIENT", _row(trailingPE=8), age_hours=(data.STALE_DAYS + 1) * 24)
    monkeypatch.setattr(data, "_ask", lambda t: (_row(trailingPE=20), False) if t == "LIVE" else ({}, True))
    df = data.fundamentals(["LIVE", "OLD", "ANCIENT"], workers=1, retry_rounds=((0, 1),), sleep=lambda s: None)
    assert df.loc["LIVE", "trailingPE"] == 20 and df.loc["OLD", "trailingPE"] == 11
    assert df.loc["ANCIENT"].isna().all()
    fetch = df.attrs["fetch"]
    assert fetch["stale"] == 1 and fetch["failed"] == 1 and fetch["ok"] == 2 and fetch["recovered"] == 0


def test_stale_row_does_not_refresh_the_cache_stamp(env, monkeypatch):
    _write(env, "OLD", _row(), age_hours=5 * 24)
    before = json.loads((env / "info_OLD.json").read_text())["_fetched"]
    monkeypatch.setattr(data, "_ask", lambda t: ({}, False))
    data.fundamentals(["OLD"], workers=1, retry_rounds=(), sleep=lambda s: None)
    assert json.loads((env / "info_OLD.json").read_text())["_fetched"] == before  # still ages out after 14 days


def test_retry_rounds_wait_long_enough_for_the_throttle():
    # 5s and 15s pauses recovered 0 of 1,696 on 2026-12-07; Yahoo's 429 window lasts minutes
    assert data.INFO_RETRY_ROUNDS and min(p for p, _ in data.INFO_RETRY_ROUNDS) >= 60
    assert max(n for _, n in data.INFO_RETRY_ROUNDS) <= 2


# ---- health --------------------------------------------------------------------------------------------------------
def _scan(stale, passed=100):
    table = [{"sector": "Tech"}] * passed
    return {"date": "2026-12-08", "table": table,
            "funnel": {"mispricing": {"universe": passed, "with_data": passed, "passed_checks": passed, "scored": passed}},
            "fetch": {"fundamentals": {"requested": passed, "ok": passed, "failed": 0, "recovered": 0, "stale": stale}}}


def test_health_warns_when_many_rows_are_stale():
    row = health.build(_scan(stale=30))
    assert row["status"] == "warn" and "30 stocks are from the cache" in row["warnings"]


def test_health_quiet_for_a_few_stale_rows():
    assert health.build(_scan(stale=5))["status"] == "ok"
