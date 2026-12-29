import json
from pathlib import Path

import pytest

from scanner import longterm as lt
from scripts import fetch_sec
from scripts.build_longterm import build

SITE = Path(__file__).resolve().parent.parent / "site"


def f(val, end, start=None, form="10-K", accn="0000000000-24-000001", filed="2024-02-01"):
    d = {"val": val, "end": end, "form": form, "accn": accn, "filed": filed}
    if start:
        d["start"] = start
    return d


def facts(**tags):
    gaap = {}
    for tag, (unit, items) in tags.items():
        gaap[tag] = {"units": {unit: items}}
    return {"facts": {"us-gaap": gaap, "dei": {}}}


def years(first, n, fn, tag_kw=None):
    out = []
    for i in range(n):
        y = first + i
        out.append(f(fn(i), f"{y}-12-31", f"{y}-01-01", accn=f"0000000000-{str(y + 1)[2:]}-000001", filed=f"{y + 1}-02-01", **(tag_kw or {})))
    return out


def sample_facts():
    rev = years(2013, 11, lambda i: 1000 * 1.1 ** i)
    return facts(
        Revenues=("USD", rev),
        OperatingIncomeLoss=("USD", years(2013, 11, lambda i: 200 + 5 * i)),
        DepreciationAndAmortization=("USD", years(2013, 11, lambda i: 50)),
        NetCashProvidedByUsedInOperatingActivities=("USD", years(2013, 11, lambda i: 300)),
        PaymentsToAcquirePropertyPlantAndEquipment=("USD", years(2013, 11, lambda i: 100)),
        StockholdersEquity=("USD", [f(1500, "2023-12-31", accn="0000000000-24-000001")]),
        CashAndCashEquivalentsAtCarryingValue=("USD", [f(100, "2023-12-31")]),
        LongTermDebt=("USD", [f(600, "2023-12-31")]),
        WeightedAverageNumberOfDilutedSharesOutstanding=("shares", years(2021, 3, lambda i: 100 - 2 * i)),
    )


def test_filters_and_dedupe():
    items = [f(1, "2023-12-31", "2023-01-01", form="10-Q"), f(2, "2023-12-31", "2023-01-01"),
             f(3, "2023-06-30", "2023-04-01"), f(4, "2023-12-31", "2023-01-01", filed="2024-03-01", accn="b")]
    ann = lt.annual_10k(items, "duration")
    assert [x["val"] for x in ann] == [2, 4]
    assert lt.dedupe(ann)[0]["val"] == 4  # restatement wins


def test_tag_fallback_per_period():
    old = f(10, "2014-12-31", "2014-01-01")
    new = f(20, "2023-12-31", "2023-01-01")
    s = lt.series(facts(SalesRevenueNet=("USD", [old]), Revenues=("USD", [new])), lt.TAGS["revenue"], "duration")
    assert s["2014-12-31"]["tag"] == "SalesRevenueNet" and s["2023-12-31"]["tag"] == "Revenues"


def test_extract_figures():
    ex = lt.extract(sample_facts())
    assert ex["fy"] == "2023-12-31"
    assert ex["rev_cagr"]["v"] == pytest.approx(0.10, abs=0.001) and ex["rev_cagr"]["yrs"] == 10
    assert ex["fcf_margin"]["v"] == pytest.approx(200 / (1000 * 1.1 ** 10), abs=0.001)
    assert ex["shares"]["v"] == pytest.approx(-0.04, abs=0.001)
    assert ex["debt_ebitda"]["v"] == pytest.approx(600 / 300, abs=0.01)
    assert 0 < ex["roic"]["v"] < 0.3
    assert ex["op_margin"]["d"] != 0 and ex["a"].startswith("0000000000-24")


def test_missing_data_is_none_not_invented():
    ex = lt.extract(facts(Revenues=("USD", years(2020, 4, lambda i: 100))))
    assert ex["rev_cagr"] is None and ex["op_margin"] is None and ex["debt_ebitda"] is None and ex["roic"] is None
    assert lt.extract({"facts": {}}) is None


def test_negative_ebitda_not_meaningful():
    fx = sample_facts()
    fx["facts"]["us-gaap"]["OperatingIncomeLoss"]["units"]["USD"] = years(2013, 11, lambda i: -500)
    assert lt.extract(fx)["debt_ebitda"] is None


