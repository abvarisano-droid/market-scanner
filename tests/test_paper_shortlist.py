import json
from collections import Counter
from pathlib import Path

from scanner.paper import config, shortlist

ROOT = Path(__file__).resolve().parent.parent


def make_scan(rows):
    """rows: (ticker, sector, short_term, swing, market_cap, price)"""
    table, st, sw = [], {}, {}
    for t, sector, a, b, cap, price in rows:
        table.append({"ticker": t, "sector": sector, "price": price, "marketCap": cap, "volatility": 0.32,
                      "chg_1d": 0.01, "chg_5d": 0.02, "chg_1m": 0.03, "chg_3m": 0.1, "rsi": 61.0,
                      "pct_from_high": -0.02, "vol_ratio": 1.3, "shortName": "ignore me <b>x</b>"})
        if a is not None:
            st[t] = {"score": a, "label": "Bullish", "reasons": ["r"]}
        if b is not None:
            sw[t] = {"score": b, "label": "Bullish", "reasons": ["r"]}
    return {"date": "2026-12-08", "table": table, "technical": {"scores": {"short_term": st, "swing": sw}}}


BIG = 5e10


def test_ranks_by_mean_of_both_scores_and_caps_size():
    scan = make_scan([("AAA", "S1", 90, 90, BIG, 50), ("BBB", "S2", 50, 100, BIG, 50),
                      ("CCC", "S3", 10, 10, BIG, 50), ("DDD", "S4", 80, 60, BIG, 50)])
    out = shortlist.build_shortlist(scan, size=3)
    assert [e["ticker"] for e in out] == ["AAA", "BBB", "DDD"]
    assert out[0]["score"] == 90.0 and out[1]["score"] == 75.0


def test_at_most_three_per_sector():
    scan = make_scan([(f"T{i}", "Tech", 90 - i, 90 - i, BIG, 50) for i in range(6)]
                     + [("Z", "Util", 10, 10, BIG, 50)])
    out = shortlist.build_shortlist(scan, size=30, per_sector=3)
    assert [e["ticker"] for e in out] == ["T0", "T1", "T2", "Z"]


def test_liquidity_filter_drops_small_cap_and_penny_names():
    scan = make_scan([("OK", "A", 80, 80, BIG, 50), ("SMALL", "B", 99, 99, 1e8, 50),
                      ("PENNY", "C", 99, 99, BIG, 2.0), ("NOCAP", "D", 99, 99, None, 50)])
    assert [e["ticker"] for e in shortlist.build_shortlist(scan)] == ["OK"]


def test_needs_both_scores():
    scan = make_scan([("BOTH", "A", 60, 60, BIG, 50), ("ONE", "B", 99, None, BIG, 50),
                      ("TWO", "C", None, 99, BIG, 50)])
    assert [e["ticker"] for e in shortlist.build_shortlist(scan)] == ["BOTH"]


def test_entry_carries_numbers_only_and_an_atr_proxy():
    e = shortlist.build_shortlist(make_scan([("AAA", "S", 80, 70, BIG, 50)]))[0]
    assert set(e) == {"ticker", "sector", "score", "signals", "market_cap", "price", "atr", "dollar_adv"}
    assert all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in e["signals"].values())
    assert e["signals"]["short_term_score"] == 80 and e["signals"]["swing_score"] == 70
    assert "shortName" not in json.dumps(e)
    assert 0 < e["atr"] < e["price"]
    assert e["dollar_adv"] is None


def _bars(n=30, close=50.0, half=1.0, vol=1_000_000, start="2026-11-01"):
    from datetime import date, timedelta
    d0 = date.fromisoformat(start)
    return [[(d0 + timedelta(days=i)).isoformat(), close, close + half, close - half, close, vol] for i in range(n)]


def test_with_bars_atr_is_the_real_wilder_atr_and_adv_is_filled():
    scan = make_scan([("AAA", "S", 80, 70, BIG, 50)])
    e = shortlist.build_shortlist(scan, bars={"AAA": _bars()}, as_of="2026-12-08")[0]
    assert e["atr"] == 2.0  # flat bars with a 2.0 range; the proxy would be ~1.0
    assert e["dollar_adv"] == 50.0 * 1_000_000


def test_with_bars_missing_or_short_history_names_are_excluded_before_ranking():
    scan = make_scan([("TOP", "A", 99, 99, BIG, 50), ("OK", "B", 60, 60, BIG, 50), ("SHORT", "C", 98, 98, BIG, 50)])
    bars = {"OK": _bars(), "SHORT": _bars(n=10)}
    out = shortlist.build_shortlist(scan, bars=bars, as_of="2026-12-08")
    assert [e["ticker"] for e in out] == ["OK"]


def test_adv_exactly_at_the_threshold_is_kept_and_just_below_is_dropped():
    scan = make_scan([("EDGE", "A", 80, 80, BIG, 50), ("LOW", "B", 80, 80, BIG, 50)])
    at = int(config.LIQUID_MIN_DOLLAR_ADV / 50.0)
    bars = {"EDGE": _bars(vol=at), "LOW": _bars(vol=at - 1)}
    assert bars["EDGE"][0][4] * bars["EDGE"][0][5] == config.LIQUID_MIN_DOLLAR_ADV
    out = shortlist.build_shortlist(scan, bars=bars, as_of="2026-12-08")
    assert [e["ticker"] for e in out] == ["EDGE"]


def test_with_bars_future_bars_after_the_scan_date_are_ignored():
    scan = make_scan([("AAA", "S", 80, 70, BIG, 50)])
    b = _bars(n=30, start="2026-11-09")  # ends 2026-12-08
    b += [["2026-12-09", 50, 90, 10, 50, 1]]
    e = shortlist.build_shortlist(scan, bars={"AAA": b}, as_of="2026-12-08")[0]
    assert e["atr"] == 2.0


def test_without_bars_the_dry_run_proxy_path_is_unchanged():
    e = shortlist.build_shortlist(make_scan([("AAA", "S", 80, 70, BIG, 50)]))[0]
    assert e["dollar_adv"] is None and 0 < e["atr"] < 50


def test_ties_break_by_ticker_so_the_list_is_deterministic():
    scan = make_scan([("BBB", "A", 70, 70, BIG, 50), ("AAA", "B", 70, 70, BIG, 50)])
    assert [e["ticker"] for e in shortlist.build_shortlist(scan)] == ["AAA", "BBB"]


def test_rules_picks_are_the_top_ten_by_code():
    scan = make_scan([(f"T{i:02d}", f"S{i}", 100 - i, 100 - i, BIG, 50) for i in range(15)])
    sl = shortlist.build_shortlist(scan)
    picks = shortlist.rules_picks(sl)
    assert [p["ticker"] for p in picks] == [e["ticker"] for e in sl[:10]]
    assert all(p["source"] == "rules" and p["confidence"] is None for p in picks)
    assert shortlist.rules_picks(sl, n=3)[2]["ticker"] == "T02"


def test_committed_scan_gives_thirty_names_three_per_sector_at_most():
    scan = json.loads((ROOT / "data" / "latest_scan.json").read_text(encoding="utf-8"))
    out = shortlist.build_shortlist(scan)
    assert len(out) == config.SHORTLIST_SIZE == 30
    assert max(Counter(e["sector"] for e in out).values()) <= config.MAX_PER_SECTOR == 3
    assert len({e["ticker"] for e in out}) == 30
    assert out == shortlist.build_shortlist(scan)
