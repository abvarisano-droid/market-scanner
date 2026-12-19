"""Prerendered Today shell (scripts/prerender.py): built only from site/data files, never invents a number or a date."""
import datetime as dt
import html
import json
import re
from pathlib import Path

from scripts import prerender

ROOT = Path(__file__).resolve().parent.parent
SITE = ROOT / "site"

SUMMARY = {
    "asof": "2026-12-18",
    "dropped": {"bad values": 0, "illiquid": 96, "no data": 30, "short history": 58, "stale": 0},
    "funnel": {
        "baskets": {"index_levels": 16},
        "mispricing": {"universe": 2577, "passed_checks": 2393, "scored": 2365, "picks": 18},
        "swing": {"universe": 2577, "passed_checks": 2393, "scored": 2393, "picks": 30},
        "short_term": {"universe": 2577, "passed_checks": 2393, "scored": 2393, "picks": 30},
    },
    "horizons": {
        hz: {"top_bull": [{"ticker": "AAA" + hz[:1].upper(), "name": "Alpha Corp", "index": "S&P 500", "score": 66.0 + i, "label": "Bullish"} for i in range(12)],
             "top_bear": [], "counts": {"Bullish": 12, "Bearish": 0, "Neutral": 5}}
        for hz in ("mispricing", "swing", "short_term")
    },
    "indexes": [{"name": "S&P 500", "chg_1d": 0.0146}] * 16,
    "universe_fallbacks": [{"name": "Russell 2000", "asof": "2026-10-29", "source": "cache", "stale": True, "count": 1922, "date": "2026-12-18"}],
}
TRACK = {
    "asof": "2026-12-18", "calls_logged": 1822, "first_logged": "2026-10-30",
    "by_lens": {"swing": {"calls": 720, "windows": {"20": {"graded": 238, "hit_rate_pct": 65.1, "avg_excess_pct": 5.42}}}},
}


def numbers(text):
    return {float(x) for x in re.findall(r"\d+(?:\.\d+)?", text.replace(",", ""))}


def test_every_number_comes_from_the_data_files():
    out = prerender.build(SUMMARY, TRACK)
    m = SUMMARY["funnel"]["mispricing"]
    allowed = numbers(json.dumps(SUMMARY) + json.dumps(TRACK)) | {float(m["universe"] - m["passed_checks"])}  # dropped = universe - passed
    text = html.unescape(re.sub(r"<[^>]+>", " ", out))
    extra = numbers(text) - allowed
    assert not extra, f"numbers not in the data: {sorted(extra)}"
    for needle in ("Today", "Fri 18 Dec 2026", "2,577", "2,393", "184", "Russell 2000", 'href="#/track"'):
        assert needle in out, needle


def test_top_ten_per_horizon_and_stale_note():
    out = prerender.build(SUMMARY, TRACK)
    assert out.count("<table") == 3
    assert out.count("AAAM</") == 10
    assert "Stale" in out and "29 Oct 2026" in out


def test_static_badge_has_the_date_but_no_verdict():
    """Fresh or Stale cannot age without JS, so the built HTML never says it; the script adds the verdict."""
    for today in (dt.date(2026, 12, 18), dt.date(2027, 3, 1)):
        out = prerender.badge(SUMMARY, today)
        assert "Data as of" in out and "Fri 18 Dec 2026" in out
        assert "Fresh" not in out and "Stale" not in out and "stale" not in out
    page = (SITE / "index.html").read_text()
    badge = re.search(r"<!--prerender-badge:start-->(.*?)<!--prerender-badge:end-->", page, re.S).group(1)
    assert "Fresh" not in badge and "Stale" not in badge and "Data as of" in badge


def test_missing_fields_are_omitted_not_invented():
    out = prerender.build({"asof": "2026-12-18"}, {})
    assert "Today" in out and "Fri 18 Dec 2026" in out
    assert "<table" not in out and "None" not in out and "NaN" not in out
    assert prerender.build({}, {}) == ""


def test_index_html_block_matches_the_current_data():
    html = (SITE / "index.html").read_text()
    summary = json.loads((SITE / "data" / "summary.json").read_text())
    track = json.loads((SITE / "data" / "track.json").read_text())
    today = prerender.parse(summary["asof"])
    assert prerender.fill(html, summary, track, today) == html, "run python3 scripts/prerender.py"
    assert "<!--prerender:start-->" in html and "<!--prerender:end-->" in html
    assert 'class="skip"' in html and 'rel="canonical" href="https://market-scanner-gamma.vercel.app/"' in html
    assert "https://market-scanner-gamma.vercel.app/og.png" in html
    assert "<noscript>" in html and "aria-busy" not in html