def test_rule_checks_and_valuation():
    ex = lt.extract(sample_facts())
    ex["_cover"] = {"val": 100.0, "accn": "0000000000-24-000001"}
    lt.add_valuation(ex, 50.0)
    assert ex["fcf_yield"]["v"] == pytest.approx(ex["fcf_margin"]["f"] / 5000, abs=0.001)
    chk = lt.rule_checks(ex)
    assert chk["measured"] == 6 and 0 <= chk["passed"] <= 6 and len(chk["flags"]) == 6
    lt.add_valuation(ex, None)
    assert ex["fcf_yield"] is None


def test_filing_url():
    assert lt.filing_url("0000320193", "0000320193-23-000106") == "https://www.sec.gov/Archives/edgar/data/320193/000032019323000106/"


class FakeResp:
    def __init__(self, code, body=None):
        self.status_code, self.body = code, body

    def json(self):
        return self.body

    def raise_for_status(self):
        raise RuntimeError(self.status_code)


class FakeSession:
    def __init__(self, routes):
        self.routes, self.calls = routes, []

    def get(self, url, timeout=0):
        self.calls.append(url)
        return self.routes[url]


def test_fetch_caches_and_rate_limits(tmp_path):
    ticks = []
    clock = {"t": 0.0}
    lim = fetch_sec.Limiter(8, clock=lambda: clock["t"], sleep=lambda s: (ticks.append(s), clock.__setitem__("t", clock["t"] + s)))
    routes = {fetch_sec.TICKERS_URL: FakeResp(200, {"0": {"cik_str": 1, "ticker": "AAA", "title": "A"}, "1": {"cik_str": 2, "ticker": "BRK-B", "title": "B"}}),
              fetch_sec.FACTS_URL.format(cik=1): FakeResp(200, {"facts": {}}),
              fetch_sec.FACTS_URL.format(cik=2): FakeResp(404)}
    s = FakeSession(routes)
    res = fetch_sec.fetch_all(["AAA", "BRK-B", "ZZZ"], s, tmp_path, lim)
    assert res["fetched"] == 1 and res["missing"] == ["BRK-B", "ZZZ"]
    assert (tmp_path / "CIK0000000001.json").exists()
    assert all(t >= 0.125 - 1e-9 for t in ticks)  # never faster than 8 a second
    n = len(s.calls)
    fetch_sec.fetch_all(["AAA"], s, tmp_path, lim)
    assert len(s.calls) == n  # cache hit, no network


def test_fetch_requires_user_agent(monkeypatch):
    monkeypatch.delenv("SEC_USER_AGENT", raising=False)
    assert fetch_sec.main() == 2


def test_no_hardcoded_contact():
    for p in ("scripts/fetch_sec.py", "scanner/longterm.py", "scripts/build_longterm.py"):
        assert "@" not in (Path(__file__).resolve().parent.parent / p).read_text()


def test_build_from_cache(tmp_path):
    (tmp_path / "CIK0000000001.json").write_text(json.dumps(sample_facts()))
    latest = {"asof": "2026-10-30", "lookup": {"AAA": {"n": "Alpha", "s": "Tech", "c": 50.0, "i": "S&P 500"}}}
    out = build(tmp_path, latest, {"AAA": 1, "NOPE": 2})
    assert out["count"] == 1 and out["missing"] == ["NOPE"] and out["universe"] == 2
    assert out["rows"][0]["cik"] == 1 and "not investment advice" in out["disclaimer"].lower()


def test_committed_longterm_json():
    d = json.loads((SITE / "data/longterm.json").read_text())
    assert d["count"] >= 400 and "Not investment advice" in d["disclaimer"]
    assert (SITE / "data/longterm.json").stat().st_size < 1_500_000
    for r in d["rows"]:
        assert r["a"].count("-") == 2 and r["cik"] > 0 and r["cm"] <= 6
    assert not any(c in (SITE / "data/longterm.json").read_text() for c in ("—", "–"))


def test_fcf_margin_over_100_percent_is_na():
    fx = sample_facts()
    fx["facts"]["us-gaap"]["NetCashProvidedByUsedInOperatingActivities"]["units"]["USD"] = years(2013, 11, lambda i: 90000)
    ex = lt.extract(fx)
    assert ex["fcf_margin"] is None and "100%" in ex["nr"]["fcf_margin"]
    ex["_cover"] = {"val": 100.0, "accn": "x"}
    lt.add_valuation(ex, 50.0)
    assert ex["fcf_yield"] is not None  # dollars still usable for yield


