"""Offline end-to-end test with fake market data. No network."""
import json
import pandas as pd

from scanner import pipeline, tracker, universe
from tests.fixtures.synthetic import fake_prices, patch_engine


def test_run(tmp_path, monkeypatch):
    patch_engine(monkeypatch, tmp_path)
    rows = [{"ticker": t, "name": "", "sector": "", "weight": ""} for t in ["AAPL"] + [f"RUT{i:03d}" for i in range(40)]]
    universe.write_russell_cache("2026-10-29", rows, tmp_path / "r.csv")
    monkeypatch.setattr(universe, "RUSSELL_CACHE", tmp_path / "r.csv")
    res = pipeline.run(live_constituents=False)
    assert len(res["table"]) > 150 and len(res["indexes"]) == len(universe.INDEXES)
    assert {p["call"] for p in res["picks"]} <= {"Bullish", "Bearish", "Neutral"}
    assert all(p["thesis"] for p in res["picks"])
    assert (tmp_path / "reports" / "latest.md").exists()
    ch = json.loads((tmp_path / "data" / "charts.json").read_text())  # candles for every called ticker
    assert set(ch) == {r["ticker"] for r in res["ledger"]} and all(c["fan"] for c in ch.values())
    f = res["funnel"]
    for k in ("mispricing", "short_term", "swing"):
        assert f[k]["universe"] >= f[k]["with_data"] >= f[k]["passed_checks"] >= f[k]["scored"] >= 0
    # Russell 2000 is scanned; AAPL is in both S&P 500 and Russell (here) so it keeps both tags
    assert f["by_index"]["Russell 2000"] == 41 and f["by_index_stages"]["passed_checks"]["Russell 2000"] <= 41
    assert sum(f["by_index"].values()) > f["mispricing"]["universe"]  # overlaps count in every index
    assert next(r for r in res["table"] if r["ticker"] == "AAPL")["indexes"][0] == "S&P 500" and "Russell 2000" in next(r for r in res["table"] if r["ticker"] == "AAPL")["indexes"]
    assert res["scorecard"]["status"] == "still noise"
    led = tracker.load()
    assert set(led["lens"]) == {"mispricing", "short_term", "swing"}
    # backdate calls 70 days and confirm the scorecard grades them on 5/20/60 windows
    led["date"] = pd.Timestamp("2026-07-01")
    led.to_csv(tracker.LEDGER, index=False)
    hist = {t: d["Close"] for t, d in fake_prices(list(led.ticker) + ["SPY"]).items()}
    ev = tracker.evaluate(tracker.load(), hist, hist["SPY"])
    sc = tracker.scorecard(ev, tracker.trading_days(tracker.load(), hist["SPY"]))
    assert 0 <= sc["hit_rate_60d"] <= 1 and sc["status"] == "enough days to read"


def test_asof_is_the_us_session_and_skips_relog(tmp_path, monkeypatch):
    """A market with a bar after SPY's last date (an Asian session already open when a late run starts) no longer
    moves the as-of date forward; that bar is cut off instead (2026-11-01 back-end fix, was max across markets)."""
    from scanner import data
    from tests.fixtures.synthetic import make_prices, patch_engine
    patch_engine(monkeypatch, tmp_path)

    def prices_with_later_bar(tickers, period="1y", n=300):
        out = fake_prices(tickers, period, n)
        for t, df in out.items():
            if t == "SPY":
                continue
            extra = df.iloc[[-1]].copy()
            extra.index = extra.index + pd.Timedelta(days=1)  # a market with one bar after SPY's last date
            out[t] = pd.concat([df, extra])
            break
        return out

    monkeypatch.setattr(data, "prices", prices_with_later_bar)
    spy_last = pd.Timestamp(fake_prices(["SPY"])["SPY"].index[-1]).normalize()
    res = pipeline.run(live_constituents=False)
    assert pd.Timestamp(res["date"]) == spy_last
    from datetime import datetime, timezone
    monkeypatch.setattr(pipeline, "_now", lambda: datetime(2026, 11, 5, 22, tzinfo=timezone.utc))
    monkeypatch.setattr(pipeline, "_RUN_ID", "a-later-run")
    led0 = tracker.load()
    led0["thesis"] = "marker"
    led0.to_csv(tracker.LEDGER, index=False)
    n = len(led0)
    import pytest
    # 11-05 has closed but SPY's last bar is 10-30: the run stops instead of publishing 10-30 again (Dec 2026 repeats)
    with pytest.raises(pipeline.StaleSession):
        pipeline.run(live_constituents=False)
    assert len(tracker.load()) == n and set(tracker.load()["thesis"]) == {"marker"}  # untouched


def test_evaluate_aligns_benchmark_by_date_not_position():
    from scanner import tracker as tr
    idx = pd.bdate_range("2026-01-01", periods=60)
    st = pd.Series(100.0, index=idx)
    st.iloc[10:] = 110.0
    bench = pd.Series(100.0, index=idx.delete(5))  # benchmark missing one day: positions would shift by one
    bench[bench.index >= idx[11]] = 120.0
    led = pd.DataFrame([{"date": idx[2], "ticker": "AAA", "index": "x", "call": "Bullish", "confidence": 1, "entry": None,
                         "bench_entry": None, "mispricing": 1, "thesis": "", "source": "t", "lens": "mispricing",
                         "score": None, "entry_rule": "next_close"}])
    ev = tr.evaluate(led, {"AAA": st}, bench)
    # entry idx[3]; 5d window ends idx[8]: stock flat 0%, benchmark flat 0% on the same dates
    assert abs(ev["ret_5d"].iloc[0]) < 1e-12 and abs(ev["alpha_5d"].iloc[0]) < 1e-12


