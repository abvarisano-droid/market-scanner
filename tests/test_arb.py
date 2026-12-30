"""Merger arb desk: spread math, deal file checks, the refresh script, the EDGAR helpers and the page."""
import copy
import json
import re
import shutil
import subprocess
from datetime import date, datetime, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest

from scanner import arb
from scanner import watchdog as w
from scripts import fetch_deals as fd
from scripts import refresh_arb as ra

ROOT = Path(__file__).resolve().parent.parent
BOOK = json.loads((ROOT / "data/arb/deals.json").read_text())
TODAY = date(2026, 11, 3)


# ---------- math ----------
def test_cash_deal():
    o = arb.offer_value(50.0, None, None)
    assert o == 50.0
    s = arb.gross_spread(48.0, o)
    assert s == pytest.approx(2 / 48)
    assert arb.annualized_spread(s, 73) == pytest.approx(2 / 48 * 5)
    assert arb.implied_close_chance(48.0, o, 40.0) == pytest.approx(0.8)


def test_stock_deal_uses_acquirer_price():
    assert arb.offer_value(None, 0.5, 80.0) == 40.0
    assert arb.offer_value(None, 0.5, None) is None  # stock leg without a price is unknown, not zero
    assert arb.gross_spread(38.0, arb.offer_value(None, 0.5, 80.0)) == pytest.approx(2 / 38)


def test_mixed_deal():
    assert arb.offer_value(10.0, 0.25, 100.0) == 35.0
    assert arb.offer_value(10.0, 0.25, None) is None


def test_nothing_known_is_none():
    assert arb.offer_value(None, None, 100.0) is None
    assert arb.gross_spread(None, 10.0) is None and arb.gross_spread(10.0, None) is None
    assert arb.gross_spread(0.0, 10.0) is None


def test_negative_spread():
    s = arb.gross_spread(52.0, 50.0)
    assert s < 0 and s == pytest.approx(-2 / 52)
    assert arb.annualized_spread(s, 365) == pytest.approx(s)


def test_unknown_or_past_close_date():
    assert arb.days_to_close(None, TODAY) is None
    assert arb.annualized_spread(0.02, None) is None
    assert arb.days_to_close("2026-11-01", TODAY) == -2
    assert arb.annualized_spread(0.02, -2) is None and arb.annualized_spread(0.02, 0) is None
    assert arb.days_to_close("2027-03-31", TODAY) == 148


def test_implied_chance_clipped_and_undefined():
    assert arb.implied_close_chance(55.0, 50.0, 40.0) == 1.0  # above the offer
    assert arb.implied_close_chance(35.0, 50.0, 40.0) == 0.0  # below unaffected
    assert arb.implied_close_chance(45.0, 40.0, 40.0) is None  # offer == unaffected
    assert arb.implied_close_chance(45.0, None, 40.0) is None and arb.implied_close_chance(45.0, 50.0, None) is None


def test_unaffected_date_rule():
    days = [date(2026, 7, 21), date(2026, 7, 22), date(2026, 7, 23), date(2026, 7, 24), date(2026, 7, 27)]
    assert arb.unaffected_date("2026-07-23", False, days) == date(2026, 7, 22)  # before the open: prior session
    assert arb.unaffected_date("2026-07-23", True, days) == date(2026, 7, 23)   # after the close: that session
    assert arb.unaffected_date("2026-07-26", False, days) == date(2026, 7, 24)  # weekend announcement
    assert arb.unaffected_date("2026-07-26", True, days) == date(2026, 7, 24)
    with pytest.raises(ValueError):
        arb.unaffected_date("2026-07-21", False, days)


def test_after_close_flag_is_required():
    d = copy.deepcopy(BOOK["deals"][0])
    d["announced_after_close"]["value"] = "no"
    del d["unaffected_price"]["date"]
    errs = arb.validate_deal(d)
    assert any("announced_after_close must be true or false" in e for e in errs)
    assert any("unaffected_price.date" in e for e in errs)