def test_financial_sector_fcf_margin_is_na():
    ex = lt.extract(sample_facts(), "Financial Services")
    assert ex["fcf_margin"] is None and "Financial" in ex["nr"]["fcf_margin"]
    ex["_cover"] = {"val": 100.0, "accn": "x"}
    lt.add_valuation(ex, 50.0)
    assert ex["fcf_yield"] is None
    assert lt.extract(sample_facts(), "Technology")["fcf_margin"] is not None


def test_stale_revenue_does_not_mix_periods():
    # revenue stops in 2023 but cash flow runs to 2025: anchor is 2025, revenue figures are n/a, not 2023 numbers
    fx = sample_facts()
    g = fx["facts"]["us-gaap"]
    g["Revenues"]["units"]["USD"] = years(2013, 11, lambda i: 1000)[:-2]
    g["NetCashProvidedByUsedInOperatingActivities"]["units"]["USD"] = years(2013, 13, lambda i: 300)
    g["PaymentsToAcquirePropertyPlantAndEquipment"]["units"]["USD"] = years(2013, 13, lambda i: 100)
    ex = lt.extract(fx)
    assert ex["fy"] == "2025-12-31"
    assert ex["rev_cagr"] is None and ex["fcf_margin"] is None and ex["op_margin"] is None
    assert "revenue" in ex["nr"]["fcf_margin"].lower()


def test_fcf_needs_capex_in_same_period():
    fx = sample_facts()
    fx["facts"]["us-gaap"]["PaymentsToAcquirePropertyPlantAndEquipment"]["units"]["USD"] = years(2013, 10, lambda i: 100)  # none for 2023
    ex = lt.extract(fx)
    assert ex["fcf_margin"] is None and "same fiscal year" in ex["nr"]["fcf_margin"]


def test_max_age_refetches_only_stale(tmp_path):
    import os
    routes = {fetch_sec.TICKERS_URL: FakeResp(200, {"0": {"cik_str": 1, "ticker": "AAA", "title": "A"}}),
              fetch_sec.FACTS_URL.format(cik=1): FakeResp(200, {"facts": {"new": 1}})}
    s = FakeSession(routes)
    lim = fetch_sec.Limiter(8, clock=lambda: 0.0, sleep=lambda s_: None)
    fetch_sec.fetch_all(["AAA"], s, tmp_path, lim)
    n = len(s.calls)
    fetch_sec.fetch_all(["AAA"], s, tmp_path, lim, max_age_days=25)
    assert len(s.calls) == n  # fresh, no refetch
    old = 1_000_000_000
    for f in tmp_path.iterdir():
        os.utime(f, (old, old))
    fetch_sec.fetch_all(["AAA"], s, tmp_path, lim, max_age_days=25)
    assert len(s.calls) == n + 2  # tickers list and company facts fetched again


def test_stale_copy_kept_when_refetch_404s(tmp_path):
    import os
    (tmp_path / "company_tickers.json").write_text(json.dumps({"0": {"cik_str": 1, "ticker": "AAA", "title": "A"}}))
    f = tmp_path / "CIK0000000001.json"
    f.write_text("{}")
    os.utime(f, (1_000_000_000, 1_000_000_000))
    s = FakeSession({fetch_sec.FACTS_URL.format(cik=1): FakeResp(404)})
    lim = fetch_sec.Limiter(8, clock=lambda: 0.0, sleep=lambda s_: None)
    res = fetch_sec.fetch_all(["AAA"], s, tmp_path, lim, max_age_days=25)
    assert res["missing"] == [] and f.exists()


def test_built_date_is_iso_in_build_and_committed_json(tmp_path):
    from datetime import date
    out = build(tmp_path, {"asof": "2026-10-30", "lookup": {}}, {})
    assert date.fromisoformat(out["built"]) == date.today()
    d = json.loads((SITE / "data/longterm.json").read_text())
    assert date.fromisoformat(d["built"])


def test_long_term_tab_shows_as_of_from_built():
    js = (SITE / "app.js").read_text()
    assert 'id="lt-asof"' in js and "Long-term data as of " in js and "D.built" in js