def test_scan_survives_stage_failures(tmp_path, monkeypatch):
    """A bad ticker, a failing news step, tracker and report must be logged and skipped, never kill the run."""
    import numpy as np
    from scanner import data, news_ai
    from tests.fixtures.synthetic import patch_engine
    patch_engine(monkeypatch, tmp_path)

    def nan_tail_prices(tickers, period="1y", n=300):
        out = fake_prices(tickers, period, n)
        for t in list(out)[:15]:
            if t != "SPY":
                out[t] = out[t].copy()
                out[t].iloc[-1, :] = np.nan  # partial final bar: NaN close and volume
        return out

    monkeypatch.setattr(data, "prices", nan_tail_prices)
    monkeypatch.setattr(news_ai, "analyze", lambda row, h: (_ for _ in ()).throw(RuntimeError("api down")))
    monkeypatch.setattr(tracker, "evaluate", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("boom")))
    monkeypatch.setattr(pipeline, "write_report", lambda res: (_ for _ in ()).throw(RuntimeError("fmt")))
    res = pipeline.run(live_constituents=False)
    assert res["picks"] and all(p["thesis"] for p in res["picks"])
    assert res["scorecard"]["status"] == "still noise" and res["ledger"] == []
    assert (tmp_path / "latest_scan.json").exists()


def test_report_handles_missing_numbers(tmp_path, monkeypatch):
    monkeypatch.setattr(pipeline, "ROOT", tmp_path)
    res = {"date": "2026-10-30", "indexes": [{"name": "X", "level": None, "chg_1d": None, "chg_1m": None,
                                              "chg_3m": None, "pct_from_high": None}],
           "picks": [{"ticker": "A", "call": "Bullish", "mispricing": None, "price": None}],
           "technical": {"horizons": {"short_term": {"top_bull": [], "top_bear": []},
                                      "swing": {"top_bull": [], "top_bear": []}}},
           "movers": [], "scorecard": {}}
    assert pipeline.write_report(res).exists()


def test_dropped_basket_recorded_and_exported(tmp_path, monkeypatch):
    patch_engine(monkeypatch, tmp_path)
    monkeypatch.setattr(universe, "RUSSELL_CACHE", tmp_path / "none.csv")  # no cache, offline: basket dropped
    res = pipeline.run(live_constituents=False)
    assert [d["name"] for d in res["dropped_baskets"]] == ["Russell 2000"]
    from scripts import export_site
    lat = export_site.build_latest(json.loads(json.dumps(res, default=str)), sample=False)
    assert lat["dropped_baskets"] == [{"name": "Russell 2000", "date": res["date"]}]


def test_no_dropped_basket_when_cache_present(tmp_path, monkeypatch):
    patch_engine(monkeypatch, tmp_path)
    rows = [{"ticker": f"RUT{i:03d}", "name": "", "sector": "", "weight": ""} for i in range(5)]
    universe.write_russell_cache("2026-10-29", rows, tmp_path / "r.csv")
    monkeypatch.setattr(universe, "RUSSELL_CACHE", tmp_path / "r.csv")
    assert pipeline.run(live_constituents=False)["dropped_baskets"] == []


def test_universe_fallback_is_flagged_in_scan_report_site_and_health(tmp_path, monkeypatch):
    """A backup index list is never silent: it lands in latest_scan.json, the report, the site data and health."""
    patch_engine(monkeypatch, tmp_path)
    rows = [{"ticker": f"RUT{i:03d}", "name": "", "sector": "", "weight": ""} for i in range(5)]
    universe.write_russell_cache("2026-10-29", rows, tmp_path / "r.csv")
    monkeypatch.setattr(universe, "RUSSELL_CACHE", tmp_path / "r.csv")
    real_tags = universe.universe_tags

    def tags_with_fallback(indexes=None, live=True):
        out = real_tags(indexes, live)
        universe.FALLBACKS["Nasdaq 100"] = {"source": "builtin", "count": 30, "asof": "", "reason": "live Wikipedia list failed: test"}
        return out

    monkeypatch.setattr(universe, "universe_tags", tags_with_fallback)
    res = pipeline.run(live_constituents=False)
    assert res["universe_fallbacks"] == [{"name": "Nasdaq 100", "source": "builtin", "count": 30, "asof": "",
                                          "reason": "live Wikipedia list failed: test"}]
    assert json.loads((tmp_path / "latest_scan.json").read_text())["universe_fallbacks"][0]["name"] == "Nasdaq 100"
    rep = (tmp_path / "reports" / "latest.md").read_text()
    assert "Universe warning:** Nasdaq 100 used a built-in backup basket, not the full index (30 names)" in rep
    from scripts import export_site
    lat = export_site.build_latest(json.loads(json.dumps(res, default=str)), sample=False)
    assert lat["universe_fallbacks"] == [{"name": "Nasdaq 100", "source": "builtin", "count": 30, "asof": None,
                                          "stale": False, "date": res["date"]}]
    from scanner import health
    row = health.build(json.loads(json.dumps(res, default=str)))
    assert row["status"] == "warn" and "Nasdaq 100 list from a built-in backup basket (30 names)" in row["warnings"]