def test_compute_row():
    d = copy.deepcopy(next(x for x in BOOK["deals"] if x["id"] == "CSR"))
    r = arb.compute(d, 55.0, 15.0, TODAY)
    assert r["kind"] == "stock" and r["offer_value"] == pytest.approx(57.0)
    assert r["spread_usd"] == pytest.approx(2.0) and r["days_to_close"] == 58
    assert r["open_steps"] == sum(s["status"] == "open" for s in d["steps"])


# ---------- validation ----------
def test_missing_source_fails_validation():
    d = copy.deepcopy(BOOK["deals"][0])
    assert arb.validate_deal(d) == []
    del d["cash_per_share"]["source_url"]
    d["announce_date"]["as_of"] = "Nov 3"
    d["steps"][0]["verified"] = "yes"
    errs = arb.validate_deal(d)
    assert any("cash_per_share: source_url" in e for e in errs)
    assert any("announce_date: as_of" in e for e in errs)
    assert any("steps[0]: verified" in e for e in errs)


def test_unverified_needs_note_and_terms_needed():
    d = copy.deepcopy(BOOK["deals"][0])
    d["target"]["verified"] = False
    d["target"].pop("note", None)
    d["cash_per_share"]["value"] = None
    d["exchange_ratio"]["value"] = None
    errs = arb.validate_deal(d)
    assert any("target: unverified facts need a note" in e for e in errs)
    assert any("needs cash_per_share or exchange_ratio" in e for e in errs)


def test_every_deal_has_source_as_of_verified_on_every_term():
    deals = BOOK["deals"]
    assert len(deals) >= 10 and arb.validate_book(BOOK) == []
    for d in deals:
        assert d["status"] == "pending"
        for k in arb.TERM_FIELDS:
            f = d[k]
            assert f["source_url"].startswith("https://") and re.match(r"\d{4}-\d{2}-\d{2}$", f["as_of"])
            assert isinstance(f["verified"], bool), (d["id"], k)
        for s in d["steps"]:
            assert s["source_url"].startswith("https://") and isinstance(s["verified"], bool) and s["status"] in ("open", "done")
    # a price history is never a verified source; unaffected prices always carry their session date
    for d in deals:
        for k in arb.TERM_FIELDS:
            if "finance.yahoo.com" in d[k]["source_url"]:
                assert not d[k]["verified"] and d[k]["note"], (d["id"], k)
        assert re.match(r"\d{4}-\d{2}-\d{2}$", d["unaffected_price"]["date"])
        assert isinstance(d["announced_after_close"]["value"], bool)
        assert d["unaffected_price"]["date"] <= d["announce_date"]["value"]
        if d["unaffected_price"]["date"] == d["announce_date"]["value"]:
            assert d["announced_after_close"]["value"] is True, d["id"]


def test_deal_file_has_no_contacts_or_dashes():
    txt = (ROOT / "data/arb/deals.json").read_text()
    assert "@" not in txt and "\u2014" not in txt and "\u2013" not in txt


# ---------- refresh ----------
def _closes(tickers):
    return {t: ("2026-11-02", 10.0) for t in tickers}


def test_refresh_needs_acquirer_only_for_stock_deals():
    need = ra.tickers_needed(BOOK)
    assert "IRT" in need and "TDY" not in need and "MKTX" in need


def test_refresh_build_and_main(tmp_path):
    out = tmp_path / "arb.json"
    assert ra.main(fetch=_closes, out=out) == 0
    page = json.loads(out.read_text())
    assert page["as_of"] == "2026-11-02" and len(page["deals"]) == len(BOOK["deals"])
    assert "Not investment advice" in page["disclaimer"]
    row = page["deals"][0]
    assert {"spread", "annualized", "implied_chance", "days_to_close", "price_date"} <= set(row["calc"])
    assert row["target"]["source_url"] and "target_cik" not in row


