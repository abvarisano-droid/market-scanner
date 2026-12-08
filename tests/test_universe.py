"""Russell 2000 constituents: parser, cache and multi-index tags. No network."""
from pathlib import Path

import pytest

from scanner import universe

FIX = Path(__file__).resolve().parent / "fixtures" / "iwm_holdings_sample.csv"


def test_parse_keeps_us_equities_only():
    asof, rows = universe.parse_ishares_holdings(FIX.read_text())
    assert asof == "2026-10-29"
    assert [r["ticker"] for r in rows] == ["ABCD", "BF-B", "IJKL"]  # dots to dashes, deduped, no cash/futures/non-US


def test_parse_rejects_html():
    with pytest.raises(ValueError):
        universe.parse_ishares_holdings("<!DOCTYPE html><html><body>sign in</body></html>")


def test_cache_roundtrip(tmp_path):
    asof, rows = universe.parse_ishares_holdings(FIX.read_text())
    p = tmp_path / "russell2000.csv"
    universe.write_russell_cache(asof, rows, p)
    assert universe.read_russell_cache(p) == ("2026-10-29", ["ABCD", "BF-B", "IJKL"])
    assert universe.read_russell_cache(tmp_path / "missing.csv") == ("", [])


def test_failed_fetch_keeps_cache(tmp_path, monkeypatch):
    p = tmp_path / "russell2000.csv"
    universe.write_russell_cache("2026-10-29", [{"ticker": "ABCD", "name": "", "sector": "", "weight": ""}], p)
    monkeypatch.setattr(universe, "RUSSELL_CACHE", p)

    class Resp:
        text = FIX.read_text()  # valid file but far too small to trust

    import requests
    monkeypatch.setattr(requests, "get", lambda *a, **k: Resp())
    assert universe.russell_constituents(live=True) == ["ABCD"]  # fell back to the cache
    assert universe.read_russell_cache(p)[0] == "2026-10-29"


def test_overlap_keeps_both_tags(tmp_path, monkeypatch):
    p = tmp_path / "russell2000.csv"
    universe.write_russell_cache("2026-10-29", [{"ticker": t, "name": "", "sector": "", "weight": ""} for t in ("AAPL", "ABCD")], p)
    monkeypatch.setattr(universe, "RUSSELL_CACHE", p)
    tags = universe.universe_tags(["S&P 500", "Russell 2000"], live=False)
    assert tags["AAPL"] == ["S&P 500", "Russell 2000"] and tags["ABCD"] == ["Russell 2000"]
    assert universe.full_universe(["S&P 500", "Russell 2000"], live=False)["AAPL"] == "S&P 500"


class _Resp:
    def __init__(self, text, status=200, headers=None):
        self.text, self.status_code, self.headers = text, status, headers or {}


def _setup(monkeypatch, tmp_path, resp):
    import requests
    monkeypatch.setattr(universe, "RUSSELL_CACHE", tmp_path / "r.csv")
    monkeypatch.setattr(requests, "get", lambda *a, **k: resp)


def test_html_response_is_a_failed_pull(tmp_path, monkeypatch, caplog):
    _setup(monkeypatch, tmp_path, _Resp("<!DOCTYPE html><html><body>Access check</body></html>", headers={"Content-Type": "text/html"}))
    with pytest.raises(ValueError, match="HTML page instead of a CSV"):
        universe.fetch_russell(tmp_path / "r.csv")
    assert not (tmp_path / "r.csv").exists()
    with caplog.at_level("WARNING"):
        assert universe.russell_constituents(live=True) == []
    assert "HTML page instead of a CSV" in caplog.text


def test_missing_cache_and_failed_pull_marks_dropped(tmp_path, monkeypatch):
    _setup(monkeypatch, tmp_path, _Resp("<html></html>"))
    tags = universe.universe_tags(["S&P 500", "Russell 2000"], live=True)
    assert universe.RUSSELL in universe.DROPPED and "no cached list" in universe.DROPPED[universe.RUSSELL]
    assert tags and all("Russell 2000" not in v for v in tags.values())


def test_cache_fallback_is_not_dropped(tmp_path, monkeypatch):
    _setup(monkeypatch, tmp_path, _Resp("<html></html>"))
    universe.write_russell_cache("2026-10-29", [{"ticker": "ABCD", "name": "", "sector": "", "weight": ""}], tmp_path / "r.csv")
    universe.universe_tags(["Russell 2000"], live=True)
    assert universe.DROPPED == {}


