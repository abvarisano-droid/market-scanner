"""The scan-day label fix (a stale session stops the run) joined with incomplete scans (they publish with a mark and
log no new call). The two must never be taken for each other. One test per order in which they meet: the SPY bar is
missing; SPY is there but many stocks are refused; the third (chart) download fails; a late or repeated run comes
for a date already logged. Fake prices only, no network."""
import json
from datetime import datetime, timezone

import pandas as pd
import pytest

from scanner import charts, data, pipeline, tracker, universe
from tests.fixtures.synthetic import END, fake_prices, patch_engine

DOW = ["Dow Jones"]


def utc(*a):
    return datetime(*a, tzinfo=timezone.utc)


def source(stale_spy=False, refuse=(), spy_refused_in_batch=False, spy_refused_alone=False, chart_fails=False):
    """A fake price source. Records every call as (tickers, period)."""
    calls = []

    def prices(tickers, period="1y", **k):
        calls.append((list(tickers), period))
        if period == charts.PERIOD and chart_fails:
            raise RuntimeError("Too Many Requests")
        alone = list(tickers) == [universe.BENCHMARK]
        out = {t: df for t, df in fake_prices(tickers).items() if t not in set(refuse)}
        if universe.BENCHMARK in out:
            if (alone and spy_refused_alone) or (not alone and spy_refused_in_batch):
                del out[universe.BENCHMARK]
            elif stale_spy:
                out[universe.BENCHMARK] = out[universe.BENCHMARK].iloc[:-1]  # no bar yet for END
        return out
    return prices, calls


def nothing_written(tmp_path):
    assert not pipeline.LATEST.exists() and not tracker.LEDGER.exists()
    assert not (tmp_path / "reports").exists() and not (tmp_path / "data" / "charts.json").exists()


def ledger_rows():
    return tracker.load().drop(columns=["chain"], errors="ignore").astype(str).values.tolist()


# ---- 1. the SPY bar is missing: the run stops, even when stocks are refused as well ----
def test_a_missing_spy_bar_stops_the_run_and_is_never_published_as_incomplete(tmp_path, monkeypatch):
    patch_engine(monkeypatch, tmp_path)
    prices, calls = source(stale_spy=True, refuse=universe.FALLBACK["Dow Jones"][:20])
    monkeypatch.setattr(data, "prices", prices)
    with pytest.raises(pipeline.StaleSession, match=END) as e:
        pipeline.run(indexes=DOW, live_constituents=False)
    assert "incomplete" not in str(e.value)
    assert all(t == [universe.BENCHMARK] for t, _ in calls)  # stopped before the big download: no counts, no mark
    nothing_written(tmp_path)


def test_spy_refused_outright_is_a_refused_download_not_a_stale_session(tmp_path, monkeypatch):
    """No SPY prices at all in every try says nothing about the session: the run stops, under its own name."""
    patch_engine(monkeypatch, tmp_path)
    prices, _ = source(spy_refused_alone=True)
    monkeypatch.setattr(data, "prices", prices)
    with pytest.raises(pipeline.BenchmarkRefused) as e:
        pipeline.run(indexes=DOW, live_constituents=False)
    assert not isinstance(e.value, pipeline.StaleSession) and "stale" not in str(e.value).lower()
    nothing_written(tmp_path)


# ---- 2. SPY has the bar but many stocks are refused: published with the mark, no new call ----
@pytest.mark.parametrize("spy_in_batch", (True, False), ids=("spy_arrives", "spy_refused_in_the_batch"))
def test_spy_there_but_many_stocks_refused_publishes_marked_and_logs_nothing(tmp_path, monkeypatch, spy_in_batch):
    """SPY's own batch can be one of the refused ones. The session's bar is known from the SPY check, so that is
    a refused download (incomplete), never a stale session."""
    patch_engine(monkeypatch, tmp_path)
    prices, _ = source(refuse=universe.FALLBACK["Dow Jones"][:20], spy_refused_in_batch=not spy_in_batch)
    monkeypatch.setattr(data, "prices", prices)
    res = pipeline.run(indexes=DOW, live_constituents=False)
    assert res["date"] == END and res["incomplete"] and res["incomplete"]["refused"] == 20
    assert res["fetch"]["prices"]["refused"] == 20  # SPY came from the SPY check: delivered, not refused
    assert tracker.load().empty and res["ledger"] == []
    assert json.loads(pipeline.LATEST.read_text())["incomplete"]["note"].startswith(f"The {END} scan is incomplete")