def test_refresh_failure_exits_nonzero_and_keeps_old_file(tmp_path, capsys):
    out = tmp_path / "arb.json"
    out.write_text('{"old": true}')

    def boom(_):
        raise ConnectionError("yahoo down")
    assert ra.main(fetch=boom, out=out) == 1
    assert "Arb refresh failed: price download failed" in capsys.readouterr().err
    assert json.loads(out.read_text()) == {"old": True}
    assert ra.main(fetch=lambda t: {}, out=out) == 1  # nothing priced = Yahoo trouble, keep the old page
    assert "no deal has a price" in capsys.readouterr().err
    assert json.loads(out.read_text()) == {"old": True}


def test_refresh_skips_a_closed_deal_and_keeps_the_rest(tmp_path, capsys):
    out = tmp_path / "arb.json"
    partial = lambda t: {k: v for k, v in _closes(t).items() if k != "MKTX"}  # MKTX delisted
    assert ra.main(fetch=partial, out=out) == 0
    page = json.loads(out.read_text())
    assert "MKTX" not in [d["id"] for d in page["deals"]]
    assert len(page["deals"]) == len(BOOK["deals"]) - 1
    assert page["skipped"][0]["id"] == "MKTX" and "MKTX" in page["skipped"][0]["reason"]
    assert "::warning::Arb deal MKTX skipped" in capsys.readouterr().out


def test_refresh_rejects_mismatched_stock_deal_dates(tmp_path, capsys):
    def f(t):
        c = _closes(t)
        c["IRT"] = ("2026-10-30", 14.72)  # acquirer close from an older session than the target's
        return c
    assert ra.main(fetch=f, out=tmp_path / "o.json") == 1
    assert "price dates differ for CSR" in capsys.readouterr().err


def test_refresh_rejects_invalid_deals(tmp_path):
    bad = copy.deepcopy(BOOK)
    del bad["deals"][0]["target"]["as_of"]
    f = tmp_path / "deals.json"
    f.write_text(json.dumps(bad))
    assert ra.main(fetch=_closes, out=tmp_path / "o.json", deals=f) == 1


def test_committed_page_data_matches_deals():
    page = json.loads((ROOT / "site/data/arb.json").read_text())
    skipped = {s["id"] for s in page.get("skipped", [])}
    assert [d["id"] for d in page["deals"]] == [d["id"] for d in BOOK["deals"] if d["id"] not in skipped]
    for d in page["deals"]:
        assert all(d[k] == next(x for x in BOOK["deals"] if x["id"] == d["id"])[k] for k in arb.TERM_FIELDS)


# ---------- a failed download is not a delisting ----------
def _fake_yahoo(monkeypatch, outcomes):
    """Stands in for yfinance, no network. outcomes[ticker] lists what each successive request gets: an exception, or
    a close. A ticker not listed always answers. As in the real library, history() raises only when raise_errors is
    set and otherwise hands back an empty frame, and download() hides a failure as an all-NaN column."""
    import pandas as pd
    import yfinance as yf

    days = pd.DatetimeIndex(["2026-10-30", "2026-11-02"]).tz_localize("America/New_York")
    asked, pauses = [], []

    def answer(t):
        asked.append(t)
        seq = outcomes.get(t) or [_closes([t])[t][1]]
        return seq.pop(0) if len(seq) > 1 else seq[0]

    def history(t, raise_errors=False, timeout=None, **kw):
        assert timeout == 15  # keeps the arb step below its 10 minute limit when Yahoo hangs
        got = answer(t)
        if isinstance(got, Exception):
            if raise_errors:
                raise got
            return pd.DataFrame({"Close": []}, index=days[:0])
        return pd.DataFrame({"Close": [got, got]}, index=days)

    def download(tickers, **kw):
        cols = {}
        for t in tickers:
            got = answer(t)
            cols[(t, "Close")] = [float("nan")] * 2 if isinstance(got, Exception) else [got, got]
        return pd.DataFrame(cols, index=days.tz_localize(None))

    monkeypatch.setattr(yf, "download", download)
    monkeypatch.setattr(yf, "Ticker", lambda t: type("T", (), {"history": lambda self, **kw: history(t, **kw)})())
    monkeypatch.setattr("time.sleep", pauses.append)
    return asked, pauses


