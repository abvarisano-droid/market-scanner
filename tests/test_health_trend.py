"""Data health record, market trend rollup and the fundamentals retry. Offline, no network."""
import json
from datetime import datetime, timezone

import pandas as pd

from scanner import data, health, trend
from scripts import build_health_trend as bht


def _row(t, ix, above, hi=-0.2, lo=0.3, c1d=0.01, c1m=0.02, c3m=0.05, sector="Tech", fund=True):
    return {"ticker": t, "index": ix[0], "indexes": ix, "above_200dma": above, "pct_from_high": hi, "pct_from_low": lo,
            "chg_1d": c1d, "chg_1m": c1m, "chg_3m": c3m, "sector": sector if fund else None,
            "marketCap": 1e9 if fund else None, "forwardPE": 12.0 if fund else None}


def _scan(rows, date="2026-11-24", spx=7200.0, scored=None):
    return {"date": date, "table": rows, "dropped_baskets": [],
            "funnel": {"mispricing": {"universe": len(rows), "with_data": len(rows), "passed_checks": len(rows),
                                      "scored": len(rows) if scored is None else scored, "picks": 18}},
            "technical": {"dropped": {"no data": 0, "illiquid": 3}},
            "indexes": [{"name": "S&P 500", "level": spx, "chg_1m": 0.01}]}


def test_breadth_counts_shares_and_skips_missing():
    rows = [_row("A", ["S&P 500"], True, hi=-0.005), _row("B", ["S&P 500"], False, lo=0.005, c1d=-0.01),
            _row("C", ["S&P 500"], None), _row("D", ["S&P 500"], True)]
    b = trend.breadth(rows)
    assert b["n"] == 4 and b["above_200"] == 66.7  # C has no 200-day average: left out, not counted as below
    assert b["near_high"] == 25.0 and b["near_low"] == 25.0 and b["net_highs"] == 0.0
    assert b["up_1d"] == 75.0 and b["median_1m"] == 2.0


def test_groups_use_every_index_tag():
    r = _row("X", ["S&P 500", "Nasdaq 100"], True)
    assert trend.in_group(r, "S&P 500") and trend.in_group(r, "US") and not trend.in_group(r, "International")
    assert trend.in_group(_row("K", ["KOSPI (Korea)"], True), "International")


def test_regime_rules():
    assert trend.regime({"above_200": 65, "net_highs": 2}) == trend.RISK_ON
    assert trend.regime({"above_200": 35, "net_highs": -4}) == trend.RISK_OFF
    assert trend.regime({"above_200": 65, "net_highs": -4}) == trend.MIXED
    assert trend.regime({"above_200": None, "net_highs": 1}) == trend.MIXED


def test_sectors_need_enough_stocks_and_sort_by_3m():
    rows = [_row(f"a{i}", ["S&P 500"], True, c3m=0.10, sector="Energy") for i in range(15)]
    rows += [_row(f"b{i}", ["S&P 500"], False, c3m=-0.05, sector="Utilities") for i in range(15)]
    rows += [_row(f"c{i}", ["S&P 500"], True, sector="Tiny") for i in range(3)]
    s = trend.sectors(rows)
    assert [x["sector"] for x in s] == ["Energy", "Utilities"] and s[0]["above_200"] == 100.0


def test_read_out_direction_and_divergence():
    hist = [{"date": f"d{i}", "us_above_200": 60 - i, "spx_level": 7000 + 20 * i} for i in range(11)]
    r = trend.read_out(hist)
    assert r["direction"] == "fading" and r["change"] == -10 and "narrow" in r["divergence"]
    assert trend.read_out(hist[:1])["direction"] is None


def test_health_flags_thin_fundamentals_and_late_runs():
    rows = [_row(f"t{i}", ["Russell 2000"], True, fund=i < 3) for i in range(10)]
    late = datetime(2026, 11, 25, 22, 0, tzinfo=timezone.utc)  # 25 hours after the Nov 24 4pm New York close
    h = health.build(_scan(rows, scored=3), late)
    assert h["fundamentals_share"] == 0.3 and h["status"] == "warn"
    assert "fundamentals for only 30%" in h["warnings"] and "ran 25 hours after the close" in h["warnings"]
    ok = health.build(_scan([_row(f"t{i}", ["S&P 500"], True) for i in range(10)]),
                      datetime(2026, 11, 24, 22, 0, tzinfo=timezone.utc))
    assert ok["status"] == "ok" and ok["warnings"] == "" and ok["lag_hours"] == 1.0 and ok["dropped_illiquid"] == 3


def test_build_writes_logs_and_site_files(tmp_path, monkeypatch):
    for name in ("SCAN", "HEALTH_LOG", "TREND_LOG", "HEALTH_JSON", "TREND_JSON"):
        monkeypatch.setattr(bht, name, tmp_path / name.lower())
    monkeypatch.setattr(bht, "_now", lambda: datetime(2026, 11, 24, 22, 0, tzinfo=timezone.utc))
    rows = [_row(f"t{i}", ["S&P 500"], i % 2 == 0) for i in range(20)]
    bht.SCAN.write_text(json.dumps(_scan(rows)))
    assert bht.main([]) == 0
    assert bht.main([]) == 0  # a re-run replaces its own date
    assert len(bht.read_log(bht.TREND_LOG)) == 1 and len(bht.read_log(bht.HEALTH_LOG)) == 1
    page = json.loads(bht.TREND_JSON.read_text())
    assert page["us"]["above_200"] == 50.0 and page["regime"] == trend.MIXED and "Not investment advice" in page["disclaimer"]
    assert json.loads(bht.HEALTH_JSON.read_text())["latest"]["status"] == "ok"