# ---- 3. the third (chart) download fails: a normal night, charts kept ----
def test_a_failed_chart_download_neither_stops_nor_marks_the_scan(tmp_path, monkeypatch):
    patch_engine(monkeypatch, tmp_path)
    store = tmp_path / "data" / "charts.json"
    store.parent.mkdir(parents=True)
    old = {"AAPL": {"t": "AAPL", "asof": "2026-10-23"}}
    store.write_text(json.dumps(old))
    prices, calls = source(chart_fails=True)
    monkeypatch.setattr(data, "prices", prices)
    res = pipeline.run(indexes=DOW, live_constituents=False)
    assert any(p == charts.PERIOD for _, p in calls)  # the chart download was tried
    assert res["date"] == END and res["incomplete"] is None and res["fetch"]["prices"]["refused"] == 0
    assert len(tracker.load()) > 0 and set(tracker.load()["date"].dt.strftime("%Y-%m-%d")) == {END}
    assert json.loads(store.read_text()) == old  # the last good file stays


# ---- 4. a late or repeated run for a date already logged ----
def test_late_and_repeated_runs_for_a_logged_date_add_nothing(tmp_path, monkeypatch):
    patch_engine(monkeypatch, tmp_path)
    tracker.log_picks([{"ticker": "GONE", "call": "Bullish", "price": 10.0, "lens": "swing"}], 100.0,
                      today="2026-10-01")
    prices, _ = source(refuse=["GONE"])  # the source no longer knows GONE
    monkeypatch.setattr(data, "prices", prices)
    monkeypatch.setattr(pipeline, "_RUN_ID", "first")
    first = pipeline.run(indexes=DOW, live_constituents=False)
    logged = ledger_rows()
    gone = lambda: next(r for r in json.loads(pipeline.LATEST.read_text())["ledger"] if r["ticker"] == "GONE")
    count = gone()["silent_scans"]
    assert first["date"] == END and len(logged) > 1 and count == 1

    # a backup start after midnight UTC, by another run: same session, nothing logged again, the count stands
    monkeypatch.setattr(pipeline, "_RUN_ID", "backup")
    monkeypatch.setattr(pipeline, "_now", lambda: utc(2026, 10, 31, 3, 47))
    again = pipeline.run(indexes=DOW, live_constituents=False)
    assert again["date"] == END and again["incomplete"] is None
    assert ledger_rows() == logged and gone()["silent_scans"] == count

    # the same date asked for again on an incomplete night: published with the mark, nothing logged, count stands
    monkeypatch.setattr(pipeline, "_RUN_ID", "catch-up")
    monkeypatch.setattr(pipeline, "_now", lambda: utc(2026, 11, 2, 22, 0))  # Monday 11-02 has closed since
    monkeypatch.setenv("SCAN_SESSION", END)
    prices, _ = source(refuse=["GONE", *universe.FALLBACK["Dow Jones"][:20]])
    monkeypatch.setattr(data, "prices", prices)
    complete = {p: p.read_bytes() for p in tmp_path.rglob("*") if p.is_file()}
    with pytest.raises(RuntimeError, match="complete scan of " + END):  # it never goes over a complete scan of its date
        pipeline.run(indexes=DOW, live_constituents=False)
    assert {p: p.read_bytes() for p in tmp_path.rglob("*") if p.is_file()} == complete
    assert ledger_rows() == logged and gone()["silent_scans"] == count

    # a late run with no SCAN_SESSION labels the newest closed session; the data stops at 10-30, so it stops
    monkeypatch.delenv("SCAN_SESSION")
    monkeypatch.setattr(pipeline, "_RUN_ID", "late")
    before = pipeline.LATEST.read_text()
    with pytest.raises(pipeline.StaleSession, match="2026-11-02"):
        pipeline.run(indexes=DOW, live_constituents=False)
    assert ledger_rows() == logged and pipeline.LATEST.read_text() == before