def _locked():
    from peewee import OperationalError  # what yfinance's own cache raised in the Dec 29 scan

    return OperationalError("database is locked")


def test_a_locked_download_is_retried_once_and_the_deal_is_priced(tmp_path, monkeypatch):
    asked, pauses = _fake_yahoo(monkeypatch, {"MKTX": [_locked(), 150.0]})
    out = tmp_path / "arb.json"
    assert ra.main(out=out) == 0
    page = json.loads(out.read_text())
    assert page["skipped"] == [] and "MKTX" in [d["id"] for d in page["deals"]]
    assert asked.count("MKTX") == 2 and len(pauses) == 1 and pauses[0] >= 1


def test_a_download_that_still_fails_says_why_and_keeps_only_the_last_price_date(tmp_path, monkeypatch, capsys):
    asked, _ = _fake_yahoo(monkeypatch, {"MKTX": [_locked()]})
    out = tmp_path / "arb.json"
    old = {"id": "MKTX", "calc": {"price_date": "2026-10-29", "target_price": 123.45}}
    out.write_text(json.dumps({"deals": [old], "skipped": []}))
    for _night in (1, 2):  # the second night reads the date back from the skipped entry
        assert ra.main(out=out) == 0
        page = json.loads(out.read_text())
        [s] = page["skipped"]
        assert s["id"] == "MKTX" and s["download_failed"] is True and s["last_price_date"] == "2026-10-29"
        assert s["reason"] == "price download failed for target MKTX (OperationalError)"
        assert s["target_ticker"] == "MKTX" and s["target"]
        assert "123.45" not in out.read_text() and "MKTX" not in [d["id"] for d in page["deals"]]
        assert "database is locked" not in out.read_text()  # the library's own words stay in the run's log
        assert "OperationalError('database is locked')" in capsys.readouterr().err
    assert asked.count("MKTX") == 4  # once and one retry, each night


def test_no_price_data_from_yahoo_still_reads_as_closed_or_delisted(tmp_path, monkeypatch):
    from yfinance.exceptions import YFPricesMissingError

    _fake_yahoo(monkeypatch, {"MKTX": [YFPricesMissingError("MKTX", "(period=10d)")]})
    out = tmp_path / "arb.json"
    assert ra.main(out=out) == 0
    [s] = json.loads(out.read_text())["skipped"]
    assert s["reason"] == "target MKTX: no price data from Yahoo (closed or delisted?)" and "download_failed" not in s


def test_a_night_without_prices_does_not_forget_the_last_price_date(tmp_path, monkeypatch):
    from yfinance.exceptions import YFPricesMissingError

    out = tmp_path / "arb.json"
    out.write_text(json.dumps({"deals": [{"id": "MKTX", "calc": {"price_date": "2026-10-29"}}]}))
    for why in (YFPricesMissingError("MKTX", "(period=10d)"), _locked()):
        _fake_yahoo(monkeypatch, {"MKTX": [why]})
        assert ra.main(out=out) == 0
        [s] = json.loads(out.read_text())["skipped"]
        assert s["last_price_date"] == "2026-10-29"


@pytest.mark.parametrize("old", ['[]', '"text"', '5', '{"deals": null}', '{"deals": [{}]}', '{"skipped": ["x"]}',
                                 '{"deals": [{"id": "MKTX", "calc": null}]}', '{"deals": [{"id": []}]}'])
