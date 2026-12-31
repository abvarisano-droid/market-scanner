"""A scan is labelled with the closed session the gate asked for, or it publishes nothing.

Dec 2026 (pull requests 98, 99, 103, 108): Yahoo had no SPY bar yet for the session that had closed hours before,
_asof took the earlier of SPY's last bar and the closed session, and the run published the day before again under
that day's label. Pull request 101 was the other half: SPY had a partial bar for the open session but none for the
closed one, so 12-21 bars went out labelled 12-22. No network: fake prices only."""
import json
from datetime import date, datetime, timezone

import pandas as pd
import pytest

from scanner import data, pipeline, tracker, universe, watchdog
from tests.fixtures.synthetic import END, fake_prices, patch_engine


def utc(*a):
    return datetime(*a, tzinfo=timezone.utc)


def _spy_without(days, extra=None):
    """fake_prices with SPY missing the given dates, optionally with one extra SPY bar (a partial session)."""
    calls = []

    def prices(tickers, period="1y", n=300):
        calls.append(list(tickers))
        out = fake_prices(tickers, period, n)
        if universe.BENCHMARK in out:
            df = out[universe.BENCHMARK]
            df = df[~df.index.isin(pd.DatetimeIndex(days))]
            if extra:
                bar = df.iloc[[-1]].copy()
                bar.index = pd.DatetimeIndex([extra])
                df = pd.concat([df, bar])
            out[universe.BENCHMARK] = df
        return out
    return prices, calls


@pytest.fixture
def env(tmp_path, monkeypatch):
    patch_engine(monkeypatch, tmp_path)
    slept = []
    monkeypatch.setattr(pipeline, "_sleep", slept.append)
    return tmp_path, slept


def _nothing_published(tmp_path):
    assert not (tmp_path / "latest_scan.json").exists()
    assert not tracker.LEDGER.exists()
    assert not (tmp_path / "reports").exists()


def test_stale_benchmark_retries_then_stops_and_publishes_nothing(env, monkeypatch):
    tmp_path, slept = env
    prices, calls = _spy_without([END])  # Yahoo has no bar yet for Friday 10-30
    monkeypatch.setattr(data, "prices", prices)
    monkeypatch.setattr(pipeline, "_now", lambda: utc(2026, 10, 31, 1, 15))  # closed session: 10-30
    with pytest.raises(pipeline.StaleSession, match="2026-10-30") as e:
        pipeline.run(live_constituents=False)
    assert "2026-10-29" in str(e.value)  # says what the price source did have
    bench_only = [c for c in calls if c == [universe.BENCHMARK]]
    assert len(bench_only) == pipeline.FRESH_TRIES and len(calls) == pipeline.FRESH_TRIES  # no full download
    assert len(slept) == pipeline.FRESH_TRIES - 1 and sum(slept) <= 20 * 60  # a short while, never for ever
    _nothing_published(tmp_path)


def test_bar_that_arrives_on_a_retry_is_used(env, monkeypatch):
    tmp_path, slept = env
    stale, _ = _spy_without([END])
    tries = {"n": 0}

    def prices(tickers, period="1y", n=300):
        if tickers == [universe.BENCHMARK]:
            tries["n"] += 1
            if tries["n"] == 1:
                return stale(tickers, period, n)
        return fake_prices(tickers, period, n)

    monkeypatch.setattr(data, "prices", prices)
    monkeypatch.setattr(pipeline, "_now", lambda: utc(2026, 10, 31, 1, 15))
    res = pipeline.run(live_constituents=False)
    assert res["date"] == END and tries["n"] == 2 and len(slept) == 1
    assert set(tracker.load()["date"].dt.strftime("%Y-%m-%d")) == {END}


def test_missing_closed_bar_behind_a_partial_bar_stops(env, monkeypatch):
    """The pull request 101 case: a partial bar for the open session hides that the closed session has no bar."""
    tmp_path, _ = env
    prices, _ = _spy_without([END], extra="2026-11-02")
    monkeypatch.setattr(data, "prices", prices)
    monkeypatch.setattr(pipeline, "_now", lambda: utc(2026, 11, 2, 19, 0))  # Monday 14:00 New York: closed is 10-30
    with pytest.raises(pipeline.StaleSession, match="2026-10-30"):
        pipeline.run(live_constituents=False)
    _nothing_published(tmp_path)


def test_full_download_without_the_bar_also_stops(env, monkeypatch):
    """The SPY check passes but the big download comes back without the bar: still nothing goes out."""
    tmp_path, _ = env
    stale, _ = _spy_without([END])
    monkeypatch.setattr(data, "prices", lambda t, period="1y", n=300:
                        fake_prices(t, period, n) if t == [universe.BENCHMARK] else stale(t, period, n))
    monkeypatch.setattr(pipeline, "_now", lambda: utc(2026, 10, 31, 1, 15))
    with pytest.raises(pipeline.StaleSession):
        pipeline.run(live_constituents=False)
    _nothing_published(tmp_path)


