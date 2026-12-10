import json
import math
import shutil
from datetime import date, timedelta
from pathlib import Path

import pandas as pd
import pytest

from scanner.paper import bars_fetch, config, journal, run
from tests.test_paper_run import FUTURE, fake_anthropic, genesis, real_root  # noqa: F401  (fixtures)

ROOT = Path(__file__).resolve().parent.parent


def frame(days, close=50.0, vol=10_000_000, tz=None):
    idx = pd.DatetimeIndex([pd.Timestamp(d) for d in days], tz=tz)
    return pd.DataFrame({"Open": 50.0, "High": 51.0, "Low": 49.0, "Close": close, "Volume": float(vol)}, index=idx)


def weekdays(start, end, skip=()):
    d, out = date.fromisoformat(start), []
    while d <= date.fromisoformat(end):
        if d.weekday() < 5 and d.isoformat() not in skip:
            out.append(d.isoformat())
        d += timedelta(days=1)
    return out


# ---- to_bars ----

def test_to_bars_has_the_six_item_shape_with_iso_dates():
    out = bars_fetch.to_bars({"AAA": frame(["2026-12-01", "2026-12-02"])})
    assert out == {"AAA": [["2026-12-01", 50.0, 51.0, 49.0, 50.0, 10_000_000.0],
                           ["2026-12-02", 50.0, 51.0, 49.0, 50.0, 10_000_000.0]]}


def test_to_bars_drops_nan_and_inf_rows():
    df = frame(["2026-12-01", "2026-12-02", "2026-12-03"])
    df.loc[pd.Timestamp("2026-12-02"), "Close"] = float("nan")
    df.loc[pd.Timestamp("2026-12-03"), "Volume"] = float("inf")
    out = bars_fetch.to_bars({"AAA": df})
    assert [r[0] for r in out["AAA"]] == ["2026-12-01"]


def test_to_bars_as_of_cuts_later_bars():
    out = bars_fetch.to_bars({"AAA": frame(["2026-12-01", "2026-12-02", "2026-12-03"])}, as_of="2026-12-02")
    assert [r[0] for r in out["AAA"]] == ["2026-12-01", "2026-12-02"]


def test_to_bars_sorts_ascending():
    out = bars_fetch.to_bars({"AAA": frame(["2026-12-03", "2026-12-01", "2026-12-02"])})
    assert [r[0] for r in out["AAA"]] == ["2026-12-01", "2026-12-02", "2026-12-03"]


def test_to_bars_drops_tickers_left_empty():
    out = bars_fetch.to_bars({"AAA": frame(["2026-12-05"]), "BBB": frame(["2026-12-01"])}, as_of="2026-12-02")
    assert list(out) == ["BBB"]


def test_to_bars_handles_tz_aware_index_and_multiindex_columns():
    df = frame(["2026-12-01", "2026-12-02"], tz="America/New_York")
    df.columns = pd.MultiIndex.from_product([["AAA"], df.columns])
    out = bars_fetch.to_bars({"AAA": df})
    assert [r[0] for r in out["AAA"]] == ["2026-12-01", "2026-12-02"]
    assert out["AAA"][0][1:] == [50.0, 51.0, 49.0, 50.0, 10_000_000.0]


def test_to_bars_missing_holiday_and_weekend_dates_are_just_absent():
    days = weekdays("2026-11-23", "2026-12-01", skip={"2026-11-26"})
    out = bars_fetch.to_bars({"AAA": frame(days)})
    got = [r[0] for r in out["AAA"]]
    assert got == days and "2026-11-26" not in got and "2026-11-28" not in got and "2026-11-29" not in got


# ---- validate_bars ----

def good(n=2):
    return {"AAA": [[f"2026-12-0{i + 1}", 50.0, 51.0, 49.0, 50.0, 100.0] for i in range(n)]}


def test_validate_bars_accepts_good_bars():
    bars_fetch.validate_bars(good())


@pytest.mark.parametrize("bad", [{}, [], None, "x", {"AAA": []}, {"AAA": "x"}])
def test_validate_bars_rejects_empty_and_non_dict(bad):
    with pytest.raises(ValueError):
        bars_fetch.validate_bars(bad)


def test_validate_bars_rejects_short_rows():
    b = good()
    b["AAA"][1] = b["AAA"][1][:5]
    with pytest.raises(ValueError):
        bars_fetch.validate_bars(b)


@pytest.mark.parametrize("val", [float("nan"), float("inf"), True, "50", None])
def test_validate_bars_rejects_bad_numbers(val):
    b = good()
    b["AAA"][1][4] = val
    with pytest.raises(ValueError):
        bars_fetch.validate_bars(b)