def test_a_previous_page_of_the_wrong_shape_only_loses_the_last_dates(tmp_path, monkeypatch, old):
    _fake_yahoo(monkeypatch, {"MKTX": [_locked()]})
    out = tmp_path / "arb.json"
    out.write_text(old)
    assert ra.main(out=out) == 0
    [s] = json.loads(out.read_text())["skipped"]
    assert s["id"] == "MKTX" and s["last_price_date"] is None


def test_a_failed_acquirer_download_holds_back_only_its_stock_deal(tmp_path, monkeypatch):
    _fake_yahoo(monkeypatch, {"IRT": [_locked()]})
    out = tmp_path / "arb.json"
    assert ra.main(out=out) == 0
    page = json.loads(out.read_text())
    [s] = page["skipped"]
    assert s["id"] == "CSR" and s["download_failed"] is True
    assert s["reason"] == "price download failed for acquirer IRT (OperationalError)"
    assert len(page["deals"]) == len(BOOK["deals"]) - 1


def test_no_new_price_request_starts_once_the_time_budget_is_spent(monkeypatch):
    # one price request can make several web requests, so the 15 second timeout alone does not bound the step
    asked, _ = _fake_yahoo(monkeypatch, {})
    monkeypatch.setattr(ra, "time", SimpleNamespace(monotonic=lambda: 100.0 * len(asked), sleep=lambda s: None))
    closes = ra.yahoo_closes(["DV", "HZO", "IRT", "ITGR", "MKTX"])
    assert asked == ["DV", "HZO", "IRT"]  # started at 0, 100 and 200 seconds; the budget is 240
    assert sorted(closes) == ["DV", "HZO", "IRT"] and closes.failed == {"ITGR": "OutOfTime", "MKTX": "OutOfTime"}


def _run_arb_page(tmp_path, page, link=""):
    """Runs site/arb.js on a stub page and returns (table rows, deal panel)."""
    node = shutil.which("node")
    if not node:
        pytest.skip("node not installed")
    run = tmp_path / "run.js"
    run.write_text("""
const els = {};
const el = () => ({ innerHTML: "", textContent: "", addEventListener() {}, querySelectorAll: () => [],
  classList: { add() {}, remove() {} }, focus() {} });
global.document = { getElementById: (id) => (els[id] = els[id] || el()) };
global.window = { matchMedia: () => ({ matches: false }) };
global.location = { hash: %s };
global.fetch = () => Promise.resolve({ ok: true, json: () => Promise.resolve(%s) });
require(%s);
setTimeout(() => process.stdout.write(JSON.stringify([els["arb-rows"].innerHTML,
  (els["arb-panel"] || {}).innerHTML || ""])), 20);
""" % (json.dumps(link), json.dumps(page), json.dumps(str(ROOT / "site/arb.js"))))
    return json.loads(subprocess.run([node, str(run)], capture_output=True, text=True, check=True).stdout)


UNPRICED_PAGE = {
    "deals": [{"id": "AAA", "target_ticker": {"value": "AAA"}, "target": {"value": "Alpha"}, "calc": {}}],
    "skipped": [
        {"id": "HZO", "target_ticker": "HZO", "target": "MarineMax", "download_failed": True,
         "reason": "price download failed for target HZO (<Locked>)", "last_price_date": "2026-12-28"},
        {"id": "GONE", "reason": "target GONE: no price data from Yahoo (closed or delisted?)",
         "last_price_date": None}]}


def test_arb_page_lists_a_deal_whose_download_failed(tmp_path):
    rows, _ = _run_arb_page(tmp_path, UNPRICED_PAGE)
    assert "HZO" in rows and "MarineMax" in rows and "Not priced" in rows and "2026-12-28" in rows
    assert "&lt;Locked&gt;" in rows and "GONE" not in rows
    assert '<td class="wrap" colspan="8">' in rows  # other cells do not wrap, so a long reason would be cut off