def test_committed_site_files_are_consistent():
    root = bht.ROOT / "site" / "data"
    t = json.loads((root / "trend.json").read_text())
    h = json.loads((root / "health.json").read_text())
    assert t["history"] and t["history"][-1]["date"] == t["asof"] == h["latest"]["date"]
    assert [r["date"] for r in t["history"]] == sorted(r["date"] for r in t["history"])


def test_fundamentals_retries_empty_answers_and_reports(monkeypatch):
    calls = {}

    def fake_info(t):
        calls[t] = calls.get(t, 0) + 1
        if t == "DEAD" or (t == "SLOW" and calls[t] < 2):
            return {k: None for k in data.FUNDAMENTAL_FIELDS}
        return {**{k: None for k in data.FUNDAMENTAL_FIELDS}, "sector": "Tech"}
    monkeypatch.setattr(data, "_info", fake_info)
    df = data.fundamentals(["OK", "SLOW", "DEAD"], workers=2, sleep=lambda s: None)
    assert df.attrs["fetch"] == {"requested": 3, "ok": 2, "recovered": 1, "failed": 1, "skipped": 0,
                                  "stale": 0, "crumb_refreshes": 0}
    assert df.loc["SLOW", "sector"] == "Tech" and calls["DEAD"] == 1 + len(data.INFO_RETRY_ROUNDS)
    assert isinstance(df, pd.DataFrame) and list(df.index) == ["OK", "SLOW", "DEAD"]


def test_retry_round_drops_crumb_before_asking_again(monkeypatch):
    events = []

    def fake_info(t):
        events.append(("info", t))
        if sum(1 for kind, name in events if kind == "info" and name == t) == 1:
            return {k: None for k in data.FUNDAMENTAL_FIELDS}
        return {**{k: None for k in data.FUNDAMENTAL_FIELDS}, "sector": "Tech"}

    def fake_drop():
        events.append(("drop", None))

    monkeypatch.setattr(data, "_info", fake_info)
    monkeypatch.setattr(data, "_drop_yahoo_crumb", fake_drop)
    df = data.fundamentals(["A"], workers=1, retry_rounds=((0, 1),), sleep=lambda s: None)
    assert df.loc["A", "sector"] == "Tech"
    assert events == [("drop", None), ("info", "A"), ("drop", None), ("info", "A")]  # one drop at session start
    assert df.attrs["fetch"]["recovered"] == 1


def test_retry_stops_when_the_budget_is_already_spent(monkeypatch):
    sleeps = []
    monkeypatch.setattr(data, "_info", lambda t: {k: None for k in data.FUNDAMENTAL_FIELDS})
    monkeypatch.setattr(data, "_drop_yahoo_crumb", lambda: sleeps.append("drop"))
    df = data.fundamentals(["A"], workers=1, retry_rounds=((10, 1), (10, 1)),
                           sleep=lambda s: sleeps.append(s), budget=-1)
    assert sleeps == ["drop"]  # only the session-start drop; no retry round ran
    assert df.attrs["fetch"] == {"requested": 1, "ok": 0, "recovered": 0, "failed": 1, "skipped": 0,
                                  "stale": 0, "crumb_refreshes": 0}


def test_drop_crumb_ignores_a_yfinance_without_a_session(monkeypatch):
    import sys
    import types
    monkeypatch.setitem(sys.modules, "yfinance", types.SimpleNamespace())
    data._drop_yahoo_crumb()


def test_drop_crumb_clears_crumb_and_cookie_while_holding_the_lock(monkeypatch):
    import sys
    import types
    log = []

    class Lock:
        held = False

        def __enter__(self):
            Lock.held = True
            log.append("enter")

        def __exit__(self, *exc):
            Lock.held = False
            log.append("exit")

    class Session:
        def __init__(self):
            object.__setattr__(self, "_cookie_lock", Lock())
            object.__setattr__(self, "_crumb", "old")
            object.__setattr__(self, "_cookie", "old")

        def __setattr__(self, name, value):
            if name in ("_crumb", "_cookie"):
                log.append((name, value, Lock.held))
            object.__setattr__(self, name, value)

    session = Session()
    fake = types.SimpleNamespace(data=types.SimpleNamespace(YfData=lambda: session))
    monkeypatch.setitem(sys.modules, "yfinance", fake)
    data._drop_yahoo_crumb()
    assert session._crumb is None and session._cookie is None
    assert log == ["enter", ("_crumb", None, True), ("_cookie", None, True), "exit"]


def test_empty_info_is_not_cached(tmp_path, monkeypatch):
    import sys
    import types
    monkeypatch.setattr(data, "CACHE", tmp_path)
    fake = types.SimpleNamespace(Ticker=lambda t: types.SimpleNamespace(info={}))
    monkeypatch.setitem(sys.modules, "yfinance", fake)
    assert data._empty(data._info("ZZZ")) and not (tmp_path / "info_ZZZ.json").exists()
