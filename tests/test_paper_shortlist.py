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
