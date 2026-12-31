import json

from scripts import export_site as ex
from scanner import pipeline
from tests.fixtures.synthetic import patch_engine


def test_export_schema(tmp_path, monkeypatch):
    patch_engine(monkeypatch, tmp_path)
    scan = pipeline.run(live_constituents=False)
    lat, tr = ex.export(scan, tmp_path / "site", sample=False)
    assert lat["sample"] is False and lat["banner"] == ""
    assert {"asof", "funnel", "horizons", "lookup", "indexes", "disclaimer", "spy_spark"} <= set(lat)
    assert set(lat["horizons"]) == {"mispricing", "short_term", "swing"}
    for hz, h in lat["horizons"].items():
        assert set(h) == {"counts", "top_bull", "top_bear"}
        for r in h["top_bull"] + h["top_bear"]:
            assert {"ticker", "name", "score", "bar", "label", "reasons"} <= set(r)
            assert r["label"] in ("Bullish", "Bearish") and 0 <= r["bar"] <= 100
    assert all(r["label"] == "Bullish" for r in lat["horizons"]["mispricing"]["top_bull"])
    mp = lat["horizons"]["mispricing"]["top_bull"]
    assert [r["score"] for r in mp] == sorted((r["score"] for r in mp), reverse=True)
    for k in ("mispricing", "short_term", "swing"):
        assert {"universe", "with_data", "passed_checks", "scored", "picks"} <= set(lat["funnel"][k])
    assert lat["sectors"], "sector heat needs at least one sector"
    for sec in lat["sectors"]:
        assert {"name", "n", "rel_1w", "rel_1m", "bullish", "bearish", "calls"} <= set(sec)
        assert sec["name"] and sec["n"] > 0 and sec["bullish"] >= 0 and sec["bearish"] >= 0
        assert sec["bullish"] + sec["bearish"] <= sec["n"]
        assert set(sec["calls"]) == {"mispricing", "short_term", "swing"}
        for v in (sec["rel_1w"], sec["rel_1m"]):
            assert v is None or -1 < v < 1
    t, row = next(iter(lat["lookup"].items()))
    assert {"n", "c", "spark", "mp", "st", "sw"} <= set(row) and len(row["spark"]) <= 60
    assert {"asof", "status", "trading_days", "min_days", "by_lens", "graded", "pending", "calls_logged",
            "entry_rule", "windows"} <= set(tr)
    assert tr["status"] == "still noise" and tr["windows"] == [5, 20, 60]
    assert set(tr["by_lens"]) == {"mispricing", "short_term", "swing"}
    assert json.loads((tmp_path / "site/data/latest.json").read_text())["asof"] == lat["asof"]


def test_sample_is_labeled(tmp_path):
    scan = ex.make_sample(tmp_path)
    lat, tr = ex.export(scan, tmp_path / "site", sample=True)
    assert lat["sample"] and lat["banner"].startswith("Sample data") and tr["banner"].startswith("Sample data")
    assert tr["graded"], "sample track record should have graded rows"
    assert all(g["label"] in ("Bullish", "Bearish") for g in tr["graded"])


def test_scrub_dashes_and_advice_words():
    assert ex.plain("a — b – c") == "a - b - c"
    assert ex.BANNED.search("a Buy rating") and ex.BANNED.search("price target") and not ex.BANNED.search("buyback")


def test_failed_grading_cannot_replace_the_public_record(tmp_path, monkeypatch):
    import pytest
    from scanner import tracker

    patch_engine(monkeypatch, tmp_path)
    site = tmp_path / "site"
    scan = pipeline.run(indexes=["Dow Jones"], live_constituents=False)
    assert scan["ledger"]
    ex.export(scan, site)
    before = {p: p.read_bytes() for p in (site / "data").glob("*.json")}

    def fail(*args, **kwargs):
        raise RuntimeError("grading interrupted")

    monkeypatch.setattr(tracker, "evaluate", fail)
    failed = pipeline.run(indexes=["Dow Jones"], live_constituents=False)
    assert not failed["ledger"] and failed["last_ledger"]
    with pytest.raises(ValueError, match="track record"):
        ex.export(failed, site)
    assert {p: p.read_bytes() for p in before} == before