def test_scan_session_pins_the_label_the_gate_asked_for(env, monkeypatch):
    monkeypatch.setenv("SCAN_SESSION", "2026-10-29")
    monkeypatch.setattr(pipeline, "_now", lambda: utc(2026, 10, 30, 21, 40))  # a newer session closed since the gate
    res = pipeline.run(live_constituents=False)
    assert res["date"] == "2026-10-29"


def test_scan_session_that_has_not_closed_is_refused(env, monkeypatch):
    tmp_path, _ = env
    monkeypatch.setenv("SCAN_SESSION", "2026-11-02")
    monkeypatch.setattr(pipeline, "_now", lambda: utc(2026, 10, 31, 1, 15))
    with pytest.raises(pipeline.StaleSession, match="has not closed"):
        pipeline.run(live_constituents=False)
    _nothing_published(tmp_path)


def test_gate_accepts_only_the_session_it_asked_for():
    assert watchdog.accept_scan("2026-12-22", date(2026, 12, 22))
    assert not watchdog.accept_scan("2026-12-21", date(2026, 12, 22))  # pull requests 98 and 99
    assert not watchdog.accept_scan(None, date(2026, 12, 22))


def test_accept_scan_cli(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(watchdog, "ROOT", tmp_path)
    (tmp_path / "data").mkdir()
    scan = tmp_path / "data" / "latest_scan.json"
    monkeypatch.setattr(watchdog, "_now", lambda: utc(2026, 12, 24, 2, 6))  # the pull request 103 run
    monkeypatch.setattr(watchdog, "scan_dates_from_git", lambda: [date(2026, 12, 22)])
    monkeypatch.delenv("SCAN_SESSION", raising=False)
    scan.write_text(json.dumps({"date": "2026-12-22"}))
    assert watchdog.main(["--accept-scan"]) == 1
    assert "2026-12-23" in capsys.readouterr().err
    scan.write_text(json.dumps({"date": "2026-12-23"}))
    assert watchdog.main(["--accept-scan"]) == 0
    monkeypatch.setenv("SCAN_SESSION", "2026-12-22")  # the session the gate asked for wins over the clock
    assert watchdog.main(["--accept-scan"]) == 1


def test_need_scan_hands_the_session_to_the_scan(tmp_path, monkeypatch, capsys):
    out = tmp_path / "gh_out"
    monkeypatch.setenv("GITHUB_OUTPUT", str(out))
    monkeypatch.setattr(watchdog, "_now", lambda: utc(2026, 12, 24, 2, 6))
    monkeypatch.setattr(watchdog, "scan_dates_from_git", lambda: [date(2026, 12, 22)])
    monkeypatch.setattr(watchdog, "remote_branch_exists", lambda d, run=None: False)
    assert watchdog.main(["--need-scan"]) == 0
    assert out.read_text().splitlines() == ["session=2026-12-23", "need=true"]


def test_the_nightly_workflow_pins_the_session_and_checks_the_label_before_anything_is_committed():
    import yaml
    doc = yaml.safe_load((pipeline.ROOT / ".github" / "workflows" / "daily-scan.yml").read_text())
    gate, scan = doc["jobs"]["gate"], doc["jobs"]["scan"]
    pin = "${{ needs.gate.outputs.session }}"
    assert gate["outputs"]["session"] == "${{ steps.check.outputs.session }}" and scan["needs"] == "gate"
    (check,) = [s for s in gate["steps"] if s.get("id") == "check"]
    forced = check["run"].split("else")[0]
    assert "need=true" in forced and "'session='" in forced and forced.count('>> "$GITHUB_OUTPUT"') == 2
    runs = [s.get("run", "").strip() for s in scan["steps"]]
    at, ok = runs.index("python run_scan.py"), runs.index("python -m scanner.watchdog --accept-scan")
    assert ok == at + 1 and scan["steps"][at]["env"]["SCAN_SESSION"] == scan["steps"][ok]["env"]["SCAN_SESSION"] == pin
    assert "continue-on-error" not in scan["steps"][ok] and "if" not in scan["steps"][ok]
    assert [s["name"] for s in scan["steps"] if "SCAN_SESSION" in (s.get("env") or {})] == [scan["steps"][i]["name"] for i in (at, ok)]
    (commit,) = [s for s in scan["steps"] if s.get("id") == "commit"]
    assert " data/published.csv " in commit["run"]
    waits = (pipeline.FRESH_TRIES - 1) * pipeline.FRESH_WAIT / 60
    (paper,) = [s for s in scan["steps"] if str(s.get("name", "")).startswith("Paper book")]
    # neither the wait nor the book step eats the time a slow night needs
    assert scan["timeout-minutes"] >= 45 + waits + paper["timeout-minutes"]