def test_valid_csv_still_loads(tmp_path, monkeypatch):
    monkeypatch.setattr(universe, "MIN_RUSSELL", 3)
    _setup(monkeypatch, tmp_path, _Resp(FIX.read_text(), headers={"Content-Type": "text/csv"}))
    asof, tickers = universe.fetch_russell(tmp_path / "r.csv")
    assert asof == "2026-10-29" and tickers == ["ABCD", "BF-B", "IJKL"]
    universe.universe_tags(["Russell 2000"], live=True)
    assert universe.DROPPED == {}


# ---- 2026-12-07 gap fixes: robust IWM pull, loud fallbacks, full Nasdaq 100 list ----------------------------
REAL = Path(__file__).resolve().parent / "fixtures" / "iwm_holdings_realistic.csv"


class _BytesResp:
    def __init__(self, body: bytes, status=200, headers=None, cookies=None, url=""):
        self.content, self.status_code, self.headers, self.cookies, self.url = body, status, headers or {}, cookies, url

    @property
    def text(self):
        return self.content.decode("latin-1")  # what requests guesses when the server sends no charset


def test_parse_real_layout_bom_crlf_nbsp_and_legal_text():
    asof, rows = universe.parse_ishares_holdings(REAL.read_bytes().decode("utf-8-sig"))
    assert asof == "2026-12-11"
    assert [r["ticker"] for r in rows] == ["ABCD", "MOG-A", "CAFE", "UVWX"]  # cash, futures, Canada and legal text dropped


def test_fetch_decodes_utf8_when_no_charset(tmp_path, monkeypatch):
    import requests
    monkeypatch.setattr(universe, "MIN_RUSSELL", 4)
    monkeypatch.setattr(requests, "get", lambda *a, **k: _BytesResp(REAL.read_bytes(), headers={"Content-Type": "text/csv"}))
    universe.fetch_russell(tmp_path / "r.csv")
    names = dict(zip(*[__import__("pandas").read_csv(tmp_path / "r.csv")[c] for c in ("ticker", "name")]))
    assert names["CAFE"] == "CAFÉ HOLDINGS INC"


def test_html_first_then_csv_after_fund_page_visit(tmp_path, monkeypatch):
    import requests
    monkeypatch.setattr(universe, "MIN_RUSSELL", 4)
    calls = []
    html = _BytesResp(b"<!DOCTYPE html><html><body>Holdings</body></html>", headers={"Content-Type": "text/html"})
    page = _BytesResp(b"<html></html>", headers={"Content-Type": "text/html"}, cookies={"session": "x"})
    csv_ = _BytesResp(REAL.read_bytes(), headers={"Content-Type": "text/csv"})

    def get(url, **k):
        calls.append((url, k.get("cookies"), k["headers"].get("Referer")))
        return [html, page, csv_][len(calls) - 1]

    monkeypatch.setattr(requests, "get", get)
    asof, tickers = universe.fetch_russell(tmp_path / "r.csv")
    assert asof == "2026-12-11" and tickers == ["ABCD", "MOG-A", "CAFE", "UVWX"]
    assert [c[0] for c in calls] == [universe.IWM_URL, universe.IWM_PAGE, universe.IWM_URL]
    assert calls[2][1] == {"session": "x"} and calls[0][2] == universe.IWM_PAGE
    assert "Mozilla" not in universe.IWM_HEADERS["User-Agent"]  # honest client name, no browser disguise


def test_html_error_names_status_type_and_url(tmp_path, monkeypatch):
    import requests
    r = _BytesResp(b"<html>x</html>", headers={"Content-Type": "text/html"}, url="https://www.ishares.com/us/site-entry")
    monkeypatch.setattr(requests, "get", lambda *a, **k: r)
    with pytest.raises(ValueError, match="text/html.*site-entry"):
        universe.fetch_russell(tmp_path / "r.csv")