def _val(price, ref=None, sector=None, fx=None):
    ex = lt.extract(fx or sample_facts(), sector)
    ex["_cover"] = {"val": 100.0, "accn": "0000000000-24-000001"}
    lt.add_valuation(ex, price, ref)
    return ex


def test_split_mismatch_withholds_yield_and_multiple():
    ok = _val(50.0, 5000.0)
    assert ok["fcf_yield"] and ok["ev_ebitda"]
    bad = _val(50.0, 1000.0)  # computed market cap is 5x the scan's
    assert bad["fcf_yield"] is None and bad["ev_ebitda"] is None
    assert "split" in bad["nr"]["fcf_yield"] and bad["nr"]["ev_ebitda"].startswith("Share count and price disagree")
    assert _val(50.0, 20000.0)["fcf_yield"] is None  # 0.25x the other way


@pytest.mark.parametrize("ratio,shown", [(0.504, False), (0.552, False), (0.74, False), (0.76, True), (0.875, True), (1.24, True), (1.34, False)])
def test_a_deal_or_split_since_the_10k_withholds_the_figures(ratio, shown):
    """Dec 2026: APH (split), KMB and DVN (mergers) showed yields about twice too high at 0.50 to 0.56 of the scan's cap."""
    from scripts.build_longterm import reguard
    ex = _val(50.0, 5000.0 / ratio)
    assert bool(ex["fcf_yield"]) is shown and bool(ex["ev_ebitda"]) is shown
    row = {"t": "X", "s": "Technology", "fcf_margin": {"v": 0.1, "f": 100.0}, "fcf_yield": {"v": 0.02}, "ev_ebitda": {"v": 9.0}}
    out = reguard({"rows": [row]}, latest={"lookup": {"X": {"mc": 5000.0 / ratio}}})["rows"][0]
    assert ("fcf_yield" in out) is shown and ("ev_ebitda" in out) is shown
    if not shown:
        assert "merger" in ex["nr"]["fcf_yield"] and out["nr"]["fcf_yield"] == ex["nr"]["fcf_yield"]


def _shipped(t, fcf, shares_cap):
    """A made-up built row: FCF `fcf` and a yield computed on a market cap of `shares_cap` (price x 10-K share count)."""
    return {"t": t, "s": "Technology", "fcf_margin": {"v": 0.1, "f": fcf}, "fcf_yield": {"v": fcf / shares_cap}, "ev_ebitda": {"v": 9.0}}


def test_reguard_withholds_a_stale_share_count_and_shows_a_right_one():
    """The APH, KMB and DVN shape: the shipped yield rests on about half the scan's market cap."""
    from scripts.build_longterm import reguard
    rows = [_shipped("HALF", 100.0, 2500.0), _shipped("NEAR", 100.0, 2800.0), _shipped("GOOD", 100.0, 5000.0)]
    latest = {"lookup": {t: {"mc": 5000.0} for t in ("HALF", "NEAR", "GOOD")}}
    out = {r["t"]: r for r in reguard({"rows": rows}, latest=latest)["rows"]}
    for t in ("HALF", "NEAR"):
        assert "fcf_yield" not in out[t] and "ev_ebitda" not in out[t] and "disagree" in out[t]["nr"]["fcf_yield"], t
    assert out["GOOD"]["fcf_yield"] == {"v": 0.02} and out["GOOD"]["ev_ebitda"] == {"v": 9.0} and not out["GOOD"].get("nr")


def test_long_term_note_says_why_a_figure_is_withheld():
    """The hover title does not reach phones or keyboards, so the visible note carries the reason."""
    js = (SITE / "app.js").read_text()
    note = js[js.index("<li><b>FCF yield and EV / EBITDA:</b>"):js.index("<li><b>Checks:</b>")]
    assert ("Withheld (n/a) when the share count and the scan's market value disagree by more than about a third, "
            "for example after a split or merger.") in note


def test_financial_company_has_no_leverage_roic_or_ev():
    ex = _val(50.0, 5000.0, "Financial Services")
    for k in ("debt_ebitda", "ev_ebitda", "roic"):
        assert ex[k] is None and "Financial" in ex["nr"][k]