def test_validate_bars_rejects_non_iso_date():
    b = good()
    b["AAA"][0][0] = "12/01/2026"
    with pytest.raises(ValueError):
        bars_fetch.validate_bars(b)


def test_validate_bars_rejects_unsorted_dates():
    b = good()
    b["AAA"].reverse()
    with pytest.raises(ValueError):
        bars_fetch.validate_bars(b)


def test_validate_bars_rejects_duplicate_dates():
    b = good()
    b["AAA"][1][0] = b["AAA"][0][0]
    with pytest.raises(ValueError):
        bars_fetch.validate_bars(b)


# ---- fetch_bars ----

def test_fetch_bars_passes_tickers_and_period_and_returns_validated_bars():
    seen = {}

    def fake(tickers, period):
        seen.update(tickers=list(tickers), period=period)
        return {"AAA": frame(["2026-12-01", "2026-12-02", "2026-12-09"])}

    out = bars_fetch.fetch_bars(["AAA", "BBB"], "2026-12-02", prices_fn=fake)
    assert seen == {"tickers": ["AAA", "BBB"], "period": "6mo"}
    assert [r[0] for r in out["AAA"]] == ["2026-12-01", "2026-12-02"]


def test_fetch_bars_raises_on_empty_result():
    with pytest.raises(ValueError):
        bars_fetch.fetch_bars(["AAA"], "2026-12-02", prices_fn=lambda t, period: {})


def test_fetch_bars_raises_when_every_bar_is_after_as_of():
    with pytest.raises(ValueError):
        bars_fetch.fetch_bars(["AAA"], "2026-11-01", prices_fn=lambda t, period: {"AAA": frame(["2026-12-01"])})


# ---- CLI, fed to run.main in real mode ----

def _tickers(root):
    scan = json.loads((root / "data/latest_scan.json").read_text())
    return scan, [r["ticker"] for r in scan["table"]]


def test_cli_writes_a_file_run_accepts_with_real_atr_and_adv_across_thanksgiving(real_root, monkeypatch, capsys):
    genesis(real_root)
    fake_anthropic(monkeypatch, [])
    scan, tickers = _tickers(real_root)
    assert scan["date"] == "2026-12-08"
    # no bars for Thanksgiving 11-26, nor for weekends; plus one bar after the scan date that must be cut
    days = weekdays("2026-10-26", "2026-12-09", skip={"2026-11-26"})
    assert "2026-11-26" not in days and len(days) >= 21

    seen_calls = []

    def fake(ts, period):
        seen_calls.append((list(ts), period))
        return {t: frame(days) for t in ts}

    out = real_root / "data/paper/bars/latest.json"
    rc = bars_fetch.main(["--scan", str(real_root / "data/latest_scan.json"), "--out", str(out)], prices_fn=fake)
    assert rc == 0
    assert seen_calls[0][0] == tickers or set(seen_calls[0][0]) == set(tickers)
    assert str(len(set(tickers))) in capsys.readouterr().out
    written = json.loads(out.read_text())
    assert all(r[0] <= "2026-12-08" for rows in written.values() for r in rows)
    assert "2026-11-26" not in [r[0] for r in written[tickers[0]]]

    spy = {}
    real = run.shortlist.build_shortlist

    def wrap(s, *a, **kw):
        res = real(s, *a, **kw)
        spy["got"] = res
        return res

    monkeypatch.setattr(run.shortlist, "build_shortlist", wrap)
    assert run.main(["--session", FUTURE, "--bars", str(out)]) == 0
    assert spy["got"] and all(e["atr"] == 2.0 and e["dollar_adv"] == 5e8 for e in spy["got"])


def test_cli_as_of_overrides_scan_date(real_root, tmp_path):
    _, tickers = _tickers(real_root)
    out = tmp_path / "b.json"
    rc = bars_fetch.main(["--scan", str(real_root / "data/latest_scan.json"), "--out", str(out), "--as-of", "2026-12-02"],
                         prices_fn=lambda ts, period: {t: frame(["2026-12-01", "2026-12-02", "2026-12-03"]) for t in ts})
    assert rc == 0
    assert [r[0] for r in json.loads(out.read_text())[tickers[0]]] == ["2026-12-01", "2026-12-02"]


def test_cli_exits_non_zero_with_message_and_writes_nothing_when_empty(real_root, tmp_path, capsys):
    out = tmp_path / "b.json"
    with pytest.raises(SystemExit) as e:
        bars_fetch.main(["--scan", str(real_root / "data/latest_scan.json"), "--out", str(out)],
                        prices_fn=lambda ts, period: {})
    assert e.value.code not in (0, None)
    assert not out.exists()
    assert "no bars" in capsys.readouterr().err.lower()