def test_failed_pull_with_cache_is_flagged_and_stale(tmp_path, monkeypatch, caplog):
    _setup(monkeypatch, tmp_path, _Resp("<html></html>", headers={"Content-Type": "text/html"}))
    universe.write_russell_cache("2026-10-29", [{"ticker": "ABCD", "name": "", "sector": "", "weight": ""}], tmp_path / "r.csv")
    with caplog.at_level("WARNING"):
        universe.universe_tags(["Russell 2000"], live=True)
    fb = universe.FALLBACKS["Russell 2000"]
    assert fb["source"] == "cache" and fb["asof"] == "2026-10-29" and fb["count"] == 1
    assert fb["stale"] is (fb["age_days"] > universe.RUSSELL_STALE_DAYS)
    assert "UNIVERSE FALLBACK: Russell 2000" in caplog.text and "HTML page" in fb["reason"]
    universe.universe_tags(["Russell 2000"], live=False)  # an offline run is not a fallback
    assert universe.FALLBACKS == {}


def test_cache_age_days():
    assert universe.cache_age_days("2026-10-29", today="2026-12-07") == 39
    assert universe.cache_age_days("", today="2026-12-07") is None


def test_refresh_script_imports_a_saved_file(tmp_path, monkeypatch, capsys):
    from scripts import refresh_russell
    monkeypatch.setattr(universe, "MIN_RUSSELL", 4)
    cache = tmp_path / "r.csv"
    universe.write_russell_cache("2026-10-29", [{"ticker": t, "name": "", "sector": "", "weight": ""} for t in ("ABCD", "OLDX")], cache)
    assert refresh_russell.main(["--file", str(REAL), "--dry-run"], cache=cache) == 0
    assert universe.read_russell_cache(cache)[0] == "2026-10-29"  # dry run writes nothing
    assert refresh_russell.main(["--file", str(REAL)], cache=cache) == 0
    assert universe.read_russell_cache(cache) == ("2026-12-11", ["ABCD", "MOG-A", "CAFE", "UVWX"])
    out = capsys.readouterr().out
    assert "Added 3" in out and "Removed 1: OLDX" in out
    monkeypatch.setattr(universe, "MIN_RUSSELL", 1000)
    assert refresh_russell.main(["--file", str(REAL)], cache=cache) == 1  # too few rows: old list kept
    assert universe.read_russell_cache(cache)[0] == "2026-12-11"


def _wiki_html(col: str, tickers, extra_small_table=True) -> str:
    small = ("<table><tr><th>Ticker</th><th>Added</th></tr>" + "".join(f"<tr><td>ZZ{i}</td><td>x</td></tr>" for i in range(5))
             + "</table>") if extra_small_table else ""
    rows = "".join(f"<tr><td>Company {t}</td><td>{t}</td><td>Tech</td></tr>" for t in tickers)
    return f"<html><body>{small}<table><tr><th>Company</th><th>{col}</th><th>Sector</th></tr>{rows}</table></body></html>"


NDX = [f"N{chr(65 + i // 26)}{chr(65 + i % 26)}" for i in range(101)]


@pytest.mark.parametrize("col", ["Ticker", "Symbol", "Ticker[14]", "ticker symbol"])
def test_nasdaq_table_found_under_any_ticker_header(col):
    import io

    import pandas as pd
    tables = pd.read_html(io.StringIO(_wiki_html(col, NDX)))
    assert universe.tickers_from_tables(tables, "Nasdaq 100", prefer="Ticker") == NDX


def test_nasdaq_table_with_too_few_names_is_rejected():
    import io

    import pandas as pd
    tables = pd.read_html(io.StringIO(_wiki_html("Ticker", NDX[:30])))
    with pytest.raises(ValueError, match="90 to 110"):
        universe.tickers_from_tables(tables, "Nasdaq 100")


def test_dotted_and_exchange_prefixed_tickers():
    import pandas as pd
    t = pd.DataFrame({"Symbol": ["NYSE: MMM", "BRK.B", "AAPL[a]"] + [f"D{chr(65 + i // 26)}{chr(65 + i % 26)}" for i in range(27)]})
    got = universe.tickers_from_tables([t], "Dow Jones")
    assert got[:3] == ["MMM", "BRK-B", "AAPL"] and len(got) == 30


def _wiki(monkeypatch, tmp_path, html=None, exc=None):
    import requests
    monkeypatch.setattr(universe, "UNIVERSE_DIR", tmp_path)

    def get(*a, **k):
        if exc:
            raise exc
        return _Resp(html)

    monkeypatch.setattr(requests, "get", get)