def test_roic_not_meaningful_for_negative_equity_or_tiny_capital():
    fx = sample_facts()
    g = fx["facts"]["us-gaap"]
    g["StockholdersEquity"]["units"]["USD"] = [f(-500, "2023-12-31")]
    ex = lt.extract(fx)
    assert ex["roic"] is None and "negative" in ex["nr"]["roic"]
    g["StockholdersEquity"]["units"]["USD"] = [f(150, "2023-12-31")]
    g["LongTermDebt"]["units"]["USD"] = [f(100, "2023-12-31")]  # capital 150 vs revenue 2593
    ex = lt.extract(fx)
    assert ex["roic"] is None and "tiny" in ex["nr"]["roic"]


def test_ev_ebitda_over_100x_is_withheld():
    fx = sample_facts()
    ex = lt.extract(fx)
    ex["_cover"] = {"val": 1e6, "accn": "0000000000-24-000001"}
    lt.add_valuation(ex, 50.0, 5e7)
    assert ex["ev_ebitda"] is None and ex["nr"]["ev_ebitda"] == "EBITDA too small to be meaningful"


def test_reguard_keeps_high_roic_only_when_capital_is_real():
    from scripts.build_longterm import reguard
    base = {"t": "X", "s": "Technology", "fy": "2025-12-31", "a": "0000000000-25-000001"}
    real = dict(base, roic={"v": 1.14, "rate": 0.131}, op_margin={"v": 0.7575, "d": 0.8})  # capital 58% of revenue
    tiny = dict(base, t="Y", roic={"v": 1.5, "rate": 0.25}, op_margin={"v": 0.1, "d": 0.0})  # capital 5% of revenue
    bare = dict(base, t="Z", roic={"v": 1.5, "rate": 0.25})  # legacy row, no op margin: cannot tell, withheld
    # built rows carry the capital ratio, so no op margin is needed (op margin is None without 5 years of history)
    shipped = dict(base, t="S", roic={"v": 1.2, "rate": 0.2, "cr": 0.25})
    shipped_tiny = dict(base, t="T", roic={"v": 1.2, "rate": 0.2, "cr": 0.05})
    no_rev = dict(base, t="U", roic={"v": 1.2, "rate": 0.2, "cr": None})  # no revenue: the build applies no capital check
    rows = [real, tiny, bare, shipped, shipped_tiny, no_rev]
    out = {r["t"]: r for r in reguard({"rows": json.loads(json.dumps(rows))}, latest={"lookup": {}})["rows"]}
    assert out["S"]["roic"]["v"] == 1.2 and out["U"]["roic"]["v"] == 1.2
    assert "roic" not in out["T"] and out["T"]["nr"]["roic"]
    assert out["X"]["roic"]["v"] == 1.14 and "roic" not in (out["X"].get("nr") or {})
    assert "roic" not in out["Y"] and out["Y"]["nr"]["roic"]
    assert "roic" not in out["Z"] and out["Z"]["nr"]["roic"]


def test_reguard_fixes_shipped_numbers_and_committed_file_is_clean():
    """#115: no figure outside the guard ships. A rule over every row, so right new numbers can never fail it."""
    from scripts.build_longterm import _capital_ok, reguard
    d = json.loads((SITE / "data/longterm.json").read_text())
    for r in d["rows"]:
        if r.get("s") == "Financial Services":
            assert not {"debt_ebitda", "ev_ebitda", "roic"} & set(r), r["t"]
        # any ROIC over 100% that ships must rest on invested capital of at least 10% of revenue (op margin x (1 - rate) / ROIC)
        if r.get("roic") and r["roic"]["v"] > 1:
            assert _capital_ok(r["roic"], r.get("op_margin")), r["t"]
        if r.get("ev_ebitda"):
            assert r["ev_ebitda"]["v"] <= 100, r["t"]
    assert reguard(json.loads(json.dumps(d)))["rows"] == d["rows"]  # share count against market cap, and idempotent