def test_a_link_to_a_deal_without_a_price_says_so_instead_of_opening_another(tmp_path):
    _, panel = _run_arb_page(tmp_path, UNPRICED_PAGE, "#HZO")
    assert "HZO" in panel and "Not priced" in panel and "2026-12-28" in panel and "Alpha" not in panel
    _, panel = _run_arb_page(tmp_path, UNPRICED_PAGE, "#GONE")
    assert "GONE" in panel and "closed or delisted?" in panel and "unknown" in panel and "Alpha" not in panel
    _, panel = _run_arb_page(tmp_path, UNPRICED_PAGE)
    assert "Alpha" in panel


# ---------- watchdog ----------
def test_watchdog_arb_freshness():
    now = datetime(2026, 11, 4, 13, 7, tzinfo=timezone.utc)  # newest closed session: Tue Nov 3
    assert w.arb_freshness("2026-11-03", now)["stale"] is False
    assert w.arb_freshness("2026-11-02", now)["stale"] is False  # one session of slack
    assert w.arb_freshness("2026-10-30", now)["stale"] is True
    assert w.arb_freshness(None, now)["stale"] is True
    mon = datetime(2026, 11, 2, 13, 7, tzinfo=timezone.utc)  # newest closed: Fri Oct 30; slack back to Thu
    assert w.arb_freshness("2026-10-29", mon)["stale"] is False
    rep = w.build_report([date(2026, 11, 3)], now, "2026-10-30")
    assert rep["arb"] == {"as_of": "2026-10-30", "stale": True} and rep["status"] == "ok"
    assert "arb" not in w.build_report([date(2026, 11, 3)], now)


# ---------- EDGAR helpers (offline) ----------
def test_user_agent_has_no_personal_contact(monkeypatch):
    monkeypatch.delenv("SEC_USER_AGENT", raising=False)
    assert fd.user_agent() == fd.GENERIC_UA and "@" not in fd.GENERIC_UA
    monkeypatch.setenv("SEC_USER_AGENT", "Some Org ops")
    assert fd.user_agent() == "Some Org ops"
    assert "@" not in (ROOT / "scripts/fetch_deals.py").read_text()


def test_candidates_from_hits():
    hits = [
        {"_id": "0001193125-26-324933:d159148d8k.htm", "_source": {"form": "8-K", "items": ["1.01", "9.01"], "file_date": "2026-07-30",
                                                                  "display_names": ["MARKETAXESS HOLDINGS INC  (MKTX)  (CIK 0001278021)"]}},
        {"_id": "0001193125-26-324933:d159148dex991.htm", "_source": {"form": "8-K", "items": ["1.01"], "file_date": "2026-07-30",
                                                                     "display_names": ["MARKETAXESS HOLDINGS INC  (MKTX)  (CIK 0001278021)"]}},
        {"_id": "0001-26-1:x.htm", "_source": {"form": "8-K", "items": ["2.02"], "display_names": ["A (A) (CIK 1)"]}},
        {"_id": "0002-26-1:y.htm", "_source": {"form": "DEFM14A", "file_date": "2026-08-06",
                                               "display_names": ["Bleichroeder Acquisition Corp. II (BBCQ, BBCQU) (CIK 0002088295)"]}},
        {"_id": "0003-26-1:z.htm", "_source": {"form": "DEFM14A", "file_date": "2026-09-18",
                                               "display_names": ["MARKETAXESS HOLDINGS INC  (MKTX)  (CIK 0001278021)"]}},
    ]
    rows = fd.candidates_from_hits(hits)
    assert [r["form"] for r in rows] == ["8-K", "DEFM14A"]  # dup filing, non-1.01 8-K and SPAC dropped
    assert rows[0]["url"] == "https://www.sec.gov/Archives/edgar/data/1278021/000119312526324933/d159148d8k.htm"
    m = fd.merge_candidates(rows)
    assert len(m) == 1 and m[0]["ticker"] == "MKTX" and m[0]["forms"] == ["8-K", "DEFM14A"] and m[0]["file_date"] == "2026-09-18"