def test_nasdaq_live_list_is_cached_and_used_when_live_fails(tmp_path, monkeypatch, caplog):
    _wiki(monkeypatch, tmp_path, html=_wiki_html("Ticker", NDX))
    assert universe.constituents("Nasdaq 100") == NDX and universe.FALLBACKS == {}
    assert universe.read_list_cache("Nasdaq 100")[1] == NDX
    mtime = (tmp_path / "nasdaq100.csv").stat().st_mtime_ns
    universe.constituents("Nasdaq 100")
    assert (tmp_path / "nasdaq100.csv").stat().st_mtime_ns == mtime  # unchanged list: file not rewritten
    _wiki(monkeypatch, tmp_path, exc=OSError("blocked"))
    with caplog.at_level("WARNING"):
        tags = universe.universe_tags(["Nasdaq 100"], live=True)
    assert len(tags) == 101
    fb = universe.FALLBACKS["Nasdaq 100"]
    assert fb["source"] == "cache" and fb["count"] == 101 and "blocked" in fb["reason"]
    assert "UNIVERSE FALLBACK: Nasdaq 100" in caplog.text


def test_nasdaq_builtin_backup_is_loud(tmp_path, monkeypatch, caplog):
    _wiki(monkeypatch, tmp_path, html=_wiki_html("Ticker", NDX[:30]))  # page parses but the list is far too short
    with caplog.at_level("WARNING"):
        tags = universe.universe_tags(["Nasdaq 100"], live=True)
    assert len(tags) == len(universe.FALLBACK["Nasdaq 100"])
    fb = universe.FALLBACKS["Nasdaq 100"]
    assert fb["source"] == "builtin" and fb["count"] == len(universe.FALLBACK["Nasdaq 100"])
    assert "NOT the full index" in caplog.text
    assert not (tmp_path / "nasdaq100.csv").exists()  # a bad pull never becomes the cache


# ---- 2026-12-08: Wikipedia moved the Nasdaq 100 and Dow tables onto list pages ----------------------------------
def _pages(monkeypatch, tmp_path, by_page: dict):
    """Fake Wikipedia: the last path segment of the URL picks the response; unknown pages are a 404."""
    import requests
    monkeypatch.setattr(universe, "UNIVERSE_DIR", tmp_path)
    monkeypatch.setattr(universe, "FALLBACKS", {})  # module state; earlier tests may have left entries
    seen = []

    def get(url, *a, **k):
        page = url.rsplit("/", 1)[-1]
        seen.append(page)
        return _Resp(by_page[page]) if page in by_page else _Resp("not found", status=404)

    monkeypatch.setattr(requests, "get", get)
    return seen


def test_list_page_is_tried_first():
    for name in ("Nasdaq 100", "Dow Jones"):
        urls, _ = universe.WIKI[name]
        assert urls[0].rsplit("/", 1)[-1].startswith("List_of_") and len(urls) == 2


def test_list_page_wins_and_old_article_is_not_fetched(tmp_path, monkeypatch):
    seen = _pages(monkeypatch, tmp_path, {"List_of_NASDAQ-100_companies": _wiki_html("Ticker", NDX)})
    assert universe.constituents("Nasdaq 100") == NDX and universe.FALLBACKS == {}
    assert seen == ["List_of_NASDAQ-100_companies"]


def test_old_article_is_the_backup_page(tmp_path, monkeypatch):
    dow = [f"D{chr(65 + i)}" for i in range(26)] + ["MMM", "AAPL", "KO", "V"]
    seen = _pages(monkeypatch, tmp_path, {"Dow_Jones_Industrial_Average": _wiki_html("Symbol", dow)})
    assert universe.constituents("Dow Jones") == dow and universe.FALLBACKS == {}
    assert seen == ["List_of_Dow_Jones_Industrial_Average_companies", "Dow_Jones_Industrial_Average"]


def test_every_failed_page_is_named_in_the_fallback_reason(tmp_path, monkeypatch):
    # list page 404s, old article has only the history table: the reason must name both
    _pages(monkeypatch, tmp_path, {"Nasdaq-100": "<table><tr><th>Year</th><th>Close</th></tr><tr><td>1985</td><td>132</td></tr></table>"})
    universe.universe_tags(["Nasdaq 100"], live=True)
    reason = universe.FALLBACKS["Nasdaq 100"]["reason"]
    assert "List_of_NASDAQ-100_companies: Wikipedia returned HTTP 404" in reason
    assert "Nasdaq-100: no table with a ticker column" in reason