def test_reguard_withholds_each_kind_of_bad_figure():
    """The shapes once found in live names, as made-up rows: split, stale count, lender, negative equity, tiny EBITDA."""
    from scripts.build_longterm import reguard
    base = {"s": "Technology"}
    split = _shipped("SPLIT", 100.0, 25000.0)  # BKNG: the count and price give 5x the scan's cap
    ev_only = dict(base, t="EVONLY", ev_ebitda={"v": 9.0}, debt_ebitda={"v": 2.0, "debt": 200.0, "ebitda": 100.0})  # PKG: cap 700
    lender = dict(base, t="BANK", s="Financial Services", debt_ebitda={"v": 2.0, "debt": 1.0, "ebitda": 1.0},
                  ev_ebitda={"v": 9.0}, roic={"v": 0.1})  # RF
    negative = dict(base, t="NEGEQ", roic={"v": 1.5, "rate": 0.21, "cr": -0.3})  # MCK, CAH, OTIS
    thin = dict(base, t="THIN", ev_ebitda={"v": 150.0})  # AXON, TTWO
    rows = [split, ev_only, lender, negative, thin]
    latest = {"lookup": {t: {"mc": 5000.0} for t in ("SPLIT", "EVONLY")}}
    out = {r["t"]: r for r in reguard({"rows": rows}, latest=latest)["rows"]}
    assert "fcf_yield" not in out["SPLIT"] and "split" in out["SPLIT"]["nr"]["fcf_yield"]
    assert "ev_ebitda" not in out["EVONLY"] and "split" in out["EVONLY"]["nr"]["ev_ebitda"]
    for k in ("debt_ebitda", "ev_ebitda", "roic"):
        assert k not in out["BANK"] and "Financial" in out["BANK"]["nr"][k]
    assert "roic" not in out["NEGEQ"] and "negative" in out["NEGEQ"]["nr"]["roic"]
    assert "ev_ebitda" not in out["THIN"] and out["THIN"]["nr"]["ev_ebitda"] == lt.SMALL_EBITDA_NR


def test_negative_fcf_is_a_valid_negative_yield_not_a_share_count_mismatch():
    """Utilities and heavy capex names: the yield is below zero and must still ship, from the build and from the guard."""
    from scripts.build_longterm import reguard
    ex = lt.extract(sample_facts())
    ex["_cover"], ex["_fcf"] = {"val": 100.0, "accn": "0000000000-24-000001"}, (-100.0,) + tuple(ex["_fcf"][1:])
    lt.add_valuation(ex, 50.0, 5000.0)
    assert ex["fcf_yield"]["v"] == -0.02 and "fcf_yield" not in (ex.get("nr") or {})
    latest = {"lookup": {t: {"mc": 5000.0} for t in ("NEG", "OLD")}}
    rows = [_shipped("NEG", -100.0, 5000.0), _shipped("OLD", -100.0, 2500.0)]
    out = {r["t"]: r for r in reguard({"rows": rows}, latest=latest)["rows"]}
    assert out["NEG"]["fcf_yield"] == {"v": -0.02} and "fcf_yield" not in (out["NEG"].get("nr") or {})
    assert "fcf_yield" not in out["OLD"] and "disagree" in out["OLD"]["nr"]["fcf_yield"]  # a stale count is still caught


def test_daily_scan_reguards_longterm_against_the_new_prices_before_tests():
    """Dec 28: new market caps put APH's shipped yield outside the guard, nothing re-applied it, and every scan failed."""
    wf = (SITE.parent / ".github/workflows/daily-scan.yml").read_text()
    export = wf.index("run: python scripts/export_site.py")
    guard = wf.index("run: python scripts/build_longterm.py --reguard")
    assert export < guard < wf.index("python -m pytest")



def test_build_ships_capital_ratio_with_roic():
    ex = lt.extract(sample_facts())
    assert ex["roic"] and "cr" in ex["roic"] and (ex["roic"]["cr"] is None or ex["roic"]["cr"] >= lt.MIN_CAP_VS_REV)


def test_reguard_keeps_high_roic_without_op_margin_when_capital_ratio_shipped():
    """QA case: SNDK has ROIC but no op margin (under 5 years of history); a build at ROIC 120% must survive reguard."""
    from scripts.build_longterm import reguard
    row = {"t": "SNDK", "s": "Technology", "fy": "2026-06-30", "a": "x", "roic": {"v": 1.2, "rate": 0.122, "cr": 0.4}}
    d = {"rows": [json.loads(json.dumps(row))]}
    out = reguard(d, latest={"lookup": {}})["rows"][0]
    assert out["roic"] == row["roic"] and "roic" not in (out.get("nr") or {})
    assert reguard(json.loads(json.dumps({"rows": [out]})), latest={"lookup": {}})["rows"][0] == out


def test_financial_roic_has_its_own_reason():
    assert "ROIC" in lt.FIN_ROIC_NR and lt.FIN_ROIC_NR != lt.FIN_NR