def test_search_url_and_display_name():
    u = fd.search_url('"Agreement and Plan of Merger"', "DEFM14A", date(2025, 11, 3), date(2026, 11, 3), 100)
    assert u.startswith(fd.EFTS + "?") and "forms=DEFM14A" in u and "startdt=2025-11-03" in u and "from=100" in u
    assert fd.parse_display_name("Centerspace (CSR) (CIK 0000798359)") == {"name": "Centerspace", "ticker": "CSR", "cik": 798359}
    assert fd.parse_display_name("Allegro Merger Corp. (CIK 0001720025)")["ticker"] is None


def test_parse_terms_best_effort():
    cash = fd.parse_terms("each Share will be converted into the right to receive $167.00 per Share in cash, without interest")
    assert cash == {"cash_per_share": 167.0, "exchange_ratio": None, "cvr_mentioned": False}
    stock = fd.parse_terms("The Exchange Ratio is fixed at 3.800 shares of IRT Common Stock")
    assert stock["exchange_ratio"] == 3.8 and stock["cash_per_share"] is None
    cvr = fd.parse_terms("$102.50 per share in cash, plus one contingent value right")
    assert cvr["cash_per_share"] == 102.5 and cvr["cvr_mentioned"]
    assert fd.parse_terms("nothing useful here") == {"cash_per_share": None, "exchange_ratio": None, "cvr_mentioned": False}
    assert "per share" in fd.html_text("<p>$1.00&nbsp;per share</p><script>x</script>")


def test_closing_events():
    hits = [{"_id": "a:1.htm", "_source": {"file_date": "2026-11-02", "items": ["2.01", "3.01"]}},
            {"_id": "b:1.htm", "_source": {"file_date": "2026-10-26", "items": ["1.02"]}},
            {"_id": "c:1.htm", "_source": {"file_date": "2026-10-20", "items": ["5.07"]}},
            {"_id": "d:1.htm", "_source": {"file_date": "2026-01-01", "items": ["2.01"]}}]
    ev = fd.closing_events(hits, "2026-08-01")
    assert [e["events"] for e in ev] == [["completed"], ["terminated"]]


# ---------- page ----------
def test_arb_page_basics():
    html = (ROOT / "site/arb.html").read_text()
    js = (ROOT / "site/arb.js").read_text()
    assert "Not investment advice" in html and "How to read this" in html
    assert 'data-nav="arb"' in html and 'aria-current="page"' in html
    assert 'href="arb.html" data-nav="arb"' in (ROOT / "site/index.html").read_text()
    assert 'load("data/arb.json")' in js or "data/arb.json" in js
    assert "Unverified" in js and "source_url" in js
    css = (ROOT / "site/arb.css").read_text()
    assert "prefers-reduced-motion" in css
    for f in ("arb.html", "arb.js", "arb.css"):
        t = (ROOT / "site" / f).read_text()
        assert not re.search(r"\b(buy|sell|price target)\b", t, re.I), f
        assert "\u2014" not in t and "\u2013" not in t, f


def test_refresh_rejects_nan_zero_prices_and_writes_atomically(tmp_path, capsys):
    out = tmp_path / "arb.json"
    out.write_text('{"old": true}')
    for bad in (float("nan"), float("inf"), 0.0, -1.0):
        f = lambda t, bad=bad: {k: (d, bad if k == "MKTX" else p) for k, (d, p) in _closes(t).items()}
        assert ra.main(fetch=f, out=out) == 1
        assert "bad price for MKTX" in capsys.readouterr().err
        assert json.loads(out.read_text()) == {"old": True}
    assert ra.main(fetch=_closes, out=out) == 0
    assert not (tmp_path / "arb.json.tmp").exists()
    assert "NaN" not in out.read_text()
